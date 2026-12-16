/** 保留旧 message 契约，同时让调用方按 HTTP 状态处理，避免字符串猜测。 */
export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly detail?: unknown, readonly retryAfter: string | null = null) {
    super(message);
    this.name = "ApiError";
  }
}

export async function parseApiError(response: Response): Promise<ApiError> {
  let detail: unknown;
  try { detail = ((await response.json()) as { detail?: unknown })?.detail; } catch { /* 非 JSON 响应保留状态 */ }
  const message = detail ? (typeof detail === "string" ? detail : JSON.stringify(detail)) : `HTTP ${response.status}`;
  return new ApiError(message, response.status, detail, response.headers.get("Retry-After"));
}

export function apiErrorCategory(error: unknown): "forbidden" | "not-found" | "rate-limit" | "server" | "network" | "other" {
  if (error instanceof ApiError) {
    if (error.status === 403) return "forbidden";
    if (error.status === 404) return "not-found";
    if (error.status === 429) return "rate-limit";
    if (error.status >= 500) return "server";
    if (error.status === 0) return "network";
  }
  if (error instanceof TypeError && /fetch|network|load failed/i.test(error.message)) return "network";
  return "other";
}
