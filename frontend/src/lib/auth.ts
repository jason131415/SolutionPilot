/**
 * Sprint 21 — client-side token storage & refresh.
 *
 * Tokens live in localStorage (MVP; CSP mitigates XSS — HttpOnly cookie is the
 * documented follow-up). `refreshTokens` performs ONE raw fetch without the
 * api.ts retry loop to avoid infinite recursion on 401.
 */

const ACCESS_KEY = "sp_access_token";
const REFRESH_KEY = "sp_refresh_token";

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(ACCESS_KEY);
}

export function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(REFRESH_KEY);
}

export function setTokens(accessToken: string, refreshToken: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(ACCESS_KEY, accessToken);
  window.localStorage.setItem(REFRESH_KEY, refreshToken);
}

export function clearTokens(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(ACCESS_KEY);
  window.localStorage.removeItem(REFRESH_KEY);
  window.dispatchEvent(new Event("sp:session-cleared"));
  // 本标签页退出时清除任务引用，不保留跨账号恢复线索。
  try {
    const storage = window.sessionStorage;
    for (const key of Object.keys(storage)) if (key.startsWith("sp_jobs:")) storage.removeItem(key);
  } catch { /* 浏览器存储不可用时不阻止退出 */ }
}

export function isAuthed(): boolean {
  return Boolean(getAccessToken());
}

let refreshInFlight: Promise<boolean> | null = null;

/** Rotate the refresh token. Returns true when a fresh access token is stored. */
export function refreshTokens(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = doRefresh().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

async function doRefresh(): Promise<boolean> {
  const refresh = getRefreshToken();
  if (!refresh) return false;
  try {
    const res = await fetch("/api/v1/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
    });
    if (!res.ok) return false;
    const body = (await res.json()) as {
      access_token: string;
      refresh_token: string;
    };
    setTokens(body.access_token, body.refresh_token);
    return true;
  } catch {
    return false;
  }
}

/** Redirect to the login page (only once, and not when already there). */
export function redirectToLogin(): void {
  if (
    typeof window !== "undefined" &&
    !window.location.pathname.startsWith("/login")
  ) {
    window.location.replace("/login");
  }
}
