from datetime import datetime
from typing import Any

from pydantic import Field, model_validator

from app.models.common import DeviceId, Model


class TrendConfigInput(Model):
    ma_window: int = Field(default=20, ge=1, le=1000)
    roc_window: int = Field(default=5, ge=1, le=1000)
    warning_threshold: float = Field(default=0.5, ge=0)
    critical_threshold: float = Field(default=0.75, ge=0)
    degrading_roc_threshold: float = Field(default=0.01, ge=0)
    enabled: bool = True

    @model_validator(mode="after")
    def ordered_thresholds(self):
        if self.warning_threshold >= self.critical_threshold:
            raise ValueError("warning_threshold must be lower than critical_threshold")
        return self


class TrendConfig(TrendConfigInput):
    device_id: str = "default"
    version: int = 1
    created_at: datetime
    updated_at: datetime


class DashboardConfigInput(Model):
    selected_devices: list[DeviceId] = Field(default_factory=list, max_length=1000)
    default_history_minutes: int = Field(default=60, ge=1, le=525600)
    preferences: dict[str, Any] = Field(default_factory=dict)


class DashboardConfig(DashboardConfigInput):
    version: int
    updated_at: datetime


class ApplyAllTrendResult(Model):
    default_config: TrendConfig
    applied_devices: int
