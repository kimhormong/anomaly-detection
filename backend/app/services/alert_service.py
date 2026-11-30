"""Raises alerts when a device's status rises or it stops reporting.

A device has at most one open (unacknowledged) alert of each kind, so a device
that stays NG doesn't raise a new alert on every result.
"""

import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.db.repository import Repository
from app.models.alert import Alert, AlertKind, AlertList
from app.models.anomaly import AnomalyResult, Status
from app.services.device_service import DeviceService
from app.services.websocket_service import WebSocketHub

logger = logging.getLogger(__name__)

LEVEL = {Status.NORMAL: 0, Status.DEGRADING: 0, Status.WARNING: 1, Status.CRITICAL: 2}
# Recent alerts consulted for duplicates and listings.
RECENT_LIMIT = 1000


def _elapsed(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    return f"{hours}h" if hours < 48 else f"{hours // 24}d"


class AlertService:
    def __init__(
        self,
        repository: Repository,
        devices: DeviceService,
        hub: WebSocketHub,
        stale_after: timedelta,
    ):
        self.repository, self.devices, self.hub = repository, devices, hub
        self.stale_after = stale_after
        # Last status seen per device since start-up; unknown counts as Normal.
        self.levels: dict[str, int] = {}

    async def _recent(self) -> list[Alert]:
        alerts = await self.repository.alerts(RECENT_LIMIT)
        acks = await self.repository.alert_acks([a.id for a in alerts])
        return [a.model_copy(update={"acknowledged_at": acks.get(a.id)}) for a in alerts]

    async def _raise(self, alert: Alert) -> Alert:
        await self.repository.insert_alert(alert)
        self.hub.broadcast({"type": "alert", **alert.model_dump(mode="json")})
        logger.info("alert_raised device_id=%s kind=%s", alert.device_id, alert.kind)
        return alert

    async def _is_open(self, device_id: str, kind: AlertKind) -> bool:
        return any(
            a.device_id == device_id and a.kind == kind and a.acknowledged_at is None
            for a in await self._recent()
        )

    async def on_result(self, result: AnomalyResult) -> Alert | None:
        """Raise an alert when this result's status is higher than the last one."""
        level = LEVEL[result.status]
        previous = self.levels.get(result.device_id, 0)
        self.levels[result.device_id] = level
        if level <= previous or level == 0:
            return None
        kind: AlertKind = "critical" if level == 2 else "warning"
        if await self._is_open(result.device_id, kind):
            return None
        device = await self.devices.get(result.device_id)
        label = "NG (Not Good)" if kind == "critical" else "Warning"
        return await self._raise(
            Alert(
                id=uuid4().hex,
                device_id=result.device_id,
                kind=kind,
                message=(f"{device.name} is {label}: moving average {result.moving_average:.3f}"),
                raised_at=datetime.now(UTC),
                value=result.moving_average,
                anomaly_id=result.id,
            )
        )

    async def check_stale(self, now: datetime | None = None) -> list[Alert]:
        """Raise a stale alert for each enabled device silent for too long.

        A device only gets a new stale alert after it has reported again.
        """
        now = now or datetime.now(UTC)
        last_seen = await self.repository.last_seen()
        recent = await self._recent()
        raised = []
        for device in await self.repository.devices():
            seen = last_seen.get(device.device_id)
            if not device.enabled or seen is None or now - seen <= self.stale_after:
                continue
            already = any(
                a.device_id == device.device_id and a.kind == "stale" and a.raised_at >= seen
                for a in recent
            )
            if already:
                continue
            raised.append(
                await self._raise(
                    Alert(
                        id=uuid4().hex,
                        device_id=device.device_id,
                        kind="stale",
                        message=(
                            f"{device.name} has stopped reporting: no results for "
                            f"{_elapsed((now - seen).total_seconds())}"
                        ),
                        raised_at=now,
                        last_seen_at=seen,
                    )
                )
            )
        return raised

    async def list_alerts(self, status: str = "open", limit: int = 100) -> AlertList:
        alerts = await self._recent()
        open_alerts = [a for a in alerts if a.acknowledged_at is None]
        items = open_alerts if status == "open" else alerts
        return AlertList(items=items[:limit], open_count=len(open_alerts))

    async def acknowledge(self, alert_ids: list[str] | None = None) -> AlertList:
        """Acknowledge the given alerts, or every open alert when none are given."""
        now = datetime.now(UTC)
        open_ids = {a.id for a in await self._recent() if a.acknowledged_at is None}
        for alert_id in open_ids if alert_ids is None else set(alert_ids) & open_ids:
            await self.repository.save_alert_ack(alert_id, now)
        self.hub.broadcast({"type": "alerts_changed"})
        return await self.list_alerts("open")
