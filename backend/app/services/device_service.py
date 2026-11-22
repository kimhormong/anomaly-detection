from datetime import UTC, datetime

from app.core.errors import AppError
from app.db.repository import Repository
from app.models.device import Device, DeviceInput


class DeviceService:
    def __init__(self, repository: Repository):
        self.repository = repository

    async def get(self, device_id: str) -> Device:
        for device in await self.repository.devices():
            if device.device_id == device_id:
                return device
        raise AppError(404, "unknown_device", "Device is not registered")

    async def save(self, device_id: str, value: DeviceInput, create: bool = False) -> Device:
        existing = next(
            (d for d in await self.repository.devices() if d.device_id == device_id), None
        )
        if create and existing:
            raise AppError(409, "device_exists", "Device is already registered")
        if not create and not existing:
            raise AppError(404, "unknown_device", "Device is not registered")
        now = datetime.now(UTC)
        device = Device(
            **value.model_dump(),
            device_id=device_id,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        await self.repository.save_device(device)
        return device
