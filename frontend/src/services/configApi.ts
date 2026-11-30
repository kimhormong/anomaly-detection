import { endpoints } from "../config/api";
import type {
  TrendConfig,
  TrendConfigInput,
  ApplyAllTrendResult,
} from "../types/config";
import { apiRequest } from "./apiClient";
export const getTrendConfig = (deviceId: string, signal?: AbortSignal) =>
  apiRequest<TrendConfig>(
    `${endpoints.trendConfig}/${encodeURIComponent(deviceId)}`,
    { signal },
  );
/** All stored configurations: device overrides plus the "default" entry. */
export const getTrendConfigs = (signal?: AbortSignal) =>
  apiRequest<TrendConfig[]>(endpoints.trendConfig, { signal });
export const updateTrendConfig = (
  deviceId: string,
  value: TrendConfigInput,
  signal?: AbortSignal,
) =>
  apiRequest<TrendConfig>(
    `${endpoints.trendConfig}/${encodeURIComponent(deviceId)}`,
    {
      method: "PUT",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(value),
    },
  );

export const applyTrendConfigToAll = (
  value: TrendConfigInput,
  signal?: AbortSignal,
) =>
  apiRequest<ApplyAllTrendResult>(endpoints.trendConfig, {
    method: "PUT",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  });
