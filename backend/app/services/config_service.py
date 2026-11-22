import logging
from datetime import UTC, datetime

from app.db.repository import Repository
from app.models.config import TrendConfig, TrendConfigInput

logger = logging.getLogger(__name__)


class ConfigService:
    def __init__(self, repository: Repository):
        self.repository = repository

    async def get(self, device_id: str) -> TrendConfig:
        configs = {c.device_id: c for c in await self.repository.configs()}
        return (
            configs.get(device_id)
            or configs.get("default")
            or TrendConfig(
                created_at=datetime(1970, 1, 1, tzinfo=UTC),
                updated_at=datetime(1970, 1, 1, tzinfo=UTC),
                version=0,
            )
        )

    async def save(self, device_id: str, value: TrendConfigInput) -> TrendConfig:
        existing = next(
            (c for c in await self.repository.configs() if c.device_id == device_id), None
        )
        now = datetime.now(UTC)
        config = TrendConfig(
            **value.model_dump(),
            device_id=device_id,
            version=existing.version + 1 if existing else 1,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        await self.repository.save_config(config)
        logger.info(
            "trend_configuration_updated device_id=%s version=%s", device_id, config.version
        )
        return config

    async def apply_all(self, value: TrendConfigInput) -> tuple[TrendConfig, int]:
        from app.core.errors import AppError, DatabaseError

        devices = await self.repository.devices()
        applied = 0
        try:
            for device in devices:
                await self.save(device.device_id, value)
                applied += 1
            default = await self.save("default", value)
        except DatabaseError:
            # QuestDB snapshots do not share a multi-row transaction. Report
            # partial work explicitly instead of claiming all devices changed.
            logger.exception("apply_all_trend_failed applied=%s total=%s", applied, len(devices))
            raise AppError(
                503,
                "configuration_apply_incomplete",
                f"Applied to {applied} of {len(devices)} devices before storage failed. "
                "The default may not be updated. Retry to apply the configuration to all devices.",
            ) from None
        logger.info("trend_configuration_applied_to_all count=%s", applied)
        return default, applied
