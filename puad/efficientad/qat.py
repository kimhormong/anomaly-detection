"""QAT distillation of selected pretrained EfficientAD networks.

Run from the repository root with: python -m puad.efficientad.qat --help
Unselected networks stay FP32. No ImageNet dataset is required.
"""
import argparse
import copy
import json
import os
from pathlib import Path

import torch
import torch.nn.functional as F
from torch.ao.quantization import disable_observer, get_default_qat_qconfig_mapping
from torch.ao.quantization.quantize_fx import convert_fx, prepare_qat_fx
from torch.utils.data import DataLoader
from tqdm import trange, tqdm

from puad.dataset import build_dataset
from puad.efficientad.inference import EfficientADInference
from puad.networks import AutoEncoder, PDN_M, PDN_S
from puad.puad import PUAD


def load_pretrained(root, size, dataset, category):
    root = Path(root) / f"{size}_size"
    weights = root / dataset / category
    network = PDN_S if size == "s" else PDN_M
    teacher, student = network(384), network(768)
    autoencoder = AutoEncoder(384, 256)
    # Explicit CPU mapping also loads checkpoints originally saved on CUDA.
    teacher.load_state_dict(torch.load(root / "teacher" / "teacher.pt", map_location="cpu"))
    student.load_state_dict(torch.load(weights / "student.pt", map_location="cpu"))
    autoencoder.load_state_dict(torch.load(weights / "autoencoder.pt", map_location="cpu"))
    return EfficientADInference(
        teacher, student, autoencoder,
        torch.load(weights / "mu.pt", map_location="cpu"),
        torch.load(weights / "sigma.pt", map_location="cpu"),
        torch.load(weights / "quantile.pt", map_location="cpu"), device="cpu",
    )


def calibrate(model, validation):
    """Recompute quantiles from normal validation images after INT8 conversion."""
    maps = {"student": [], "autoencoder": []}
    with torch.no_grad():
        for image in tqdm(validation, desc="Validation score calibration"):
            image = image.unsqueeze(0)
            teacher = model.normalization(model.teacher(image))
            student = model.student(image)
            autoencoder = model.autoencoder(image)
            channels = teacher.shape[1]
            errors = {
                "student": (teacher - student[:, :channels]).square(),
                "autoencoder": (autoencoder - student[:, channels:]).square(),
            }
            for name, error in errors.items():
                maps[name].append(F.interpolate(
                    error.mean(1, keepdim=True), size=(256, 256), mode="bilinear"
                ).flatten())
    quantiles = {}
    for name, values in maps.items():
        low, high = torch.quantile(torch.cat(values), torch.tensor([0.9, 0.995]))
        if not torch.isfinite(low + high) or high <= low:
            raise ValueError(f"Invalid validation quantiles for {name}")
        quantiles[f"q_a_{name}"] = low
        quantiles[f"q_b_{name}"] = high
    for name, value in quantiles.items():
        setattr(model, name, value)
    return quantiles


class FP16Teacher(torch.nn.Module):
    """Run teacher convolutions in FP16; keep scoring and normalization FP32."""
    def __init__(self, teacher):
        super().__init__()
        self.teacher = teacher.half().eval()
        self.set_execution_device()

    def set_execution_device(self):
        device = os.environ.get("PUAD_TEACHER_DEVICE", "auto")
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device not in ("cpu", "cuda"):
            raise ValueError("PUAD_TEACHER_DEVICE must be auto, cpu, or cuda")
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("PUAD_TEACHER_DEVICE=cuda requires an available CUDA GPU")
        self.teacher.to(device)

    def forward(self, images):
        device = next(self.teacher.parameters()).device
        features = self.teacher(images.to(device=device, dtype=torch.float16))
        return features.to(device=images.device, dtype=torch.float32)


def load_qat(output_dir):
    """Load CPU INT8 networks and use CUDA for the FP16 teacher when available."""
    output = Path(output_dir)
    config = json.loads((output / "config.json").read_text())
    backend = config["backend"]
    if backend not in torch.backends.quantized.supported_engines:
        raise ValueError(f"Unsupported quantization backend: {backend}")
    torch.backends.quantized.engine = backend
    network = PDN_S if config["size"] == "s" else PDN_M
    teacher, autoencoder = network(384), AutoEncoder(384, 256)
    selected = config.get("targets", "student").split("+")
    networks = {"teacher": teacher, "autoencoder": autoencoder}
    for name in ("student", "teacher", "autoencoder"):
        if name in selected:
            networks[name] = torch.jit.load(str(output / f"{name}_int8.pt"), map_location="cpu")
        else:
            if name == "teacher" and config.get("teacher_precision") == "fp16":
                networks[name].half()
            networks[name].load_state_dict(torch.load(output / f"{name}.pt", map_location="cpu"))
    if config.get("teacher_precision") == "fp16":
        if "teacher" in selected:
            raise ValueError("FP16 teacher cannot also be selected for INT8")
        networks["teacher"] = FP16Teacher(networks["teacher"])
    stats = torch.load(output / "normalization.pt", map_location="cpu")
    inference = EfficientADInference(
        networks["teacher"], networks["student"], networks["autoencoder"],
        stats["mu"], stats["sigma"],
        torch.load(output / "quantile.pt", map_location="cpu"), device="cpu",
    )
    if isinstance(inference.teacher, FP16Teacher):
        # EfficientADInference.to(cpu) moves all children during construction.
        inference.teacher.set_execution_device()
    return inference


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_path", type=Path, help="Single MVTec AD or LOCO category directory")
    parser.add_argument("model_dir_path", type=Path)
    parser.add_argument("output_dir", type=Path, help="Must be a new directory")
    parser.add_argument("--size", choices=("s", "m"), default="s")
    parser.add_argument("--targets", choices=("student", "student+teacher", "student+autoencoder",
                                             "student+teacher+autoencoder"), default="student")
    parser.add_argument("--steps", type=int, default=1000)
    parser.add_argument("--teacher-precision", choices=("fp32", "fp16"), default="fp32",
                        help="Precision of the unquantized teacher; normalization stays FP32")
    parser.add_argument("--teacher-steps", type=int, help="Override updates for the teacher only (>= 2)")
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--backend", choices=("fbgemm", "qnnpack"), default="fbgemm")
    parser.add_argument("--device", choices=("cpu", "cuda"),
                        default="cuda" if torch.cuda.is_available() else "cpu")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--evaluate", action="store_true", help="Evaluate INT8 EfficientAD and refit/evaluate PUAD")
    args = parser.parse_args()
    if args.steps < 2 or not 0 < args.lr < float("inf"):
        parser.error("--steps must be >= 2 and --lr must be finite and positive")
    if args.teacher_precision == "fp16" and "teacher" in args.targets.split("+"):
        parser.error("--teacher-precision fp16 cannot be combined with teacher INT8 targets")
    if args.teacher_steps is not None and (args.teacher_steps < 2 or "teacher" not in args.targets.split("+")):
        parser.error("--teacher-steps requires a selected teacher and must be >= 2")
    if args.backend not in torch.backends.quantized.supported_engines:
        parser.error(f"Backend {args.backend} is unavailable")
    if args.output_dir.exists():
        parser.error("output_dir exists; choose a new directory to preserve previous results")
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA is unavailable; use --device cpu")
    torch.manual_seed(args.seed)
    torch.backends.quantized.engine = args.backend
    dataset = args.dataset_path.resolve()
    train, valid, test = build_dataset(str(dataset))
    if not len(train) or not len(valid):
        parser.error("Normal training and validation sets must be nonempty")
    model = load_pretrained(args.model_dir_path, args.size, dataset.parent.name, dataset.name)
    args.output_dir.mkdir(parents=True)
    config = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    config.update(torch_version=str(torch.__version__), method="QAT output distillation",
                  teacher_normalization="original_fp32")
    (args.output_dir / "config.json").write_text(json.dumps(config, indent=2))
    for name in args.targets.split("+"):
        # Reset each network's seed so its training is comparable across variants.
        torch.manual_seed(args.seed)
        original = getattr(model, name)
        reference = copy.deepcopy(original).to(args.device).eval().requires_grad_(False)
        prepared = prepare_qat_fx(
            copy.deepcopy(original).cpu().train(), get_default_qat_qconfig_mapping(args.backend),
            (torch.zeros(1, 3, 256, 256),),
        ).to(args.device)
        optimizer = torch.optim.Adam(prepared.parameters(), lr=args.lr)
        loader = DataLoader(train, batch_size=1, shuffle=True)
        batches = iter(loader)
        steps = args.teacher_steps if name == "teacher" and args.teacher_steps is not None else args.steps
        with trange(steps, desc=f"QAT {dataset.name}/{name}") as progress:
            for step in progress:
                if step == int(steps * 0.8):
                    prepared.apply(disable_observer)
                try:
                    images = next(batches)
                except StopIteration:
                    batches = iter(loader)
                    images = next(batches)
                images = images.to(args.device)
                with torch.no_grad():
                    target = reference(images)
                loss = F.mse_loss(prepared(images), target)
                if not torch.isfinite(loss):
                    raise RuntimeError(f"Non-finite QAT loss for {name}")
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
                progress.set_postfix(loss=loss.item())
        prepared.eval().apply(disable_observer)
        torch.save(prepared.cpu().state_dict(), args.output_dir / f"{name}_qat_state.pt")
        converted = convert_fx(prepared.cpu().eval())
        torch.jit.save(torch.jit.script(converted), str(args.output_dir / f"{name}_int8.pt"))
        setattr(model, name, converted)
        del reference, prepared, optimizer
    for name in ("teacher", "autoencoder"):
        if name not in args.targets.split("+"):
            torch.save(getattr(model, name).state_dict(), args.output_dir / f"{name}.pt")
    if args.teacher_precision == "fp16":
        model.teacher = FP16Teacher(model.teacher)
        torch.save(model.teacher.teacher.state_dict(), args.output_dir / "teacher.pt")
    # Keep the pretrained FP32 teacher statistics for every target combination.
    print("Preserving original FP32 teacher normalization", flush=True)
    torch.save({"mu": model.normalization.mean, "sigma": model.normalization.std},
               args.output_dir / "normalization.pt")
    print("Calibrating CPU INT8 validation scores", flush=True)
    torch.save(calibrate(model, valid), args.output_dir / "quantile.pt")
    if args.evaluate:
        # Evaluate the serialized deployment model, including refitting PUAD.
        model = load_qat(args.output_dir)
        efficient, efficient_types = model.auroc_for_anomalies(test)
        puad = PUAD(feature_extractor="student")
        puad.load_efficient_ad(model)
        puad.train(train)
        puad.valid(valid)
        combined, combined_types = puad.auroc_for_anomalies(test)
        results = {"efficient_ad_image_auroc": float(efficient),
                   "puad_image_auroc": float(combined),
                   "efficient_ad_by_anomaly": {k: float(v) for k, v in efficient_types.items()},
                   "puad_by_anomaly": {k: float(v) for k, v in combined_types.items()}}
        (args.output_dir / "results.json").write_text(json.dumps(results, indent=2))
        print(json.dumps(results, indent=2))
    print(f"Saved QAT experiment to {args.output_dir}")


if __name__ == "__main__":
    main()
