import asyncio
import logging
import mimetypes
from pathlib import Path

import httpx

from simulator.models import AnomalyResult

logger = logging.getLogger("simulator")


class SimulatorClient:
    """Uses public endpoints only; never overwrites existing device settings."""

    def __init__(self, http: httpx.AsyncClient):
        self.http = http
        self.registered: set[str] = set()

    @staticmethod
    def failure(device_id: str, error: Exception) -> None:
        if isinstance(error, httpx.HTTPStatusError):
            message = f"HTTP {error.response.status_code}"
            try:
                body = error.response.json()
                message += f": {str(body.get('error', {}).get('message', ''))[:160]}"
            except (ValueError, AttributeError):
                pass
        elif isinstance(error, httpx.TimeoutException):
            message = "request timed out"
        else:
            message = str(error) or type(error).__name__
        logger.warning("[%s] request failed: %s", device_id, message)

    async def ensure_device(self, device_id: str) -> bool:
        if device_id in self.registered:
            return True
        try:
            response = await self.http.get(f"api/v1/devices/{device_id}")
            if response.status_code == 404:
                response = await self.http.post(
                    "api/v1/devices",
                    json={
                        "device_id": device_id,
                        "name": f"Simulated {device_id}",
                        "description": "Development simulator; synthetic measurements, not real inspection data.",
                        "enabled": True,
                    },
                )
                if response.status_code == 409:
                    response = await self.http.get(f"api/v1/devices/{device_id}")
            response.raise_for_status()
            if not response.json().get("enabled", False):
                logger.warning(
                    "[%s] device is disabled; leaving existing settings unchanged",
                    device_id,
                )
                return False
            self.registered.add(device_id)
            return True
        except (httpx.HTTPError, ValueError, AttributeError) as error:
            self.failure(device_id, error)
            return False

    async def send(self, result: AnomalyResult, image: Path | None = None) -> bool:
        try:
            files = None
            if image is not None:
                try:
                    data = await asyncio.to_thread(image.read_bytes)
                    files = {
                        "image": (
                            image.name,
                            data,
                            mimetypes.guess_type(image.name)[0]
                            or "application/octet-stream",
                        )
                    }
                except OSError:
                    logger.warning(
                        "[%s] cannot read sample image %s; sending score only",
                        result.device_id,
                        image.name,
                    )
            response = await self.http.post(
                "api/v1/anomalies", data=result.form_fields(), files=files
            )
            response.raise_for_status()
            logger.info(
                "[%s] score=%.3f image=%s sent",
                result.device_id,
                result.normalized_score,
                "yes" if files else "no",
            )
            return True
        except httpx.HTTPError as error:
            if isinstance(
                error, httpx.HTTPStatusError
            ) and error.response.status_code in {404, 409}:
                self.registered.discard(result.device_id)
            self.failure(result.device_id, error)
            return False
