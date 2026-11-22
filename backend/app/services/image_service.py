import asyncio
import io
import logging
import uuid
import warnings
from datetime import datetime
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.errors import AppError

logger = logging.getLogger(__name__)


class ImageService:
    def __init__(self, root: Path, max_bytes: int):
        self.root = root.resolve()
        self.max_bytes = max_bytes

    async def save(self, upload: UploadFile, device_id: str, timestamp: datetime) -> str:
        data = bytearray()
        try:
            while chunk := await upload.read(65536):
                data.extend(chunk)
                if len(data) > self.max_bytes:
                    raise AppError(413, "image_too_large", "Image exceeds upload limit")
            return await asyncio.to_thread(self._save, bytes(data), device_id, timestamp)
        finally:
            await upload.close()

    def _save(self, data: bytes, device_id: str, timestamp: datetime) -> str:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    if image.format not in {"JPEG", "PNG", "WEBP"}:
                        raise ValueError("Unsupported format")
                    image.verify()
                    extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[image.format]
        except (
            UnidentifiedImageError,
            OSError,
            ValueError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ):
            raise AppError(
                422, "invalid_image", "Upload must be a valid JPEG, PNG or WebP image"
            ) from None
        relative = Path(device_id) / timestamp.strftime("%Y-%m-%d") / (uuid.uuid4().hex + extension)
        path = self.root / relative
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(data)
        except OSError:
            path.unlink(missing_ok=True)
            logger.exception("image_storage_failed")
            raise AppError(
                503, "image_storage_unavailable", "Image storage is unavailable"
            ) from None
        return "/images/" + relative.as_posix()

    async def delete(self, url: str) -> None:
        try:
            await asyncio.to_thread(
                self.resolve(url.removeprefix("/images/")).unlink, missing_ok=True
            )
        except (OSError, AppError):
            logger.exception("image_cleanup_failed")

    def resolve(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise AppError(404, "image_not_found", "Image not found")
        return path

    async def health(self) -> bool:
        def probe():
            try:
                self.root.mkdir(parents=True, exist_ok=True)
                path = self.root / (".health-" + uuid.uuid4().hex)
                path.write_bytes(b"ok")
                path.unlink()
                return True
            except OSError:
                return False

        return await asyncio.to_thread(probe)
