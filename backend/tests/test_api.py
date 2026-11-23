import io

import pytest
from PIL import Image

from app.core.errors import DatabaseError


def data(score=0.8, second=0, **overrides):
    return {
        "device_id": "jetson_01",
        "timestamp": f"2026-11-02T17:20:{second:02d}Z",
        "raw_score": str(score),
        "model_version": "v1",
        **overrides,
    }


def png():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="PNG")
    return buffer.getvalue()


def test_ingest_optional_image_and_history(client):
    response = client.post("/api/v1/anomalies", data=data())
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "CRITICAL"
    response = client.post(
        "/api/v1/anomalies", data=data(second=1), files={"image": ("a.png", png(), "image/png")}
    )
    assert response.status_code == 201, response.text
    url = response.json()["image_url"]
    assert client.get(url).content == png()
    assert len(client.get("/api/v1/anomalies?has_image=true").json()) == 1
    assert len(client.get("/api/v1/anomalies/jetson_01").json()) == 2


@pytest.mark.parametrize(
    "override",
    [
        {"raw_score": "nan"},
        {"raw_score": "inf"},
        {"normalized_score": "-0.1"},
        {"normalized_score": "1.1"},
        {"timestamp": "2026-11-02T00:00:00"},
        {"device_id": "../unsafe"},
        {"model_version": ""},
    ],
)
def test_invalid_results(client, override):
    response = client.post("/api/v1/anomalies", data=data(**override))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_signed_raw_score_with_normalized_score(client):
    response = client.post(
        "/api/v1/anomalies",
        data=data(raw_score="-1.4657", normalized_score="0.5"),
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["raw_score"] == pytest.approx(-1.4657)
    assert payload["normalized_score"] == pytest.approx(0.5)
    assert payload["score"] == pytest.approx(0.5)


def test_device_errors(client):
    assert client.post("/api/v1/anomalies", data=data(device_id="unknown")).status_code == 404
    assert (
        client.post("/api/v1/devices", json={"device_id": "jetson_01", "name": "x"}).status_code
        == 409
    )
    client.put("/api/v1/devices/jetson_01", json={"name": "x", "enabled": False})
    assert client.post("/api/v1/anomalies", data=data()).status_code == 409


def test_image_validation(client):
    response = client.post(
        "/api/v1/anomalies", data=data(), files={"image": ("x.jpg", b"fake", "image/jpeg")}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_image"
    assert client.get("/images/missing.jpg").status_code == 404
    assert client.get("/images/%2e%2e/pyproject.toml").status_code == 404


def test_reconfiguration_and_range_warmup(client):
    config = {"ma_window": 2, "roc_window": 1, "warning_threshold": 0.5, "critical_threshold": 0.9}
    assert client.put("/api/v1/config/trend/default", json=config).status_code == 200
    for second, score in enumerate([0.1, 0.3, 0.9]):
        assert client.post("/api/v1/anomalies", data=data(score, second)).status_code == 201
    rows = client.get(
        "/api/v1/anomalies/jetson_01", params={"start_time": "2026-11-02T17:20:02Z"}
    ).json()
    assert rows[0]["moving_average"] == pytest.approx(0.6)
    assert rows[0]["rate_of_change"] == pytest.approx(0.4)
    config["ma_window"] = 1
    client.put("/api/v1/config/trend/default", json=config)
    rows = client.get("/api/v1/anomalies/jetson_01?status=CRITICAL").json()
    assert rows[0]["moving_average"] == 0.9
    assert rows[0]["config_version"] == 2
    assert client.get("/api/v1/config/trend/jetson_01").json()["device_id"] == "default"
    config["warning_threshold"] = 1
    assert client.put("/api/v1/config/trend/default", json=config).status_code == 422


def test_late_event_recomputed_in_event_order(client):
    client.put("/api/v1/config/trend/default", json={"ma_window": 2, "roc_window": 1})
    for second, score in [(0, 0.1), (2, 0.9), (1, 0.3)]:
        assert client.post("/api/v1/anomalies", data=data(score, second)).status_code == 201
    rows = client.get("/api/v1/anomalies").json()
    assert rows[0]["moving_average"] == pytest.approx(0.6)
    assert rows[1]["moving_average"] == pytest.approx(0.2)


def test_websocket(client):
    with client.websocket_connect("/ws/anomalies") as ws:
        response = client.post("/api/v1/anomalies", data=data())
        assert response.status_code == 201
        event = ws.receive_json()
        assert event["id"] == response.json()["id"]
        assert event["type"] == "anomaly"


def test_dashboard_and_health(client):
    assert client.get("/health").status_code == 200
    assert client.get("/health/db").status_code == 200
    assert (
        client.put("/api/v1/config/dashboard", json={"selected_devices": ["jetson_01"]}).json()[
            "version"
        ]
        == 1
    )
    assert client.get("/api/v1/config/dashboard").json()["selected_devices"] == ["jetson_01"]


def test_database_failure_removes_image(client):
    async def fail(value):
        raise DatabaseError()

    client.app.state.container.repository.insert_anomaly = fail
    response = client.post(
        "/api/v1/anomalies", data=data(), files={"image": ("x.png", png(), "image/png")}
    )
    assert response.status_code == 503
    assert not list(client.app.state.container.images.root.rglob("*.png"))


def test_range_and_disabled_trends(client):
    assert (
        client.get(
            "/api/v1/anomalies",
            params={"start_time": "2026-11-03T00:00:00Z", "end_time": "2026-11-01T00:00:00Z"},
        ).status_code
        == 422
    )
    client.put("/api/v1/config/trend/default", json={"enabled": False})
    assert client.post("/api/v1/anomalies", data=data()).json()["status"] == "NORMAL"


def test_normalized_zero_and_device_isolation(client):
    client.post("/api/v1/devices", json={"device_id": "jetson_02", "name": "Line 2"})
    response = client.post("/api/v1/anomalies", data=data(raw_score="99", normalized_score="0"))
    assert response.json()["score"] == 0
    assert (
        client.post("/api/v1/anomalies", data=data(device_id="jetson_02")).json()["moving_average"]
        == 0.8
    )


def test_recent_history_uses_limit_without_scanning_every_record(client):
    client.app.state.container.anomalies.history_limit = 2
    for second in range(3):
        client.post("/api/v1/anomalies", data=data(second=second))
    response = client.get("/api/v1/anomalies?limit=1")
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["timestamp"].endswith("02Z")
    response = client.get("/api/v1/anomalies?status=CRITICAL")
    assert response.status_code == 422


def test_oversized_image(client):
    client.app.state.container.images.max_bytes = 10
    response = client.post(
        "/api/v1/anomalies", data=data(), files={"image": ("x.png", png(), "image/png")}
    )
    assert response.status_code == 413


def test_image_archive_pages_all_images_with_identical_timestamps(client):
    client.app.state.container.anomalies.history_limit = 2
    uploaded = set()
    for _ in range(5):
        response = client.post(
            "/api/v1/anomalies", data=data(), files={"image": ("x.png", png(), "image/png")}
        )
        assert response.status_code == 201
        uploaded.add(response.json()["id"])
    client.post("/api/v1/anomalies", data=data(second=1))
    client.post("/api/v1/devices", json={"device_id": "jetson_02", "name": "Other device"})
    client.post(
        "/api/v1/anomalies",
        data=data(device_id="jetson_02"),
        files={"image": ("x.png", png(), "image/png")},
    )
    seen = []
    cursor = None
    for _ in range(3):
        params = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        response = client.get("/api/v1/anomalies/jetson_01/images", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        assert all(item["device_id"] == "jetson_01" and item["image_url"] for item in page["items"])
        seen.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
    assert cursor is None
    assert len(seen) == 5 and set(seen) == uploaded
    assert seen == sorted(seen, reverse=True)
    numbered = []
    for page_number in range(1, 4):
        response = client.get(
            "/api/v1/anomalies/jetson_01/images", params={"page": page_number, "limit": 2}
        )
        assert response.status_code == 200, response.text
        page = response.json()
        assert (page["page"], page["total"], page["total_pages"]) == (page_number, 5, 3)
        numbered.extend(item["id"] for item in page["items"])
    assert numbered == seen
    ascending = []
    for page_number in range(1, 4):
        response = client.get(
            "/api/v1/anomalies/jetson_01/images",
            params={"page": page_number, "limit": 2, "sort": "asc"},
        )
        assert response.status_code == 200, response.text
        ascending.extend(item["id"] for item in response.json()["items"])
    assert ascending == list(reversed(seen))
    assert client.get("/api/v1/anomalies/jetson_01/images?page=1&sort=invalid").status_code == 422
    assert client.get("/api/v1/anomalies/jetson_01/images?page=4&limit=2").json()["items"] == []
    assert client.get("/api/v1/anomalies/jetson_01/images?page=0").status_code == 422
    assert client.get("/api/v1/anomalies/jetson_01/images?page=1&cursor=x").status_code == 422


def test_image_archive_empty_unknown_and_invalid_cursor(client):
    assert client.get("/api/v1/anomalies/jetson_01/images").json() == {
        "items": [],
        "next_cursor": None,
    }
    assert client.get("/api/v1/anomalies/missing/images").status_code == 404
    response = client.get("/api/v1/anomalies/jetson_01/images?cursor=not-a-cursor")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_image_cursor"
    assert client.get("/api/v1/anomalies/jetson_01/images?limit=101").status_code == 422


def test_apply_trend_config_to_all_replaces_overrides_and_future_default(client):
    client.post(
        "/api/v1/devices", json={"device_id": "jetson_02", "name": "Second", "enabled": False}
    )
    client.put("/api/v1/config/trend/jetson_01", json={"ma_window": 2})
    client.put("/api/v1/config/trend/jetson_02", json={"ma_window": 3})
    response = client.put("/api/v1/config/trend", json={"ma_window": 7, "roc_window": 4})
    assert response.status_code == 200, response.text
    assert response.json()["applied_devices"] == 2
    for device_id in ("jetson_01", "jetson_02", "default"):
        config = client.get(f"/api/v1/config/trend/{device_id}").json()
        assert config["ma_window"] == 7 and config["roc_window"] == 4
    assert client.get("/api/v1/devices/jetson_02").json()["enabled"] is False
    client.post("/api/v1/devices", json={"device_id": "jetson_03", "name": "Future device"})
    assert client.get("/api/v1/config/trend/jetson_03").json()["ma_window"] == 7
    client.put("/api/v1/config/trend/jetson_01", json={"ma_window": 11})
    assert client.get("/api/v1/config/trend/jetson_02").json()["ma_window"] == 7
    assert (
        client.put(
            "/api/v1/config/trend", json={"warning_threshold": 0.9, "critical_threshold": 0.5}
        ).status_code
        == 422
    )


def test_apply_all_reports_partial_database_failure_and_can_retry(client):
    client.post("/api/v1/devices", json={"device_id": "jetson_02", "name": "Second"})
    repo = client.app.state.container.repository
    original = repo.save_config

    async def fail_second(value):
        if value.device_id == "jetson_02":
            raise DatabaseError()
        await original(value)

    repo.save_config = fail_second
    response = client.put("/api/v1/config/trend", json={"ma_window": 9})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "configuration_apply_incomplete"
    assert "1 of 2" in response.json()["error"]["message"]
    assert client.get("/api/v1/config/trend/default").json()["version"] == 0
    repo.save_config = original
    assert client.put("/api/v1/config/trend", json={"ma_window": 9}).status_code == 200
    assert client.get("/api/v1/config/trend/jetson_02").json()["ma_window"] == 9
