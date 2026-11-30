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
import type { Alert } from "../src/types/anomaly";
import type { StreamMessage } from "../src/hooks/useAnomalyWebSocket";

const mocks = vi.hoisted(() => ({
  onMessage: null as ((message: StreamMessage) => void) | null,
  getAlerts: vi.fn(),
  acknowledgeAlert: vi.fn(),
  acknowledgeAllAlerts: vi.fn(),
}));
vi.mock("../src/hooks/useAnomalyWebSocket", () => ({
  useAnomalyWebSocket: (
    _event: unknown,
    _resync: unknown,
    onMessage: (message: StreamMessage) => void,
  ) => {
    mocks.onMessage = onMessage;
    return { connection: "connected", malformedCount: 0 };
  },
}));
vi.mock("../src/services/alertApi", () => ({
  getAlerts: mocks.getAlerts,
  acknowledgeAlert: mocks.acknowledgeAlert,
  acknowledgeAllAlerts: mocks.acknowledgeAllAlerts,
}));

import { AlertsProvider, TOAST_MS } from "../src/hooks/useAlerts";
import AlertBell from "../src/components/AlertBell";
import AlertToasts from "../src/components/AlertToasts";

const alert = (id: string, kind: Alert["kind"] = "critical"): Alert => ({
  id,
  device_id: "mac_bottle",
  kind,
  message: `Bottle is NG (${id})`,
  raised_at: "2026-12-01T01:00:00Z",
  acknowledged_at: null,
});

function mount() {
  return render(
    createElement(
      MemoryRouter,
      null,
      createElement(
        AlertsProvider,
        null,
        createElement(AlertBell),
        createElement(AlertToasts),
      ),
    ),
  );
}

beforeEach(() => {
  mocks.getAlerts.mockResolvedValue({ items: [alert("a")], open_count: 1 });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("alerts", () => {
  it("shows the open count, and a pop-up for a new live alert", async () => {
    const view = mount();
    // The stream's resync loads the open alerts.
    await act(async () => mocks.onMessage?.({ type: "alerts_changed" }));
    await waitFor(() =>
      expect(view.getByRole("link", { name: "Alerts: 1 open" })).toBeTruthy(),
    );
    act(() => mocks.onMessage?.({ type: "alert", ...alert("b", "stale") }));
    expect(view.getByRole("link", { name: "Alerts: 2 open" })).toBeTruthy();
    const popup = within(view.getByRole("region", { name: "New alerts" }));
    expect(popup.getByText("Device stopped reporting")).toBeTruthy();
    expect(popup.getByText("Bottle is NG (b)")).toBeTruthy();
  });

  it("acknowledging from the pop-up updates the count and closes it", async () => {
    mocks.acknowledgeAlert.mockResolvedValue({ items: [], open_count: 0 });
    const view = mount();
    act(() => mocks.onMessage?.({ type: "alert", ...alert("c") }));
    fireEvent.click(view.getByRole("button", { name: "Acknowledge" }));
    await waitFor(() =>
      expect(
        view.getByRole("link", { name: "Alerts: none open" }),
      ).toBeTruthy(),
    );
    expect(mocks.acknowledgeAlert).toHaveBeenCalledWith("c");
    expect(view.queryByRole("region", { name: "New alerts" })).toBeNull();
  });

  it("pop-ups fade on their own and ignore malformed alerts", () => {
    vi.useFakeTimers();
    const view = mount();
    act(() => mocks.onMessage?.({ type: "alert", id: "broken" }));
    expect(view.queryByRole("region", { name: "New alerts" })).toBeNull();
    act(() => mocks.onMessage?.({ type: "alert", ...alert("d") }));
    expect(view.getByRole("region", { name: "New alerts" })).toBeTruthy();
    act(() => vi.advanceTimersByTime(TOAST_MS + 10));
    expect(view.queryByRole("region", { name: "New alerts" })).toBeNull();
  });
});
