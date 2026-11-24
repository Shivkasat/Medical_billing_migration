// Active branch of the logged-in client user (D37 / D38). Kept in localStorage so every api call can send it as the
// `X-Branch-Id` header; the BACKEND re-checks it against the user's allowed branches on every request, so a stale or
// edited value can only ever produce a 403, never another branch's (or shop's) data.
const KEY = "activeBranchId";

/** "all" = the OWNER looks at every branch together (reads only; the server refuses it for staff and for writes). */
export type ActiveBranch = number | "all";

export function getActiveBranchId(): ActiveBranch | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (raw === "all") return "all";
    const n = Number(raw);
    return Number.isInteger(n) && n > 0 ? n : null;
  } catch {
    return null;
  }
}

export function setActiveBranchId(id: ActiveBranch | null): void {
  try {
    if (id) window.localStorage.setItem(KEY, String(id));
    else window.localStorage.removeItem(KEY);
  } catch {
    /* private mode: the header is then simply not sent and the backend uses the user's default branch */
  }
}

/** Paths that must NOT carry the header (own tenants' portals, public site, auth, the branch list itself). */
export const NO_BRANCH_HEADER: readonly string[] = __MEDVERSE_DESKTOP__
  ? ["/api/auth", "/api/branches", "/healthz"]   // desktop bundle: no Super Admin / storefront routes exist (owner rule D6)
  : ["/api/superadmin", "/api/storefront/public", "/api/auth", "/api/branches", "/healthz"];
