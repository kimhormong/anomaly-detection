function baseUrl(
  value: string | undefined,
  variable: string,
  protocols: string[],
): string {
  if (!value)
    throw new Error(
      `Missing ${variable}. Copy .env.example to .env before starting.`,
    );
  const url = new URL(value);
  if (
    !protocols.includes(url.protocol) ||
    url.search ||
    url.hash ||
    url.username ||
    url.password
  ) {
    throw new Error(`Invalid ${variable}`);
  }
  return url.toString().replace(/\/+$/, "");
}

export const apiConfig = Object.freeze({
  restBaseUrl: baseUrl(import.meta.env.VITE_API_BASE_URL, "VITE_API_BASE_URL", [
    "http:",
    "https:",
  ]),
  wsBaseUrl: baseUrl(import.meta.env.VITE_WS_BASE_URL, "VITE_WS_BASE_URL", [
    "ws:",
    "wss:",
  ]),
});

// Relative application paths keep all REST, image and WebSocket URLs centralized.
export function apiUrl(path: string): string {
  return `${apiConfig.restBaseUrl}/${path.replace(/^\/+/, "")}`;
}

export function websocketUrl(path: string): string {
  return `${apiConfig.wsBaseUrl}/${path.replace(/^\/+/, "")}`;
}

export const endpoints = Object.freeze({
  health: apiUrl("/health"),
  anomalies: apiUrl("/api/v1/anomalies"),
  devices: apiUrl("/api/v1/devices"),
  trendConfig: apiUrl("/api/v1/config/trend"),
  dashboardConfig: apiUrl("/api/v1/config/dashboard"),
  anomalyStream: websocketUrl("/ws/anomalies"),
});

export function imageUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  try {
    const url = new URL(path, `${apiConfig.restBaseUrl}/`);
    // Images are served by FastAPI; never navigate to an arbitrary supplied origin.
    return url.origin === new URL(apiConfig.restBaseUrl).origin &&
      ["http:", "https:"].includes(url.protocol)
      ? url.toString()
      : undefined;
  } catch {
    return undefined;
  }
}
