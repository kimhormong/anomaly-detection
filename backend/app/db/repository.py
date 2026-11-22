import json
from datetime import UTC, datetime
from typing import Literal, Protocol

from app.db.questdb import QuestDB
from app.models.anomaly import AnomalyRecord
from app.models.config import DashboardConfig, TrendConfig
from app.models.device import Device


class Repository(Protocol):
    async def devices(self) -> list[Device]: ...
    async def save_device(self, value: Device) -> None: ...
    async def configs(self) -> list[TrendConfig]: ...
    async def save_config(self, value: TrendConfig) -> None: ...
    async def insert_anomaly(self, value: AnomalyRecord) -> None: ...
    async def records(
        self, device_id: str | None, start: datetime | None, end: datetime | None, limit: int
    ) -> list[AnomalyRecord]: ...
    async def image_records(
        self,
        device_id: str,
        limit: int,
        before: tuple[datetime, str] | None = None,
        offset: int = 0,
        sort: Literal["asc", "desc"] = "desc",
    ) -> list[AnomalyRecord]: ...
    async def image_count(self, device_id: str) -> int: ...
    async def dashboard(self) -> DashboardConfig | None: ...
    async def save_dashboard(self, value: DashboardConfig) -> None: ...


class QuestRepository:
    def __init__(self, db: QuestDB):
        self.db = db

    async def _insert(self, table: str, data: dict) -> None:
        # Table and column names come only from application models, never user SQL.
        columns = ",".join(data)
        placeholders = ",".join(["%s"] * len(data))
        values = tuple(
            v.astimezone(UTC).replace(tzinfo=None) if isinstance(v, datetime) else v
            for v in data.values()
        )
        await self.db.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", values)

    async def devices(self) -> list[Device]:
        rows = await self.db.execute(
            "SELECT * FROM devices LATEST ON updated_at PARTITION BY device_id", fetch=True
        )
        return [Device(**row) for row in rows]

    async def save_device(self, value: Device) -> None:
        await self._insert("devices", value.model_dump())

    async def configs(self) -> list[TrendConfig]:
        rows = await self.db.execute(
            "SELECT * FROM trend_config LATEST ON updated_at PARTITION BY device_id", fetch=True
        )
        return [TrendConfig(**row) for row in rows]

    async def save_config(self, value: TrendConfig) -> None:
        await self._insert("trend_config", value.model_dump())

    async def insert_anomaly(self, value: AnomalyRecord) -> None:
        await self._insert("anomaly_scores", value.model_dump())

    async def records(
        self, device_id: str | None, start: datetime | None, end: datetime | None, limit: int
    ) -> list[AnomalyRecord]:
        clauses, params = [], []
        for column, op, value in [
            ("device_id", "=", device_id),
            ("timestamp", ">=", start),
            ("timestamp", "<=", end),
        ]:
            if value is not None:
                clauses.append(f"{column} {op} %s")
                params.append(
                    value.astimezone(UTC).replace(tzinfo=None)
                    if isinstance(value, datetime)
                    else value
                )
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(limit)
        rows = await self.db.execute(
            "SELECT * FROM anomaly_scores" + where + " ORDER BY timestamp DESC, id DESC LIMIT %s",
            tuple(params),
            fetch=True,
        )
        return [AnomalyRecord(**row) for row in rows]

    async def image_records(
        self,
        device_id: str,
        limit: int,
        before: tuple[datetime, str] | None = None,
        offset: int = 0,
        sort: Literal["asc", "desc"] = "desc",
    ) -> list[AnomalyRecord]:
        clauses = ["device_id = %s", "image_url IS NOT NULL"]
        params: list = [device_id]
        if before:
            timestamp, record_id = before
            timestamp = timestamp.astimezone(UTC).replace(tzinfo=None)
            clauses.append("(timestamp < %s OR (timestamp = %s AND id < %s))")
            params.extend([timestamp, timestamp, record_id])
        params.extend([offset, offset + limit])
        direction = {"asc": "ASC", "desc": "DESC"}[sort]
        rows = await self.db.execute(
            "SELECT * FROM anomaly_scores WHERE "
            + " AND ".join(clauses)
            + f" ORDER BY timestamp {direction}, id {direction} LIMIT %s, %s",
            tuple(params),
            fetch=True,
        )
        return [AnomalyRecord(**row) for row in rows]

    async def image_count(self, device_id: str) -> int:
        rows = await self.db.execute(
            "SELECT count() AS total FROM anomaly_scores WHERE device_id = %s AND image_url IS NOT NULL",
            (device_id,),
            fetch=True,
        )
        return int(rows[0]["total"])

    async def dashboard(self) -> DashboardConfig | None:
        rows = await self.db.execute(
            "SELECT * FROM dashboard_config ORDER BY updated_at DESC LIMIT 1", fetch=True
        )
        if not rows:
            return None
        row = rows[0]
        return DashboardConfig(
            **json.loads(row["payload"]), version=row["version"], updated_at=row["updated_at"]
        )

    async def save_dashboard(self, value: DashboardConfig) -> None:
        await self._insert(
            "dashboard_config",
            {
                "updated_at": value.updated_at,
                "version": value.version,
                "payload": value.model_dump_json(exclude={"version", "updated_at"}),
            },
        )
