from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_", env_file=".env", extra="ignore")
    questdb_dsn: SecretStr = SecretStr(
        "host=localhost port=8812 user=admin password=quest dbname=qdb connect_timeout=5"
    )
    image_root: Path = Path(__file__).resolve().parents[2] / "storage" / "anomalies"
    max_image_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    websocket_queue_size: int = Field(default=100, ge=1)
    max_history_rows: int = Field(default=10000, ge=1, le=100000)
    # A device silent for longer than this raises a stale alert (matches the
    # Overview's 5-minute stale label); checked every alert_check_seconds.
    alert_stale_seconds: int = Field(default=300, ge=10)
    alert_check_seconds: int = Field(default=30, ge=1)
