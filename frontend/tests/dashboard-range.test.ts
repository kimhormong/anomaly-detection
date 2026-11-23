import { createElement } from "react";
import { MemoryRouter } from "react-router-dom";
import {
  act,
  cleanup,
  fireEvent,
  render,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AnomalyEvent } from "../src/types/anomaly";
import DashboardPage from "../src/pages/DashboardPage";

const mocks = vi.hoisted(() => ({
  history: vi.fn(),
  onEvent: null as ((event: AnomalyEvent) => void) | null,
}));
vi.mock("../src/hooks/useDevices", () => ({
  useDevices: () => ({
    devices: [{ device_id: "jetson_01", name: "Jetson 01" }],
    selected: "jetson_01",
    setSelected: vi.fn(),
    loading: false,
    error: "",
    reload: vi.fn(),
  }),
}));
vi.mock("../src/hooks/useAnomalyWebSocket", () => ({
  useAnomalyWebSocket: (callback: (event: AnomalyEvent) => void) => {
    mocks.onEvent = callback;
    return { connection: "connected", malformedCount: 0 };
  },
}));
vi.mock("../src/services/anomalyApi", () => ({
  getAnomaliesByDevice: mocks.history,
}));
vi.mock("../src/services/configApi", () => ({
  getTrendConfig: async () => ({ ma_window: 20, roc_window: 5, enabled: true }),
}));
vi.mock("../src/components/AnomalyChart", () => ({ default: () => null }));

function mount() {
  const view = render(
    createElement(MemoryRouter, null, createElement(DashboardPage)),
  );
  return {
    view,
    metrics: within(
      view.getByRole("region", { name: "Selected range measurements" }),
    ),
  };
}
function measurement(
  minutesAgo: number,
  score: number,
  status: AnomalyEvent["status"],
): AnomalyEvent {
  return {
    id: `record-${minutesAgo}`,
    device_id: "jetson_01",
    timestamp: new Date(Date.now() - minutesAgo * 60000).toISOString(),
    score,
    moving_average: score,
    rate_of_change: 0.01,
    status,
    image_url: null,
  };
}
const localInput = (time: number) => {
  const date = new Date(time);
  return new Date(time - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
};
beforeEach(() => {
  mocks.history.mockReset();
  mocks.onEvent = null;
});
afterEach(cleanup);

describe("dashboard metrics follow the selected range", () => {
  it("shows No data instead of an unrelated all-time latest status", async () => {
    const outside = measurement(180, 0.99, "CRITICAL");
    mocks.history.mockImplementation(async (_id, query) =>
      query.start_time ? [] : [outside],
    );
    const { metrics } = mount();
    await waitFor(() => expect(metrics.getByText("No data")).toBeTruthy());
    expect(metrics.queryByText("NG (Not Good)")).toBeNull();
    expect(metrics.queryByText("0.990")).toBeNull();
    expect(
      mocks.history.mock.calls.every(
        ([, query]) => query.start_time && query.end_time,
      ),
    ).toBe(true);
  });

  it("clears metric values and status when changing to an empty shorter range", async () => {
    const older = measurement(45, 0.9, "CRITICAL");
    mocks.history.mockImplementation(async (_id, query) =>
      query.has_image
        ? []
        : Date.parse(query.start_time) <= Date.parse(older.timestamp)
          ? [older]
          : [],
    );
    const { view, metrics } = mount();
    await waitFor(() =>
      expect(metrics.getByText("NG (Not Good)")).toBeTruthy(),
    );
    fireEvent.change(view.getByRole("combobox", { name: /Historical range/ }), {
      target: { value: "5m" },
    });
    await waitFor(() => expect(metrics.getByText("No data")).toBeTruthy());
    expect(metrics.queryByText("0.900")).toBeNull();
    expect(metrics.queryByText("NG (Not Good)")).toBeNull();
  });

  it("uses the latest point in a custom range and ignores live events outside it", async () => {
    const older = measurement(45, 0.9, "CRITICAL");
    mocks.history.mockImplementation(async (_id, query) =>
      query.has_image ? [] : [older],
    );
    const { view, metrics } = mount();
    await waitFor(() =>
      expect(metrics.getByText("NG (Not Good)")).toBeTruthy(),
    );
    fireEvent.change(view.getByRole("combobox", { name: /Historical range/ }), {
      target: { value: "custom" },
    });
    fireEvent.change(view.getByLabelText("From (local time)"), {
      target: { value: localInput(Date.now() - 50 * 60000) },
    });
    fireEvent.change(view.getByLabelText("To (local time)"), {
      target: { value: localInput(Date.now() - 40 * 60000) },
    });
    fireEvent.click(view.getByRole("button", { name: "Apply range" }));
    await waitFor(() =>
      expect(metrics.getByText("NG (Not Good)")).toBeTruthy(),
    );
    act(() => mocks.onEvent?.(measurement(0, 0.2, "NORMAL")));
    expect(metrics.getByText("NG (Not Good)")).toBeTruthy();
    expect(metrics.queryByText("0.200")).toBeNull();
    act(() => mocks.onEvent?.(measurement(44, 0.6, "WARNING")));
    await waitFor(() => expect(metrics.getByText("Warning")).toBeTruthy());
    expect(metrics.queryByText("NG (Not Good)")).toBeNull();
  });
});
