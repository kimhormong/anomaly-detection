import { describe, expect, it } from "vitest";
import { summarizeTrend } from "../src/utils/trendSummary";
import type { AnomalyEvent } from "../src/types/anomaly";
const record = (
  score: number,
  status: AnomalyEvent["status"],
  id: string,
): AnomalyEvent => ({
  id,
  device_id: "jetson_01",
  timestamp: "2026-11-02T12:00:00Z",
  score,
  status,
});
describe("selected-range trend overview", () => {
  it("summarizes scores and counts backend statuses without reclassifying raw spikes", () => {
    const rows = [
      record(0.9, "NORMAL", "a"),
      record(0.4, "WARNING", "b"),
      record(0.8, "CRITICAL", "c"),
    ];
    const result = summarizeTrend(rows);
    expect(result.average).toBeCloseTo(0.7);
    expect(result.peak?.id).toBe("a");
    expect(result.counts.NORMAL).toBe(1);
    expect(result.counts.WARNING).toBe(1);
    expect(result.counts.CRITICAL).toBe(1);
    expect(result.counts.DEGRADING).toBe(0);
  });
  it("leaves score summaries empty when there are no measurements", () => {
    const result = summarizeTrend([]);
    expect(result.average).toBeUndefined();
    expect(result.peak).toBeUndefined();
    expect(Object.values(result.counts).every((value) => value === 0)).toBe(
      true,
    );
  });
});
