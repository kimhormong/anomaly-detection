from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import AwareDatetime, ValidationError

from app.api.dependencies import container
from app.core.errors import AppError
from app.models.anomaly import (
    AnomalyImagePage,
    AnomalyInput,
    AnomalyResult,
    PagedAnomalyImages,
    Status,
)
from app.models.common import DeviceId

router = APIRouter(prefix="/api/v1/anomalies", tags=["anomalies"])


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
