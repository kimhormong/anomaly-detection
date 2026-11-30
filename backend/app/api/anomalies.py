import asyncio
import csv
import io
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, File, Form, Path, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, ValidationError

from app.api.dependencies import container
from app.core.errors import AppError
from app.models.analysis import DeviceAnalysis
from app.models.anomaly import (
    AnomalyImagePage,
    AnomalyInput,
    AnomalyResult,
    PagedAnomalyEvents,
    PagedAnomalyImages,
    Status,
)
from app.models.common import DeviceId
from app.models.review import Review, ReviewInput
from app.services.export_service import MAX_ROWS, build_workbook

router = APIRouter(prefix="/api/v1/anomalies", tags=["anomalies"])

# Result ids are uuid4 hex strings.
AnomalyId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


@router.post("", response_model=AnomalyResult, status_code=201)
async def ingest(
    device_id: Annotated[DeviceId, Form()],
    timestamp: Annotated[AwareDatetime, Form()],
    raw_score: Annotated[float, Form()],
    model_version: Annotated[str, Form()],
    product_id: Annotated[str | None, Form()] = None,
    normalized_score: Annotated[float | None, Form()] = None,
    model_name: Annotated[str | None, Form()] = None,
    latency_ms: Annotated[float | None, Form()] = None,
    image: Annotated[UploadFile | None, File()] = None,
    c=Depends(container),
):
    try:
        data = AnomalyInput(
            device_id=device_id,
            timestamp=timestamp,
            raw_score=raw_score,
            model_version=model_version,
            product_id=product_id,
            normalized_score=normalized_score,
            model_name=model_name,
            latency_ms=latency_ms,
        )
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from None
    async with c.lock:
        return await c.anomalies.ingest(data, image)


async def history(
    device_id: DeviceId | None = None,
    start_time: AwareDatetime | None = None,
    end_time: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=10000)] = 100,
    status: Status | None = None,
    has_image: bool | None = None,
    c=Depends(container),
) -> list[AnomalyResult]:
    async with c.lock:
        return await c.anomalies.history(device_id, start_time, end_time, limit, status, has_image)


router.add_api_route("", history, methods=["GET"], response_model=list[AnomalyResult])
router.add_api_route("/{device_id}", history, methods=["GET"], response_model=list[AnomalyResult])


@router.get("/{device_id}/events", response_model=PagedAnomalyEvents)
async def event_history(
    device_id: DeviceId,
    page: Annotated[int, Query(ge=1, le=1000000000)] = 1,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    sort: Literal["asc", "desc"] = "desc",
    start_time: AwareDatetime | None = None,
    end_time: AwareDatetime | None = None,
    has_image: bool | None = None,
    product: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    c=Depends(container),
) -> PagedAnomalyEvents:
    async with c.lock:
        return await c.anomalies.paged_events(
            device_id, limit, page, sort, start_time, end_time, has_image, product
        )


CSV_COLUMNS = [
    "timestamp",
    "id",
    "device_id",
    "product_id",
    "raw_score",
    "normalized_score",
    "latency_ms",
    "model_name",
    "model_version",
    "image_url",
    "review",
]


def csv_text(value: object) -> str:
    """A cell value, with text that a spreadsheet would run as a formula defused."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    text = str(value)
    if isinstance(value, str) and text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


@router.get("/{device_id}/events.csv")
async def export_events(
    device_id: DeviceId,
    sort: Literal["asc", "desc"] = "desc",
    start_time: AwareDatetime | None = None,
    end_time: AwareDatetime | None = None,
    has_image: bool | None = None,
    product: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    c=Depends(container),
) -> StreamingResponse:
    """Every result matching the data page's filters, as a CSV file."""
    chunks = await c.anomalies.export_rows(
        device_id, sort, start_time, end_time, has_image, product
    )

    async def body():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(CSV_COLUMNS)
        async for chunk in chunks:
            for row, review in chunk:
                values = {**row.model_dump(), "review": review}
                writer.writerow([csv_text(values[column]) for column in CSV_COLUMNS])
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
        yield buffer.getvalue()

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        body(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{device_id}-{stamp}.csv"'},
    )


@router.get("/{device_id}/events.xlsx")
async def export_events_excel(
    device_id: DeviceId,
    sort: Literal["asc", "desc"] = "desc",
    start_time: AwareDatetime | None = None,
    end_time: AwareDatetime | None = None,
    has_image: bool | None = None,
    product: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    c=Depends(container),
) -> StreamingResponse:
    """The same rows as the CSV export, as an Excel workbook with an About sheet."""
    chunks = await c.anomalies.export_rows(
        device_id, sort, start_time, end_time, has_image, product
    )
    rows, truncated = [], False
    async for chunk in chunks:
        rows.extend(chunk)
        if len(rows) > MAX_ROWS:
            rows, truncated = rows[:MAX_ROWS], True
            break
    device = await c.devices.get(device_id)
    now = datetime.now(UTC)
    about = [
        ("Device", f"{device.name} ({device_id})"),
        ("From", start_time.astimezone(UTC).isoformat() if start_time else "Start of data"),
        ("To", end_time.astimezone(UTC).isoformat() if end_time else "Now"),
        ("Rows shown", "Only results with an image" if has_image else "All results"),
        ("Image", product.rstrip("_") if product else "All images"),
        ("Order", "Oldest first" if sort == "asc" else "Newest first"),
        ("Exported", now.isoformat().replace("+00:00", "Z")),
    ]
    handle = await asyncio.to_thread(build_workbook, rows, about, truncated)

    def body():
        with handle:
            while chunk := handle.read(64 * 1024):
                yield chunk

    stamp = now.strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(
        body(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{device_id}-{stamp}.xlsx"'},
    )


@router.get("/{device_id}/{anomaly_id}/review", response_model=Review)
async def get_review(device_id: DeviceId, anomaly_id: AnomalyId, c=Depends(container)) -> Review:
    return await c.anomalies.review(device_id, anomaly_id)


@router.put("/{device_id}/{anomaly_id}/review", response_model=Review)
async def put_review(
    device_id: DeviceId,
    anomaly_id: AnomalyId,
    value: Annotated[ReviewInput, Body()],
    c=Depends(container),
) -> Review:
    async with c.lock:
        return await c.anomalies.save_review(device_id, anomaly_id, value.verdict)


@router.get("/{device_id}/analysis", response_model=DeviceAnalysis)
async def device_analysis(
    device_id: DeviceId,
    start_time: AwareDatetime | None = None,
    end_time: AwareDatetime | None = None,
    c=Depends(container),
) -> DeviceAnalysis:
    async with c.lock:
        return await c.anomalies.analysis(device_id, start_time, end_time)


@router.get("/{device_id}/images", response_model=AnomalyImagePage | PagedAnomalyImages)
async def image_history(
    device_id: DeviceId,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    cursor: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
    page: Annotated[int | None, Query(ge=1, le=1000000000)] = None,
    sort: Literal["asc", "desc"] = "desc",
    c=Depends(container),
):
    if page is not None or sort == "asc":
        if cursor is not None:
            raise AppError(422, "invalid_pagination", "Use page or cursor, not both")
        return await c.anomalies.paged_images(device_id, limit, page or 1, sort)
    return await c.anomalies.image_history(device_id, limit, cursor)
