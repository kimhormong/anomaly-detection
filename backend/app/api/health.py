from fastapi import APIRouter, Depends

from app.api.dependencies import container
from app.core.errors import AppError

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(c=Depends(container)):
    if not await c.images.health():
        raise AppError(503, "image_storage_unavailable", "Image storage is unavailable")
    return {"status": "ok", "api": "ok", "image_storage": "ok"}


@router.get("/health/db")
async def database_health(c=Depends(container)):
    await c.db.health()
    return {"status": "ok", "database": "ok"}
