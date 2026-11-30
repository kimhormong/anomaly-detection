import { cleanup, render, waitFor, within } from "@testing-library/react";
import { createElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AnomalyEvent } from "../src/types/anomaly";
import type { Device } from "../src/types/device";
import {
  STALE_AFTER_MS,
  configFor,
  countFleet,
  fleetState,
  pageOf,
  relativeTime,
  sortFleet,
  type FleetDevice,
} from "../src/utils/fleet";

const NOW = Date.parse("2026-11-30T12:00:00Z");
const device = (id: string, name = id, enabled = true): Device => ({
  device_id: id,
  name,
  description: null,
  enabled,
  created_at: "2026-11-01T00:00:00Z",
  updated_at: "2026-11-01T00:00:00Z",
});
const event = (
  id: string,
  status: AnomalyEvent["status"],
  msAgo = 1000,
  now = NOW,
): AnomalyEvent => ({
  id: `${id}-${msAgo}`,
  device_id: id,
  timestamp: new Date(now - msAgo).toISOString(),
  score: 0.5,
  moving_average: 0.5,
  status,
});
const item = (d: Device, latest: AnomalyEvent | null): FleetDevice => ({
  device: d,
  events: latest ? [latest] : [],
  latest,
  config: null,
  state: fleetState(latest, NOW),
});

describe("fleet helpers", () => {
  it("derives state, flagging silent devices as stale", () => {
    expect(fleetState(null, NOW)).toBe("NO_DATA");
    expect(fleetState(event("a", "WARNING"), NOW)).toBe("WARNING");
    expect(fleetState(event("a", "CRITICAL", STALE_AFTER_MS + 1000), NOW)).toBe(
      "STALE",
    );
  });

  it("orders by urgency, then name, with disabled devices last", () => {
    const sorted = sortFleet([
      item(device("n", "Normal box"), event("n", "NORMAL")),
      item(device("off", "Off", false), event("off", "CRITICAL")),
      item(device("s", "Stale box"), event("s", "NORMAL", STALE_AFTER_MS * 2)),
      item(device("c", "NG box"), event("c", "CRITICAL")),
      item(device("e", "Empty"), null),
      item(device("w", "Warn box"), event("w", "WARNING")),
    ]);
    expect(sorted.map((s) => s.device.device_id)).toEqual([
      "c",
      "w",
      "s",
      "n",
      "e",
      "off",
    ]);
    expect(countFleet(sorted)).toMatchObject({
      CRITICAL: 2,
      WARNING: 1,
      STALE: 1,
      NORMAL: 1,
      NO_DATA: 1,
    });
  });

  it("falls back to the default configuration", () => {
    const base = {
      ma_window: 5,
      roc_window: 3,
      warning_threshold: 0.6,
      critical_threshold: 0.75,
      degrading_roc_threshold: 0.01,
      enabled: true,
      version: 1,
      created_at: "",
      updated_at: "",
    };
    const configs = [
      { ...base, device_id: "default" },
      { ...base, device_id: "a", warning_threshold: 0.5 },
    ];
    expect(configFor("a", configs)?.warning_threshold).toBe(0.5);
    expect(configFor("b", configs)?.device_id).toBe("default");
    expect(configFor("b", [])).toBeNull();
  });

  it("formats relative times", () => {
    expect(relativeTime(new Date(NOW - 5000).toISOString(), NOW)).toBe(
      "5s ago",
    );
    expect(relativeTime(new Date(NOW - 7 * 60000).toISOString(), NOW)).toBe(
      "7m ago",
    );
    expect(relativeTime(new Date(NOW - 3 * 3600000).toISOString(), NOW)).toBe(
      "3h ago",
    );
  });
});

describe("pageOf", () => {
  const items = Array.from({ length: 20 }, (_, i) => i + 1);
  it("slices one page and reports where it starts", () => {
    expect(pageOf(items, 1, 12)).toEqual({
      items: items.slice(0, 12),
      page: 1,
      totalPages: 2,
      first: 1,
    });
    expect(pageOf(items, 2, 12)).toMatchObject({
      items: [13, 14, 15, 16, 17, 18, 19, 20],
      first: 13,
    });
  });
  it("clamps pages that don't exist", () => {
    expect(pageOf(items, 9, 12).page).toBe(2);
    expect(pageOf(items, 0, 12).page).toBe(1);
    expect(pageOf(items, Number.NaN, 12).page).toBe(1);
    expect(pageOf([], 3, 12)).toEqual({
      items: [],
      page: 1,
      totalPages: 1,
      first: 0,
    });
  });
});

const mocks = vi.hoisted(() => ({ history: vi.fn() }));
vi.mock("../src/hooks/useAnomalyWebSocket", () => ({
  useAnomalyWebSocket: () => ({ connection: "connected", malformedCount: 0 }),
}));
vi.mock("../src/hooks/useDevices", () => ({
  useDevices: () => ({
    devices: [device("jetson_01", "Line A"), device("jetson_02", "Line B")],
    selected: "jetson_01",
    setSelected: () => {},
    loading: false,
    error: "",
    reload: () => {},
  }),
}));
vi.mock("../src/services/anomalyApi", () => ({
  getAnomaliesByDevice: mocks.history,
}));
vi.mock("../src/services/configApi", () => ({
  getTrendConfigs: async () => [],
}));

afterEach(cleanup);

describe("overview page", () => {
  it("lists every device with the most urgent first", async () => {
    mocks.history.mockImplementation(async (id: string) => [
      event(id, id === "jetson_02" ? "CRITICAL" : "NORMAL", 1000, Date.now()),
    ]);
    const { default: OverviewPage } = await import("../src/pages/OverviewPage");
    const view = render(
      createElement(MemoryRouter, null, createElement(OverviewPage)),
    );
    const list = within(view.getByRole("list", { name: "Devices" }));
    await waitFor(() =>
      expect(list.getAllByRole("button")[0].getAttribute("aria-label")).toBe(
        "Line B: NG. Open dashboard",
      ),
    );
    expect(list.getAllByRole("button")[1].getAttribute("aria-label")).toBe(
      "Line A: Normal. Open dashboard",
    );
    const summary = within(view.getByLabelText("Fleet status summary"));
    expect(summary.getByText("NG").textContent).toContain("1");
    // Two devices fit on one page, so no page controls are shown.
    expect(view.queryByRole("navigation", { name: "Device pages" })).toBeNull();
  });
});
