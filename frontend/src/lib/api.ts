/**
 * Tiny fetch wrapper that speaks the backend's contract:
 *   - success:  any JSON body
 *   - failure:  { "success": false, "error": "<message>" } with a non-2xx status
 * Cookies (httpOnly session) are sent automatically; for mutating requests the
 * CSRF double-submit token is copied from the `csrf_token` cookie into the
 * `X-CSRF-Token` header (backend: core/csrf.py). The backend sets that cookie on *every*
 * response, so if it is missing (first visit) one cheap GET /healthz fetches it before the first
 * mutating call — otherwise the very first login POST would be rejected with 400.
 */
import { readWithDeadline } from "./readDeadline.ts";
import { NO_BRANCH_HEADER, getActiveBranchId } from "./branch";
export { ApiError } from "./apiError";
import { ApiError } from "./apiError";
import { desktopRequest } from "./desktopRequest";
import { keyedRequest, setWriteScope } from "./writeKeys.ts";

type JsonBody = Record<string, unknown> | unknown[];

function getCookie(name: string): string | null {
  for (const part of document.cookie.split("; ")) {
    const idx = part.indexOf("=");
    if (idx > -1 && part.slice(0, idx) === name) return decodeURIComponent(part.slice(idx + 1));
  }
  return null;
}

async function ensureCsrfCookie(): Promise<void> {
  if (getCookie("csrf_token")) return;
  try {
    if (__MEDVERSE_DESKTOP__) await readWithDeadline("/healthz", { credentials: "include" }, 6000);
    else await fetch("/healthz", { credentials: "include" });
  } catch {
    /* backend unreachable: the real request below reports that error itself */
  }
}

async function request<T>(method: string, path: string, body?: JsonBody): Promise<T> {
  const branchId = path.startsWith("/api/") && !NO_BRANCH_HEADER.some((p) => path.startsWith(p)) ? getActiveBranchId() : null;
  const send = async (extraHeaders: Record<string, string>): Promise<T> => {
    const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET" && method !== "HEAD") {
      await ensureCsrfCookie();
      const csrf = getCookie("csrf_token");
      if (csrf) headers["X-CSRF-Token"] = csrf;
    }

    if (branchId) {
      headers["X-Branch-Id"] = String(branchId); // D38: the backend validates it against the user's branches
    }

    const init: RequestInit = {
      method, headers, credentials: "include",
      body: body === undefined ? undefined : JSON.stringify(body),
    };
    // Read deadlines cannot create an uncertain financial write. Mutation
    // retries keep using the existing explicit idempotency/outcome rules.
    let res: Response;
    let text: string;
    if (__MEDVERSE_DESKTOP__ && (method === "GET" || method === "HEAD")) {
      ({ response: res, text } = await readWithDeadline(path, init));
    } else {
      res = await fetch(path, init);
      text = await res.text();
    }
    let data: { success?: boolean; error?: string; code?: string } | null = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        /* non-JSON response (e.g. proxy error page) */
      }
    }

    if (!res.ok || data?.success === false) {
      throw new ApiError(data?.error ?? `Request failed (${res.status})`, res.status, data?.code);
    }
    if (path === "/api/auth/me") setWriteScope(res.headers.get("X-Medverse-Write-Scope"));
    if (path === "/api/auth/logout" || path === "/api/auth/login") setWriteScope(null);
    return data as T;
  };
  // Cloud bundle: exactly the request above. Desktop bundle (compile-time flag, dead code in the cloud build): friendly errors + safe LAN writes (S4b).
  if (__MEDVERSE_DESKTOP__) return desktopRequest<T>(method, path, body === undefined ? "" : JSON.stringify(body), send, branchId);
  return keyedRequest(method, path, body === undefined ? "" : JSON.stringify(body), send, branchId);
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: JsonBody) => request<T>("POST", path, body),
  put: <T>(path: string, body?: JsonBody) => request<T>("PUT", path, body),
  delete: <T>(path: string) => request<T>("DELETE", path),
};

/**
 * Upload one file as the raw request body (used by the Super Admin Custom Website Manager: a .zip is sent as-is, not as base64 JSON).
 * Same CSRF + cookie handling as `request`. A non-2xx answer throws ApiError; the parsed JSON body is on `ApiError.body` so the screen
 * can show a refused upload's report (the server answers 422 with {success:false, error, version}).
 */
export async function uploadFile<T>(path: string, file: Blob): Promise<T> {
  await ensureCsrfCookie();
  const headers: Record<string, string> = { Accept: "application/json", "Content-Type": file.type || "application/octet-stream" };
  const csrf = getCookie("csrf_token");
  if (csrf) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(path, { method: "POST", headers, credentials: "include", body: file });
  const text = await res.text();
  let data: ({ success?: boolean; error?: string } & Record<string, unknown>) | null = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      /* non-JSON response (e.g. proxy error page) */
    }
  }
  if (!res.ok || data?.success === false) {
    const err = new ApiError(data?.error ?? (res.status === 413 ? "The file is too large." : `Request failed (${res.status})`), res.status);
    err.body = data;
    throw err;
  }
  return data as T;
}

/** Message to show in a toast for any caught error (legacy api(): `data.error || "Request failed."`). */
export function errorMessage(err: unknown): string {
  return err instanceof Error && err.message ? err.message : "Request failed.";
}
