from typing import Literal

from pydantic import AwareDatetime

from app.models.common import Model


class Confusion(Model):
    """Counts over labelled rows, judged at the device's NG threshold."""

    caught: int = 0  # defective, flagged NG
    missed: int = 0  # defective, passed
    false_alarms: int = 0  # good, flagged NG
    correct_passes: int = 0  # good, passed


class ScorePoint(Model):
    """One inspection result for the score scatter plot."""

    timestamp: AwareDatetime
    score: float
    label: Literal["good", "defective", "unlabelled"]
    product_id: str | None
    image: str | None  # product_id prefix of its image, when labelled


class ProblemImage(Model):
    image: str  # product_id prefix; pass as `product` to filter the events table
    name: str
    kind: str
    good: bool
    inspections: int
    misjudged: int
    median_score: float
    issue: Literal["false_alarm", "missed", "near_threshold"]


class DeviceAnalysis(Model):
    device_id: str
    total: int
    labelled: int
    reviewed: int  # labelled results whose label came from an operator review
    threshold: float
    truncated: bool
    confusion: Confusion
    points: list[ScorePoint]  # newest first, at most POINT_LIMIT
    points_truncated: bool
    problem_images: list[ProblemImage]
