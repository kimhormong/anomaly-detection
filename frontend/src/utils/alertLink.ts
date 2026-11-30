import type { Alert } from "../types/anomaly";
import { localInput } from "./timeRange";

// Minutes of data shown either side of a Warning/NG alert, and before a device
// went quiet for a stale alert.
export const ALERT_WINDOW_MINUTES = 10;

const MINUTE = 60_000;
const floorMinute = (time: number) => Math.floor(time / MINUTE) * MINUTE;
const ceilMinute = (time: number) => Math.ceil(time / MINUTE) * MINUTE;

// The device data page, filtered to the time around an alert. Date fields are
// minute-precise, so the window is widened to whole minutes on both ends.
export function alertDataLink(alert: Alert): string {
  const path = `/devices/${encodeURIComponent(alert.device_id)}/data`;
  const window = ALERT_WINDOW_MINUTES * MINUTE;
  let start: number;
  let end: number;
  if (alert.kind === "stale") {
    // Show the last results before the silence. Older alerts don't record
    // when that was, so fall back to all data, newest first.
    const seen = alert.last_seen_at ? Date.parse(alert.last_seen_at) : NaN;
    if (!Number.isFinite(seen)) return path;
    start = seen - window;
    end = seen + MINUTE;
  } else {
    const raised = Date.parse(alert.raised_at);
    if (!Number.isFinite(raised)) return path;
    start = raised - window;
    end = raised + window;
  }
  const params = new URLSearchParams({
    range: "custom",
    from: localInput(new Date(floorMinute(start))),
    to: localInput(new Date(ceilMinute(end))),
  });
  return `${path}?${params}`;
}
