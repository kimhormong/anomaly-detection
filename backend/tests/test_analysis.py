from datetime import UTC, datetime, timedelta

import pytest

from app.services import analysis_service
from app.services.analysis_service import analyse, parse_label

RUN = "545da931"


def pid(kind, stem, step, category="bottle"):
    return f"{category}_{kind}_{stem}_{RUN}_{step:06d}"


@pytest.mark.parametrize(
    ("product_id", "device_id", "expected"),
    [
        (pid("good", "015", 1), "mac_bottle", ("bottle_good_015_", "good")),
        (pid("broken_large", "003", 2), "mac_bottle", ("bottle_broken_large_003_", "broken_large")),
        (
            pid("scratch", "007", 3, category="metal_nut"),
            "jetson_metal_nut",
            ("metal_nut_scratch_007_", "scratch"),
        ),
        (
            pid("logical_anomalies", "010", 4, category="screw_bag"),
            "screw_bag",
            ("screw_bag_logical_anomalies_010_", "logical_anomalies"),
        ),
        # Device name doesn't carry the category: only "good" can still be recognised.
        (pid("good", "001", 5), "line_7", ("bottle_good_001_", "good")),
        (pid("broken_small", "001", 5), "line_7", None),
        ("SN-2026-000123", "mac_bottle", None),
        (None, "mac_bottle", None),
        ("bottle_good_015_notarun_000001", "mac_bottle", None),
    ],
)
def test_parse_label(product_id, device_id, expected):
    label = parse_label(product_id, device_id)
    assert (label.image, label.kind) == expected if expected else label is None


T0 = datetime(2026, 11, 24, 5, 0, tzinfo=UTC)


def timed(rows):
    """Give (product_id, score) rows newest-first timestamps and ids, one second apart."""
    return [(T0 - timedelta(seconds=i), f"{i:032x}", p, s) for i, (p, s) in enumerate(rows)]


def test_analyse_counts_accuracy_points_and_problem_images():
    rows = timed(
        [(pid("good", "015", i), 0.916) for i in range(4)]  # always a false alarm
        + [(pid("good", "019", 10 + i), 0.731) for i in range(3)]  # near the threshold
        + [(pid("good", "002", 20 + i), 0.12) for i in range(5)]  # fine
        + [(pid("contamination", "009", 30 + i), 1.0) for i in range(6)]  # caught
        + [(pid("broken_small", "004", 40), 0.4)]  # missed once
        + [("SN-1", 0.5), (None, 0.95)]  # unlabelled
    )
    result = analyse("mac_bottle", rows, threshold=0.75)
    assert (result.total, result.labelled, result.threshold) == (21, 19, 0.75)
    assert result.reviewed == 0
    c = result.confusion
    assert (c.caught, c.missed, c.false_alarms, c.correct_passes) == (6, 1, 4, 8)
    labels = [p.label for p in result.points]
    assert (labels.count("good"), labels.count("defective"), labels.count("unlabelled")) == (
        12,
        7,
        2,
    )
    first = result.points[0]
    assert (first.timestamp, first.score, first.image) == (T0, 0.916, "bottle_good_015_")
    assert result.points[-1].product_id is None and result.points[-1].image is None
    assert result.points_truncated is False
    assert [(p.name, p.issue, p.misjudged, p.inspections) for p in result.problem_images] == [
        ("good_015", "false_alarm", 4, 4),
        ("broken_small_004", "missed", 1, 1),
        ("good_019", "near_threshold", 0, 3),
    ]
    assert result.problem_images[0].image == "bottle_good_015_"


def test_analyse_caps_points_but_counts_every_row(monkeypatch):
    monkeypatch.setattr(analysis_service, "POINT_LIMIT", 3)
    rows = timed([(pid("good", "001", i), 0.1) for i in range(5)])
    result = analyse("mac_bottle", rows, 0.75)
    assert len(result.points) == 3 and result.points_truncated is True
    assert result.confusion.correct_passes == 5
    # The newest results are the ones kept.
    assert [p.timestamp for p in result.points] == [r[0] for r in rows[:3]]


def data(second, product_id, score, **extra):
    return {
        "device_id": "jetson_bottle",
        "timestamp": f"2026-11-02T17:20:{second:02d}Z",
        "raw_score": str(score * 10),
        "normalized_score": str(score),
        "model_version": "v1",
        "product_id": product_id,
        **extra,
    }


def test_analysis_endpoint_and_product_filter(client):
    client.post("/api/v1/devices", json={"device_id": "jetson_bottle", "name": "Bottle"})
    rows = (
        [("good", "015", 0.92)] * 3 + [("good", "002", 0.1)] * 2 + [("contamination", "009", 1.0)]
    )
    for second, (kind, stem, score) in enumerate(rows):
        response = client.post(
            "/api/v1/anomalies", data=data(second, pid(kind, stem, second), score)
        )
        assert response.status_code == 201, response.text
    body = client.get("/api/v1/anomalies/jetson_bottle/analysis").json()
    assert body["threshold"] == 0.75 and body["truncated"] is False
    assert body["confusion"] == {
        "caught": 1,
        "missed": 0,
        "false_alarms": 3,
        "correct_passes": 2,
    }
    problem = body["problem_images"][0]
    assert (problem["name"], problem["issue"]) == ("good_015", "false_alarm")
    # The problem image's prefix filters the data table to its inspections.
    filtered = client.get(
        "/api/v1/anomalies/jetson_bottle/events", params={"product": problem["image"]}
    ).json()
    assert filtered["total"] == 3
    assert all(item["product_id"].startswith("bottle_good_015_") for item in filtered["items"])
    ranged = client.get(
        "/api/v1/anomalies/jetson_bottle/analysis",
        params={"start_time": "2026-11-02T17:20:03Z"},
    ).json()
    assert ranged["total"] == 3 and ranged["problem_images"] == []
    assert [p["label"] for p in body["points"]] == ["defective"] + ["good"] * 5
    assert body["points"][0]["timestamp"] == "2026-11-02T17:20:05Z"
    assert client.get("/api/v1/anomalies/missing/analysis").status_code == 404
    response = client.get(
        "/api/v1/anomalies/jetson_bottle/analysis",
        params={"start_time": "2026-11-02T18:00:00Z", "end_time": "2026-11-02T17:00:00Z"},
    )
    assert response.json()["error"]["code"] == "invalid_time_range"


def test_analysis_reports_truncation(client):
    client.post("/api/v1/devices", json={"device_id": "jetson_bottle", "name": "Bottle"})
    client.app.state.container.anomalies.analysis_limit = 2
    for second in range(3):
        client.post("/api/v1/anomalies", data=data(second, pid("good", "001", second), 0.1))
    body = client.get("/api/v1/anomalies/jetson_bottle/analysis").json()
    assert body["truncated"] is True and body["total"] == 2


def test_reviews_override_product_labels_and_label_unlabelled_rows():
    rows = timed(
        [(pid("good", "015", i), 0.916) for i in range(4)]  # flagged, labelled good
        + [("SN-7", 0.95), ("SN-8", 0.2)]  # no label from the product ID
    )
    ids = [row[1] for row in rows]
    # The operator says two of the good_015 inspections were real defects, and
    # labels both serial-numbered items.
    reviews = {ids[0]: "defective", ids[1]: "defective", ids[4]: "defective", ids[5]: "good"}
    result = analyse("mac_bottle", rows, 0.75, reviews=reviews)
    assert (result.labelled, result.reviewed) == (6, 4)
    c = result.confusion
    assert (c.caught, c.missed, c.false_alarms, c.correct_passes) == (3, 0, 2, 1)
    assert [p.label for p in result.points] == ["defective"] * 2 + ["good"] * 2 + [
        "defective",
        "good",
    ]
    # Two of four inspections are now defective: the tie keeps the image "good".
    problem = result.problem_images[0]
    assert (problem.name, problem.good, problem.misjudged) == ("good_015", True, 2)


def test_problem_label_names_the_mistake_not_the_image_type():
    # A defective image always flagged NG, but one inspection reviewed as good:
    # that inspection is a false alarm, not a missed defect.
    rows = timed([(pid("broken_small", "017", i), 1.0) for i in range(4)])
    result = analyse("mac_bottle", rows, 0.75, reviews={rows[0][1]: "good"})
    problem = result.problem_images[0]
    assert (problem.name, problem.good, problem.issue, problem.misjudged) == (
        "broken_small_017",
        False,
        "false_alarm",
        1,
    )
