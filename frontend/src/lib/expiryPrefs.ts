// The shop's own expiry window (Reports > Expiry). Nothing is fixed at 30/60/90: the pharmacist picks the number of days
// and the colour bands, and the Dashboard card follows the same choice. Kept in this browser only (a per-viewer
// convenience): localStorage can be blocked or empty, so every access is wrapped and the defaults always work.
export interface ExpiryPrefs {
  days: number; // show batches expiring within this many days
  critical: number; // red up to this many days left
  warning: number; // orange up to this many days left (grey after)
  includeExpired: boolean;
}

export const DEFAULT_EXPIRY_PREFS: ExpiryPrefs = { days: 90, critical: 30, warning: 60, includeExpired: true };
const KEY = "expiryWindowPrefs.v1";

function whole(v: unknown, min: number, max: number, fallback: number): number {
  const n = typeof v === "number" ? v : Number.NaN;
  return Number.isInteger(n) && n >= min && n <= max ? n : fallback;
}

export function loadExpiryPrefs(): ExpiryPrefs {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return DEFAULT_EXPIRY_PREFS;
    const p = JSON.parse(raw) as Partial<ExpiryPrefs>;
    const critical = whole(p.critical, 0, 730, DEFAULT_EXPIRY_PREFS.critical);
    return {
      days: whole(p.days, 1, 730, DEFAULT_EXPIRY_PREFS.days),
      critical,
      warning: Math.max(critical, whole(p.warning, 0, 730, DEFAULT_EXPIRY_PREFS.warning)),
      includeExpired: typeof p.includeExpired === "boolean" ? p.includeExpired : true,
    };
  } catch {
    return DEFAULT_EXPIRY_PREFS;
  }
}

export function saveExpiryPrefs(p: ExpiryPrefs): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(p));
  } catch {
    /* private window / blocked storage: the choice just is not remembered */
  }
}
