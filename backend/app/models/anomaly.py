from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, Field

from app.models.common import DeviceId, Model


class Status(StrEnum):
    NORMAL = "NORMAL"
    DEGRADING = "DEGRADING"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AnomalyInput(Model):
    device_id: DeviceId
    timestamp: AwareDatetime
    product_id: str | None = Field(default=None, max_length=128)
    raw_score: float
    normalized_score: float | None = Field(default=None, ge=0, le=1)
    model_name: str | None = Field(default=None, max_length=128)
    model_version: str = Field(min_length=1, max_length=128)
    latency_ms: float | None = Field(default=None, ge=0)


class AnomalyRecord(AnomalyInput):
    id: str
    image_url: str | None = None


class AnomalyResult(AnomalyRecord):
    score: float
    moving_average: float
    rate_of_change: float
    status: Status
    config_version: int
    config_device_id: str


class AnomalyImage(AnomalyRecord):
    image_url: str
    score: float


class ImageCursor(Model):
    device_id: DeviceId
    timestamp: AwareDatetime
    id: str = Field(pattern=r"^[0-9a-f]{32}$")


class AnomalyImagePage(Model):
    items: list[AnomalyImage]
    next_cursor: str | None = None


class PagedAnomalyImages(Model):
    items: list[AnomalyImage]
    page: int
    total: int
    total_pages: int


class ReviewedRecord(AnomalyRecord):
    """A stored inspection result plus the operator's current verdict, if any."""

    review: Literal["defective", "good"] | None = None


class PagedAnomalyEvents(Model):
    items: list[ReviewedRecord]
    page: int
    total: int
    total_pages: int
