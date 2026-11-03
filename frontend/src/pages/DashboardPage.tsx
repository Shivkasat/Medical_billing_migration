import { useState, type CSSProperties } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { loadExpiryPrefs } from "../lib/expiryPrefs";
import { fc, todayStr } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import DashboardTrend, { type TrendPoint } from "../ui/DashboardTrend";
import InvoiceModal from "../ui/InvoiceModal";

// Port of the legacy Dashboard tab (templates/client/index.html: markup L141-L174, JS loadDashboard L877-L913,
// goToReportTab L915). Nine stat cards, low-stock alerts, recent sales (View opens the invoice). The two expiry cards
// open Reports on the Expiry pill. Icons are dropped (no icon font is bundled).
// Module 1 adds, on top: a period selector (Today / 7 Days / This Month), Sales / Profit / Bills for it with the change against
// the previous window, the total udhaar, the 30-day sales trend and the top 5 products. All numbers come from /api/dashboard
// (definitions: backend/app/core/dashboard_stats.py); nothing is computed in the browser except the arrows.
type Period = "today" | "week" | "month";
const PERIODS: { key: Period; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "week", label: "7 Days" },
  { key: "month", label: "This Month" },
];
interface Win {
  from: string;
  to: string;
  sales: number;
  profit: number;
  bills: number;
  refunds: number;
}
interface Dash {
  total_products: number;
  total_stock: number;
  stock_value: number;
  today_sales_total: number;
  total_revenue: number;
  total_profit: number;
  low_stock_count: number;
  expired_batch_count: number;
  expiring_soon_batch_count: number;
  expiry_days?: number;
  period_stats?: {
    period: Period;
    compare_label: string;
    current: Win;
    previous: Win;
    change: { has_data: boolean; sales_pct: number | null; profit_pct: number | null; bills_pct: number | null };
  };
  trend?: { total_sales: number; points: TrendPoint[] };
  top_products?: { rows: { product_name: string; total_qty: number; revenue: number; profit: number }[] };
  udhaar?: { total: number; bills: number };
  recent_sales: { id: number; invoice_no: string; customer_name: string | null; grand_total: number | null; status: string | null }[];
  low_stock_products: { id: number; name: string; stock_qty: number; low_stock_threshold: number | null }[];
}

/** Change against the previous window. null = the previous window had no data (growth is undefined, so no arrow, no 0%). */
function Delta({ pct, hasData, label }: { pct: number | null; hasData: boolean; label: string }) {
  if (!hasData) return <div className="small opacity-75">No sales {label}</div>;
  if (pct === null) return <div className="small opacity-75">vs {label}: n/a</div>;
  const arrow = pct > 0 ? "▲" : pct < 0 ? "▼" : "•";
  return (
    <div className="small fw-semibold">
      {arrow} {Math.abs(pct).toFixed(1)}% <span className="opacity-75 fw-normal">vs {label}</span>
    </div>
  );
}

export default function DashboardPage() {
  const navigate = useNavigate();
  const expiryDays = loadExpiryPrefs().days; // the shop's own "expiring soon" window (Reports > Expiry), default 90
  const [period, setPeriod] = useState<Period>("today");
  const localDate = todayStr(); // in the key: a page left open past midnight asks again for the new day
  const q = useQuery({
    queryKey: ["dashboard", expiryDays, period, localDate],
    queryFn: () => api.get<Dash>(`/api/dashboard?expiry_days=${expiryDays}&period=${period}&local_date=${localDate}&tz_offset=${new Date().getTimezoneOffset()}`),
    refetchOnMount: "always",
    placeholderData: keepPreviousData, // keep the old numbers on screen while another period loads (no flicker to zeros)
  });
  useToastOnError(q);
  const [invoiceId, setInvoiceId] = useState<number | null>(null);
  const d = q.data;
  const toExpiry = () => navigate("/reports", { state: { rep: "expiry" } });

  const cards: { cls: string; label: string; value: string | number; onClick?: () => void; style?: CSSProperties }[] = [
    { cls: "bg-g1", label: "Products", value: d?.total_products ?? 0 },
    { cls: "bg-g2", label: "Total Stock", value: d?.total_stock ?? 0 },
    { cls: "bg-g3", label: "Today Sales", value: fc(d?.today_sales_total) },
    { cls: "bg-g4", label: "Total Revenue", value: fc(d?.total_revenue) },
    { cls: "bg-g6", label: "Total Profit", value: fc(d?.total_profit) },
    { cls: "bg-g5", label: "Low Stock", value: d?.low_stock_count ?? 0 },
    { cls: "bg-g7", label: "Stock Value", value: fc(d?.stock_value) },
    { cls: "", label: `Expiring ≤${d?.expiry_days ?? expiryDays}d`, value: d?.expiring_soon_batch_count || 0, onClick: toExpiry, style: { background: "linear-gradient(135deg,#f97316,#ea580c)", cursor: "pointer" } },
    { cls: "", label: "Already Expired", value: d?.expired_batch_count || 0, onClick: toExpiry, style: { background: "linear-gradient(135deg,#dc2626,#991b1b)", cursor: "pointer" } },
  ];

  const ps = d?.period_stats;
  const periodCards: { cls: string; label: string; value: string | number; pct: number | null }[] = [
    { cls: "bg-g3", label: "Sales", value: fc(ps?.current.sales), pct: ps?.change.sales_pct ?? null },
    { cls: "bg-g6", label: "Profit", value: fc(ps?.current.profit), pct: ps?.change.profit_pct ?? null },
    { cls: "bg-g2", label: "Bills", value: ps?.current.bills ?? 0, pct: ps?.change.bills_pct ?? null },
  ];

  return (
    <>
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
        <h6 className="fw-bold mb-0">Overview</h6>
        <div className="btn-group btn-group-sm" role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <button key={p.key} type="button" className={`btn ${period === p.key ? "btn-primary" : "btn-outline-primary"}`} onClick={() => setPeriod(p.key)}>
              {p.label}
            </button>
          ))}
        </div>
      </div>
      <div className="row g-2 mb-3">
        {periodCards.map((c) => (
          <div key={c.label} className="col-6 col-md-3">
            <div className={`stat-card ${c.cls}`}>
              <div className="lbl">{c.label}</div>
              <h3>{c.value}</h3>
              <Delta pct={c.pct} hasData={!!ps?.change.has_data} label={ps?.compare_label ?? ""} />
            </div>
          </div>
        ))}
        <div className="col-6 col-md-3">
          <div className="stat-card bg-g5">
            <div className="lbl">Total Due (Udhaar)</div>
            <h3>{fc(d?.udhaar?.total)}</h3>
            <div className="small opacity-75">{d?.udhaar?.bills ?? 0} unpaid bill{d?.udhaar?.bills === 1 ? "" : "s"}</div>
          </div>
        </div>
      </div>
      <div className="row g-3 mb-3">
        <div className="col-12 col-lg-8">
          <div className="card-s p-3 h-100">
            <div className="d-flex justify-content-between align-items-baseline mb-1">
              <h6 className="fw-bold mb-0">Sales – last 30 days</h6>
              <small className="text-muted">{fc(d?.trend?.total_sales)}</small>
            </div>
            {d?.trend && <DashboardTrend points={d.trend.points} />}
          </div>
        </div>
        <div className="col-12 col-lg-4">
          <div className="card-s p-3 h-100">
            <h6 className="fw-bold mb-2">Top 5 products ({PERIODS.find((p) => p.key === period)?.label})</h6>
            <div className="table-responsive">
              <table className="table table-sm table-hover mb-0">
                <thead>
                  <tr>
                    <th>Product</th>
                    <th className="text-end">Qty</th>
                    <th className="text-end">Revenue</th>
                  </tr>
                </thead>
                <tbody>
                  {d?.top_products?.rows.map((r) => (
                    <tr key={r.product_name}>
                      <td className="fw-semibold">{r.product_name}</td>
                      <td className="text-end">{r.total_qty}</td>
                      <td className="text-end">{fc(r.revenue)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {d?.top_products && d.top_products.rows.length === 0 && <div className="text-muted text-center py-2 small">No sales in this period.</div>}
          </div>
        </div>
      </div>
      <div className="row g-2 mb-3">
        {cards.map((c) => (
          <div key={c.label} className="col-6 col-md-3">
            <div className={`stat-card ${c.cls}`} style={c.style} onClick={c.onClick}>
              <div className="lbl">{c.label}</div>
              <h3>{c.value}</h3>
            </div>
          </div>
        ))}
      </div>
      <div className="row g-3">
        <div className="col-12 col-lg-6">
          <div className="card-s p-3">
            <h6 className="fw-bold mb-2">Low Stock Alerts</h6>
            <div className="table-responsive">
              <table className="table table-sm table-hover mb-0">
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>Barcode</th>
                    <th>Stock</th>
                    <th>Min</th>
                  </tr>
                </thead>
                <tbody>
                  {d?.low_stock_products.map((p) => (
                    <tr key={p.id}>
                      <td className="fw-semibold">{p.name}</td>
                      <td>
                        <small>-</small>
                      </td>
                      <td>
                        <span className="badge badge-low">{p.stock_qty}</span>
                      </td>
                      <td>{p.low_stock_threshold || 5}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {d && d.low_stock_products.length === 0 && <div className="text-muted text-center py-2 small">All good! 🎉</div>}
          </div>
        </div>
        <div className="col-12 col-lg-6">
          <div className="card-s p-3">
            <h6 className="fw-bold mb-2">Recent Sales</h6>
            <div className="table-responsive">
              <table className="table table-sm table-hover mb-0">
                <thead>
                  <tr>
                    <th>Invoice</th>
                    <th>Customer</th>
                    <th>Total</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {d?.recent_sales.map((s) => {
                    const st = s.status || "paid";
                    return (
                      <tr key={s.id}>
                        <td className="fw-semibold">{s.invoice_no}</td>
                        <td>{s.customer_name || "Walk-in"}</td>
                        <td>{fc(s.grand_total)}</td>
                        <td>
                          <span className={`badge badge-${st}`}>{st}</span>
                        </td>
                        <td>
                          <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => setInvoiceId(s.id)}>
                            View
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {d && d.recent_sales.length === 0 && <div className="text-muted text-center py-2 small">No sales yet.</div>}
          </div>
        </div>
      </div>
      {invoiceId !== null && (
        <InvoiceModal
          saleId={invoiceId}
          onClose={() => setInvoiceId(null)}
          onOpen={setInvoiceId}
          onRepeat={(id) => navigate("/billing", { state: { repeatSaleId: id } })}
        />
      )}
    </>
  );
}
