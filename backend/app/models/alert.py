from typing import Literal

from pydantic import AwareDatetime

from app.models.common import Model

# critical: status rose to NG; warning: status rose to Warning; stale: stopped reporting.
AlertKind = Literal["critical", "warning", "stale"]


class Alert(Model):
    id: str
    device_id: str
    kind: AlertKind
    message: str
    raised_at: AwareDatetime
    value: float | None = None  # moving average for status alerts
    anomaly_id: str | None = None  # the result that raised a status alert
    last_seen_at: AwareDatetime | None = None  # stale alerts: the last report
    acknowledged_at: AwareDatetime | None = None


class AlertList(Model):
    items: list[Alert]
    open_count: int
