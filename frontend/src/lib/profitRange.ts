// Date ranges of the Profit report. Every range is a pair of LOCAL calendar days ("YYYY-MM-DD", both inclusive) - the server turns
// them into UTC bounds with the browser's tz_offset, exactly like Sales History (backend core/date_filter.py).
// Financial year = Indian FY, 1 Apr - 31 Mar. Quarter = calendar quarter (Jan-Mar, Apr-Jun, ...).
export type ProfitPreset = "today" | "yesterday" | "7d" | "month" | "lastmonth" | "quarter" | "fy" | "all" | "custom";

export const PROFIT_PRESETS: { key: ProfitPreset; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "7d", label: "Last 7 Days" },
  { key: "month", label: "This Month" },
  { key: "lastmonth", label: "Last Month" },
  { key: "quarter", label: "This Quarter" },
  { key: "fy", label: "This Financial Year (Apr-Mar)" },
  { key: "all", label: "All Time" },
  { key: "custom", label: "Custom Date Range" },
];

export interface Span {
  from: string;
  to: string;
}

const pad = (n: number) => String(n).padStart(2, "0");
export const ymd = (d: Date): string => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parse = (s: string): Date => new Date(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
const addDays = (d: Date, n: number): Date => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const daysBetween = (a: Date, b: Date): number => Math.round((b.getTime() - a.getTime()) / 86400000);

/** Start / end of the period that contains `d` for month / quarter / financial year. */
function bounds(kind: "month" | "quarter" | "fy", d: Date): [Date, Date] {
  const y = d.getFullYear();
  const m = d.getMonth();
  if (kind === "month") return [new Date(y, m, 1), new Date(y, m + 1, 0)];
  if (kind === "quarter") {
    const q = Math.floor(m / 3) * 3;
    return [new Date(y, q, 1), new Date(y, q + 3, 0)];
  }
  const fy = m >= 3 ? y : y - 1;
  return [new Date(fy, 3, 1), new Date(fy + 1, 2, 31)];
}

/** Range of a preset. Recomputed on every render, so a page left open past midnight rolls over. "all" = no bounds. */
export function profitRange(p: ProfitPreset, from: string, to: string): Span {
  const t = new Date();
  const today = new Date(t.getFullYear(), t.getMonth(), t.getDate());
  switch (p) {
    case "today":
      return { from: ymd(today), to: ymd(today) };
    case "yesterday":
      return { from: ymd(addDays(today, -1)), to: ymd(addDays(today, -1)) };
    case "7d":
      return { from: ymd(addDays(today, -6)), to: ymd(today) };
    case "month":
      return { from: ymd(bounds("month", today)[0]), to: ymd(today) };
    case "lastmonth": {
      const [s, e] = bounds("month", new Date(today.getFullYear(), today.getMonth() - 1, 1));
      return { from: ymd(s), to: ymd(e) };
    }
    case "quarter":
      return { from: ymd(bounds("quarter", today)[0]), to: ymd(today) };
    case "fy":
      return { from: ymd(bounds("fy", today)[0]), to: ymd(today) };
    case "custom":
      return { from, to };
    default:
      return { from: "", to: "" };
  }
}

/** The period to compare with: equivalent calendar span for month / quarter / FY, else the immediately preceding span of equal length. */
export function previousSpan(p: ProfitPreset, r: Span): Span | null {
  if (!r.from || !r.to) return null;
  const a = parse(r.from);
  const b = parse(r.to);
  const elapsed = daysBetween(a, b); // days after the first day
  if (p === "month" || p === "quarter" || p === "fy") {
    const [ps, pe] = bounds(p, addDays(a, -1));
    const end = addDays(ps, elapsed);
    return { from: ymd(ps), to: ymd(end > pe ? pe : end) };
  }
  if (p === "lastmonth") {
    const [ps, pe] = bounds("month", addDays(a, -1));
    return { from: ymd(ps), to: ymd(pe) };
  }
  const len = elapsed + 1;
  return { from: ymd(addDays(a, -len)), to: ymd(addDays(a, -1)) };
}

const show = (s: string): string => parse(s).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

/** "1 Oct 2026 - 26 Oct 2026" (one day: "26 Oct 2026"); open ends are spelled out. */
export function spanLabel(r: Span): string {
  if (!r.from && !r.to) return "All time";
  if (r.from && r.to) return r.from === r.to ? show(r.from) : `${show(r.from)} \u2013 ${show(r.to)}`;
  return r.from ? `from ${show(r.from)}` : `up to ${show(r.to)}`;
}
