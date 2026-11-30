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

// An operator's verdict on one result: what the item really was.
export type Verdict = "defective" | "good";
export const isVerdict = (value: unknown): value is Verdict =>
  value === "defective" || value === "good";
export interface Review {
  anomaly_id: string;
  device_id: string;
  verdict: Verdict | null;
  reviewed_at: string | null;
}

// One inspection result exactly as the client submitted it (plus its id and the
// saved image path). No trend values are derived for these rows.
export interface InspectionRecord {
  id: string;
  device_id: string;
  timestamp: string;
  product_id?: string | null;
  raw_score: number;
  normalized_score?: number | null;
  model_name?: string | null;
  model_version: string;
  latency_ms?: number | null;
  image_url?: string | null;
  review?: Verdict | null; // what an operator said the item really was
}
const optional = (value: unknown, type: "string" | "number") =>
  value == null ||
  (typeof value === type && (type === "string" || Number.isFinite(value)));
export function isInspectionRecord(value: unknown): value is InspectionRecord {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.id === "string" &&
    typeof v.device_id === "string" &&
    typeof v.timestamp === "string" &&
    Number.isFinite(Date.parse(v.timestamp)) &&
    typeof v.raw_score === "number" &&
    Number.isFinite(v.raw_score) &&
    typeof v.model_version === "string" &&
    optional(v.normalized_score, "number") &&
    optional(v.latency_ms, "number") &&
    optional(v.product_id, "string") &&
    optional(v.model_name, "string") &&
    optional(v.image_url, "string") &&
    (v.review == null || isVerdict(v.review))
  );
}
export interface EventPage {
  items: InspectionRecord[];
  page: number;
  total: number;
  total_pages: number;
}

// True when a single score reaches the Warning threshold (so also NG).
export function isFlaggedScore(
  score: number,
  config?: Pick<
    TrendConfig,
    "warning_threshold" | "critical_threshold" | "enabled"
  > | null,
): boolean {
  const status = evaluateImageStatus(score, config);
  return status === "WARNING" || status === "CRITICAL";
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

// Model-quality analysis for one device, computed by the backend from stored rows.
export type PointLabel = "good" | "defective" | "unlabelled";
export interface ScorePoint {
  timestamp: string;
  score: number;
  label: PointLabel;
  product_id: string | null;
  image: string | null; // product_id prefix of its image, when labelled
}
export interface ProblemImage {
  image: string; // product_id prefix; filters the data table to this image
  name: string;
  kind: string;
  good: boolean;
  inspections: number;
  misjudged: number;
  median_score: number;
  issue: "false_alarm" | "missed" | "near_threshold";
}
export interface DeviceAnalysis {
  device_id: string;
  total: number;
  labelled: number;
  reviewed: number; // labels that came from operator reviews
  threshold: number;
  truncated: boolean;
  confusion: {
    caught: number;
    missed: number;
    false_alarms: number;
    correct_passes: number;
  };
  points: ScorePoint[]; // newest first
  points_truncated: boolean;
  problem_images: ProblemImage[];
}
const count = (value: unknown) =>
  Number.isSafeInteger(value) && (value as number) >= 0;
export function isDeviceAnalysis(value: unknown): value is DeviceAnalysis {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  const c = v.confusion as Record<string, unknown> | undefined;
  return (
    typeof v.device_id === "string" &&
    count(v.total) &&
    count(v.labelled) &&
    count(v.reviewed) &&
    typeof v.threshold === "number" &&
    typeof v.truncated === "boolean" &&
    !!c &&
    ["caught", "missed", "false_alarms", "correct_passes"].every((k) =>
      count(c[k]),
    ) &&
    typeof v.points_truncated === "boolean" &&
    Array.isArray(v.points) &&
    v.points.every(
      (p) =>
        p &&
        typeof p.timestamp === "string" &&
        Number.isFinite(Date.parse(p.timestamp)) &&
        typeof p.score === "number" &&
        Number.isFinite(p.score) &&
        ["good", "defective", "unlabelled"].includes(p.label) &&
        (p.product_id === null || typeof p.product_id === "string") &&
        (p.image === null || typeof p.image === "string"),
    ) &&
    Array.isArray(v.problem_images) &&
    v.problem_images.every(
      (p) =>
        p &&
        typeof p.image === "string" &&
        typeof p.name === "string" &&
        typeof p.good === "boolean" &&
        count(p.inspections) &&
        count(p.misjudged) &&
        typeof p.median_score === "number" &&
        ["false_alarm", "missed", "near_threshold"].includes(p.issue),
    )
  );
}

// Share of a part in a whole, as a percentage; null when there is nothing to divide.
export const percent = (part: number, whole: number): number | null =>
  whole > 0 ? (part / whole) * 100 : null;

// Alerts raised by the backend when a device's status rises or it goes quiet.
export type AlertKind = "critical" | "warning" | "stale";
export interface Alert {
  id: string;
  device_id: string;
  kind: AlertKind;
  message: string;
  raised_at: string;
  value?: number | null;
  anomaly_id?: string | null;
  last_seen_at?: string | null; // stale alerts: when the device last reported
  acknowledged_at?: string | null;
}
export interface AlertList {
  items: Alert[];
  open_count: number;
}
export function isAlert(value: unknown): value is Alert {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.id === "string" &&
    typeof v.device_id === "string" &&
    ["critical", "warning", "stale"].includes(v.kind as string) &&
    typeof v.message === "string" &&
    typeof v.raised_at === "string" &&
    Number.isFinite(Date.parse(v.raised_at)) &&
    (v.acknowledged_at == null || typeof v.acknowledged_at === "string")
  );
}
