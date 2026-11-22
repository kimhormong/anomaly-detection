from datetime import UTC, datetime

from fastapi import APIRouter, Depends

from app.api.dependencies import container
from app.models.common import DeviceId
from app.models.config import (
    ApplyAllTrendResult,
    DashboardConfig,
    DashboardConfigInput,
    TrendConfig,
    TrendConfigInput,
)

router = APIRouter(prefix="/api/v1/config", tags=["configuration"])


@router.get("/trend", response_model=list[TrendConfig])
async def configs(c=Depends(container)):
    values = await c.repository.configs()
    if not any(v.device_id == "default" for v in values):
        values.append(await c.configs.get("default"))
    return values


@router.put("/trend", response_model=ApplyAllTrendResult)
async def apply_all_config(value: TrendConfigInput, c=Depends(container)):
    async with c.lock:
        default, count = await c.configs.apply_all(value)
        return ApplyAllTrendResult(default_config=default, applied_devices=count)


@router.get("/trend/{device_id}", response_model=TrendConfig)
async def config(device_id: DeviceId, c=Depends(container)):
    if device_id != "default":
        await c.devices.get(device_id)
    return await c.configs.get(device_id)


@router.put("/trend/{device_id}", response_model=TrendConfig)
async def save_config(device_id: DeviceId, value: TrendConfigInput, c=Depends(container)):
    async with c.lock:
        if device_id != "default":
            await c.devices.get(device_id)
        return await c.configs.save(device_id, value)


@router.get("/dashboard", response_model=DashboardConfig)
async def dashboard(c=Depends(container)):
    return await c.repository.dashboard() or DashboardConfig(
        version=0, updated_at=datetime(1970, 1, 1, tzinfo=UTC)
    )


@router.put("/dashboard", response_model=DashboardConfig)
async def save_dashboard(value: DashboardConfigInput, c=Depends(container)):
    async with c.lock:
        for device_id in value.selected_devices:
            await c.devices.get(device_id)
        previous = await c.repository.dashboard()
        result = DashboardConfig(
            **value.model_dump(),
            version=previous.version + 1 if previous else 1,
            updated_at=datetime.now(UTC),
        )
        await c.repository.save_dashboard(result)
        return result
