from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import container
from app.core.errors import AppError
from app.models.alert import AlertList

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])

AlertId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


@router.get("", response_model=AlertList)
async def list_alerts(
    status: Literal["open", "all"] = "open",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    c=Depends(container),
) -> AlertList:
    return await c.alerts.list_alerts(status, limit)


@router.post("/acknowledge-all", response_model=AlertList)
async def acknowledge_all(c=Depends(container)) -> AlertList:
    async with c.lock:
        return await c.alerts.acknowledge()


@router.post("/{alert_id}/acknowledge", response_model=AlertList)
async def acknowledge(alert_id: AlertId, c=Depends(container)) -> AlertList:
    async with c.lock:
        current = await c.alerts.list_alerts("all", 500)
        if not any(a.id == alert_id for a in current.items):
            raise AppError(404, "alert_not_found", "Alert not found")
        return await c.alerts.acknowledge([alert_id])
