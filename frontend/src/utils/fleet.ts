import type { AnomalyEvent, AnomalyStatus } from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import type { Device } from "../types/device";

/** A device with no measurement for this long is flagged as stale. */
export const STALE_AFTER_MS = 5 * 60_000;
/** Samples kept per device for the overview sparkline. */
export const FLEET_SAMPLE_LIMIT = 100;

export type FleetState = AnomalyStatus | "STALE" | "NO_DATA";

export interface FleetDevice {
  device: Device;
  events: AnomalyEvent[];
  latest: AnomalyEvent | null;
  config: TrendConfig | null;
  state: FleetState;
  error?: string;
}

// Lower rank = more urgent; drives tile ordering.
const rank: Record<FleetState, number> = {
  CRITICAL: 0,
  WARNING: 1,
  STALE: 2,
  DEGRADING: 3,
  NORMAL: 4,
  NO_DATA: 5,
};

export function fleetState(
  latest: AnomalyEvent | null,
  now: number,
): FleetState {
  if (!latest) return "NO_DATA";
  if (isStale(latest.timestamp, now)) return "STALE";
  return latest.status;
}

export function configFor(
  deviceId: string,
  configs: TrendConfig[],
): TrendConfig | null {
  return (
    configs.find((c) => c.device_id === deviceId) ??
    configs.find((c) => c.device_id === "default") ??
    null
  );
}

export function sortFleet(items: FleetDevice[]): FleetDevice[] {
  return [...items].sort(
    (a, b) =>
      Number(!a.device.enabled) - Number(!b.device.enabled) ||
      rank[a.state] - rank[b.state] ||
      a.device.name.localeCompare(b.device.name),
  );
}

export function countFleet(items: FleetDevice[]) {
  const counts: Record<FleetState, number> = {
    CRITICAL: 0,
    WARNING: 0,
    STALE: 0,
    DEGRADING: 0,
    NORMAL: 0,
    NO_DATA: 0,
  };
  for (const item of items) counts[item.state] += 1;
  return counts;
}

/** Compact elapsed time since `timestamp`, e.g. "45s", "7m", "3h", "2d". */
export function elapsed(timestamp: string, now: number): string {
  const seconds = Math.max(0, Math.round((now - Date.parse(timestamp)) / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours}h`;
  return `${Math.round(hours / 24)}d`;
}

export const relativeTime = (timestamp: string, now: number) =>
  `${elapsed(timestamp, now)} ago`;

export const isStale = (timestamp: string, now: number) =>
  now - Date.parse(timestamp) > STALE_AFTER_MS;

export const FLEET_PAGE_SIZES = [12, 24, 48] as const;
export const DEFAULT_FLEET_PAGE_SIZE = 12;

// One page of an already sorted list. An out-of-range page (for example after
// devices were removed) is clamped to the nearest real page.
export function pageOf<T>(
  items: T[],
  page: number,
  size: number,
): { items: T[]; page: number; totalPages: number; first: number } {
  const totalPages = Math.max(1, Math.ceil(items.length / size));
  const current = Math.min(Math.max(1, Math.floor(page) || 1), totalPages);
  const start = (current - 1) * size;
  return {
    items: items.slice(start, start + size),
    page: current,
    totalPages,
    first: items.length ? start + 1 : 0,
  };
}
