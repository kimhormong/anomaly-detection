from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

MVTEC_AD_CATEGORIES: tuple[str, ...] = (
    "bottle",
    "cable",
    "capsule",
    "carpet",
    "grid",
    "hazelnut",
    "leather",
    "metal_nut",
    "pill",
    "screw",
    "tile",
    "toothbrush",
    "transistor",
    "wood",
    "zipper",
)

MVTEC_LOCO_CATEGORIES: tuple[str, ...] = (
    "breakfast_box",
    "juice_bottle",
    "pushpins",
    "screw_bag",
    "splicing_connectors",
)

ALL_CATEGORIES: tuple[str, ...] = MVTEC_AD_CATEGORIES + MVTEC_LOCO_CATEGORIES
TENSORRT_MODEL_VERSION = "trt_t-fp16_s-int8_ae-int8"


@dataclass(frozen=True)
class CategorySpec:
    category: str
    domain: str
    dataset_subdir: str

    @property
    def domain_label(self) -> str:
        return "MVTec LOCO" if self.domain == "mvtec_loco_ad" else "MVTec AD"

    @property
    def display_name(self) -> str:
        title = self.category.replace("_", " ").title()
        return f"{title} ({self.domain_label})"


CATEGORY_SPECS: dict[str, CategorySpec] = {
    **{
        cat: CategorySpec(
            category=cat,
            domain="mvtec_ad",
            dataset_subdir="mvtec_anomaly_detection",
        )
        for cat in MVTEC_AD_CATEGORIES
    },
    **{
        cat: CategorySpec(
            category=cat,
            domain="mvtec_loco_ad",
            dataset_subdir="mvtec_loco_anomaly_detection",
        )
        for cat in MVTEC_LOCO_CATEGORIES
    },
}


class Mode(str, Enum):
    NORMAL = "normal"
    SPIKE = "spike"
    DEGRADATION = "degradation"
    RECOVERY = "recovery"
    NOISY = "noisy"
    REPLAY = "replay"
    MIXED = "mixed"

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class InferenceOutput:
    raw_score: float
    normalized_score: float
    threshold: float
    is_anomaly: bool
    latency_ms: float
    image_path: Path
    anomaly_map: Any | None = None
    model_version: str = TENSORRT_MODEL_VERSION


@dataclass(frozen=True)
class AnomalyResult:
    device_id: str
    timestamp: datetime
    product_id: str
    raw_score: float
    normalized_score: float
    latency_ms: float
    model_name: str = "puad_v2_final"
    model_version: str = TENSORRT_MODEL_VERSION
    image_path: Path | None = None

    def form_fields(self) -> dict[str, str]:
        return {
            "device_id": self.device_id,
            "timestamp": self.timestamp.isoformat(),
            "product_id": self.product_id,
            "raw_score": str(self.raw_score),
            "normalized_score": str(self.normalized_score),
            "latency_ms": str(self.latency_ms),
            "model_name": self.model_name,
            "model_version": self.model_version,
        }
