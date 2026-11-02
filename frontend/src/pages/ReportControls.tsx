import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { todayStr } from "../lib/format";

// Small controls shared by the Reports panes: date range with presets, pager, category dropdown.

export interface Span {
  from: string;
  to: string;
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

const PRESETS: { key: string; label: string; span: () => Span }[] = [
  { key: "today", label: "Today", span: () => ({ from: todayStr(), to: todayStr() }) },
  { key: "7d", label: "Last 7 days", span: () => ({ from: iso(new Date(Date.now() - 6 * 86400000)), to: todayStr() }) },
  { key: "month", label: "This month", span: () => ({ from: todayStr().slice(0, 8) + "01", to: todayStr() }) },
  { key: "all", label: "All time", span: () => ({ from: "", to: "" }) },
];

/** From / To (local days, inclusive) + quick presets. Blank on both sides = all time. */
export function DateRange({ value, onChange }: { value: Span; onChange: (s: Span) => void }) {
  const bad = !!value.from && !!value.to && value.from > value.to;
  return (
    <div className="d-flex flex-wrap align-items-end gap-2">
      <div>
        <label className="form-label small mb-0" htmlFor="rptFrom">From</label>
        <input id="rptFrom" type="date" className={`form-control form-control-sm${bad ? " is-invalid" : ""}`} value={value.from} max={value.to || undefined} onChange={(e) => onChange({ ...value, from: e.target.value })} />
      </div>
      <div>
        <label className="form-label small mb-0" htmlFor="rptTo">To</label>
        <input id="rptTo" type="date" className={`form-control form-control-sm${bad ? " is-invalid" : ""}`} value={value.to} min={value.from || undefined} onChange={(e) => onChange({ ...value, to: e.target.value })} />
      </div>
      <div className="btn-group btn-group-sm" role="group" aria-label="Quick range">
        {PRESETS.map((p) => {
          const s = p.span();
          const on = s.from === value.from && s.to === value.to;
          return (
            <button key={p.key} type="button" className={`btn ${on ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => onChange(s)}>
              {p.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/** Applies a date range only while it is valid (a half-typed range never fires a request that the server would reject). */
export const validSpan = (s: Span) => !(s.from && s.to && s.from > s.to);

export interface PageInfo {
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

/** "Showing 1–25 of 480 · Page 1 of 20" + per-page + Prev / Next. */
export function Pager({ info, noun, onPage, onPageSize }: { info?: PageInfo; noun: string; onPage: (p: number) => void; onPageSize: (n: number) => void }) {
  if (!info) return null;
  const first = info.total === 0 ? 0 : (info.page - 1) * info.page_size + 1;
  const last = Math.min(info.page * info.page_size, info.total);
  return (
    <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mt-3">
      <small className="text-muted">
        {info.total === 0 ? `0 ${noun}` : `Showing ${first}\u2013${last} of ${info.total} ${noun}`} · Page {info.page} of {info.pages}
      </small>
      <div className="d-flex align-items-center gap-2">
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Rows per page" value={info.page_size} onChange={(e) => onPageSize(Number(e.target.value))}>
          {[25, 50, 100].map((n) => (
            <option key={n} value={n}>
              {n} per page
            </option>
          ))}
        </select>
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={info.page <= 1} onClick={() => onPage(info.page - 1)}>
          Prev
        </button>
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={info.page >= info.pages} onClick={() => onPage(info.page + 1)}>
          Next
        </button>
      </div>
    </div>
  );
}

/** Category dropdown fed by GET /api/reports/stock-categories ("" = all, "__none__" = uncategorised). */
export function CategorySelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const q = useQuery({
    queryKey: ["reports", "stock-categories"],
    queryFn: () => api.get<{ categories: string[]; has_uncategorized: boolean }>("/api/reports/stock-categories"),
    staleTime: 60_000,
  });
  return (
    <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Category" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">All categories</option>
      {q.data?.categories.map((c) => (
        <option key={c} value={c}>
          {c}
        </option>
      ))}
      {q.data?.has_uncategorized && <option value="__none__">Uncategorized</option>}
    </select>
  );
}

/** Resets the page to 1 whenever any filter in `deps` changes. */
export function useResetPage(setPage: (p: number) => void, deps: unknown[]) {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => setPage(1), deps);
}

/** Page + page-size state in one place. */
export function usePaging(initialSize = 25) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(initialSize);
  return { page, setPage, pageSize, setPageSize };
}
