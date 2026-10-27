// Branch the CUSTOMER is shopping at on a shop's website (one shared website, several branches). Separate key from the
// owner's `activeBranchId`. The server validates the id on every call (an unknown / inactive id is a 404 "Branch not found.").
const KEY = "sf_branch_id";

export function getSfBranch(): number | undefined {
  try {
    const n = Number(window.localStorage.getItem(KEY));
    return Number.isInteger(n) && n > 0 ? n : undefined;
  } catch {
    return undefined;
  }
}

export function setSfBranch(id: number | undefined): void {
  try {
    if (id) window.localStorage.setItem(KEY, String(id));
    else window.localStorage.removeItem(KEY);
  } catch {
    /* storage blocked: the shop's default branch is used */
  }
}
