import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAnomalyWebSocket } from "../src/hooks/useAnomalyWebSocket";
import { apiConfig, endpoints, imageUrl } from "../src/config/api";
import {
  isAnomalyEvent,
  mergeEvents,
  type AnomalyEvent,
} from "../src/types/anomaly";
import { getAnomalies } from "../src/services/anomalyApi";
import { updateTrendConfig } from "../src/services/configApi";
const event: AnomalyEvent = {
  id: "a",
  device_id: "jetson_01",
  timestamp: "2026-11-02T09:00:00Z",
  score: 0.7,
  moving_average: 0.6,
  rate_of_change: 0.04,
  status: "WARNING",
  image_url: "/images/jetson_01/test.jpg",
};
class FakeSocket {
  static instances: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((message: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  constructor(public url: string) {
    FakeSocket.instances.push(this);
  }
  close() {
    this.closed = true;
    this.onclose?.();
  }
  message(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
  }
}
beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
describe("live stream lifecycle", () => {
  it("hands alert messages to their own callback instead of counting them as malformed", () => {
    const onEvent = vi.fn(),
      onResync = vi.fn(),
      onMessage = vi.fn();
    const hook = renderHook(() =>
      useAnomalyWebSocket(onEvent, onResync, onMessage),
    );
    const socket = FakeSocket.instances[0];
    act(() => socket.onopen?.());
    act(() => socket.message({ type: "alert", id: "x", kind: "stale" }));
    act(() => socket.message({ type: "alerts_changed" }));
    expect(onMessage).toHaveBeenCalledTimes(2);
    expect(onMessage.mock.calls[0][0]).toMatchObject({
      type: "alert",
      id: "x",
    });
    expect(onEvent).not.toHaveBeenCalled();
    expect(hook.result.current.malformedCount).toBe(0);
    // Pages that don't pass a callback still don't count them as malformed.
    const quiet = renderHook(() => useAnomalyWebSocket(onEvent, onResync));
    const second = FakeSocket.instances[1];
    act(() => second.onopen?.());
    act(() => second.message({ type: "alert", id: "y" }));
    expect(quiet.result.current.malformedCount).toBe(0);
  });

  it("uses the configured WS endpoint, requests REST resync, and accepts the actual backend envelope", () => {
    const onEvent = vi.fn(),
      onResync = vi.fn();
    const hook = renderHook(() => useAnomalyWebSocket(onEvent, onResync));
    const socket = FakeSocket.instances[0];
    expect(socket.url).toBe(endpoints.anomalyStream);
    act(() => socket.onopen?.());
    expect(hook.result.current.connection).toBe("connected");
    expect(onResync).toHaveBeenCalledOnce();
    act(() => socket.message({ type: "anomaly", ...event }));
    expect(onEvent).toHaveBeenCalledWith({ type: "anomaly", ...event });
    act(() => socket.message({ type: "resync_required" }));
    expect(onResync).toHaveBeenCalledTimes(2);
  });
  it("ignores malformed data without losing valid messages", () => {
    const onEvent = vi.fn();
    const hook = renderHook(() => useAnomalyWebSocket(onEvent, vi.fn()));
    const socket = FakeSocket.instances[0];
    act(() => {
      socket.onmessage?.({ data: "not-json" });
      socket.message({ ...event, score: "bad" });
      socket.message(event);
    });
    expect(hook.result.current.malformedCount).toBe(2);
    expect(onEvent).toHaveBeenCalledOnce();
  });
  it("reconnects after disconnection and cancels retry timers on unmount", () => {
    const hook = renderHook(() => useAnomalyWebSocket(vi.fn(), vi.fn()));
    act(() => FakeSocket.instances[0].onclose?.());
    expect(hook.result.current.connection).toBe("reconnecting");
    act(() => vi.advanceTimersByTime(1500));
    expect(FakeSocket.instances).toHaveLength(2);
    hook.unmount();
    expect(FakeSocket.instances[1].closed).toBe(true);
    act(() => vi.advanceTimersByTime(60000));
    expect(FakeSocket.instances).toHaveLength(2);
  });
});
describe("measurement integrity", () => {
  it("rejects invalid statuses, timestamps and nonfinite scores", () => {
    expect(isAnomalyEvent(event)).toBe(true);
    for (const bad of [
      { status: "broken" },
      { timestamp: "yesterday" },
      { score: Infinity },
      { moving_average: null },
    ])
      expect(isAnomalyEvent({ ...event, ...bad })).toBe(false);
  });
  it("orders late arrivals and prefers recalculated REST records for the same ID", () => {
    const later = { ...event, id: "b", timestamp: "2026-11-02T09:01:00Z" };
    const recalculated = { ...event, moving_average: 0.4, config_version: 2 };
    const rows = mergeEvents([later, event], [recalculated]);
    expect(rows.map((e) => e.id)).toEqual(["a", "b"]);
    expect(rows[0].moving_average).toBe(0.4);
  });
  it("resolves relative images through FastAPI and rejects external or executable URLs", () => {
    expect(imageUrl(event.image_url)).toBe(
      `${apiConfig.restBaseUrl}/images/jetson_01/test.jpg`,
    );
    expect(imageUrl(null)).toBeUndefined();
    expect(imageUrl("javascript:alert(1)")).toBeUndefined();
    expect(imageUrl("https://untrusted.invalid/image.jpg")).toBeUndefined();
  });
});
describe("REST integration", () => {
  it("sends device and timezone-aware range filters to the configured FastAPI URL", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify([event]), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetcher);
    await getAnomalies({
      device_id: "jetson_01",
      start_time: event.timestamp,
      has_image: true,
    });
    const url = new URL(fetcher.mock.calls[0][0]);
    expect(url.origin).toBe(new URL(apiConfig.restBaseUrl).origin);
    expect(url.pathname).toBe("/api/v1/anomalies");
    expect(url.searchParams.get("start_time")).toBe(event.timestamp);
    expect(url.searchParams.get("has_image")).toBe("true");
  });
  it("sends all configuration fields and surfaces safe backend validation messages", async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            message: "Invalid request",
            details: [{ message: "warning must be below critical" }],
          },
        }),
        { status: 422 },
      ),
    );
    vi.stubGlobal("fetch", fetcher);
    const value = {
      ma_window: 20,
      roc_window: 5,
      warning_threshold: 0.8,
      critical_threshold: 0.7,
      degrading_roc_threshold: 0.03,
      enabled: true,
    };
    await expect(updateTrendConfig("jetson_01", value)).rejects.toThrow(
      "warning must be below critical",
    );
    expect(fetcher.mock.calls[0][1].method).toBe("PUT");
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(value);
  });
});

describe("device image archive", () => {
  it("requests a numbered all-time image page and accepts recorded data without a derived status", async () => {
    const { getDeviceImages } = await import("../src/services/anomalyApi");
    const image = {
      id: "archive-image",
      device_id: "jetson_01",
      timestamp: event.timestamp,
      score: 0.7,
      image_url: "/images/jetson_01/test.jpg",
    };
    const fetcher = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          items: [image],
          page: 2,
          total: 25,
          total_pages: 3,
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal("fetch", fetcher);
    const page = await getDeviceImages("jetson_01", 2, undefined, "asc");
    const url = new URL(fetcher.mock.calls[0][0]);
    expect(url.pathname).toBe("/api/v1/anomalies/jetson_01/images");
    expect(url.searchParams.get("page")).toBe("2");
    expect(url.searchParams.get("limit")).toBe("8");
    expect(url.searchParams.get("sort")).toBe("asc");
    expect(url.searchParams.has("start_time")).toBe(false);
    expect(page.items[0].id).toBe("archive-image");
    expect(page.total_pages).toBe(3);
  });
  it("rejects records from a different device", async () => {
    const { getDeviceImages } = await import("../src/services/anomalyApi");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            items: [{ ...event, device_id: "other" }],
            page: 1,
            total: 1,
            total_pages: 1,
          }),
          { status: 200 },
        ),
      ),
    );
    await expect(getDeviceImages("jetson_01")).rejects.toThrow(
      "invalid image archive response",
    );
  });
  it("renders more than eight images in archive mode", async () => {
    const { createElement } = await import("react");
    const { render } = await import("@testing-library/react");
    const { default: RecentAnomalies } =
      await import("../src/components/RecentAnomalies");
    const images = Array.from({ length: 25 }, (_, index) => ({
      ...event,
      id: `image-${index}`,
    }));
    const view = render(
      createElement(RecentAnomalies, {
        events: images,
        loading: false,
        error: "",
        limit: null,
      }),
    );
    expect(view.getAllByRole("button", { name: /Preview image/ })).toHaveLength(
      25,
    );
  });
  it("rates image cards by the image's own score against NG and Warning thresholds", async () => {
    const { createElement } = await import("react");
    const { render } = await import("@testing-library/react");
    const { default: RecentAnomalies } =
      await import("../src/components/RecentAnomalies");
    const view = render(
      createElement(RecentAnomalies, {
        events: [{ ...event, id: "high-img", score: 0.89, status: "WARNING" }],
        config: {
          device_id: "default",
          version: 0,
          created_at: event.timestamp,
          updated_at: event.timestamp,
          ma_window: 20,
          roc_window: 5,
          warning_threshold: 0.5,
          critical_threshold: 0.75,
          degrading_roc_threshold: 0.01,
          enabled: true,
        },
        loading: false,
        error: "",
      }),
    );
    expect(view.getByText("NG (Not Good)")).toBeTruthy();
    expect(view.queryByText("Warning")).toBeNull();
  });
});

describe("configuration scope", () => {
  it("applies All devices through the bulk API instead of updating only the default", async () => {
    vi.useRealTimers();
    const { createElement } = await import("react");
    const { render, fireEvent } = await import("@testing-library/react");
    const deviceApi = await import("../src/services/deviceApi");
    const configApi = await import("../src/services/configApi");
    const { DevicesProvider } = await import("../src/hooks/useDevices");
    const { default: TrendSettingsPage } =
      await import("../src/pages/TrendSettingsPage");
    const config = {
      device_id: "default",
      version: 1,
      created_at: event.timestamp,
      updated_at: event.timestamp,
      ma_window: 20,
      roc_window: 5,
      warning_threshold: 0.5,
      critical_threshold: 0.75,
      degrading_roc_threshold: 0.01,
      enabled: true,
    };
    vi.spyOn(deviceApi, "getDevices").mockResolvedValue([
      {
        device_id: "jetson_01",
        name: "Jetson 01",
        description: null,
        enabled: true,
        created_at: event.timestamp,
        updated_at: event.timestamp,
      },
    ]);
    vi.spyOn(configApi, "getTrendConfig").mockResolvedValue(config);
    const bulk = vi
      .spyOn(configApi, "applyTrendConfigToAll")
      .mockResolvedValue({ default_config: config, applied_devices: 3 });
    const single = vi.spyOn(configApi, "updateTrendConfig");
    try {
      const view = render(
        createElement(DevicesProvider, null, createElement(TrendSettingsPage)),
      );
      fireEvent.change(
        view.getByRole("combobox", { name: "Apply configuration to" }),
        { target: { value: "all" } },
      );
      const save = await view.findByRole("button", {
        name: "Apply to all devices",
      });
      fireEvent.click(save);
      await view.findByText(
        /Configuration applied to all 3 registered devices/,
      );
      expect(bulk).toHaveBeenCalledOnce();
      expect(single).not.toHaveBeenCalled();
    } finally {
      vi.restoreAllMocks();
    }
  });
});
