import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


class MemoryRepository:
    def __init__(self):
        self.device_rows, self.config_rows, self.anomalies = [], [], []
        self.dashboard_value = None
        self.review_rows = []
        self.alert_rows, self.ack_rows = [], []

    async def initialize(self):
        pass

    async def health(self):
        pass

    async def devices(self):
        return self.device_rows

    async def configs(self):
        return self.config_rows

    async def save_device(self, value):
        self.device_rows = [v for v in self.device_rows if v.device_id != value.device_id] + [value]

    async def save_config(self, value):
        self.config_rows = [v for v in self.config_rows if v.device_id != value.device_id] + [value]

    async def insert_anomaly(self, value):
        self.anomalies.append(value)

    async def records(self, device_id, start, end, limit):
        return sorted(
            [
                r
                for r in self.anomalies
                if (device_id is None or r.device_id == device_id)
                and (start is None or r.timestamp >= start)
                and (end is None or r.timestamp <= end)
            ],
            key=lambda r: (r.timestamp, r.id),
            reverse=True,
        )[:limit]

    async def image_records(self, device_id, limit, before=None, offset=0, sort="desc"):
        rows = [
            r
            for r in self.anomalies
            if r.device_id == device_id
            and r.image_url
            and (before is None or (r.timestamp, r.id) < before)
        ]
        return sorted(rows, key=lambda r: (r.timestamp, r.id), reverse=sort == "desc")[
            offset : offset + limit
        ]

    async def image_count(self, device_id):
        return sum(1 for row in self.anomalies if row.device_id == device_id and row.image_url)

    async def event_records(
        self,
        device_id,
        limit,
        offset=0,
        sort="desc",
        start=None,
        end=None,
        has_image=None,
        product=None,
    ):
        rows = [
            r
            for r in self.anomalies
            if r.device_id == device_id
            and (start is None or r.timestamp >= start)
            and (end is None or r.timestamp <= end)
            and (has_image is None or bool(r.image_url) == has_image)
            and (not product or (r.product_id or "").startswith(product))
        ]
        return sorted(rows, key=lambda r: (r.timestamp, r.id), reverse=sort == "desc")[
            offset : offset + limit
        ]

    async def event_count(self, device_id, start=None, end=None, has_image=None, product=None):
        return len(
            await self.event_records(
                device_id, len(self.anomalies) + 1, 0, "desc", start, end, has_image, product
            )
        )

    async def analysis_rows(self, device_id, start, end, limit):
        rows = await self.event_records(device_id, limit, 0, "desc", start, end)
        return [
            (
                r.timestamp,
                r.id,
                r.product_id,
                r.normalized_score if r.normalized_score is not None else r.raw_score,
            )
            for r in rows
        ]

    async def record(self, device_id, anomaly_id):
        return next(
            (r for r in self.anomalies if r.device_id == device_id and r.id == anomaly_id), None
        )

    async def save_review(self, anomaly_id, device_id, verdict, reviewed_at):
        self.review_rows.append((reviewed_at, anomaly_id, device_id, verdict))

    async def reviews(self, device_id, anomaly_ids=None):
        latest = {}
        for reviewed_at, anomaly_id, device, verdict in sorted(self.review_rows):
            if device == device_id and (anomaly_ids is None or anomaly_id in anomaly_ids):
                latest[anomaly_id] = (verdict, reviewed_at)
        return {k: v for k, v in latest.items() if v[0] != "cleared"}

    async def insert_alert(self, alert):
        self.alert_rows.append(alert)

    async def alerts(self, limit):
        return sorted(self.alert_rows, key=lambda a: a.raised_at, reverse=True)[:limit]

    async def save_alert_ack(self, alert_id, acked_at):
        self.ack_rows.append((acked_at, alert_id))

    async def alert_acks(self, alert_ids):
        return {alert_id: at for at, alert_id in sorted(self.ack_rows) if alert_id in alert_ids}

    async def last_seen(self):
        seen = {}
        for r in self.anomalies:
            seen[r.device_id] = max(seen.get(r.device_id, r.timestamp), r.timestamp)
        return seen

    async def dashboard(self):
        return self.dashboard_value

    async def save_dashboard(self, value):
        self.dashboard_value = value


@pytest.fixture
def client(tmp_path):
    repo = MemoryRepository()
    app = create_app(Settings(image_root=tmp_path), repository=repo, database=repo)
    with TestClient(app) as client:
        client.post("/api/v1/devices", json={"device_id": "jetson_01", "name": "Line 1"})
        yield client
