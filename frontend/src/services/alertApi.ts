import { apiUrl } from "../config/api";
import { isAlert, type AlertList } from "../types/anomaly";
import { apiRequest } from "./apiClient";

const base = apiUrl("/api/v1/alerts");

function checkList(value: unknown): AlertList {
  const list = value as AlertList | null;
  if (
    !list ||
    !Array.isArray(list.items) ||
    !list.items.every(isAlert) ||
    !Number.isSafeInteger(list.open_count)
  )
    throw new Error("The backend returned an invalid alert response.");
  return list;
}

export async function getAlerts(
  status: "open" | "all" = "open",
  signal?: AbortSignal,
): Promise<AlertList> {
  const url = new URL(base);
  url.searchParams.set("status", status);
  return checkList(await apiRequest<unknown>(url.toString(), { signal }));
}

export async function acknowledgeAlert(alertId: string): Promise<AlertList> {
  return checkList(
    await apiRequest<unknown>(
      `${base}/${encodeURIComponent(alertId)}/acknowledge`,
      { method: "POST" },
    ),
  );
}

export async function acknowledgeAllAlerts(): Promise<AlertList> {
  return checkList(
    await apiRequest<unknown>(`${base}/acknowledge-all`, { method: "POST" }),
  );
}
