// Pure helpers of the admin dashboard (no React, no browser): tested with node:test.

export type Tone = "ok" | "warn" | "bad" | "muted";

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "-";
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]} UTC` : String(iso);
}

export function ago(days: number | null | undefined): string {
  if (days == null) return "-";
  if (days <= 0) return "today";
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

export function standingTone(s: string | null | undefined): Tone {
  return s === "current" ? "ok" : s === "behind" ? "warn" : s === "unsupported" ? "bad" : "muted";
}

export function standingLabel(s: string | null | undefined): string {
  switch (s) {
    case "current": return "up to date";
    case "behind": return "behind";
    case "unsupported": return "too old";
    default: return "version unknown";
  }
}

export function licenceTone(state: string | null | undefined): Tone {
  return state === "active" ? "ok" : state === "not_started" ? "warn" : state === "expired" || state === "revoked" ? "bad" : "muted";
}

// Sync health words come from the sync server (S5e): ok / behind / silent / revoked.
export function syncTone(health: string | null | undefined): Tone {
  return health === "ok" ? "ok" : health === "behind" || health === "silent" ? "warn" : health === "revoked" ? "bad" : "muted";
}

export interface ApiErrorBody { error?: { code?: string; message?: string; details?: { fields?: { field: string; problem: string }[] } } }

// The one place that turns an error answer into a sentence for the screen. Never shows a stack trace or an HTTP body it did not expect.
export function errorMessage(status: number, body: ApiErrorBody | null | undefined): string {
  const e = body?.error;
  if (e?.code === "mfa_required") return "Enter the 6-digit code from your authenticator app.";
  if (e?.code === "login_failed") return "Wrong username, password or code.";
  if (e?.code === "account_locked") return "Too many failed sign-ins. Wait a few minutes and try again.";
  if (e?.code === "mfa_setup_required") return "This server requires two-step sign-in. Set it up under Account first.";
  if (e?.code === "rate_limited") return "Too many requests. Wait a moment and try again.";
  const fields = e?.details?.fields;
  if (status === 422 && fields?.length) return `${e?.message ?? "The request is not valid."} (${fields.map((f) => f.field || "request").join(", ")})`;
  if (e?.message) return e.message;
  if (status === 401) return "Your session ended. Sign in again.";
  if (status === 403) return "Your role may not do this.";
  if (status === 404) return "Not found.";
  if (status >= 500) return "The server had a problem. Try again in a minute.";
  return `The request failed (${status}).`;
}

export type Page = "overview" | "customers" | "licences" | "devices" | "releases" | "audit" | "account" | "users";
export const PAGES: Page[] = ["overview", "customers", "licences", "devices", "releases", "audit", "account", "users"];

// '#/licences/abc' -> {page: 'licences', id: 'abc'}. Anything unknown is the overview (never an error page).
export function parseHash(hash: string): { page: Page; id: string | null } {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const page = (PAGES as string[]).includes(parts[0]) ? (parts[0] as Page) : "overview";
  const id = page === parts[0] && parts[1] && /^[A-Za-z0-9_-]{1,64}$/.test(parts[1]) ? parts[1] : null;
  return { page, id };
}

// Which pages a role sees. The server enforces the same rules; this only hides what would answer 403.
export function visiblePages(role: string | null | undefined): Page[] {
  if (role === "owner") return PAGES;
  if (role === "support") return PAGES.filter((p) => p !== "users");
  if (role === "viewer") return PAGES.filter((p) => p !== "users" && p !== "audit");       // the audit log needs the support role on the server
  return [];
}

export function canWrite(role: string | null | undefined, what: "support" | "owner"): boolean {
  return what === "support" ? role === "owner" || role === "support" : role === "owner";
}

// A pasted manifest is checked for SHAPE only (the server verifies the signature). Catches the usual paste mistakes before a round trip.
export function manifestProblem(text: string): string | null {
  const t = (text ?? "").trim();
  if (!t) return "Paste the contents of manifest.json.";
  if (t.length > 65_536) return "That is too large for a manifest.";
  let doc: unknown;
  try { doc = JSON.parse(t); } catch { return "That is not JSON. Paste the whole manifest.json file."; }
  const d = doc as { payload?: unknown; signature?: unknown };
  if (!d || typeof d !== "object" || typeof d.payload !== "object" || d.payload === null || typeof d.signature !== "object" || d.signature === null) {
    return "A signed manifest has a \"payload\" and a \"signature\". This is something else (channel pointers and licence files do not work here).";
  }
  return null;
}

export function bytes(n: number | null | undefined): string {
  if (n == null) return "-";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function shortHash(h: string | null | undefined): string {
  return h ? `${h.slice(0, 12)}...` : "-";
}
