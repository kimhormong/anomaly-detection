import base64
import logging
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from fastapi import UploadFile

from app.core.errors import AppError
from app.db.repository import Repository
from app.models.analysis import DeviceAnalysis
from app.models.anomaly import (
    AnomalyImage,
    AnomalyImagePage,
    AnomalyInput,
    AnomalyRecord,
    AnomalyResult,
    ImageCursor,
    PagedAnomalyEvents,
    PagedAnomalyImages,
    ReviewedRecord,
    Status,
)
from app.models.review import Review
from app.services.analysis_service import analyse
from app.services.config_service import ConfigService
from app.services.device_service import DeviceService
from app.services.image_service import ImageService
from app.services.trend_service import TrendService
from app.services.websocket_service import WebSocketHub

logger = logging.getLogger(__name__)

# Rows fetched per database query while streaming a CSV export.
EXPORT_CHUNK = 5000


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
        self.alerts = None  # an AlertService, wired up in create_app
        # Newest rows analysed per request; older ones are reported as truncated.
        self.analysis_limit = 200_000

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
        if self.alerts is not None:
            # Alerting must never make an accepted measurement look failed.
            try:
                await self.alerts.on_result(result)
            except Exception:
                logger.exception("alert_check_failed device_id=%s", value.device_id)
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

    async def paged_events(
        self,
        device_id: str,
        limit: int,
        page: int,
        sort: Literal["asc", "desc"] = "desc",
        start: datetime | None = None,
        end: datetime | None = None,
        has_image: bool | None = None,
        product: str | None = None,
    ) -> PagedAnomalyEvents:
        """Every inspection result one device sent, a page at a time, exactly as stored.

        No trend values are derived here: the rows are what the client submitted.
        """
        if start and end and start > end:
            raise AppError(422, "invalid_time_range", "start_time must precede end_time")
        await self.devices.get(device_id)
        total = await self.repository.event_count(device_id, start, end, has_image, product)
        rows = await self.repository.event_records(
            device_id,
            limit,
            offset=(page - 1) * limit,
            sort=sort,
            start=start,
            end=end,
            has_image=has_image,
            product=product,
        )
        reviews = await self.repository.reviews(device_id, [row.id for row in rows])
        items = [
            ReviewedRecord(**row.model_dump(), review=reviews.get(row.id, (None,))[0])
            for row in rows
        ]
        return PagedAnomalyEvents(
            items=items,
            page=page,
            total=total,
            total_pages=(total + limit - 1) // limit,
        )

    async def analysis(
        self, device_id: str, start: datetime | None = None, end: datetime | None = None
    ) -> DeviceAnalysis:
        """Accuracy, score spread and problem images, judged at the device's NG threshold."""
        if start and end and start > end:
            raise AppError(422, "invalid_time_range", "start_time must precede end_time")
        await self.devices.get(device_id)
        config = await self.configs.get(device_id)
        rows = await self.repository.analysis_rows(device_id, start, end, self.analysis_limit + 1)
        truncated = len(rows) > self.analysis_limit
        reviews = await self.repository.reviews(device_id)
        return analyse(
            device_id,
            rows[: self.analysis_limit],
            config.critical_threshold,
            truncated,
            {anomaly_id: verdict for anomaly_id, (verdict, _) in reviews.items()},
        )

    async def _reviewable(self, device_id: str, anomaly_id: str) -> None:
        await self.devices.get(device_id)
        if await self.repository.record(device_id, anomaly_id) is None:
            raise AppError(404, "anomaly_not_found", "Inspection result not found")

    async def review(self, device_id: str, anomaly_id: str) -> Review:
        await self._reviewable(device_id, anomaly_id)
        verdict, reviewed_at = (await self.repository.reviews(device_id, [anomaly_id])).get(
            anomaly_id, (None, None)
        )
        return Review(
            anomaly_id=anomaly_id, device_id=device_id, verdict=verdict, reviewed_at=reviewed_at
        )

    async def save_review(self, device_id: str, anomaly_id: str, verdict: str | None) -> Review:
        """Record what an operator says the item really was; None withdraws the review."""
        await self._reviewable(device_id, anomaly_id)
        reviewed_at = datetime.now(UTC)
        await self.repository.save_review(anomaly_id, device_id, verdict or "cleared", reviewed_at)
        return Review(
            anomaly_id=anomaly_id,
            device_id=device_id,
            verdict=verdict,
            reviewed_at=reviewed_at if verdict else None,
        )

    async def export_rows(
        self,
        device_id: str,
        sort: Literal["asc", "desc"] = "desc",
        start: datetime | None = None,
        end: datetime | None = None,
        has_image: bool | None = None,
        product: str | None = None,
    ):
        """Every matching result with its review, in chunks, for the CSV download."""
        if start and end and start > end:
            raise AppError(422, "invalid_time_range", "start_time must precede end_time")
        await self.devices.get(device_id)
        reviews = await self.repository.reviews(device_id)

        async def chunks():
            offset = 0
            while True:
                rows = await self.repository.event_records(
                    device_id,
                    EXPORT_CHUNK,
                    offset=offset,
                    sort=sort,
                    start=start,
                    end=end,
                    has_image=has_image,
                    product=product,
                )
                if not rows:
                    return
                yield [(row, reviews.get(row.id, (None,))[0]) for row in rows]
                if len(rows) < EXPORT_CHUNK:
                    return
                offset += EXPORT_CHUNK

        return chunks()
