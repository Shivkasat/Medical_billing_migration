import { useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { loadExpiryPrefs } from "../lib/expiryPrefs";
import { fc } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import InvoiceModal from "../ui/InvoiceModal";

// Port of the legacy Dashboard tab (templates/client/index.html: markup L141-L174, JS loadDashboard L877-L913,
// goToReportTab L915). Nine stat cards, low-stock alerts, recent sales (View opens the invoice). The two expiry cards
// open Reports on the Expiry pill. Icons are dropped (no icon font is bundled).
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
  recent_sales: { id: number; invoice_no: string; customer_name: string | null; grand_total: number | null; status: string | null }[];
  low_stock_products: { id: number; name: string; stock_qty: number; low_stock_threshold: number | null }[];
}

export default function DashboardPage() {
  const navigate = useNavigate();
  const expiryDays = loadExpiryPrefs().days; // the shop's own "expiring soon" window (Reports > Expiry), default 90
  const q = useQuery({ queryKey: ["dashboard", expiryDays], queryFn: () => api.get<Dash>(`/api/dashboard?expiry_days=${expiryDays}`), refetchOnMount: "always" });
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

  return (
    <>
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
