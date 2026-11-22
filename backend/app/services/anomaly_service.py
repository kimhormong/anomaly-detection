import base64
import logging
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from fastapi import UploadFile

from app.core.errors import AppError
from app.db.repository import Repository
from app.models.anomaly import (
    AnomalyImage,
    AnomalyImagePage,
    AnomalyInput,
    AnomalyRecord,
    AnomalyResult,
    ImageCursor,
    PagedAnomalyImages,
    Status,
)
from app.services.config_service import ConfigService
from app.services.device_service import DeviceService
from app.services.image_service import ImageService
from app.services.trend_service import TrendService
from app.services.websocket_service import WebSocketHub

logger = logging.getLogger(__name__)


def record_key(record: AnomalyRecord) -> tuple[datetime, str]:
    return record.timestamp, record.id


class AnomalyService:
    def __init__(
        self,
        repository: Repository,
        devices: DeviceService,
        configs: ConfigService,
        images: ImageService,
        hub: WebSocketHub,
        history_limit: int,
    ):
        self.repository, self.devices, self.configs = repository, devices, configs
        self.images, self.hub, self.history_limit = images, hub, history_limit
        self.trends = TrendService()

    async def _derive(self, rows: list[AnomalyRecord]) -> list[AnomalyResult]:
        results = []
        for device_id in sorted({r.device_id for r in rows}):
            selected = sorted([r for r in rows if r.device_id == device_id], key=record_key)
            config = await self.configs.get(device_id)
            # Warm up the MA and lagged MA before the requested range. The extra
            # sample handles inclusive timestamp boundaries; UUIDs order timestamp ties.
            count = config.ma_window + config.roc_window
            context = await self.repository.records(
                device_id, None, selected[0].timestamp, count + len(selected) + 1
            )
            preceding = sorted(
                [r for r in context if record_key(r) < record_key(selected[0])], key=record_key
            )[-count:]
            # A large equal-timestamp group could conceal older context. Fail explicitly.
            if len(context) == count + len(selected) + 1 and len(preceding) < count:
                raise AppError(
                    422,
                    "ambiguous_history_boundary",
                    "Too many equal-timestamp records; narrow the query",
                )
            ids = {r.id for r in selected}
            results.extend(
                r for r in self.trends.calculate(preceding + selected, config) if r.id in ids
            )
        return sorted(results, key=record_key, reverse=True)

    async def ingest(self, value: AnomalyInput, image: UploadFile | None) -> AnomalyResult:
        device = await self.devices.get(value.device_id)
        if not device.enabled:
            raise AppError(409, "device_disabled", "Device is disabled")
        timestamp = value.timestamp.astimezone(UTC)
        record = AnomalyRecord(
            **value.model_dump(exclude={"timestamp"}), timestamp=timestamp, id=uuid4().hex
        )
        if image is not None:
            record.image_url = await self.images.save(image, value.device_id, timestamp)
        # Calculate before persistence, so a failed read cannot leave a committed
        # measurement while returning an error. The app lock serializes mutations.
        try:
            result = (await self._derive([record]))[0]
            await self.repository.insert_anomaly(record)
        except Exception:
            if record.image_url:
                await self.images.delete(record.image_url)
            raise
        self.hub.broadcast({"type": "anomaly", **result.model_dump(mode="json")})
        logger.debug("anomaly_ingested device_id=%s id=%s", value.device_id, record.id)
        return result

    async def history(
        self,
        device_id: str | None,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        status: Status | None,
        has_image: bool | None,
    ) -> list[AnomalyResult]:
        if start and end and start > end:
            raise AppError(422, "invalid_time_range", "start_time must precede end_time")
        if device_id:
            await self.devices.get(device_id)
        filtered = status is not None or has_image is not None
        scan_limit = self.history_limit if filtered else limit
        rows = await self.repository.records(device_id, start, end, scan_limit + 1)
        if filtered and len(rows) > self.history_limit:
            raise AppError(422, "history_range_too_large", "Narrow the time range or device filter")
        derived = await self._derive(rows[:scan_limit])
        return [
            r
            for r in derived
            if (status is None or r.status == status)
            and (has_image is None or bool(r.image_url) == has_image)
        ][:limit]

    async def image_history(
        self, device_id: str, limit: int, cursor: str | None
    ) -> AnomalyImagePage:
        await self.devices.get(device_id)
        before = None
        if cursor:
            try:
                decoded = base64.b64decode(
                    cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True
                )
                position = ImageCursor.model_validate_json(decoded)
                if position.device_id != device_id:
                    raise ValueError("Device mismatch")
                before = (position.timestamp, position.id)
            except ValueError:
                raise AppError(
                    422, "invalid_image_cursor", "Invalid image pagination cursor"
                ) from None
        rows = await self.repository.image_records(device_id, limit + 1, before)
        selected = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = selected[-1]
            position = ImageCursor(device_id=device_id, timestamp=last.timestamp, id=last.id)
            next_cursor = (
                base64.urlsafe_b64encode(position.model_dump_json().encode()).decode().rstrip("=")
            )
        return AnomalyImagePage(
            items=[
                AnomalyImage(
                    **row.model_dump(),
                    score=(
                        row.normalized_score if row.normalized_score is not None else row.raw_score
                    ),
                )
                for row in selected
            ],
            next_cursor=next_cursor,
        )

    async def paged_images(
        self, device_id: str, limit: int, page: int, sort: Literal["asc", "desc"] = "desc"
    ) -> PagedAnomalyImages:
        await self.devices.get(device_id)
        total = await self.repository.image_count(device_id)
        rows = await self.repository.image_records(
            device_id, limit, offset=(page - 1) * limit, sort=sort
        )
        return PagedAnomalyImages(
            items=[
                AnomalyImage(
                    **row.model_dump(),
                    score=(
                        row.normalized_score if row.normalized_score is not None else row.raw_score
                    ),
                )
                for row in rows
            ],
            page=page,
            total=total,
            total_pages=(total + limit - 1) // limit,
        )
