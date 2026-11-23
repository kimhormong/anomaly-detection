import type { TrendConfig } from "./config";

export const anomalyStatuses = [
  "NORMAL",
  "DEGRADING",
  "WARNING",
  "CRITICAL",
] as const;
export type AnomalyStatus = (typeof anomalyStatuses)[number];
export const statusMeta: Record<
  AnomalyStatus,
  { label: string; tone: string; description: string }
> = {
  NORMAL: {
    label: "Normal",
    tone: "normal",
    description: "Within configured limits",
  },
  DEGRADING: {
    label: "Degrading",
    tone: "degrading",
    description: "An upward trend is developing",
  },
  WARNING: {
    label: "Warning",
    tone: "warning",
    description: "Moving average exceeds warning threshold",
  },
  CRITICAL: {
    label: "NG (Not Good)",
    tone: "critical",
    description: "Moving average exceeds NG (Not Good) threshold",
  },
};
export interface AnomalyEvent {
  id?: string;
  device_id: string;
  timestamp: string;
  score: number;
  moving_average?: number;
  rate_of_change?: number;
  status: AnomalyStatus;
  image_url?: string | null;
  raw_score?: number;
  normalized_score?: number | null;
  model_name?: string | null;
  model_version?: string;
  latency_ms?: number | null;
  config_version?: number;
  config_device_id?: string;
}
export function isAnomalyEvent(value: unknown): value is AnomalyEvent {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.device_id === "string" &&
    v.device_id.length > 0 &&
    typeof v.timestamp === "string" &&
    Number.isFinite(Date.parse(v.timestamp)) &&
    typeof v.score === "number" &&
    Number.isFinite(v.score) &&
    anomalyStatuses.includes(v.status as AnomalyStatus) &&
    ["moving_average", "rate_of_change"].every(
      (k) =>
        v[k] === undefined ||
        (typeof v[k] === "number" && Number.isFinite(v[k])),
    ) &&
    (v.image_url == null || typeof v.image_url === "string") &&
    (v.id === undefined || typeof v.id === "string")
  );
}
export const eventKey = (
  event: Pick<AnomalyEvent, "id" | "device_id" | "timestamp">,
) => event.id ?? `${event.device_id}:${event.timestamp}`;
export function mergeEvents(...groups: AnomalyEvent[][]): AnomalyEvent[] {
  const map = new Map<string, AnomalyEvent>();
  for (const event of groups.flat()) map.set(eventKey(event), event);
  return [...map.values()].sort(
    (a, b) =>
      Date.parse(a.timestamp) - Date.parse(b.timestamp) ||
      eventKey(a).localeCompare(eventKey(b)),
  );
}

// Archives expose recorded image measurements; trend statuses are optional because
// historical statuses depend on the current trend configuration.
export type InspectionImage = Pick<
  AnomalyEvent,
  "id" | "device_id" | "timestamp" | "score" | "image_url"
> & {
  status?: AnomalyStatus;
};
export interface ImagePage {
  items: InspectionImage[];
  page: number;
  total: number;
  total_pages: number;
}

export function evaluateImageStatus(
  score: number,
  config?: Pick<
    TrendConfig,
    "warning_threshold" | "critical_threshold" | "enabled"
  > | null,
  fallback?: AnomalyStatus,
): AnomalyStatus | undefined {
  if (
    !config ||
    typeof config.warning_threshold !== "number" ||
    typeof config.critical_threshold !== "number"
  ) {
    return fallback;
  }
  if (!config.enabled) return "NORMAL";
  if (score >= config.critical_threshold) return "CRITICAL";
  if (score >= config.warning_threshold) return "WARNING";
  return "NORMAL";
}
