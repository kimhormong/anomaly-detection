from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

from simulator.models import (
    CATEGORY_SPECS,
    TENSORRT_MODEL_VERSION,
    CategorySpec,
    InferenceOutput,
)

logger = logging.getLogger("simulator")

PUAD_ROOT = Path(__file__).resolve().parents[2]
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
LN_3 = math.log(3.0)  # logit(0.75): anchors threshold_f1_max at 0.75 (NG / Critical)


def _build_jet_lut() -> np.ndarray:
    """256x3 uint8 thermal/jet lookup table (deep blue -> cyan -> yellow -> red)."""
    x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    r = np.clip(1.5 - np.abs(4.0 * x - 3.0), 0.0, 1.0)
    g = np.clip(1.5 - np.abs(4.0 * x - 2.0), 0.0, 1.0)
    b = np.clip(1.5 - np.abs(4.0 * x - 1.0), 0.0, 1.0)
    return np.stack([r, g, b], axis=-1).mul(255.0).astype(np.uint8) if hasattr(r, "mul") else (np.stack([r, g, b], axis=-1) * 255.0).astype(np.uint8)


_JET_LUT = _build_jet_lut()


def normalize_puad_score(raw_score: float, threshold: float) -> float:
    """Map PUAD v2 4-cue score into [0, 1] via shifted sigmoid with F1-Max anchored at 0.75."""
    scale = max(0.25 * max(threshold, 0.0), 0.75)
    z = max(-60.0, min(60.0, LN_3 + (raw_score - threshold) / scale))
    return round(1.0 / (1.0 + math.exp(-z)), 6)


def render_heatmap_png(
    image_path: Path,
    anomaly_map: np.ndarray,
    max_side: int = 512,
) -> bytes:
    """Blend quantile-calibrated PUAD v2 anomaly_map onto the inspection image as PNG bytes."""
    with Image.open(image_path) as raw_img:
        rgb = raw_img.convert("RGB")
        width, height = rgb.size
        scale = min(1.0, float(max_side) / float(max(width, height)))
        if scale < 1.0:
            width = max(1, int(round(width * scale)))
            height = max(1, int(round(height * scale)))
            rgb = rgb.resize((width, height), Image.Resampling.BILINEAR)
        base = np.asarray(rgb, dtype=np.float32)

    amap = np.asarray(anomaly_map, dtype=np.float32).squeeze()
    amap_img = Image.fromarray(amap, mode="F").resize(
        (width, height), Image.Resampling.BILINEAR
    )
    amap_resized = np.asarray(amap_img, dtype=np.float32)

    # In EfficientAD/PUAD, q_a (90% normal) -> 0.0 and q_b (99.5% normal) -> 0.1.
    # Suppress normal background below 0.05 and scale hotspot peaks cleanly.
    floor = 0.05
    ceil = max(0.28, float(np.percentile(amap_resized, 99.8)))
    norm_map = np.clip((amap_resized - floor) / max(ceil - floor, 1e-6), 0.0, 1.0)

    lut_idx = np.clip((norm_map * 255.0).astype(np.int32), 0, 255)
    heat_rgb = _JET_LUT[lut_idx].astype(np.float32)

    # Subtle cool tint on normal regions, ramping up to vivid 0.65 alpha on anomaly hotspots.
    alpha = (0.10 + 0.55 * np.power(norm_map, 0.75))[..., None]
    blended = np.clip((1.0 - alpha) * base + alpha * heat_rgb, 0.0, 255.0).astype(
        np.uint8
    )

    buffer = io.BytesIO()
    Image.fromarray(blended, mode="RGB").save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


@dataclass(frozen=True)
class CategoryDataset:
    spec: CategorySpec
    good_images: tuple[Path, ...]
    anomaly_images: tuple[Path, ...]

    @property
    def all_images(self) -> tuple[Path, ...]:
        return self.good_images + self.anomaly_images


def discover_category_dataset(dataset_root: Path, spec: CategorySpec) -> CategoryDataset:
    test_dir = dataset_root / spec.dataset_subdir / spec.category / "test"
    if not test_dir.is_dir():
        raise FileNotFoundError(
            f"Missing test dataset directory for category '{spec.category}': {test_dir}"
        )

    good_images: list[Path] = []
    anomaly_images: list[Path] = []
    for subdir in sorted(p for p in test_dir.iterdir() if p.is_dir()):
        files = sorted(
            f
            for f in subdir.rglob("*")
            if f.is_file() and f.suffix.lower() in IMAGE_SUFFIXES
        )
        if subdir.name == "good":
            good_images.extend(files)
        else:
            anomaly_images.extend(files)

    if not good_images:
        raise FileNotFoundError(
            f"No normal ('good') test images found for category '{spec.category}' in {test_dir}"
        )
    if not anomaly_images:
        raise FileNotFoundError(
            f"No anomaly test images found for category '{spec.category}' in {test_dir}"
        )

    return CategoryDataset(
        spec=spec,
        good_images=tuple(good_images),
        anomaly_images=tuple(anomaly_images),
    )


def discover_all_category_datasets(
    dataset_root: Path, categories: Sequence[str]
) -> dict[str, CategoryDataset]:
    return {
        category: discover_category_dataset(dataset_root, CATEGORY_SPECS[category])
        for category in categories
    }


class InferenceBackend(Protocol):
    async def warmup(self, categories: Sequence[str]) -> None: ...

    async def infer(self, category: str, image_path: Path) -> InferenceOutput: ...

    def close(self) -> None: ...


def _verify_engine_bundle(engine_dir: Path) -> None:
    required = (
        "teacher.engine",
        "student.engine",
        "autoencoder.engine",
        "normalization.pt",
        "quantile.pt",
        "cue_stats.pt",
    )
    missing = [name for name in required if not (engine_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(
            f"Incomplete PUAD v2 Final TensorRT bundle in {engine_dir}; missing: {', '.join(missing)}"
        )

    manifest_path = engine_dir / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        teacher_prec = manifest.get("teacher_precision", "")
        student_prec = manifest.get("student_precision", "")
        ae_prec = manifest.get("autoencoder_precision", "")
        if teacher_prec != "fp16":
            raise ValueError(
                f"Expected FP16 teacher in {manifest_path}, got '{teacher_prec}'"
            )
        if "int8" not in student_prec:
            raise ValueError(
                f"Expected INT8 student in {manifest_path}, got '{student_prec}'"
            )
        if "int8" not in ae_prec:
            raise ValueError(
                f"Expected INT8 autoencoder in {manifest_path}, got '{ae_prec}'"
            )


class PUADV2Backend:
    """Runs PUAD v2 Final inference on a dedicated thread."""

    def __init__(self, engines_root: Path, runtime: str = "tensorrt") -> None:
        self.engines_root = engines_root
        self._runtime = runtime
        self._device = "cpu" if runtime == "onnx" else "cuda"
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="puad_v2")
        self._models: dict[str, object] = {}
        self._thresholds: dict[str, float] = {}
        self._transform = None
        self._torch = None
        self._F = None

    def _load_sync(self, categories: Sequence[str]) -> None:
        if str(PUAD_ROOT) not in sys.path:
            sys.path.insert(0, str(PUAD_ROOT))

        import torch
        import torch.nn.functional as F
        import torchvision.transforms as T

        from v2_final_tensorrt.puad_v2_tensorrt import (
            PUADV2TensorRT,
            load_tensorrt_efficient_ad,
        )

        if self._runtime == "onnx":
            from simulator.onnx_backend import load_onnx_efficient_ad

            load_model = load_onnx_efficient_ad
        else:
            load_model = load_tensorrt_efficient_ad

        self._torch = torch
        self._F = F
        self._transform = T.Compose(
            [
                T.Resize((256, 256)),
                T.ToTensor(),
                T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
            ]
        )

        t0 = time.perf_counter()
        dummy = torch.zeros((1, 3, 256, 256), device=self._device)
        for category in categories:
            if category in self._models:
                continue
            spec = CATEGORY_SPECS[category]
            engine_dir = self.engines_root / spec.domain / spec.category
            if self._runtime == "tensorrt":
                _verify_engine_bundle(engine_dir)

            puad = PUADV2TensorRT(calibration_source="validation")
            puad.load_efficient_ad(load_model(engine_dir))
            puad.load_cue_stats(engine_dir / "cue_stats.pt")
            _ = puad.test(dummy)

            self._models[category] = puad
            self._thresholds[category] = (
                float(puad.threshold_f1_max)
                if puad.threshold_f1_max is not None
                else 0.0
            )

        if self._device == "cuda":
            torch.cuda.synchronize()
        elapsed = time.perf_counter() - t0
        logger.info(
            "Loaded PUAD v2 Final (%s) for %d categories in %.2fs",
            self._runtime,
            len(categories),
            elapsed,
        )

    def _forward_with_map(self, puad, batch) -> tuple[float, np.ndarray]:
        """Return the 4-cue raw score and 256x256 anomaly map in a single pass."""
        torch = self._torch
        F = self._F
        model = puad.efficient_ad_inference

        with torch.no_grad():
            teacher_output = model.normalization(model.teacher(batch))
            student_output = model.student(batch)
            autoencoder_output = model.autoencoder(batch)

            half = student_output.shape[1] // 2
            student_st = student_output[:, :half, :, :]
            student_ae = student_output[:, half:, :, :]

            diff_st = (teacher_output - student_st) ** 2
            diff_ae = (autoencoder_output - student_ae) ** 2

            s_map = F.interpolate(
                diff_st.mean(1, keepdim=True),
                (model.img_size, model.img_size),
                mode="bilinear",
            )
            a_map = F.interpolate(
                diff_ae.mean(1, keepdim=True),
                (model.img_size, model.img_size),
                mode="bilinear",
            )

            s_map = (
                0.1 * (s_map - model.q_a_student) / (model.q_b_student - model.q_a_student)
            )
            a_map = (
                0.1
                * (a_map - model.q_a_autoencoder)
                / (model.q_b_autoencoder - model.q_a_autoencoder)
            )
            anomaly_map = 0.5 * s_map + 0.5 * a_map

            pixel_max_t = anomaly_map.flatten(1).max(dim=1).values
            cell_vals_t = F.adaptive_max_pool2d(
                anomaly_map, (puad.grid_size, puad.grid_size)
            ).flatten()
            dae_std_t = diff_ae.std(dim=(-2, -1), unbiased=False).squeeze(0)
            student_feat_t = student_st.mean(dim=(-2, -1)).squeeze(0)

            packed = (
                torch.cat([pixel_max_t, cell_vals_t, dae_std_t, student_feat_t])
                .cpu()
                .numpy()
            )
            amap_np = anomaly_map.squeeze().cpu().numpy().astype(np.float32)

        n_cells = puad.grid_size * puad.grid_size
        c_dim = dae_std_t.shape[0]
        pixel_max = float(packed[0])
        cell_vals = packed[1 : 1 + n_cells]
        dae_std = packed[1 + n_cells : 1 + n_cells + c_dim]
        student_feat = packed[1 + n_cells + c_dim :]

        raw_cs = float(np.max((cell_vals - puad.cell_mean) / puad.cell_std))
        raw_var = float(np.linalg.norm((dae_std - puad.dae_mu) @ puad.pca_proj))
        diff = student_feat - puad.student_mean
        raw_maha = float(
            np.sqrt(max(0.0, float(np.dot(np.dot(diff, puad.cov_inv), diff))))
        )

        zp = (pixel_max - puad.p_mu) / puad.p_sd
        zcs = (raw_cs - puad.cs_mu) / puad.cs_sd
        zv = (raw_var - puad.v_mu) / puad.v_sd
        zm = (puad._log_maha(raw_maha) - puad.lm_mu) / puad.lm_sd
        return float(zp + zcs + zv + zm), amap_np

    def _infer_sync(self, category: str, image_path: Path) -> InferenceOutput:
        puad = self._models[category]
        threshold = self._thresholds[category]
        torch = self._torch

        with Image.open(image_path) as img:
            rgb = img.convert("RGB")
        tensor = self._transform(rgb).unsqueeze(0).to(self._device)
        if self._device == "cuda":
            torch.cuda.synchronize()

        t0 = time.perf_counter()
        raw_score, amap_np = self._forward_with_map(puad, tensor)
        if self._device == "cuda":
            torch.cuda.synchronize()
        latency_ms = (time.perf_counter() - t0) * 1000.0

        normalized_score = normalize_puad_score(raw_score, threshold)
        return InferenceOutput(
            raw_score=round(raw_score, 6),
            normalized_score=normalized_score,
            threshold=round(threshold, 6),
            is_anomaly=raw_score >= threshold,
            latency_ms=round(latency_ms, 2),
            image_path=image_path,
            anomaly_map=amap_np,
            model_version="onnx-cpu" if self._runtime == "onnx" else TENSORRT_MODEL_VERSION,
        )

    async def warmup(self, categories: Sequence[str]) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor, self._load_sync, list(categories))

    async def infer(self, category: str, image_path: Path) -> InferenceOutput:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor, self._infer_sync, category, image_path
        )

    def close(self) -> None:
        self._models.clear()
        self._executor.shutdown(wait=True)


PUADV2TensorRTBackend = PUADV2Backend
