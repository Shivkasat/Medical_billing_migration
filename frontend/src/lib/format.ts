// Small helpers copied from the legacy page's "Utilities" block (templates/client/index.html L813-L822).

/** Legacy fc(): Indian-grouped rupee amount with 2 decimals. */
export const fc = (n: unknown): string =>
  "₹" + (Number(n) || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Legacy todayStr(): local date as YYYY-MM-DD. */
export const todayStr = (): string => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Legacy daysLeft(): whole days from today until an ISO date (null when there is no date). */
export const daysLeft = (iso: string | null | undefined): number | null => {
  if (!iso) return null;
  const ms = new Date(iso + "T00:00:00").getTime() - new Date(todayStr() + "T00:00:00").getTime();
  return Math.round(ms / 86400000);
};

/** Legacy isNearExpiry(): 60 days or less (already expired counts). */
export const isNearExpiry = (iso: string | null | undefined): boolean => {
  const d = daysLeft(iso);
  return d !== null && d <= 60;
};

/** Legacy r2(): round to 2 decimals (index.html L828). */
export const r2 = (n: unknown): number => Math.round(((Number(n) || 0) + Number.EPSILON) * 100) / 100;

/** Legacy fmtDT(): local "12 Oct 2026, 4:30 pm" style date-time (index.html L833). */
export const fmtDT = (s: string | null | undefined): string => {
  if (!s) return "";
  try {
    return new Date(s).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
  } catch {
    return s;
  }
};

/** Digits-only WhatsApp number for wa.me links: a bare 10-digit Indian number gets the 91 prefix (wa.me needs the country code). */
export const waPhone = (raw: string | null | undefined): string => {
  let d = (raw || "").replace(/\D/g, "");
  if (d.startsWith("00")) d = d.slice(2);
  if (d.length === 11 && d.startsWith("0")) d = d.slice(1);
  return d.length === 10 ? "91" + d : d;
};
