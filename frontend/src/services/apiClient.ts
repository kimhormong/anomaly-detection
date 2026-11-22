export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
export async function apiRequest<T>(
  url: string,
  options: RequestInit = {},
): Promise<T> {
  const timeout = AbortSignal.timeout(20000);
  const signal = options.signal
    ? AbortSignal.any([options.signal, timeout])
    : timeout;
  let response: Response;
  try {
    response = await fetch(url, {
      ...options,
      signal,
      headers: { Accept: "application/json", ...options.headers },
    });
  } catch (error) {
    if (options.signal?.aborted) throw error;
    throw new ApiError(
      "Unable to reach FastAPI. Check the backend connection and try again.",
      0,
    );
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const envelope = body as {
      error?: { message?: string; details?: { message: string }[] };
    } | null;
    const details = envelope?.error?.details?.map((d) => d.message).join("; ");
    throw new ApiError(
      details ||
        envelope?.error?.message ||
        `Request failed (${response.status})`,
      response.status,
    );
  }
  return body as T;
}
export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : "An unexpected error occurred.";
