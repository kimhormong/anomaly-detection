from fastapi import APIRouter, Depends

from app.api.dependencies import container
from app.models.common import DeviceId
from app.models.device import Device, DeviceCreate, DeviceInput

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


@router.get("", response_model=list[Device])
async def devices(c=Depends(container)):
    return await c.repository.devices()


@router.get("/{device_id}", response_model=Device)
async def device(device_id: DeviceId, c=Depends(container)):
    return await c.devices.get(device_id)


@router.post("", response_model=Device, status_code=201)
async def create(value: DeviceCreate, c=Depends(container)):
    from app.core.errors import AppError

    if value.device_id == "default":
        raise AppError(422, "reserved_device_id", "default is reserved for global configuration")
    async with c.lock:
        return await c.devices.save(
            value.device_id, DeviceInput(**value.model_dump(exclude={"device_id"})), create=True
        )


@router.put("/{device_id}", response_model=Device)
async def update(device_id: DeviceId, value: DeviceInput, c=Depends(container)):
    async with c.lock:
        return await c.devices.save(device_id, value)
