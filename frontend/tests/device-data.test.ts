import { describe, expect, it, vi } from "vitest";
import { pageWindow } from "../src/components/Pagination";
import {
  localInputToIso,
  rangeError,
  rangeQuery,
} from "../src/pages/DeviceDataPage";
import { isInspectionRecord } from "../src/types/anomaly";

describe("pageWindow", () => {
  it("shows first, last and two pages around the current page", () => {
    expect(pageWindow(1, 0)).toEqual([1]);
    expect(pageWindow(1, 3)).toEqual([1, 2, 3]);
    expect(pageWindow(10, 40)).toEqual([1, 8, 9, 10, 11, 12, 40]);
    expect(pageWindow(40, 40)).toEqual([1, 38, 39, 40]);
  });
});

describe("localInputToIso", () => {
  it("converts datetime-local values and ignores blanks or junk", () => {
    expect(localInputToIso("")).toBeUndefined();
    expect(localInputToIso("not a date")).toBeUndefined();
    const local = "2026-11-30T12:34:56";
    expect(localInputToIso(local)).toBe(new Date(local).toISOString());
  });
});

describe("isInspectionRecord", () => {
  const record = {
    id: "a1",
    device_id: "mac_bottle",
    timestamp: "2026-12-01T00:37:12Z",
    product_id: "bottle_good_003_545da931_000321",
    raw_score: 3.6846,
    normalized_score: 0.1567,
    model_name: "puad_v2_final",
    model_version: "onnx-cpu",
    latency_ms: 878.0,
    image_url: "/images/mac_bottle/x.png",
  };
  it("accepts what the client sent, with optional fields missing", () => {
    expect(isInspectionRecord(record)).toBe(true);
    expect(isInspectionRecord({ ...record, review: "defective" })).toBe(true);
    expect(
      isInspectionRecord({
        ...record,
        product_id: null,
        normalized_score: null,
        latency_ms: null,
        model_name: null,
        image_url: null,
      }),
    ).toBe(true);
  });
  it("rejects malformed rows", () => {
    expect(isInspectionRecord({ ...record, raw_score: "3.6" })).toBe(false);
    expect(isInspectionRecord({ ...record, timestamp: "soon" })).toBe(false);
    expect(isInspectionRecord({ ...record, normalized_score: NaN })).toBe(
      false,
    );
    expect(isInspectionRecord({ ...record, id: undefined })).toBe(false);
    expect(isInspectionRecord({ ...record, review: "maybe" })).toBe(false);
  });
});

describe("rangeError", () => {
  it("allows open-ended and ordered ranges", () => {
    expect(rangeError("", "")).toBe("");
    expect(rangeError("2026-11-24T05:00:00", "")).toBe("");
    expect(rangeError("", "2026-11-24T05:00:00")).toBe("");
    expect(rangeError("2026-11-24T05:00:00", "2026-11-24T05:00:00")).toBe("");
  });
  it("blocks reversed or unreadable dates", () => {
    expect(rangeError("2026-11-25T00:00:00", "2026-11-24T00:00:00")).toBe(
      "From must be before To.",
    );
    expect(rangeError("not a date", "")).toBe("Enter a complete date.");
  });
});

describe("rangeQuery", () => {
  const now = Date.parse("2026-12-01T12:00:00Z");
  it("sends no bounds for all time", () => {
    expect(rangeQuery("all", "", "", now)).toEqual({});
  });
  it("starts a rolling range that long before now, with no end", () => {
    expect(rangeQuery("1h", "", "", now)).toEqual({
      start_time: "2026-12-01T11:00:00.000Z",
    });
    expect(rangeQuery("24h", "ignored", "ignored", now)).toEqual({
      start_time: "2026-11-30T12:00:00.000Z",
    });
  });
  it("uses the typed dates for a custom range", () => {
    const from = "2026-11-24T05:00";
    expect(rangeQuery("custom", from, "", now)).toEqual({
      start_time: new Date(from).toISOString(),
      end_time: undefined,
    });
  });
});

describe("eventsCsvUrl", () => {
  it("carries the table's filters but not its paging", async () => {
    vi.resetModules();
    vi.doMock("../src/config/api", () => ({
      endpoints: { anomalies: "http://localhost:8000/api/v1/anomalies" },
    }));
    const { eventsCsvUrl } = await import("../src/services/anomalyApi");
    const url = new URL(
      eventsCsvUrl("mac_bottle", {
        sort: "asc",
        start_time: "2026-11-24T00:00:00.000Z",
        has_image: true,
        product: "bottle_good_015_",
        end_time: undefined,
      }),
    );
    expect(url.pathname).toBe("/api/v1/anomalies/mac_bottle/events.csv");
    expect(
      new URL(eventsCsvUrl("mac_bottle", { sort: "desc" }, "xlsx")).pathname,
    ).toBe("/api/v1/anomalies/mac_bottle/events.xlsx");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      sort: "asc",
      start_time: "2026-11-24T00:00:00.000Z",
      has_image: "true",
      product: "bottle_good_015_",
    });
  });
});
