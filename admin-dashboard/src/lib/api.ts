import { errorMessage, type ApiErrorBody } from "./format";

// The session token lives in sessionStorage only (gone when the tab closes), is sent as a Bearer header and is never put into a URL or written to the console.
const KEY = "medverse_admin_session";

export interface Session { token: string; username: string; role: string; expires_at: string; mfa_enabled?: boolean; mfa_setup_required?: boolean }

export function loadSession(): Session | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    const s = raw ? (JSON.parse(raw) as Session) : null;
    return s && typeof s.token === "string" && s.token ? s : null;
  } catch { return null; }
}
export function saveSession(s: Session | null): void {
  try { if (s) sessionStorage.setItem(KEY, JSON.stringify(s)); else sessionStorage.removeItem(KEY); } catch { /* private mode: the session simply does not survive a reload */ }
}

export class ApiError extends Error {
  constructor(public status: number, public code: string | undefined, message: string) { super(message); }
}

let onUnauthorised: () => void = () => {};
export function setUnauthorisedHandler(fn: () => void) { onUnauthorised = fn; }

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  const s = loadSession();
  let res: Response;
  try {
    res = await fetch(`/admin/v1${path}`, {
      method, cache: "no-store",
      headers: { Accept: "application/json", ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...(s ? { Authorization: `Bearer ${s.token}` } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch { throw new ApiError(0, "network", "Could not reach the server. Check your connection."); }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* an empty or non-JSON answer */ }
  if (!res.ok) {
    const code = (data as ApiErrorBody | null)?.error?.code;
    if (res.status === 401 && code !== "mfa_required" && code !== "login_failed" && s) onUnauthorised();
    throw new ApiError(res.status, code, errorMessage(res.status, data as ApiErrorBody | null));
  }
  return data as T;
}
export const get = <T,>(path: string) => api<T>("GET", path);
export const post = <T,>(path: string, body?: unknown) => api<T>("POST", path, body ?? {});
export const patch = <T,>(path: string, body: unknown) => api<T>("PATCH", path, body);
