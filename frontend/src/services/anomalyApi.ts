import { endpoints } from "../config/api";
import {
  isAnomalyEvent,
  type AnomalyEvent,
  type AnomalyStatus,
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
