import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { fc, fmtDT, todayStr } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { useAuth } from "../auth/AuthContext";
import { CategorySelect, DateRange, Pager, usePaging, useResetPage, validSpan, type PageInfo, type Span } from "./ReportControls";

// Reports tab panes backed by /api/reports/*: Sales (Daily | Weekly | Monthly in ONE pane, date range, paged), Bill-wise, Low Stock, Valuation.
// Every list is paged on the server (25 / 50 / 100 rows) and every total covers ALL matching rows, not just the visible page.

const tz = () => String(new Date().getTimezoneOffset());      // JS minutes, India = -330 (same contract as Sales History / Profit)

function Empty({ show, children }: { show: boolean; children: string }) {
  return show ? <div className="text-muted text-center py-3">{children}</div> : null;
}

function spanParams(s: Span, p: URLSearchParams) {
  if (s.from) p.set("date_from", s.from);
  if (s.to) p.set("date_to", s.to);
  p.set("tz_offset", tz());
}

const dShort = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

// ── Sales: day | week | month ────────────────────────────────────────────────

type Group = "day" | "week" | "month";

interface SalesRow {
  period: string;
  period_end?: string;
  bill_count: number;
  refund_count: number;
  subtotal: number;
  discount: number;
  gst_amount: number;
  total: number;
  profit: number;
}
interface SalesData extends PageInfo {
  report: SalesRow[];
  totals: Omit<SalesRow, "period" | "period_end">;
}

const GROUPS: { g: Group; label: string; perm: string; col: string }[] = [
  { g: "day", label: "Daily", perm: "reports.daily", col: "Date" },
  { g: "week", label: "Weekly", perm: "reports.daily", col: "Week (Mon\u2013Sun)" },
  { g: "month", label: "Monthly", perm: "reports.monthly", col: "Month" },
];

function periodLabel(g: Group, r: SalesRow): string {
  if (g === "month") return new Date(r.period + "-01T00:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  if (g === "week" && r.period_end) return `${dShort(r.period)} \u2013 ${dShort(r.period_end)}`;
  return dShort(r.period);
}

export function SalesPane({ initialGroup = "day" }: { initialGroup?: Group }) {
  const { can } = useAuth();
  const allowed = GROUPS.filter((x) => can(x.perm));
  const [group, setGroup] = useState<Group>(allowed.some((x) => x.g === initialGroup) ? initialGroup : allowed[0]?.g ?? "day");
  // default window: this month, so the first screen is small even for a shop with years of bills; "All time" is one click
  const [span, setSpan] = useState<Span>({ from: todayStr().slice(0, 8) + "01", to: todayStr() });
  const { page, setPage, pageSize, setPageSize } = usePaging();
  useResetPage(setPage, [group, span.from, span.to, pageSize]);

  const params = new URLSearchParams({ group, page: String(page), page_size: String(pageSize) });
  spanParams(span, params);
  const q = useQuery({
    queryKey: ["reports", "sales", params.toString()],
    queryFn: () => api.get<SalesData>(`/api/reports/sales-summary?${params.toString()}`),
    enabled: validSpan(span) && allowed.length > 0,
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const d = q.data;
  const col = GROUPS.find((x) => x.g === group)!.col;

  return (
    <div className="card-s p-3">
      <div className="d-flex flex-wrap align-items-end justify-content-between gap-2 mb-3">
        <div className="btn-group btn-group-sm" role="group" aria-label="Group sales by">
          {allowed.map((x) => (
            <button key={x.g} type="button" className={`btn ${group === x.g ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setGroup(x.g)}>
              {x.label}
            </button>
          ))}
        </div>
        <DateRange value={span} onChange={setSpan} />
      </div>
      {d && (
        <div className="row g-2 mb-3">
          {[
            ["Bills", d.totals.bill_count, ""],
            ["Revenue", fc(d.totals.total), ""],
            ["GST", fc(d.totals.gst_amount), ""],
            ["Profit", fc(d.totals.profit), "text-success"],
          ].map(([label, v, cls]) => (
            <div key={String(label)} className="col-6 col-md-3">
              <div className="border rounded p-2 text-center">
                <div className="text-muted small">{label}</div>
                <div className={`fw-bold ${cls}`}>{v}</div>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="table-responsive">
        <table className="table table-hover mb-0">
          <thead>
            <tr>
              <th>{col}</th>
              <th>Bills</th>
              <th>Subtotal</th>
              <th>Discount</th>
              <th>GST</th>
              <th>Revenue</th>
              <th>Profit</th>
            </tr>
          </thead>
          <tbody>
            {d?.report.map((r) => (
              <tr key={r.period}>
                <td>{periodLabel(group, r)}</td>
                <td>
                  {r.bill_count}
                  {r.refund_count > 0 && <small className="text-muted"> (+{r.refund_count} refund{r.refund_count > 1 ? "s" : ""})</small>}
                </td>
                <td>{fc(r.subtotal)}</td>
                <td>{fc(r.discount)}</td>
                <td>{fc(r.gst_amount)}</td>
                <td className="fw-semibold">{fc(r.total)}</td>
                <td className="text-success">{fc(r.profit)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Empty show={q.isSuccess && d?.report.length === 0}>No sales in this period.</Empty>
      <Pager info={d} noun={group === "day" ? "days" : group === "week" ? "weeks" : "months"} onPage={setPage} onPageSize={setPageSize} />
    </div>
  );
}

// ── Bill-wise ────────────────────────────────────────────────────────────────

interface BillRow {
  id: number;
  invoice_no: string;
  sale_date: string | null;
  customer_name: string | null;
  customer_phone: string | null;
  payment_mode: string | null;
  status: string | null;
  is_refund: boolean;
  item_count: number;
  subtotal: number;
  discount: number;
  gst_amount: number;
  grand_total: number;
  profit: number;
  amount_paid: number;
  due: number;
}
interface BillData extends PageInfo {
  report: BillRow[];
  totals: { bill_count: number; refund_count: number; subtotal: number; discount: number; gst_amount: number; grand_total: number; profit: number; due: number };
}

export function BillwisePane() {
  const [span, setSpan] = useState<Span>({ from: todayStr(), to: todayStr() });
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [kind, setKind] = useState("all");
  const [mode, setMode] = useState("");
  const [sort, setSort] = useState("date_desc");
  const { page, setPage, pageSize, setPageSize } = usePaging();
  const text = useDebounced(search.trim());
  useResetPage(setPage, [span.from, span.to, text, status, kind, mode, sort, pageSize]);

  const filters = new URLSearchParams({ status, kind, sort });
  spanParams(span, filters);
  if (text) filters.set("q", text);
  if (mode) filters.set("payment_mode", mode);
  const params = new URLSearchParams(filters);
  params.set("page", String(page));
  params.set("page_size", String(pageSize));

  const q = useQuery({
    queryKey: ["reports", "billwise", params.toString()],
    queryFn: () => api.get<BillData>(`/api/reports/billwise?${params.toString()}`),
    enabled: validSpan(span),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const d = q.data;

  return (
    <div className="card-s p-3">
      <div className="mb-2">
        <DateRange value={span} onChange={setSpan} />
      </div>
      <div className="d-flex flex-wrap gap-2 mb-3">
        <input type="search" className="form-control form-control-sm" style={{ maxWidth: 240 }} placeholder="Invoice, customer or phone" aria-label="Search bills" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Payment status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="all">All statuses</option>
          <option value="paid">Paid</option>
          <option value="partial">Partial</option>
          <option value="due">Due</option>
        </select>
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Payment mode" value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="">All modes</option>
          <option value="Cash">Cash</option>
          <option value="UPI">UPI</option>
          <option value="Card">Card</option>
        </select>
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Bill type" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="all">Sales + refunds</option>
          <option value="sales">Sales only</option>
          <option value="refunds">Refunds only</option>
        </select>
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="date_desc">Newest first</option>
          <option value="date_asc">Oldest first</option>
          <option value="amount_desc">Highest amount</option>
          <option value="amount_asc">Lowest amount</option>
        </select>
        <a className={`btn btn-sm btn-outline-secondary ms-auto${validSpan(span) ? "" : " disabled"}`} href={`/api/reports/billwise/export?${filters.toString()}`}>
          Export CSV
        </a>
      </div>
      {d && (
        <div className="row g-2 mb-3">
          {[
            ["Bills", d.totals.bill_count + (d.totals.refund_count ? ` (+${d.totals.refund_count} refunds)` : ""), ""],
            ["Total", fc(d.totals.grand_total), ""],
            ["Due", fc(d.totals.due), d.totals.due > 0 ? "text-danger" : ""],
            ["Profit", fc(d.totals.profit), "text-success"],
          ].map(([label, v, cls]) => (
            <div key={String(label)} className="col-6 col-md-3">
              <div className="border rounded p-2 text-center">
                <div className="text-muted small">{label}</div>
                <div className={`fw-bold ${cls}`}>{v}</div>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="table-responsive">
        <table className="table table-hover mb-0">
          <thead>
            <tr>
              <th>Invoice</th>
              <th>Date</th>
              <th>Customer</th>
              <th>Mode</th>
              <th>Status</th>
              <th>Items</th>
              <th>Discount</th>
              <th>GST</th>
              <th>Total</th>
              <th>Due</th>
              <th>Profit</th>
            </tr>
          </thead>
          <tbody>
            {d?.report.map((b) => (
              <tr key={b.id}>
                <td className="fw-semibold">
                  {b.invoice_no} {b.is_refund && <span className="badge text-bg-warning">Refund</span>}
                </td>
                <td>
                  <small>{fmtDT(b.sale_date)}</small>
                </td>
                <td>
                  {b.customer_name || "-"}
                  {b.customer_phone && (
                    <>
                      <br />
                      <small className="text-muted">{b.customer_phone}</small>
                    </>
                  )}
                </td>
                <td>{b.payment_mode || "-"}</td>
                <td>{b.status || "-"}</td>
                <td>{b.item_count}</td>
                <td>{fc(b.discount)}</td>
                <td>{fc(b.gst_amount)}</td>
                <td className="fw-semibold">{fc(b.grand_total)}</td>
                <td className={b.due > 0 ? "text-danger" : ""}>{b.due > 0 ? fc(b.due) : "-"}</td>
                <td className={b.profit < 0 ? "text-danger" : "text-success"}>{fc(b.profit)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Empty show={q.isSuccess && d?.report.length === 0}>No bills match these filters.</Empty>
      <Pager info={d} noun="bills" onPage={setPage} onPageSize={setPageSize} />
    </div>
  );
}

// ── Low Stock ────────────────────────────────────────────────────────────────

interface ProductRow {
  id: number;
  name: string;
  brand: string | null;
  category: string | null;
  barcode: string | null;
  stock_qty: number;
  low_stock_threshold: number | null;
  purchase_price: number | null;
  selling_price: number | null;
  purchase_value?: number;
  selling_value?: number;
}

export function LowStockPane() {
  const { can } = useAuth();
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const { page, setPage, pageSize, setPageSize } = usePaging();
  const text = useDebounced(search.trim());
  useResetPage(setPage, [text, category, pageSize]);
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (text) params.set("q", text);
  if (category) params.set("category", category);
  const q = useQuery({
    queryKey: ["reports", "low-stock", params.toString()],
    queryFn: () => api.get<PageInfo & { report: ProductRow[] }>(`/api/reports/low-stock?${params.toString()}`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const rows = q.data?.report ?? [];
  return (
    <div className="card-s p-3">
      <div className="d-flex flex-wrap align-items-center gap-2 mb-3">
        <h6 className="fw-bold mb-0 me-auto">Low Stock</h6>
        {can("purchase.view") && can("purchase.create") && <Link className="btn btn-sm btn-outline-primary" to="/purchases" state={{ section: "orders" }}>Create supplier order</Link>}
        <input type="search" className="form-control form-control-sm" style={{ maxWidth: 220 }} placeholder="Name, brand or barcode" aria-label="Search products" value={search} onChange={(e) => setSearch(e.target.value)} />
        <CategorySelect value={category} onChange={setCategory} />
      </div>
      <div className="table-responsive">
        <table className="table table-hover mb-0">
          <thead>
            <tr>
              <th>Product</th>
              <th>Category</th>
              <th>Brand</th>
              <th>Barcode</th>
              <th>Stock</th>
              <th>Min</th>
              <th>Suggestion</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => {
              const thr = p.low_stock_threshold || 5;
              const sugg = Math.max(thr * 2 - p.stock_qty, thr);      // legacy "Order N units" rule, kept
              return (
                <tr key={p.id}>
                  <td className="fw-semibold">{p.name}</td>
                  <td>{p.category || "-"}</td>
                  <td>{p.brand || "-"}</td>
                  <td>
                    <small>{p.barcode || "-"}</small>
                  </td>
                  <td>
                    <span className="badge badge-low">{p.stock_qty}</span>
                  </td>
                  <td>{thr}</td>
                  <td className="text-warning">Order {sugg} units</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Empty show={q.isSuccess && rows.length === 0}>{text || category ? "No low-stock products match these filters." : "All sufficiently stocked! 🎉"}</Empty>
      <Pager info={q.data} noun="products" onPage={setPage} onPageSize={setPageSize} />
    </div>
  );
}

// ── Valuation ────────────────────────────────────────────────────────────────

interface CategoryRow {
  category: string;
  product_count: number;
  stock_qty: number;
  purchase_value: number;
  selling_value: number;
  potential_profit: number;
}
interface ValuationData extends PageInfo {
  group: "product" | "category";
  report: (ProductRow & CategoryRow)[];
  total_purchase_value: number;
  total_selling_value: number;
  total_potential_profit: number;
  product_count: number;
  total_units: number;
}

export function ValuationPane() {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [group, setGroup] = useState<"product" | "category">("product");
  const [inStock, setInStock] = useState(false);
  const { page, setPage, pageSize, setPageSize } = usePaging();
  const text = useDebounced(search.trim());
  useResetPage(setPage, [text, category, group, inStock, pageSize]);
  const params = new URLSearchParams({ group, page: String(page), page_size: String(pageSize) });
  if (text) params.set("q", text);
  if (category) params.set("category", category);
  if (inStock) params.set("in_stock_only", "1");
  const q = useQuery({
    queryKey: ["reports", "valuation", params.toString()],
    queryFn: () => api.get<ValuationData>(`/api/reports/stock-valuation?${params.toString()}`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const d = q.data;
  const byCategory = group === "category";
  return (
    <>
      <div className="row g-2 mb-3">
        {[
          ["Buy Value", d?.total_purchase_value, ""],
          ["Sell Value", d?.total_selling_value, ""],
          ["Potential Profit", d?.total_potential_profit, "text-success"],
        ].map(([label, v, cls]) => (
          <div key={String(label)} className="col-4">
            <div className="card-s p-3 text-center">
              <div className="text-muted small">{label}</div>
              <h5 className={String(cls)}>{fc(v)}</h5>
            </div>
          </div>
        ))}
      </div>
      {d && <div className="text-muted small mb-2">Totals cover all {d.product_count} matching products · {d.total_units} units</div>}
      <div className="card-s p-3">
        <div className="d-flex flex-wrap align-items-center gap-2 mb-3">
          <div className="btn-group btn-group-sm" role="group" aria-label="Group by">
            <button type="button" className={`btn ${!byCategory ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setGroup("product")}>
              Product-wise
            </button>
            <button type="button" className={`btn ${byCategory ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setGroup("category")}>
              Category-wise
            </button>
          </div>
          <input type="search" className="form-control form-control-sm" style={{ maxWidth: 220 }} placeholder="Name, brand or barcode" aria-label="Search products" value={search} onChange={(e) => setSearch(e.target.value)} />
          <CategorySelect value={category} onChange={setCategory} />
          <div className="form-check form-switch mb-0">
            <input className="form-check-input" type="checkbox" role="switch" id="valInStock" checked={inStock} onChange={(e) => setInStock(e.target.checked)} />
            <label className="form-check-label small" htmlFor="valInStock">
              In stock only
            </label>
          </div>
        </div>
        <div className="table-responsive">
          <table className="table table-hover mb-0">
            <thead>
              {byCategory ? (
                <tr>
                  <th>Category</th>
                  <th>Products</th>
                  <th>Units</th>
                  <th>Buy Val</th>
                  <th>Sell Val</th>
                  <th>Potential Profit</th>
                </tr>
              ) : (
                <tr>
                  <th>Product</th>
                  <th>Category</th>
                  <th>Barcode</th>
                  <th>Stock</th>
                  <th>Buy ₹</th>
                  <th>Sell ₹</th>
                  <th>Buy Val</th>
                  <th>Sell Val</th>
                </tr>
              )}
            </thead>
            <tbody>
              {d?.report.map((p) =>
                byCategory ? (
                  <tr key={p.category}>
                    <td className="fw-semibold">{p.category}</td>
                    <td>{p.product_count}</td>
                    <td>{p.stock_qty}</td>
                    <td>{fc(p.purchase_value)}</td>
                    <td>{fc(p.selling_value)}</td>
                    <td className="text-success">{fc(p.potential_profit)}</td>
                  </tr>
                ) : (
                  <tr key={p.id}>
                    <td>{p.name}</td>
                    <td>{p.category || "-"}</td>
                    <td>
                      <small>{p.barcode || "-"}</small>
                    </td>
                    <td>{p.stock_qty}</td>
                    <td>{fc(p.purchase_price)}</td>
                    <td>{fc(p.selling_price)}</td>
                    <td>{fc(p.purchase_value)}</td>
                    <td>{fc(p.selling_value)}</td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
        <Empty show={!!d && d.report.length === 0}>{text || category || inStock ? "No products match these filters." : "No products."}</Empty>
        <Pager info={d} noun={byCategory ? "categories" : "products"} onPage={setPage} onPageSize={setPageSize} />
      </div>
    </>
  );
}
