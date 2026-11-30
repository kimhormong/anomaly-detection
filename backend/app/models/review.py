from typing import Literal

from pydantic import AwareDatetime

from app.models.common import Model

# An operator's verdict on one inspection result: what the item really was.
Verdict = Literal["defective", "good"]


class ReviewInput(Model):
    verdict: Verdict | None  # None clears an earlier review


class Review(Model):
    anomaly_id: str
    device_id: str
    verdict: Verdict | None
    reviewed_at: AwareDatetime | None
