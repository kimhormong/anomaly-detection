from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

from puad.efficientad.inference import EfficientADInference
from v2_final_tensorrt.puad_v2_tensorrt import _safe_torch_load


class ONNXNetwork(torch.nn.Module):
    def __init__(self, path: Path, options: ort.SessionOptions) -> None:
        super().__init__()
        self.session = ort.InferenceSession(
            path, sess_options=options, providers=["CPUExecutionProvider"]
        )
        input_metadata = self.session.get_inputs()[0]
        self.input_name = input_metadata.name
        self.input_dtype = (
            np.float16 if input_metadata.type == "tensor(float16)" else np.float32
        )

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        array = np.ascontiguousarray(images.numpy(), dtype=self.input_dtype)
        (output,) = self.session.run(None, {self.input_name: array})
        return torch.from_numpy(output).float()


def load_onnx_efficient_ad(bundle: Path) -> EfficientADInference:
    options = ort.SessionOptions()
    # The simulator runs one frame at a time and can open three sessions per category.
    options.intra_op_num_threads = 1
    stats = _safe_torch_load(bundle / "normalization.pt")
    return EfficientADInference(
        teacher=ONNXNetwork(bundle / "teacher.onnx", options),
        student=ONNXNetwork(bundle / "student.onnx", options),
        autoencoder=ONNXNetwork(bundle / "autoencoder.onnx", options),
        mu=stats["mu"],
        sigma=stats["sigma"],
        quantile=_safe_torch_load(bundle / "quantile.pt"),
        img_size=256,
        device="cpu",
    )
