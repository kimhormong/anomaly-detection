from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Mode(StrEnum):
    NORMAL = "normal"
    SPIKE = "spike"
    DEGRADATION = "degradation"
    RECOVERY = "recovery"
    NOISY = "noisy"
    MIXED = "mixed"


@dataclass(frozen=True)
class AnomalyResult:
    device_id: str
    timestamp: datetime
    product_id: str
    raw_score: float
    normalized_score: float
    latency_ms: float
    model_name: str = "simulated_model"
    model_version: str = "simulation_v1"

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
