import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


class MemoryRepository:
    def __init__(self):
        self.device_rows, self.config_rows, self.anomalies = [], [], []
        self.dashboard_value = None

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
