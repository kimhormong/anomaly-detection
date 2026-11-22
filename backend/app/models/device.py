from datetime import datetime

from pydantic import Field, field_validator

from app.models.common import DeviceId, Model


class DeviceInput(Model):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value.strip()


class DeviceCreate(DeviceInput):
    device_id: DeviceId


class Device(DeviceCreate):
    created_at: datetime
    updated_at: datetime
