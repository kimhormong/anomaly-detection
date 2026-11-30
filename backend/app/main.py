import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException

from app.api import alerts, anomalies, config, devices, health, websocket
from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import setup_logging
from app.db.questdb import QuestDB
from app.db.repository import QuestRepository
from app.services.alert_service import AlertService
from app.services.anomaly_service import AnomalyService
from app.services.config_service import ConfigService
from app.services.device_service import DeviceService
from app.services.image_service import ImageService
from app.services.websocket_service import WebSocketHub

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, repository=None, database=None) -> FastAPI:
    settings = settings or Settings()
    db = database or QuestDB(settings.questdb_dsn.get_secret_value())
    repo = repository or QuestRepository(db)
    c = SimpleNamespace(settings=settings, db=db, repository=repo, lock=asyncio.Lock())
    c.images = ImageService(settings.image_root, settings.max_image_bytes)
    c.devices, c.configs = DeviceService(repo), ConfigService(repo)
    c.hub = WebSocketHub(settings.websocket_queue_size)
    c.anomalies = AnomalyService(
        repo, c.devices, c.configs, c.images, c.hub, settings.max_history_rows
    )
    c.alerts = AlertService(repo, c.devices, c.hub, timedelta(seconds=settings.alert_stale_seconds))
    c.anomalies.alerts = c.alerts

    async def stale_checks():
        while True:
            await asyncio.sleep(settings.alert_check_seconds)
            try:
                await c.alerts.check_stale()
            except Exception:
                logger.exception("stale_check_failed")

    @asynccontextmanager
    async def lifespan(app):
        setup_logging()
        await db.initialize()
        if not await c.images.health():
            raise RuntimeError("Image storage is unavailable")
        checker = asyncio.create_task(stale_checks())
        try:
            yield
        finally:
            checker.cancel()
            with suppress(asyncio.CancelledError):
                await checker

    application = FastAPI(title="Industrial Anomaly Monitor", version="0.1.0", lifespan=lifespan)
    application.state.container = c
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["*"],
    )

    @application.exception_handler(AppError)
    async def app_error(request: Request, error: AppError):
        return JSONResponse(
            status_code=error.status,
            content={"error": {"code": error.code, "message": error.message}},
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        details = [
            {"location": list(e["loc"]), "message": e["msg"], "type": e["type"]}
            for e in error.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Invalid request",
                    "details": details,
                }
            },
        )

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        return JSONResponse(
            status_code=error.status_code,
            content={"error": {"code": "http_error", "message": str(error.detail)}},
        )

    @application.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception):
        logger.exception("unexpected_error path=%s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Unexpected server error"}},
        )

    @application.middleware("http")
    async def request_log(request: Request, call_next):
        response = await call_next(request)
        logger.debug(
            "http_request method=%s path=%s status=%s",
            request.method,
            request.url.path,
            response.status_code,
        )
        return response

    @application.get("/images/{relative:path}", tags=["images"])
    async def image(relative: str):
        return FileResponse(
            c.images.resolve(relative), headers={"X-Content-Type-Options": "nosniff"}
        )

    for router in (
        anomalies.router,
        alerts.router,
        devices.router,
        config.router,
        health.router,
        websocket.router,
    ):
        application.include_router(router)
    return application


app = create_app()
