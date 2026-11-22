"""Opt in with TEST_QUESTDB_DSN pointing to a disposable QuestDB database."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.mark.skipif(
    not os.getenv("TEST_QUESTDB_DSN"), reason="QuestDB integration DSN not configured"
)
def test_real_questdb_round_trip(tmp_path):
    settings = Settings(questdb_dsn=os.environ["TEST_QUESTDB_DSN"], image_root=tmp_path)
    with TestClient(create_app(settings)) as client:
        device_id = "test_" + uuid4().hex
        assert client.get("/health/db").status_code == 200
        response = client.post(
            "/api/v1/devices", json={"device_id": device_id, "name": "Integration"}
        )
        assert response.status_code == 201, response.text
        assert client.get(f"/api/v1/devices/{device_id}").status_code == 200
        response = client.put(f"/api/v1/config/trend/{device_id}", json={"ma_window": 2})
        assert response.status_code == 200, response.text
        response = client.post(
            "/api/v1/anomalies",
            data={
                "device_id": device_id,
                "timestamp": "2026-11-02T00:00:00.123456Z",
                "raw_score": "0.8",
                "model_version": "v1",
            },
        )
        assert response.status_code == 201, response.text
        rows = client.get(f"/api/v1/anomalies/{device_id}").json()
        assert rows[0]["raw_score"] == 0.8
        assert rows[0]["normalized_score"] is None
        assert rows[0]["timestamp"] == "2026-11-02T00:00:00.123456Z"
        assert rows[0]["config_version"] == 1
