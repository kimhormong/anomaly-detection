import { describe, expect, it } from "vitest";
import {
  accuracy,
  clampThreshold,
  confusionAt,
  pct,
} from "../src/components/DeviceAnalysisPanel";
import { scatterSeries } from "../src/components/ScoreScatterChart";
import {
  isDeviceAnalysis,
  percent,
  type ScorePoint,
} from "../src/types/anomaly";

// Newest first, as the backend sends them.
const points: ScorePoint[] = [
  {
    timestamp: "2026-11-24T05:26:38Z",
    score: 1,
    label: "defective",
    product_id: "bottle_contamination_009_545da931_000321",
    image: "bottle_contamination_009_",
  },
  {
    timestamp: "2026-11-24T05:26:37Z",
    score: 0.916,
    label: "good",
    product_id: "bottle_good_015_545da931_000320",
    image: "bottle_good_015_",
  },
  {
    timestamp: "2026-11-24T05:26:36Z",
    score: 0.12,
    label: "good",
    product_id: "bottle_good_002_545da931_000319",
    image: "bottle_good_002_",
  },
  {
    timestamp: "2026-11-24T05:26:35Z",
    score: 0.5,
    label: "unlabelled",
    product_id: null,
    image: null,
  },
];

const analysis = {
  device_id: "mac_bottle",
  total: 4,
  labelled: 3,
  reviewed: 0,
  threshold: 0.75,
  truncated: false,
  confusion: { caught: 1, missed: 0, false_alarms: 1, correct_passes: 1 },
  points,
  points_truncated: false,
  problem_images: [
    {
      image: "bottle_good_015_",
      name: "good_015",
      kind: "good",
      good: true,
      inspections: 1,
      misjudged: 1,
      median_score: 0.916,
      issue: "false_alarm",
    },
  ],
};

describe("scatterSeries", () => {
  it("groups points by label and numbers them oldest first", () => {
    const groups = scatterSeries(points);
    expect(groups.good).toEqual([
      [
        2,
        0.12,
        "bottle_good_002_545da931_000319",
        "bottle_good_002_",
        Date.parse("2026-11-24T05:26:36Z"),
      ],
      [
        3,
        0.916,
        "bottle_good_015_545da931_000320",
        "bottle_good_015_",
        Date.parse("2026-11-24T05:26:37Z"),
      ],
    ]);
    expect(groups.defective.map((d) => d[0])).toEqual([4]);
    expect(groups.unlabelled).toEqual([
      [1, 0.5, "", "", Date.parse("2026-11-24T05:26:35Z")],
    ]);
  });
});

describe("percent", () => {
  it("returns null rather than dividing by zero", () => {
    expect(percent(1, 4)).toBe(25);
    expect(percent(0, 0)).toBeNull();
  });
});

describe("isDeviceAnalysis", () => {
  it("accepts a well-formed analysis", () => {
    expect(isDeviceAnalysis(analysis)).toBe(true);
  });
  it("rejects bad counts, points or issues", () => {
    expect(isDeviceAnalysis({ ...analysis, total: -1 })).toBe(false);
    expect(
      isDeviceAnalysis({
        ...analysis,
        confusion: { ...analysis.confusion, caught: 1.5 },
      }),
    ).toBe(false);
    expect(
      isDeviceAnalysis({
        ...analysis,
        points: [{ ...points[0], label: "maybe" }],
      }),
    ).toBe(false);
    expect(
      isDeviceAnalysis({ ...analysis, points: [{ ...points[0], score: NaN }] }),
    ).toBe(false);
    expect(isDeviceAnalysis({ ...analysis, points_truncated: undefined })).toBe(
      false,
    );
    expect(
      isDeviceAnalysis({
        ...analysis,
        problem_images: [{ ...analysis.problem_images[0], issue: "odd" }],
      }),
    ).toBe(false);
  });
});

describe("pct", () => {
  it("never rounds a near-perfect result up to 100%", () => {
    expect(pct(99.96)).toBe("99.9%");
    expect(pct(98.62)).toBe("98.6%");
    expect(pct(100)).toBe("100%");
    expect(pct(0)).toBe("0%");
    expect(pct(5.41)).toBe("5.4%");
    expect(pct(null)).toBe("—");
  });
});

describe("threshold preview", () => {
  it("recounts labelled points at a trial threshold, skipping unlabelled", () => {
    // points: defective 1.0, good 0.916, good 0.12, unlabelled 0.5
    expect(confusionAt(points, 0.75)).toEqual({
      caught: 1,
      missed: 0,
      false_alarms: 1,
      correct_passes: 1,
    });
    // Raising the threshold above 0.916 removes the false alarm.
    expect(confusionAt(points, 0.95)).toEqual({
      caught: 1,
      missed: 0,
      false_alarms: 0,
      correct_passes: 2,
    });
    // Above every score, the defect is missed.
    expect(confusionAt(points, 1.01).missed).toBe(1);
  });
  it("turns counts into the tile figures", () => {
    const figures = accuracy({
      caught: 1129,
      missed: 0,
      false_alarms: 21,
      correct_passes: 370,
    });
    expect(figures.total).toBe(1520);
    expect(pct(figures.identified)).toBe("98.6%");
    expect(pct(figures.falseAlarms)).toBe("5.3%");
    expect(pct(figures.precision)).toBe("98.1%");
  });
  it("needs the reviewed count in the analysis", () => {
    const { reviewed: _, ...withoutReviewed } = analysis;
    expect(isDeviceAnalysis(withoutReviewed)).toBe(false);
  });
});

describe("clampThreshold", () => {
  it("keeps steps exact and inside the slider range", () => {
    let t = 0.75;
    for (let i = 0; i < 5; i += 1) t = clampThreshold(t + 0.01, 1);
    expect(t).toBe(0.8);
    expect(clampThreshold(0.1 + 0.2, 1)).toBe(0.3);
    expect(clampThreshold(-0.01, 1)).toBe(0);
    expect(clampThreshold(1.4, 1)).toBe(1);
    expect(clampThreshold(Number.NaN, 1)).toBe(0);
  });
});
