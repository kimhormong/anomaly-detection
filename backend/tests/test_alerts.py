from datetime import UTC, datetime, timedelta


def result(client, second, score, minute=20):
    response = client.post(
        "/api/v1/anomalies",
        data={
            "device_id": "jetson_01",
            "timestamp": f"2026-11-02T17:{minute:02d}:{second:02d}Z",
            "raw_score": str(score),
            "model_version": "v1",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def open_alerts(client):
    return client.get("/api/v1/alerts").json()


def test_status_rise_raises_one_alert_until_acknowledged(client):
    # Default thresholds: Warning 0.5, NG 0.75, on the moving average.
    result(client, 0, 0.1)
    assert open_alerts(client) == {"items": [], "open_count": 0}
    ng = result(client, 1, 2.0)  # average jumps to 1.05: NG
    body = open_alerts(client)
    assert body["open_count"] == 1
    alert = body["items"][0]
    assert (alert["device_id"], alert["kind"], alert["anomaly_id"]) == (
        "jetson_01",
        "critical",
        ng["id"],
    )
    assert "NG" in alert["message"] and alert["acknowledged_at"] is None
    # Staying NG doesn't raise again, even after dropping and rising, while it's open.
    result(client, 2, 2.0)
    result(client, 3, 0.0)
    result(client, 4, 0.0)
    result(client, 5, 0.0)
    result(client, 6, 0.0)
    result(client, 7, 5.0)
    assert open_alerts(client)["open_count"] == 1
    acked = client.post(f"/api/v1/alerts/{alert['id']}/acknowledge")
    assert acked.status_code == 200 and acked.json()["open_count"] == 0
    everything = client.get("/api/v1/alerts", params={"status": "all"}).json()
    assert everything["items"][0]["acknowledged_at"] is not None


def test_warning_then_ng_are_separate_alerts(client):
    result(client, 0, 0.0)
    result(client, 1, 1.2)  # average 0.6: Warning
    result(client, 2, 2.0)  # average about 1.07: NG
    kinds = [a["kind"] for a in open_alerts(client)["items"]]
    assert sorted(kinds) == ["critical", "warning"]
    body = client.post("/api/v1/alerts/acknowledge-all").json()
    assert body == {"items": [], "open_count": 0}


def test_alert_is_broadcast_on_the_live_stream(client):
    with client.websocket_connect("/ws/anomalies") as socket:
        result(client, 0, 2.0)
        messages = [socket.receive_json(), socket.receive_json()]
    assert [m["type"] for m in messages] == ["anomaly", "alert"]
    assert messages[1]["kind"] == "critical"


def test_stale_alert_once_per_silence(client):
    service = client.app.state.container.alerts
    result(client, 0, 0.1)
    last = datetime(2026, 11, 2, 17, 20, tzinfo=UTC)
    import asyncio

    async def check(minutes):
        return await service.check_stale(last + timedelta(minutes=minutes))

    assert asyncio.run(check(4)) == []  # under the 5-minute limit
    raised = asyncio.run(check(6))
    assert [a.kind for a in raised] == ["stale"]
    assert "stopped reporting" in raised[0].message and "6m" in raised[0].message
    assert raised[0].last_seen_at == last
    listed = client.get("/api/v1/alerts").json()["items"][0]
    assert listed["last_seen_at"] == "2026-11-02T17:20:00Z"
    assert asyncio.run(check(30)) == []  # same silence, already alerted
    # Acknowledging doesn't re-raise for the same silence either.
    client.post("/api/v1/alerts/acknowledge-all")
    assert asyncio.run(check(60)) == []
    # Reporting again, then going silent again, raises a new one.
    result(client, 0, 0.1, minute=35)  # after the stale alert at 17:26
    again = asyncio.run(check(70))
    assert [a.kind for a in again] == ["stale"] and "55m" in again[0].message


def test_alerting_failure_does_not_break_ingest(client):
    service = client.app.state.container.alerts

    async def broken(_result):
        raise RuntimeError("alerting down")

    service.on_result = broken
    assert result(client, 0, 2.0)["status"] == "CRITICAL"


def test_acknowledge_unknown_alert(client):
    assert client.post(f"/api/v1/alerts/{'0' * 32}/acknowledge").status_code == 404
    assert client.post("/api/v1/alerts/not-an-id/acknowledge").status_code == 422
