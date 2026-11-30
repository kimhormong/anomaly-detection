import { describe, expect, it } from "vitest";
import { alertDataLink } from "../src/utils/alertLink";
import type { Alert } from "../src/types/anomaly";

// Local wall-clock times, as the data page's date fields use.
const local = (
  y: number,
  mo: number,
  d: number,
  h: number,
  mi: number,
  s = 0,
) => new Date(y, mo - 1, d, h, mi, s);
const base: Alert = {
  id: "a",
  device_id: "mac_bottle",
  kind: "critical",
  message: "Bottle is NG",
  raised_at: local(2026, 12, 1, 1, 43, 46).toISOString(),
};
const params = (link: string) =>
  Object.fromEntries(new URL(link, "http://x").searchParams);

describe("alertDataLink", () => {
  it("opens 10 minutes either side of a status alert, widened to whole minutes", () => {
    const link = alertDataLink(base);
    expect(link.startsWith("/devices/mac_bottle/data?")).toBe(true);
    expect(params(link)).toEqual({
      range: "custom",
      from: "2026-12-01T01:33",
      to: "2026-12-01T01:54",
    });
  });

  it("shows the last results before a device went quiet", () => {
    const link = alertDataLink({
      ...base,
      kind: "stale",
      raised_at: local(2026, 12, 7, 9, 0).toISOString(),
      last_seen_at: local(2026, 12, 1, 1, 43, 46).toISOString(),
    });
    expect(params(link)).toEqual({
      range: "custom",
      from: "2026-12-01T01:33",
      to: "2026-12-01T01:45",
    });
  });

  it("falls back to all data for stale alerts without a last report time", () => {
    expect(alertDataLink({ ...base, kind: "stale", last_seen_at: null })).toBe(
      "/devices/mac_bottle/data",
    );
  });

  it("encodes the device id", () => {
    expect(
      alertDataLink({ ...base, device_id: "line 7" }).startsWith(
        "/devices/line%207/data?",
      ),
    ).toBe(true);
  });
});
