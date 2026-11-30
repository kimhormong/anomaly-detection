import json
from datetime import UTC, datetime
from typing import Literal, Protocol

from app.db.questdb import QuestDB
from app.models.alert import Alert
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
    async def event_records(
        self,
        device_id: str,
        limit: int,
        offset: int = 0,
        sort: Literal["asc", "desc"] = "desc",
        start: datetime | None = None,
        end: datetime | None = None,
        has_image: bool | None = None,
        product: str | None = None,
    ) -> list[AnomalyRecord]: ...
    async def event_count(
        self,
        device_id: str,
        start: datetime | None = None,
        end: datetime | None = None,
        has_image: bool | None = None,
        product: str | None = None,
    ) -> int: ...
    async def analysis_rows(
        self, device_id: str, start: datetime | None, end: datetime | None, limit: int
    ) -> list[tuple[datetime, str, str | None, float]]: ...
    async def record(self, device_id: str, anomaly_id: str) -> AnomalyRecord | None: ...
    async def save_review(
        self, anomaly_id: str, device_id: str, verdict: str, reviewed_at: datetime
    ) -> None: ...
    async def reviews(
        self, device_id: str, anomaly_ids: list[str] | None = None
    ) -> dict[str, tuple[str, datetime]]: ...
    async def insert_alert(self, alert: Alert) -> None: ...
    async def alerts(self, limit: int) -> list[Alert]: ...
    async def save_alert_ack(self, alert_id: str, acked_at: datetime) -> None: ...
    async def alert_acks(self, alert_ids: list[str]) -> dict[str, datetime]: ...
    async def last_seen(self) -> dict[str, datetime]: ...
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

    @staticmethod
    def _event_filter(
        device_id: str,
        start: datetime | None,
        end: datetime | None,
        has_image: bool | None = None,
        product: str | None = None,
    ) -> tuple[str, list]:
        clauses, params = ["device_id = %s"], [device_id]
        for op, value in [(">=", start), ("<=", end)]:
            if value is not None:
                clauses.append(f"timestamp {op} %s")
                params.append(value.astimezone(UTC).replace(tzinfo=None))
        if has_image is not None:
            clauses.append("image_url IS NOT NULL" if has_image else "image_url IS NULL")
        if product:
            clauses.append("starts_with(product_id, %s)")
            params.append(product)
        return " WHERE " + " AND ".join(clauses), params

    async def event_records(
        self,
        device_id: str,
        limit: int,
        offset: int = 0,
        sort: Literal["asc", "desc"] = "desc",
        start: datetime | None = None,
        end: datetime | None = None,
        has_image: bool | None = None,
        product: str | None = None,
    ) -> list[AnomalyRecord]:
        where, params = self._event_filter(device_id, start, end, has_image, product)
        params.extend([offset, offset + limit])
        direction = {"asc": "ASC", "desc": "DESC"}[sort]
        rows = await self.db.execute(
            "SELECT * FROM anomaly_scores"
            + where
            + f" ORDER BY timestamp {direction}, id {direction} LIMIT %s, %s",
            tuple(params),
            fetch=True,
        )
        return [AnomalyRecord(**row) for row in rows]

    async def event_count(
        self,
        device_id: str,
        start: datetime | None = None,
        end: datetime | None = None,
        has_image: bool | None = None,
        product: str | None = None,
    ) -> int:
        where, params = self._event_filter(device_id, start, end, has_image, product)
        rows = await self.db.execute(
            "SELECT count() AS total FROM anomaly_scores" + where, tuple(params), fetch=True
        )
        return int(rows[0]["total"])

    async def analysis_rows(
        self, device_id: str, start: datetime | None, end: datetime | None, limit: int
    ) -> list[tuple[datetime, str, str | None, float]]:
        where, params = self._event_filter(device_id, start, end)
        params.append(limit)
        rows = await self.db.execute(
            "SELECT timestamp, id, product_id, coalesce(normalized_score, raw_score) AS score"
            " FROM anomaly_scores" + where + " ORDER BY timestamp DESC LIMIT %s",
            tuple(params),
            fetch=True,
        )
        return [
            (row["timestamp"], row["id"], row["product_id"], float(row["score"])) for row in rows
        ]

    async def record(self, device_id: str, anomaly_id: str) -> AnomalyRecord | None:
        rows = await self.db.execute(
            "SELECT * FROM anomaly_scores WHERE device_id = %s AND id = %s LIMIT 1",
            (device_id, anomaly_id),
            fetch=True,
        )
        return AnomalyRecord(**rows[0]) if rows else None

    async def save_review(
        self, anomaly_id: str, device_id: str, verdict: str, reviewed_at: datetime
    ) -> None:
        await self._insert(
            "reviews",
            {
                "reviewed_at": reviewed_at,
                "anomaly_id": anomaly_id,
                "device_id": device_id,
                "verdict": verdict,
            },
        )

    async def reviews(
        self, device_id: str, anomaly_ids: list[str] | None = None
    ) -> dict[str, tuple[str, datetime]]:
        """Current verdict and time per anomaly; withdrawn reviews are left out."""
        if anomaly_ids is not None and not anomaly_ids:
            return {}
        clauses, params = ["device_id = %s"], [device_id]
        if anomaly_ids is not None:
            clauses.append(f"anomaly_id IN ({','.join(['%s'] * len(anomaly_ids))})")
            params.extend(anomaly_ids)
        rows = await self.db.execute(
            "SELECT anomaly_id, verdict, reviewed_at FROM reviews WHERE "
            + " AND ".join(clauses)
            + " LATEST ON reviewed_at PARTITION BY anomaly_id",
            tuple(params),
            fetch=True,
        )
        return {
            row["anomaly_id"]: (row["verdict"], row["reviewed_at"])
            for row in rows
            if row["verdict"] != "cleared"
        }

    async def insert_alert(self, alert: Alert) -> None:
        await self._insert("alerts", alert.model_dump(exclude={"acknowledged_at"}))

    async def alerts(self, limit: int) -> list[Alert]:
        rows = await self.db.execute(
            "SELECT * FROM alerts ORDER BY raised_at DESC LIMIT %s", (limit,), fetch=True
        )
        return [Alert(**row) for row in rows]

    async def save_alert_ack(self, alert_id: str, acked_at: datetime) -> None:
        await self._insert("alert_acks", {"acked_at": acked_at, "alert_id": alert_id})

    async def alert_acks(self, alert_ids: list[str]) -> dict[str, datetime]:
        if not alert_ids:
            return {}
        rows = await self.db.execute(
            "SELECT alert_id, acked_at FROM alert_acks WHERE alert_id IN ("
            + ",".join(["%s"] * len(alert_ids))
            + ") LATEST ON acked_at PARTITION BY alert_id",
            tuple(alert_ids),
            fetch=True,
        )
        return {row["alert_id"]: row["acked_at"] for row in rows}

    async def last_seen(self) -> dict[str, datetime]:
        rows = await self.db.execute(
            "SELECT device_id, max(timestamp) AS last_seen FROM anomaly_scores", fetch=True
        )
        return {row["device_id"]: row["last_seen"] for row in rows if row["last_seen"]}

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
