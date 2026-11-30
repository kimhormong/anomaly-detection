import { endpoints } from "../config/api";
import {
  isAnomalyEvent,
  type AnomalyEvent,
  type AnomalyStatus,
  type DeviceAnalysis,
  type EventPage,
  type Review,
  type Verdict,
  isVerdict,
  isDeviceAnalysis,
  isInspectionRecord,
  type ImagePage,
} from "../types/anomaly";
import { apiRequest } from "./apiClient";
export const IMAGE_PAGE_SIZE = 8;

export interface HistoryQuery {
  device_id?: string;
  start_time?: string;
  end_time?: string;
  limit?: number;
  status?: AnomalyStatus;
  has_image?: boolean;
}
export async function getAnomalies(
  query: HistoryQuery = {},
  signal?: AbortSignal,
): Promise<AnomalyEvent[]> {
  const url = new URL(endpoints.anomalies);
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined) url.searchParams.set(key, String(value));
  });
  const values = await apiRequest<unknown>(url.toString(), { signal });
  if (!Array.isArray(values) || !values.every(isAnomalyEvent))
    throw new Error("The backend returned an invalid anomaly response.");
  return values;
}
export const getAnomaliesByDevice = (
  deviceId: string,
  query: Omit<HistoryQuery, "device_id"> = {},
  signal?: AbortSignal,
) => getAnomalies({ ...query, device_id: deviceId }, signal);

export const EVENT_PAGE_SIZES = [10, 20, 50, 100, 200] as const;
export const DEFAULT_EVENT_PAGE_SIZE = 10;

export interface EventPageQuery {
  page?: number;
  limit?: number;
  sort?: "asc" | "desc";
  start_time?: string;
  end_time?: string;
  has_image?: boolean;
  product?: string;
}

// Every inspection result one device sent, a page at a time, exactly as stored.
export async function getDeviceEvents(
  deviceId: string,
  query: EventPageQuery = {},
  signal?: AbortSignal,
): Promise<EventPage> {
  const url = new URL(
    `${endpoints.anomalies}/${encodeURIComponent(deviceId)}/events`,
  );
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== "")
      url.searchParams.set(key, String(value));
  });
  const page = await apiRequest<EventPage>(url.toString(), { signal });
  if (
    !page ||
    !Array.isArray(page.items) ||
    page.page !== (query.page ?? 1) ||
    !Number.isSafeInteger(page.total) ||
    page.total < 0 ||
    !Number.isSafeInteger(page.total_pages) ||
    page.total_pages < 0 ||
    !page.items.every(
      (item) => isInspectionRecord(item) && item.device_id === deviceId,
    )
  ) {
    throw new Error("The backend returned an invalid device data response.");
  }
  return page;
}

const reviewUrl = (deviceId: string, anomalyId: string) =>
  `${endpoints.anomalies}/${encodeURIComponent(deviceId)}/${encodeURIComponent(anomalyId)}/review`;

function checkReview(value: unknown, anomalyId: string): Review {
  const review = value as Review | null;
  if (
    !review ||
    review.anomaly_id !== anomalyId ||
    !(review.verdict === null || isVerdict(review.verdict))
  )
    throw new Error("The backend returned an invalid review response.");
  return review;
}

export async function getReview(
  deviceId: string,
  anomalyId: string,
  signal?: AbortSignal,
): Promise<Review> {
  return checkReview(
    await apiRequest<unknown>(reviewUrl(deviceId, anomalyId), { signal }),
    anomalyId,
  );
}

// Records what the item really was; null withdraws an earlier review.
export async function saveReview(
  deviceId: string,
  anomalyId: string,
  verdict: Verdict | null,
): Promise<Review> {
  return checkReview(
    await apiRequest<unknown>(reviewUrl(deviceId, anomalyId), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ verdict }),
    }),
    anomalyId,
  );
}

// Download link for every result matching the data page's filters.
export function eventsCsvUrl(
  deviceId: string,
  query: Omit<EventPageQuery, "page" | "limit"> = {},
  format: "csv" | "xlsx" = "csv",
): string {
  const url = new URL(
    `${endpoints.anomalies}/${encodeURIComponent(deviceId)}/events.${format}`,
  );
  Object.entries(query).forEach(([key, value]) => {
    if (value !== undefined && value !== "")
      url.searchParams.set(key, String(value));
  });
  return url.toString();
}

export async function getDeviceAnalysis(
  deviceId: string,
  query: Pick<EventPageQuery, "start_time" | "end_time"> = {},
  signal?: AbortSignal,
): Promise<DeviceAnalysis> {
  const url = new URL(
    `${endpoints.anomalies}/${encodeURIComponent(deviceId)}/analysis`,
  );
  Object.entries(query).forEach(([key, value]) => {
    if (value) url.searchParams.set(key, value);
  });
  const analysis = await apiRequest<unknown>(url.toString(), { signal });
  if (!isDeviceAnalysis(analysis) || analysis.device_id !== deviceId)
    throw new Error("The backend returned an invalid analysis response.");
  return analysis;
}

export async function getDeviceImages(
  deviceId: string,
  pageNumber = 1,
  signal?: AbortSignal,
  sort: "asc" | "desc" = "desc",
): Promise<ImagePage> {
  const url = new URL(
    `${endpoints.anomalies}/${encodeURIComponent(deviceId)}/images`,
  );
  url.searchParams.set("limit", String(IMAGE_PAGE_SIZE));
  url.searchParams.set("page", String(pageNumber));
  url.searchParams.set("sort", sort);
  const page = await apiRequest<ImagePage>(url.toString(), { signal });
  if (
    !page ||
    !Array.isArray(page.items) ||
    page.page !== pageNumber ||
    !Number.isSafeInteger(page.total) ||
    page.total < 0 ||
    !Number.isSafeInteger(page.total_pages) ||
    page.total_pages < 0 ||
    !page.items.every(
      (item) =>
        item &&
        typeof item.id === "string" &&
        item.device_id === deviceId &&
        typeof item.image_url === "string" &&
        typeof item.timestamp === "string" &&
        Number.isFinite(Date.parse(item.timestamp)) &&
        typeof item.score === "number" &&
        Number.isFinite(item.score),
    )
  ) {
    throw new Error("The backend returned an invalid image archive response.");
  }
  return page;
}
