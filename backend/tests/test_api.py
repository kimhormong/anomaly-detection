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


SENT_FIELDS = {
    "review",
    "id",
    "device_id",
    "timestamp",
    "product_id",
    "raw_score",
    "normalized_score",
    "model_name",
    "model_version",
    "latency_ms",
    "image_url",
}


def sent(item):
    return {key: item.get(key) for key in SENT_FIELDS}


def test_device_events_pages_stored_records_as_sent(client):
    for second, score in enumerate([0.1, 0.2, 0.9, 0.95, 0.3]):
        response = client.post(
            "/api/v1/anomalies",
            data=data(
                score=score,
                second=second,
                normalized_score=str(score / 2),
                product_id=f"bottle_good_{second:03d}",
                model_name="puad_v2_final",
                latency_ms="12.5",
            ),
        )
        assert response.status_code == 201, response.text
    client.post("/api/v1/devices", json={"device_id": "jetson_02", "name": "Other device"})
    client.post("/api/v1/anomalies", data=data(device_id="jetson_02"))
    expected = [sent(item) for item in client.get("/api/v1/anomalies/jetson_01").json()]
    assert len(expected) == 5
    seen = []
    for page_number in range(1, 4):
        response = client.get(
            "/api/v1/anomalies/jetson_01/events", params={"page": page_number, "limit": 2}
        )
        assert response.status_code == 200, response.text
        page = response.json()
        assert (page["page"], page["total"], page["total_pages"]) == (page_number, 5, 3)
        seen.extend(page["items"])
    # Rows hold exactly the submitted fields: nothing derived is added.
    assert all(set(item) == SENT_FIELDS for item in seen)
    assert seen == expected
    assert seen[0]["product_id"] == "bottle_good_004"
    assert (seen[0]["raw_score"], seen[0]["normalized_score"]) == (0.3, 0.15)
    ascending = []
    for page_number in range(1, 4):
        ascending.extend(
            client.get(
                "/api/v1/anomalies/jetson_01/events",
                params={"page": page_number, "limit": 2, "sort": "asc"},
            ).json()["items"]
        )
    assert ascending == list(reversed(expected))
    ranged = client.get(
        "/api/v1/anomalies/jetson_01/events",
        params={"start_time": "2026-11-02T17:20:01Z", "end_time": "2026-11-02T17:20:03Z"},
    ).json()
    assert ranged["total"] == 3
    assert [item["id"] for item in ranged["items"]] == [item["id"] for item in expected[1:4]]


def test_device_events_empty_unknown_and_invalid(client):
    assert client.get("/api/v1/anomalies/jetson_01/events").json() == {
        "items": [],
        "page": 1,
        "total": 0,
        "total_pages": 0,
    }
    assert client.get("/api/v1/anomalies/missing/events").status_code == 404
    assert client.get("/api/v1/anomalies/jetson_01/events?page=0").status_code == 422
    assert client.get("/api/v1/anomalies/jetson_01/events?limit=501").status_code == 422
    assert client.get("/api/v1/anomalies/jetson_01/events?sort=sideways").status_code == 422
    response = client.get(
        "/api/v1/anomalies/jetson_01/events",
        params={"start_time": "2026-11-02T18:00:00Z", "end_time": "2026-11-02T17:00:00Z"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_time_range"


def test_device_events_image_filter(client):
    for second, score in enumerate([0.1, 0.9, 0.95, 0.2, 0.85, 0.3]):
        files = {"image": ("x.png", png(), "image/png")} if second in (2, 4) else None
        response = client.post(
            "/api/v1/anomalies", data=data(score=score, second=second), files=files
        )
        assert response.status_code == 201, response.text
    full = [sent(item) for item in client.get("/api/v1/anomalies/jetson_01").json()]
    with_images = [item for item in full if item["image_url"]]
    assert len(with_images) == 2
    page = client.get(
        "/api/v1/anomalies/jetson_01/events", params={"has_image": "true", "limit": 1}
    ).json()
    assert (page["total"], page["total_pages"]) == (2, 2)
    second_page = client.get(
        "/api/v1/anomalies/jetson_01/events",
        params={"has_image": "true", "limit": 1, "page": 2},
    ).json()
    assert page["items"] + second_page["items"] == with_images
    ascending = client.get(
        "/api/v1/anomalies/jetson_01/events", params={"has_image": "true", "sort": "asc"}
    ).json()["items"]
    assert ascending == list(reversed(with_images))
    without = client.get("/api/v1/anomalies/jetson_01/events", params={"has_image": "false"}).json()
    assert without["total"] == 4
    assert all(item["image_url"] is None for item in without["items"])


def test_operator_review_round_trip_and_events(client):
    first = client.post("/api/v1/anomalies", data=data(second=0)).json()
    second = client.post("/api/v1/anomalies", data=data(second=1)).json()
    url = f"/api/v1/anomalies/jetson_01/{first['id']}/review"
    assert client.get(url).json() == {
        "anomaly_id": first["id"],
        "device_id": "jetson_01",
        "verdict": None,
        "reviewed_at": None,
    }
    saved = client.put(url, json={"verdict": "good"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["verdict"] == "good" and saved.json()["reviewed_at"]
    client.put(url, json={"verdict": "defective"})
    assert client.get(url).json()["verdict"] == "defective"
    items = client.get("/api/v1/anomalies/jetson_01/events").json()["items"]
    assert {item["id"]: item["review"] for item in items} == {
        first["id"]: "defective",
        second["id"]: None,
    }
    # Clearing withdraws the review.
    assert client.put(url, json={"verdict": None}).json()["verdict"] is None
    assert client.get(url).json()["verdict"] is None


def test_review_rejects_unknown_rows_and_bad_verdicts(client):
    row = client.post("/api/v1/anomalies", data=data()).json()
    missing = "0" * 32
    assert client.get(f"/api/v1/anomalies/jetson_01/{missing}/review").status_code == 404
    assert client.get("/api/v1/anomalies/jetson_01/not-an-id/review").status_code == 422
    client.post("/api/v1/devices", json={"device_id": "jetson_02", "name": "Other"})
    # A row can only be reviewed under the device that sent it.
    assert client.get(f"/api/v1/anomalies/jetson_02/{row['id']}/review").status_code == 404
    response = client.put(
        f"/api/v1/anomalies/jetson_01/{row['id']}/review", json={"verdict": "maybe"}
    )
    assert response.status_code == 422


def test_csv_export_includes_every_filtered_row_and_reviews(client, monkeypatch):
    from app.services import anomaly_service

    monkeypatch.setattr(anomaly_service, "EXPORT_CHUNK", 2)  # force several chunks
    ids = []
    for second in range(5):
        product = "=HYPERLINK(evil)" if second == 4 else f"bottle_good_00{second}"
        files = {"image": ("x.png", png(), "image/png")} if second % 2 else None
        response = client.post(
            "/api/v1/anomalies",
            data=data(second=second, product_id=product, normalized_score="0.5"),
            files=files,
        )
        ids.append(response.json()["id"])
    client.put(f"/api/v1/anomalies/jetson_01/{ids[1]}/review", json={"verdict": "good"})
    response = client.get("/api/v1/anomalies/jetson_01/events.csv", params={"sort": "asc"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="jetson_01-' in response.headers["content-disposition"]
    lines = response.text.strip().splitlines()
    assert lines[0].split(",")[:4] == ["timestamp", "id", "device_id", "product_id"]
    rows = [line.split(",") for line in lines[1:]]
    assert [r[1] for r in rows] == ids
    assert rows[0][0] == "2026-11-02T17:20:00Z"
    assert rows[1][-1] == "good" and rows[0][-1] == ""
    # Spreadsheet formulas in text are defused.
    assert rows[4][3] == "'=HYPERLINK(evil)"
    only_images = (
        client.get("/api/v1/anomalies/jetson_01/events.csv", params={"has_image": "true"})
        .text.strip()
        .splitlines()
    )
    assert len(only_images) == 3  # header + rows 1 and 3
    assert client.get("/api/v1/anomalies/missing/events.csv").status_code == 404


def test_excel_export_keeps_types_and_defuses_formulas(client):
    from datetime import datetime
    from io import BytesIO

    from openpyxl import load_workbook

    ids = []
    for second in range(3):
        product = "=HYPERLINK(evil)" if second == 2 else f"bottle_good_00{second}"
        response = client.post(
            "/api/v1/anomalies",
            data=data(
                second=second,
                product_id=product,
                normalized_score="0.5",
                latency_ms="812.5",
            ),
        )
        ids.append(response.json()["id"])
    client.put(f"/api/v1/anomalies/jetson_01/{ids[0]}/review", json={"verdict": "defective"})
    response = client.get(
        "/api/v1/anomalies/jetson_01/events.xlsx",
        params={"sort": "asc", "start_time": "2026-11-02T17:20:00Z"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.headers["content-disposition"].endswith('.xlsx"')
    book = load_workbook(BytesIO(response.content))
    assert book.sheetnames == ["Data", "About"]
    sheet = book["Data"]
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][:4] == ("Timestamp (UTC)", "Product ID", "Raw score", "Normalized score")
    assert len(rows) == 4
    first = rows[1]
    assert first[0] == datetime(2026, 11, 2, 17, 20, 0)
    assert (first[2], first[3], first[4]) == (0.8, 0.5, 812.5)  # numbers, not text
    assert first[7] == "defective" and rows[2][7] is None
    formula_cell = sheet.cell(row=4, column=2)
    assert formula_cell.value == "=HYPERLINK(evil)" and formula_cell.data_type == "s"
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref == "A1:J4"
    about = dict(book["About"].iter_rows(values_only=True))
    assert about["Device"] == "Line 1 (jetson_01)"
    assert about["Rows"] == "3" and about["From"].startswith("2026-11-02T17:20:00")
    assert about["To"] == "Now" and about["Rows shown"] == "All results"
    assert client.get("/api/v1/anomalies/missing/events.xlsx").status_code == 404
