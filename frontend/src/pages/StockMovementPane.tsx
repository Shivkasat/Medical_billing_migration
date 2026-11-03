import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fc, todayStr } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { useAuth } from "../auth/AuthContext";
import { CategorySelect, Pager, usePaging, useResetPage, type PageInfo } from "./ReportControls";

// Reports > Stock Movement (module 3): Dead stock | Slow stock | Top sellers, all from GET /api/reports/stock-movement
// (definitions: backend/app/core/stock_movement.py). The three cards always cover every matching product; the CSV button is a plain
// link with the same filters, so the file matches the screen.
type View = "dead" | "slow" | "top";
const WINDOWS = [7, 14, 30, 60, 90, 180, 365];
const COVERS = [30, 60, 90, 180, 365];

interface StockRow {
  product_id: number;
  product_name: string;
  brand?: string | null;
  category?: string | null;
  stock_qty: number;
  stock_value: number;
  selling_value: number;
  qty_sold: number;
  last_sold: string | null;
  days_since_sale: number | null;
  days_of_cover: number | null;
  stocked_on: string | null;
}
interface TopRow {
  rank: number;
  product_id: number;
  product_name: string;
  category?: string | null;
  qty_sold: number;
  revenue: number | null;
  stock_qty: number;
  out_of_stock: boolean;
  days_of_cover: number;
}
interface Data extends PageInfo {
  view: View;
  window: { days: number; from: string; to: string };
  can_see_revenue: boolean;
  summary: { in_stock_products: number; too_new: number; dead_count: number; dead_value: number; slow_count: number; slow_value: number };
  rows: (StockRow & TopRow)[];
}

const dShort = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

export function StockMovementPane() {
  const { canAny } = useAuth();
  const mayRevenue = canAny(["reports.daily"]);
  const [view, setView] = useState<View>("dead");
  const [days, setDays] = useState(90);
  const [cover, setCover] = useState(90);
  const [sort, setSort] = useState<"qty" | "revenue">("qty");
  const [topN, setTopN] = useState(10);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const { page, setPage, pageSize, setPageSize } = usePaging();
  const text = useDebounced(search.trim());
  useResetPage(setPage, [view, days, cover, text, category, pageSize]);

  const params = new URLSearchParams({ view, days: String(days), cover_days: String(cover), local_date: todayStr(), tz_offset: String(new Date().getTimezoneOffset()) });
  if (view === "top") {
    params.set("sort", sort);
    params.set("top_n", String(topN));
  }
  if (text) params.set("q", text);
  if (category) params.set("category", category);
  const exportQs = params.toString();
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  const q = useQuery({
    queryKey: ["reports", "stock-movement", params.toString()],
    queryFn: () => api.get<Data>(`/api/reports/stock-movement?${params.toString()}`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const d = q.data;
  const s = d?.summary;
  const rows = d?.rows ?? [];
  const tab = (v: View, label: string) => (
    <button type="button" className={`btn btn-sm ${view === v ? "btn-primary" : "btn-outline-primary"}`} onClick={() => setView(v)}>
      {label}
    </button>
  );

  return (
    <div className="card-s p-3">
      <div className="d-flex flex-wrap align-items-center gap-2 mb-3">
        <div className="btn-group btn-group-sm" role="group" aria-label="View">
          {tab("dead", "Dead stock")}
          {tab("slow", "Slow stock")}
          {tab("top", "Top sellers")}
        </div>
        <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Window" value={days} onChange={(e) => setDays(+e.target.value)}>
          {WINDOWS.map((w) => (
            <option key={w} value={w}>
              Last {w} days
            </option>
          ))}
        </select>
        {view === "slow" && (
          <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Stock lasts at least" value={cover} onChange={(e) => setCover(+e.target.value)}>
            {COVERS.map((c) => (
              <option key={c} value={c}>
                Stock lasts {c}+ days
              </option>
            ))}
          </select>
        )}
        {view === "top" && (
          <>
            <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Rank by" value={sort} onChange={(e) => setSort(e.target.value as "qty" | "revenue")}>
              <option value="qty">Most units</option>
              {mayRevenue && <option value="revenue">Most revenue</option>}
            </select>
            <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="How many" value={topN} onChange={(e) => setTopN(+e.target.value)}>
              {[10, 20, 50].map((n) => (
                <option key={n} value={n}>
                  Top {n}
                </option>
              ))}
            </select>
          </>
        )}
        <input type="search" className="form-control form-control-sm" style={{ maxWidth: 200 }} placeholder="Name, brand or barcode" aria-label="Search products" value={search} onChange={(e) => setSearch(e.target.value)} />
        <CategorySelect value={category} onChange={setCategory} />
        <a className="btn btn-sm btn-outline-secondary ms-auto" href={`/api/reports/stock-movement/export?${exportQs}`}>
          CSV
        </a>
      </div>

      <div className="row g-2 mb-3">
        <div className="col-6 col-md-4">
          <div className="stat-card bg-g5">
            <div className="lbl">Dead stock (cost)</div>
            <h3 style={{ fontSize: "1.15rem" }}>{fc(s?.dead_value)}</h3>
            <div className="small opacity-75">{s?.dead_count ?? 0} products, no sale in {days} days</div>
          </div>
        </div>
        <div className="col-6 col-md-4">
          <div className="stat-card bg-g3">
            <div className="lbl">Slow stock (cost)</div>
            <h3 style={{ fontSize: "1.15rem" }}>{fc(s?.slow_value)}</h3>
            <div className="small opacity-75">{s?.slow_count ?? 0} products, {cover}+ days of cover</div>
          </div>
        </div>
        <div className="col-12 col-md-4">
          <div className="stat-card bg-g2">
            <div className="lbl">Not judged yet</div>
            <h3 style={{ fontSize: "1.15rem" }}>{s?.too_new ?? 0}</h3>
            <div className="small opacity-75">stocked less than {days} days ago</div>
          </div>
        </div>
      </div>

      {view === "top" ? (
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>#</th>
                <th>Product</th>
                <th>Category</th>
                <th className="text-end">Units sold</th>
                {d?.can_see_revenue && <th className="text-end">Revenue</th>}
                <th className="text-end">Stock now</th>
                <th className="text-end">Lasts (days)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.product_id}>
                  <td>{r.rank}</td>
                  <td className="fw-semibold">{r.product_name}</td>
                  <td>{r.category || "-"}</td>
                  <td className="text-end">{r.qty_sold}</td>
                  {d?.can_see_revenue && <td className="text-end">{fc(r.revenue)}</td>}
                  <td className="text-end">{r.out_of_stock ? <span className="badge badge-low">Out of stock</span> : r.stock_qty}</td>
                  <td className="text-end">{r.out_of_stock ? "-" : r.days_of_cover}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Product</th>
                <th>Category</th>
                <th className="text-end">Stock</th>
                <th className="text-end">Stock value (cost)</th>
                <th className="text-end">Sold ({days}d)</th>
                <th>Last sold</th>
                {view === "slow" && <th className="text-end">Lasts (days)</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.product_id}>
                  <td className="fw-semibold">
                    {r.product_name}
                    {r.brand && <small className="text-muted d-block">{r.brand}</small>}
                  </td>
                  <td>{r.category || "-"}</td>
                  <td className="text-end">{r.stock_qty}</td>
                  <td className="text-end">{fc(r.stock_value)}</td>
                  <td className="text-end">{r.qty_sold}</td>
                  <td>{r.last_sold ? `${dShort(r.last_sold)} (${r.days_since_sale}d ago)` : "Never sold"}</td>
                  {view === "slow" && <td className="text-end">{r.days_of_cover}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {q.isSuccess && rows.length === 0 && (
        <div className="text-muted text-center py-3">
          {view === "top" ? "No sales in this window." : text || category ? "No products match these filters." : view === "dead" ? "No dead stock. Everything in stock has sold recently." : "No slow stock at this pace."}
        </div>
      )}
      {view !== "top" && <Pager info={d} noun="products" onPage={setPage} onPageSize={setPageSize} />}

      <small className="text-muted d-block mt-2">
        {d ? `Window: ${dShort(d.window.from)} to ${dShort(d.window.to)}. ` : ""}
        Dead = in stock, no net sale in the window. Slow = sold, but today&apos;s stock lasts {cover}+ days at that pace. Products stocked (created or purchased) inside the window are
        not judged. Refunds reduce units sold. Value = units x purchase price.
      </small>
    </div>
  );
}
