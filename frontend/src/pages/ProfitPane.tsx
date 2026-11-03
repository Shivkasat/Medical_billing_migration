import { useEffect, useState, type ReactNode } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fc, todayStr } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { PROFIT_PRESETS, previousSpan, profitRange, spanLabel, type ProfitPreset, type Span } from "../lib/profitRange";
import { Legend, ProfitTrendChart, RevenueCogsChart, type SeriesPoint } from "../ui/ProfitCharts";

// Reports -> Profit (Profit Analytics). One request (GET /api/reports/profit) returns the KPIs, chart points, insights and ONE page of
// the product table, all from the same date range; searching / sorting / paging only change the table part (backend core/profit_report.py).
// The applied period survives switching to another report pill and back (module variable, this browser tab only).

interface Kpis {
  revenue: number;
  cogs: number;
  gross_profit: number;
  gross_margin_pct: number | null;
  bills: number;
  refunds: number;
  returns_value: number;
  avg_bill: number | null;
}
interface ProductRow {
  product_name: string;
  category: string | null;
  total_qty: number;
  revenue: number;
  cost: number;
  profit: number;
  margin_pct: number | null;
  profit_per_unit: number | null;
}
interface Insights {
  most_profitable: ProductRow | null;
  highest_revenue: ProductRow | null;
  top_selling: ProductRow | null;
  loss_count: number;
  loss_making: ProductRow[];
  low_margin_count: number;
  low_margin: ProductRow[];
  low_margin_below_pct: number;
}
// Module 5: expenses of the same days (Expenses tab) and Net Profit = gross profit - expenses. Stock purchases are not expenses.
interface NetBlock {
  total: number;
  count: number;
  top_categories: { category: string; amount: number; count: number }[];
  net_profit: number;
  net_margin_pct: number | null;
}
interface ProfitData {
  period: { from: string | null; to: string | null; all_time: boolean };
  kpis: Kpis;
  expenses?: NetBlock;
  series: { granularity: string; points: SeriesPoint[] };
  products: { total: number; page: number; page_size: number; pages: number; rows: ProductRow[] };
  insights: Insights;
  categories: string[];
  comparison: null | {
    has_data: boolean;
    period: { from: string; to: string };
    revenue_change_pct: number | null;
    gross_profit_change_pct: number | null;
    margin_change_pp: number | null;
    net_profit_change_pct?: number | null;
    expenses?: NetBlock;
  };
}

const SORTS: [string, string][] = [
  ["profit_desc", "Highest Profit"],
  ["profit_asc", "Lowest Profit"],
  ["revenue_desc", "Highest Revenue"],
  ["qty_desc", "Highest Quantity Sold"],
  ["margin_asc", "Lowest Margin"],
  ["name_asc", "Product Name (A-Z)"],
];

let remembered: { preset: ProfitPreset; applied: Span; compare: boolean } = { preset: "month", applied: { from: "", to: "" }, compare: false };

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "\u2014" : `${v.toFixed(2)}%`);

function Change({ v, unit }: { v: number | null | undefined; unit: "%" | "pp" }) {
  if (v === null || v === undefined) return <div className="small text-muted">change n/a</div>;
  if (v === 0) return <div className="small text-muted">no change</div>;
  const up = v > 0;
  return (
    <div className={`small fw-semibold ${up ? "text-success" : "text-danger"}`}>
      {up ? "\u25B2" : "\u25BC"} {Math.abs(v).toFixed(2)}
      {unit === "%" ? "%" : " pts"}
    </div>
  );
}

export function ProfitPane() {
  const [preset, setPreset] = useState<ProfitPreset>(remembered.preset);
  const [draft, setDraft] = useState<Span>(remembered.applied.from || remembered.applied.to ? remembered.applied : { from: todayStr(), to: todayStr() });
  const [applied, setApplied] = useState<Span>(remembered.applied);
  const [compare, setCompare] = useState(remembered.compare);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("profit_desc");
  const [filter, setFilter] = useState("all");
  const [category, setCategory] = useState("");
  const [pageSize, setPageSize] = useState(25);
  const [page, setPage] = useState(1);
  const q = useDebounced(search);

  useEffect(() => {
    remembered = { preset, applied, compare };
  }, [preset, applied, compare]);

  const range = preset === "custom" ? applied : profitRange(preset, "", "");
  const prev = compare ? previousSpan(preset, range) : null;
  const draftBad = !!draft.from && !!draft.to && draft.from > draft.to;
  const draftMissing = !draft.from || !draft.to;

  // any change of period or of a table filter starts again at page 1
  useEffect(() => setPage(1), [range.from, range.to, q, sort, filter, category, pageSize]);

  // Period + table filters. The CSV export gets the same period and filters (all matching rows); the page request adds comparison + paging.
  const exportParams = new URLSearchParams();
  if (range.from) exportParams.set("date_from", range.from);
  if (range.to) exportParams.set("date_to", range.to);
  exportParams.set("tz_offset", String(new Date().getTimezoneOffset()));
  if (q.trim()) exportParams.set("q", q.trim());
  if (category) exportParams.set("category", category);
  exportParams.set("sort", sort);
  exportParams.set("product_filter", filter);
  const full = new URLSearchParams(exportParams);
  if (prev) {
    full.set("compare_from", prev.from);
    full.set("compare_to", prev.to);
  }
  full.set("page", String(page));
  full.set("page_size", String(pageSize));

  const query = useQuery({
    queryKey: ["reports", "profit", full.toString()],
    queryFn: () => api.get<ProfitData>(`/api/reports/profit?${full.toString()}`),
    placeholderData: keepPreviousData,
    enabled: preset !== "custom" || (!!applied.from && !!applied.to),
  });
  useToastOnError(query);
  const d = query.data;
  const stale = query.isPlaceholderData;      // previous result still on screen while the new one loads - dimmed, never mixed in

  const pickPreset = (p: ProfitPreset) => {
    setPreset(p);
    if (p === "custom" && !applied.from) setApplied(draft.from && draft.to && !draftBad ? draft : { from: "", to: "" });
  };
  const reset = () => {
    setPreset("month");
    setApplied({ from: "", to: "" });
    setDraft({ from: todayStr(), to: todayStr() });
    setCompare(false);
    setSearch("");
    setSort("profit_desc");
    setFilter("all");
    setCategory("");
  };
  const k = d?.kpis;
  const c = d?.comparison;
  const cards: { label: string; value: string; sub?: string; cls?: string; change?: ReactNode }[] = [
    { label: "Total Revenue", value: fc(k?.revenue), sub: "net of discounts & returns, excl. GST", change: c && <Change v={c.revenue_change_pct} unit="%" /> },
    { label: "Cost of Goods Sold", value: fc(k?.cogs), sub: "purchase cost of units sold" },
    { label: "Gross Profit", value: fc(k?.gross_profit), cls: (k?.gross_profit ?? 0) < 0 ? "text-danger" : "text-success", change: c && <Change v={c.gross_profit_change_pct} unit="%" /> },
    { label: "Gross Profit Margin", value: pct(k?.gross_margin_pct), change: c && <Change v={c.margin_change_pp} unit="pp" /> },
    { label: "Expenses", value: fc(d?.expenses?.total), sub: d?.expenses?.count ? `${d.expenses.count} entr${d.expenses.count > 1 ? "ies" : "y"} (rent, salary...)` : "none entered for this period" },
    { label: "Net Profit", value: fc(d?.expenses?.net_profit), cls: (d?.expenses?.net_profit ?? 0) < 0 ? "text-danger" : "text-success", sub: `gross profit - expenses${d?.expenses?.net_margin_pct == null ? "" : ` (${d.expenses.net_margin_pct.toFixed(2)}% of revenue)`}`, change: c && <Change v={c.net_profit_change_pct ?? null} unit="%" /> },
    { label: "Total Bills", value: String(k?.bills ?? 0), sub: k?.refunds ? `${k.refunds} return${k.refunds > 1 ? "s" : ""} not counted` : "completed bills" },
    { label: "Average Bill Value", value: k?.avg_bill == null ? "\u2014" : fc(k.avg_bill) },
  ];
  const ins = d?.insights;
  const first = d ? (d.products.page - 1) * d.products.page_size + 1 : 0;
  const last = d ? Math.min(d.products.page * d.products.page_size, d.products.total) : 0;

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-end">
          <div className="col-12 col-md-4">
            <label className="form-label small text-muted mb-1">Period</label>
            <select className="form-select" aria-label="Profit period" value={preset} onChange={(e) => pickPreset(e.target.value as ProfitPreset)}>
              {PROFIT_PRESETS.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>
          {preset === "custom" && (
            <>
              <div className="col-6 col-md-2">
                <label className="form-label small text-muted mb-1">Start date</label>
                <input type="date" className={`form-control${draftBad ? " is-invalid" : ""}`} value={draft.from} max={todayStr()} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
              </div>
              <div className="col-6 col-md-2">
                <label className="form-label small text-muted mb-1">End date</label>
                <input type="date" className={`form-control${draftBad ? " is-invalid" : ""}`} value={draft.to} max={todayStr()} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />
              </div>
              <div className="col-6 col-md-auto">
                <button type="button" className="btn btn-primary w-100" disabled={draftBad || draftMissing} onClick={() => setApplied(draft)}>
                  Apply Filter
                </button>
              </div>
            </>
          )}
          <div className="col-6 col-md-auto">
            <button type="button" className="btn btn-outline-secondary w-100" onClick={reset}>
              Reset
            </button>
          </div>
          <div className="col-12 col-md-auto">
            <div className="form-check mb-2">
              <input className="form-check-input" type="checkbox" id="profit-compare" checked={compare} disabled={preset === "all"} onChange={(e) => setCompare(e.target.checked)} />
              <label className="form-check-label" htmlFor="profit-compare">
                Compare with Previous Period
              </label>
            </div>
          </div>
        </div>
        {draftBad && preset === "custom" && <div className="text-danger small mt-2">Start date must not be after the end date.</div>}
        {preset === "custom" && !applied.from && !draftBad && <div className="text-muted small mt-2">Pick the two dates and press Apply Filter.</div>}
      </div>

      <h6 className="fw-bold mb-1">Profit Report: {range.from || range.to || preset !== "custom" ? spanLabel(range) : "choose a date range"}</h6>
      {preset === "all" && <div className="alert alert-info py-2 small mb-2">All Time: every sale ever recorded for this shop is included, not just the current month.</div>}
      {prev && <div className="small text-muted mb-2">Compared with {spanLabel(prev)}{c && !c.has_data ? " \u2014 no sales in that period, so no change can be shown." : "."}</div>}
      <div className="small text-muted mb-3">Gross Profit = Net Revenue − Cost of Goods Sold. Net Profit = Gross Profit − the expenses (rent, salary...) entered in the Expenses tab for the same days.</div>

      {query.isError && !d && <div className="alert alert-danger">Could not load the profit report. Change the period or try again.</div>}
      {query.isPending && query.fetchStatus !== "idle" && !d && <div className="text-muted text-center py-4">Loading...</div>}

      {d && (
        <div style={{ opacity: stale ? 0.5 : 1, transition: "opacity .15s" }} aria-busy={stale}>
          <div className="row g-2 mb-3">
            {cards.map((cd) => (
              <div key={cd.label} className="col-6 col-md-4 col-xl-2">
                <div className="card-s p-3 h-100">
                  <div className="text-muted small">{cd.label}</div>
                  <h5 className={`mb-0 ${cd.cls ?? ""}`}>{cd.value}</h5>
                  {cd.change}
                  {cd.sub && <div className="text-muted" style={{ fontSize: ".72rem" }}>{cd.sub}</div>}
                </div>
              </div>
            ))}
          </div>

          <div className="row g-3 mb-3">
            <div className="col-12 col-xl-6">
              <div className="card-s p-3 h-100">
                <div className="d-flex justify-content-between flex-wrap">
                  <h6 className="fw-bold">Revenue vs COGS vs Gross Profit</h6>
                  <Legend />
                </div>
                {d.kpis.bills + d.kpis.refunds === 0 ? <div className="text-muted text-center py-4">No sales in this period.</div> : <RevenueCogsChart points={d.series.points} gran={d.series.granularity} />}
                <div className="text-muted small">Grouped {d.series.granularity === "hour" ? "by hour" : d.series.granularity === "day" ? "by day" : d.series.granularity === "week" ? "by week (Mon-Sun)" : "by month"}.</div>
              </div>
            </div>
            <div className="col-12 col-xl-6">
              <div className="card-s p-3 h-100">
                <h6 className="fw-bold">Gross Profit trend</h6>
                {d.kpis.bills + d.kpis.refunds === 0 ? <div className="text-muted text-center py-4">No sales in this period.</div> : <ProfitTrendChart points={d.series.points} gran={d.series.granularity} />}
              </div>
            </div>
          </div>

          <div className="card-s p-3 mb-3">
            <h6 className="fw-bold">Product insights</h6>
            {!ins?.most_profitable ? (
              <div className="text-muted">No eligible sales in this period.</div>
            ) : (
              <div className="row g-2 small">
                <div className="col-12 col-md-4">
                  <div className="text-muted">Most profitable</div>
                  <div className="fw-semibold">{ins.most_profitable.product_name}</div>
                  <div>{fc(ins.most_profitable.profit)} profit</div>
                </div>
                <div className="col-12 col-md-4">
                  <div className="text-muted">Highest revenue</div>
                  <div className="fw-semibold">{ins.highest_revenue?.product_name}</div>
                  <div>{fc(ins.highest_revenue?.revenue)}</div>
                </div>
                <div className="col-12 col-md-4">
                  <div className="text-muted">Top selling (quantity)</div>
                  <div className="fw-semibold">{ins.top_selling?.product_name}</div>
                  <div>{ins.top_selling?.total_qty} units</div>
                </div>
                <div className="col-12 col-md-6">
                  <div className="text-muted">Loss-making products ({ins.loss_count})</div>
                  {ins.loss_count === 0 ? <div>None</div> : ins.loss_making.map((r) => <div key={r.product_name}>{r.product_name} <span className="text-danger">{fc(r.profit)}</span></div>)}
                  {ins.loss_count > ins.loss_making.length && <div className="text-muted">+ {ins.loss_count - ins.loss_making.length} more (use "Loss-making only" below)</div>}
                </div>
                <div className="col-12 col-md-6">
                  <div className="text-muted">Low margin, under {ins.low_margin_below_pct}% ({ins.low_margin_count})</div>
                  {ins.low_margin_count === 0 ? <div>None</div> : ins.low_margin.map((r) => <div key={r.product_name}>{r.product_name} <span className="text-warning">{pct(r.margin_pct)}</span></div>)}
                </div>
              </div>
            )}
          </div>

          <div className="card-s p-3">
            <div className="row g-2 mb-2">
              <div className="col-12 col-md-4">
                <input className="form-control" placeholder="Search product" aria-label="Search product" value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
              <div className="col-6 col-md-2">
                <select className="form-select" aria-label="Sort products" value={sort} onChange={(e) => setSort(e.target.value)}>
                  {SORTS.map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </div>
              <div className="col-6 col-md-2">
                <select className="form-select" aria-label="Product filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
                  <option value="all">All products</option>
                  <option value="loss">Loss-making only</option>
                  <option value="profit">Profitable only</option>
                </select>
              </div>
              {d.categories.length > 0 && (
                <div className="col-6 col-md-2">
                  <select className="form-select" aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
                    <option value="">All categories</option>
                    {d.categories.map((cat) => (
                      <option key={cat} value={cat}>
                        {cat}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div className="col-6 col-md-2">
                <a className="btn btn-outline-secondary w-100" href={`/api/reports/profit/export?${exportParams.toString()}`}>
                  Export CSV
                </a>
              </div>
            </div>
            <div className="table-responsive">
              <table className="table table-hover mb-0">
                <thead>
                  <tr>
                    <th>Product Name</th>
                    <th className="text-end">Quantity Sold</th>
                    <th className="text-end">Net Revenue</th>
                    <th className="text-end">COGS</th>
                    <th className="text-end">Gross Profit</th>
                    <th className="text-end">Margin %</th>
                    <th className="text-end">Profit / Unit</th>
                  </tr>
                </thead>
                <tbody>
                  {d.products.rows.map((r) => (
                    <tr key={r.product_name}>
                      <td>{r.product_name}</td>
                      <td className="text-end">{r.total_qty}</td>
                      <td className="text-end">{fc(r.revenue)}</td>
                      <td className="text-end">{fc(r.cost)}</td>
                      <td className={`text-end fw-semibold ${r.profit < 0 ? "text-danger" : "text-success"}`}>{fc(r.profit)}</td>
                      <td className="text-end">{pct(r.margin_pct)}</td>
                      <td className="text-end">{r.profit_per_unit === null ? "\u2014" : fc(r.profit_per_unit)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {d.products.total === 0 && <div className="text-muted text-center py-3">{q.trim() || filter !== "all" || category ? "No products match these filters." : "No sales in this period."}</div>}
            <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mt-3">
              <div className="small text-muted">
                {d.products.total === 0 ? "0 products" : `Showing ${first}\u2013${last} of ${d.products.total} products`} · Page {d.products.page} of {d.products.pages}
              </div>
              <div className="d-flex gap-2 align-items-center">
                <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Products per page" value={pageSize} onChange={(e) => setPageSize(Number(e.target.value))}>
                  {[10, 25, 50, 100].map((n) => (
                    <option key={n} value={n}>
                      {n} per page
                    </option>
                  ))}
                </select>
                <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Prev
                </button>
                <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page >= d.products.pages} onClick={() => setPage(page + 1)}>
                  Next
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
