"""Model-quality analysis for one device, computed from the stored inspection rows.

Labels come from `product_id`. The simulator names each result
`{category}_{kind}_{stem}_{run}_{step}`, where `kind` is the dataset folder the
image came from: `good` for normal items, otherwise the defect type. Rows whose
product IDs don't follow that shape are counted but left unlabelled, so the
accuracy figures only cover items whose true answer is known.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import median

from app.models.analysis import (
    Confusion,
    DeviceAnalysis,
    ProblemImage,
    ScorePoint,
)

RUN_ID = re.compile(r"^[0-9a-f]{8}$")
STEP = re.compile(r"^\d{6}$")
# Newest results drawn on the scatter plot; all rows still count towards accuracy.
POINT_LIMIT = 5000
NEAR_THRESHOLD = 0.05
PROBLEM_LIMIT = 8


@dataclass(frozen=True)
class Label:
    image: str  # product_id prefix shared by every inspection of one image
    kind: str  # "good" or a defect type
    stem: str

    @property
    def good(self) -> bool:
        return self.kind == "good"


def parse_label(product_id: str | None, device_id: str) -> Label | None:
    if not product_id:
        return None
    parts = product_id.split("_")
    if len(parts) < 5 or not RUN_ID.match(parts[-2]) or not STEP.match(parts[-1]):
        return None
    stem, head = parts[-3], parts[:-3]
    # The category may contain underscores (metal_nut). The device ID ends with it.
    for split in range(len(head) - 1, 0, -1):
        category = "_".join(head[:split])
        if device_id == category or device_id.endswith("_" + category):
            kind = "_".join(head[split:])
            break
    else:
        if head[-1] != "good":
            return None
        category, kind = "_".join(head[:-1]), "good"
    return Label(image=f"{category}_{kind}_{stem}_", kind=kind, stem=stem)


def analyse(
    device_id: str,
    rows: list[tuple[datetime, str, str | None, float]],
    threshold: float,
    truncated: bool = False,
    reviews: dict[str, str] | None = None,
) -> DeviceAnalysis:
    """Rows are (timestamp, id, product_id, score), newest first.

    The score is normalized_score, or raw_score when no normalized score was sent.
    `reviews` maps a result id to an operator verdict ("defective" or "good"),
    which overrides any label read from the product ID.
    """
    reviews = reviews or {}
    points: list[ScorePoint] = []
    confusion = Confusion()
    # Per image: (score, whether that inspection's item was really good).
    images: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    labels: dict[str, Label] = {}
    labelled = reviewed = 0
    for timestamp, anomaly_id, product_id, score in rows:
        label = parse_label(product_id, device_id)
        verdict = reviews.get(anomaly_id)
        good = (verdict == "good") if verdict else (label.good if label else None)
        flagged = score >= threshold
        if len(points) < POINT_LIMIT:
            points.append(
                ScorePoint(
                    timestamp=timestamp,
                    score=score,
                    label="unlabelled" if good is None else "good" if good else "defective",
                    product_id=product_id,
                    image=label and label.image,
                )
            )
        if good is None:
            continue
        labelled += 1
        reviewed += verdict is not None
        if label:
            labels[label.image] = label
            images[label.image].append((score, good))
        if good:
            confusion.false_alarms += flagged
            confusion.correct_passes += not flagged
        else:
            confusion.caught += flagged
            confusion.missed += not flagged

    problems = []
    for image, results in images.items():
        label = labels[image]
        # Reviews can relabel some inspections; the image takes the majority answer.
        good = sum(g for _, g in results) * 2 >= len(results)
        # Name the mistake that actually happened, whatever the image mostly is.
        false_alarms = sum(g and s >= threshold for s, g in results)
        missed = sum(not g and s < threshold for s, g in results)
        wrong = false_alarms + missed
        middle = median(s for s, _ in results)
        if wrong:
            issue = "false_alarm" if false_alarms >= missed else "missed"
        elif abs(middle - threshold) <= NEAR_THRESHOLD:
            issue = "near_threshold"
        else:
            continue
        problems.append(
            ProblemImage(
                image=image,
                name=f"{label.kind}_{label.stem}",
                kind=label.kind,
                good=good,
                inspections=len(results),
                misjudged=wrong,
                median_score=middle,
                issue=issue,
            )
        )
    problems.sort(key=lambda p: (-p.misjudged, abs(p.median_score - threshold), p.name))
    return DeviceAnalysis(
        device_id=device_id,
        total=len(rows),
        labelled=labelled,
        reviewed=reviewed,
        threshold=threshold,
        truncated=truncated,
        confusion=confusion,
        points=points,
        points_truncated=len(rows) > POINT_LIMIT,
        problem_images=problems[:PROBLEM_LIMIT],
    )
