// Keep the visible branch and the API header in the same tab. Another tab can use a different branch.
const KEY = "medverse.tabBranchId";
let activeBranch: ActiveBranch | null | undefined;

/** "all" = the OWNER looks at every branch together (reads only; the server refuses it for staff and for writes). */
export type ActiveBranch = number | "all";

export function getActiveBranchId(): ActiveBranch | null {
  if (activeBranch !== undefined) return activeBranch;
  try {
    const raw = window.sessionStorage.getItem(KEY);
    const n = Number(raw);
    activeBranch = raw === "all" ? "all" : Number.isSafeInteger(n) && n > 0 ? n : null;
  } catch {
    activeBranch = null;
  }
  return activeBranch;
}

export function setActiveBranchId(id: ActiveBranch | null): void {
  activeBranch = id;
  try {
    if (id) window.sessionStorage.setItem(KEY, String(id));
    else window.sessionStorage.removeItem(KEY);
  } catch {
    // Continue with the in-memory selection if storage is unavailable.
  }
}

/** Paths that must NOT carry the header (own tenants' portals, public site, auth, the branch list itself). */
export const NO_BRANCH_HEADER: readonly string[] = __MEDVERSE_DESKTOP__
  ? ["/api/auth", "/api/branches", "/healthz"]   // desktop bundle: no Super Admin / storefront routes exist (owner rule D6)
  : ["/api/superadmin", "/api/storefront/public", "/api/auth", "/api/branches", "/healthz"];
