import { useState } from "react";
import { todayStr } from "./format";

// The date filter of History (Sales history + Purchase history): presets + custom range, default TODAY. Dates are LOCAL days
// ("YYYY-MM-DD"); "" = open end. Moved out of SalesPage.tsx unchanged so Purchase history uses the very same filter.
export type Preset = "today" | "yesterday" | "7d" | "month" | "all" | "custom";
export const PRESETS: { key: Preset; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "7d", label: "Last 7 days" },
  { key: "month", label: "This month" },
  { key: "all", label: "All time" },
  { key: "custom", label: "Custom range" },
];

export interface DateRange {
  from: string;
  to: string;
}

const ymd = (d: Date): string => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const daysAgo = (n: number): string => {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return ymd(d);
};

/** Local-day range for a preset; recomputed on every render so a page left open past midnight rolls over. */
export function rangeFor(p: Preset, from: string, to: string): DateRange {
  switch (p) {
    case "today":
      return { from: todayStr(), to: todayStr() };
    case "yesterday":
      return { from: daysAgo(1), to: daysAgo(1) };
    case "7d":
      return { from: daysAgo(6), to: todayStr() };
    case "month":
      return { from: todayStr().slice(0, 8) + "01", to: todayStr() };
    case "custom":
      return { from, to };
    default:
      return { from: "", to: "" };
  }
}

/** Query string for the SALES endpoints (they also need the browser time-zone offset: sale_date is a UTC timestamp). */
export function dateParams(r: DateRange): URLSearchParams {
  const p = new URLSearchParams();
  if (r.from) p.set("date_from", r.from);
  if (r.to) p.set("date_to", r.to);
  if (r.from || r.to) p.set("tz_offset", String(new Date().getTimezoneOffset()));
  return p;
}

/** Query string for the PURCHASE endpoints (bill date is a plain date: no time-zone offset). */
export function plainDateParams(r: DateRange): URLSearchParams {
  const p = new URLSearchParams();
  if (r.from) p.set("date_from", r.from);
  if (r.to) p.set("date_to", r.to);
  return p;
}

export function useDateFilter(initial: Preset = "today") {
  const [preset, setPreset] = useState<Preset>(initial);
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const range = rangeFor(preset, customFrom, customTo);

  const pickPreset = (p: Preset) => {
    setPreset(p);
    if (p === "custom" && !customFrom && !customTo) {
      setCustomFrom(todayStr());
      setCustomTo(todayStr());
    }
  };
  // Keep from <= to: moving one end past the other drags the other end along (the server rejects a reversed range).
  const changeFrom = (v: string) => {
    setCustomFrom(v);
    if (v && customTo && v > customTo) setCustomTo(v);
  };
  const changeTo = (v: string) => {
    setCustomTo(v);
    if (v && customFrom && v < customFrom) setCustomFrom(v);
  };
  return { preset, setPreset, customFrom, customTo, range, pickPreset, changeFrom, changeTo };
}

export type DateFilter = ReturnType<typeof useDateFilter>;
