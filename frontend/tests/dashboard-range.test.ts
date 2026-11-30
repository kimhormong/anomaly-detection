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
  getTrendConfig: async () => ({
    ma_window: 20,
    roc_window: 5,
    enabled: true,
    warning_threshold: 0.5,
    critical_threshold: 0.75,
  }),
}));
vi.mock("../src/components/AnomalyChart", () => ({ default: () => null }));

function mount() {
  const view = render(
    createElement(MemoryRouter, null, createElement(DashboardPage)),
  );
  return {
    view,
    // The latest score now lives in the status banner.
    metrics: within(
      view.getByRole("region", { name: "Current inspection status" }),
    ),
    status: within(
      view.getByRole("region", { name: "Current inspection status" }),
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
  it("flags a silent device as stale in live ranges but not in custom ranges", async () => {
    const silent = measurement(10, 0.9, "CRITICAL");
    mocks.history.mockImplementation(async (_id, query) =>
      query.has_image ? [] : [silent],
    );
    const { view, status } = mount();
    await waitFor(() =>
      expect(
        status.getByText("No data for 10m", {
          selector: ".status-hero-label",
        }),
      ).toBeTruthy(),
    );
    expect(status.getByText(/stopped reporting/)).toBeTruthy();
    fireEvent.change(view.getByRole("combobox", { name: /Historical range/ }), {
      target: { value: "custom" },
    });
    fireEvent.change(view.getByLabelText("From (local time)"), {
      target: { value: localInput(Date.now() - 20 * 60000) },
    });
    fireEvent.change(view.getByLabelText("To (local time)"), {
      target: { value: localInput(Date.now()) },
    });
    fireEvent.click(view.getByRole("button", { name: "Apply range" }));
    await waitFor(() =>
      expect(
        status.getByText("NG", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
    );
  });
  it("shows No data instead of an unrelated all-time latest status", async () => {
    const outside = measurement(180, 0.99, "CRITICAL");
    mocks.history.mockImplementation(async (_id, query) =>
      query.start_time ? [] : [outside],
    );
    const { metrics, status } = mount();
    await waitFor(() =>
      expect(
        status.getByText("No data", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
    );
    expect(
      status.queryByText("NG", { selector: ".status-hero-label" }),
    ).toBeNull();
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
    const { view, metrics, status } = mount();
    await waitFor(() =>
      expect(
        status.getByText("No data for 45m", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
    );
    fireEvent.change(view.getByRole("combobox", { name: /Historical range/ }), {
      target: { value: "5m" },
    });
    await waitFor(() =>
      expect(
        status.getByText("No data", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
    );
    expect(metrics.queryByText("0.900")).toBeNull();
    expect(
      status.queryByText("NG", { selector: ".status-hero-label" }),
    ).toBeNull();
    expect(status.queryByText(/No data for/)).toBeNull();
  });

  it("uses the latest point in a custom range and ignores live events outside it", async () => {
    const older = measurement(45, 0.9, "CRITICAL");
    mocks.history.mockImplementation(async (_id, query) =>
      query.has_image ? [] : [older],
    );
    const { view, metrics, status } = mount();
    await waitFor(() =>
      expect(
        status.getByText("No data for 45m", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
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
      expect(
        status.getByText("NG", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
    );
    act(() => mocks.onEvent?.(measurement(0, 0.2, "NORMAL")));
    expect(
      status.getByText("NG", { selector: ".status-hero-label" }),
    ).toBeTruthy();
    expect(metrics.queryByText("0.200")).toBeNull();
    act(() => mocks.onEvent?.(measurement(44, 0.6, "WARNING")));
    await waitFor(() =>
      expect(
        status.getByText("Warning", { selector: ".status-hero-label" }),
      ).toBeTruthy(),
    );
    expect(
      status.queryByText("NG", { selector: ".status-hero-label" }),
    ).toBeNull();
  });

  it("shows the latest score in the banner and only flagged images", async () => {
    const latest = measurement(1, 0.3, "WARNING");
    const image = (minutesAgo: number, score: number): AnomalyEvent => ({
      ...measurement(minutesAgo, score, "NORMAL"),
      id: `image-${minutesAgo}`,
      image_url: `/images/jetson_01/${minutesAgo}.png`,
    });
    mocks.history.mockImplementation(async (_id, query) =>
      query.has_image
        ? [image(4, 0.9), image(3, 0.2), image(2, 0.6)]
        : [latest],
    );
    const { view, status } = mount();
    await waitFor(() =>
      expect(
        status.getByText("0.300", { selector: ".status-hero-score" }),
      ).toBeTruthy(),
    );
    expect(view.queryByText("Rate of change")).toBeNull();
    expect(view.queryByText("Average")).toBeNull();
    const images = within(
      view.getByRole("heading", { name: "Flagged images" }).closest("section")!,
    );
    await waitFor(() =>
      expect(images.getByText("Score above NG")).toBeTruthy(),
    );
    expect(images.getByText("Score above Warning")).toBeTruthy();
    expect(images.queryByText("0.200")).toBeNull();
    expect(images.getAllByRole("img")).toHaveLength(2);
    // Newest flagged image first.
    expect(images.getAllByText(/^0\.\d{3}$/).map((n) => n.textContent)).toEqual(
      ["0.600", "0.900"],
    );
  });
});
