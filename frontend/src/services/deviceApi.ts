import { endpoints } from "../config/api";
import type { Device } from "../types/device";
import { apiRequest } from "./apiClient";
export const getDevices = (signal?: AbortSignal) =>
  apiRequest<Device[]>(endpoints.devices, { signal });
