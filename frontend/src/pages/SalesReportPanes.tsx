import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fc } from "../lib/format";
import { useToastOnError } from "../lib/hooks";

// Panes of the legacy Reports tab that need backend Step 4p (templates/client/index.html: markup L450-L475,
// JS loadDailyReport L3135 … loadValuationReport L3193): Daily, Monthly, Profit, Low Stock, Valuation.
// Differences: none intended; the legacy "Order N units" suggestion for low stock is kept (max(2*min - stock, min)).

interface AggRow {
  bill_count: number;
  subtotal: number;
  discount: number;
  gst_amount: number;
  total: number;
  profit: number;
}

function Empty({ show, children }: { show: boolean; children: string }) {
  return show ? <div className="text-muted text-center py-3">{children}</div> : null;
}

function AggTable({ rows, label, name }: { rows: (AggRow & { key: string; label: string })[]; label: string; name: string }) {
  return (
    <div className="card-s p-3">
      <h6 className="fw-bold mb-2">{name}</h6>
      <div className="table-responsive">
        <table className="table table-hover mb-0">
          <thead>
            <tr>
              <th>{label}</th>
              <th>Bills</th>
              <th>Subtotal</th>
              <th>Discount</th>
              <th>GST</th>
              <th>Revenue</th>
              <th>Profit</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td>{r.label}</td>
                <td>{r.bill_count}</td>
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
      <Empty show={rows.length === 0}>No data yet.</Empty>
    </div>
  );
}

export function DailyPane() {
  const q = useQuery({ queryKey: ["reports", "daily"], queryFn: () => api.get<{ report: (AggRow & { day: string })[] }>("/api/reports/daily-sales") });
  useToastOnError(q);
  const rows = (q.data?.report ?? []).map((r) => ({ ...r, key: r.day, label: r.day }));
  return <AggTable rows={rows} label="Date" name="Daily Sales" />;
}

export function MonthlyPane() {
  const q = useQuery({ queryKey: ["reports", "monthly"], queryFn: () => api.get<{ report: (AggRow & { month: string })[] }>("/api/reports/monthly-sales") });
  useToastOnError(q);
  const rows = (q.data?.report ?? []).map((r) => ({
    ...r,
    key: r.month,
    label: new Date(r.month + "-01").toLocaleDateString("en-IN", { month: "long", year: "numeric" }),
  }));
  return <AggTable rows={rows} label="Month" name="Monthly Sales" />;
}

export function ProfitPane() {
  const q = useQuery({
    queryKey: ["reports", "profit"],
    queryFn: () =>
      api.get<{
        total_revenue: number;
        total_cost: number;
        total_profit: number;
        report: { product_name: string; total_qty: number; revenue: number; cost: number; profit: number }[];
      }>("/api/reports/profit"),
  });
  useToastOnError(q);
  const d = q.data;
  return (
    <>
      <div className="row g-2 mb-3">
        {[
          ["Revenue", d?.total_revenue, ""],
          ["Cost", d?.total_cost, ""],
          ["Net Profit", d?.total_profit, "text-success"],
        ].map(([label, v, cls]) => (
          <div key={String(label)} className="col-4">
            <div className="card-s p-3 text-center">
              <div className="text-muted small">{label}</div>
              <h5 className={String(cls)}>{fc(v)}</h5>
            </div>
          </div>
        ))}
      </div>
      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover mb-0">
            <thead>
              <tr>
                <th>Product</th>
                <th>Qty</th>
                <th>Revenue</th>
                <th>Cost</th>
                <th>Profit</th>
              </tr>
            </thead>
            <tbody>
              {d?.report.map((r) => (
                <tr key={r.product_name}>
                  <td>{r.product_name}</td>
                  <td>{r.total_qty}</td>
                  <td>{fc(r.revenue)}</td>
                  <td>{fc(r.cost)}</td>
                  <td className="text-success fw-semibold">{fc(r.profit)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Empty show={!!d && d.report.length === 0}>No sales data.</Empty>
      </div>
    </>
  );
}

interface ProductRow {
  id: number;
  name: string;
  brand: string | null;
  barcode: string | null;
  stock_qty: number;
  low_stock_threshold: number | null;
  purchase_price: number | null;
  selling_price: number | null;
  purchase_value?: number;
  selling_value?: number;
}

export function LowStockPane() {
  const q = useQuery({ queryKey: ["reports", "low-stock"], queryFn: () => api.get<{ report: ProductRow[] }>("/api/reports/low-stock") });
  useToastOnError(q);
  const rows = q.data?.report ?? [];
  return (
    <div className="card-s p-3">
      <h6 className="fw-bold mb-2">Low Stock</h6>
      <div className="table-responsive">
        <table className="table table-hover mb-0">
          <thead>
            <tr>
              <th>Product</th>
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
              const sugg = Math.max(thr * 2 - p.stock_qty, thr);
              return (
                <tr key={p.id}>
                  <td className="fw-semibold">{p.name}</td>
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
      <Empty show={q.isSuccess && rows.length === 0}>All sufficiently stocked! 🎉</Empty>
    </div>
  );
}

export function ValuationPane() {
  const q = useQuery({
    queryKey: ["reports", "valuation"],
    queryFn: () =>
      api.get<{ report: ProductRow[]; total_purchase_value: number; total_selling_value: number; total_potential_profit: number }>("/api/reports/stock-valuation"),
  });
  useToastOnError(q);
  const d = q.data;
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
      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover mb-0">
            <thead>
              <tr>
                <th>Product</th>
                <th>Barcode</th>
                <th>Stock</th>
                <th>Buy ₹</th>
                <th>Sell ₹</th>
                <th>Buy Val</th>
                <th>Sell Val</th>
              </tr>
            </thead>
            <tbody>
              {d?.report.map((p) => (
                <tr key={p.id}>
                  <td>{p.name}</td>
                  <td>
                    <small>{p.barcode || "-"}</small>
                  </td>
                  <td>{p.stock_qty}</td>
                  <td>{fc(p.purchase_price)}</td>
                  <td>{fc(p.selling_price)}</td>
                  <td>{fc(p.purchase_value)}</td>
                  <td>{fc(p.selling_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Empty show={!!d && d.report.length === 0}>No products.</Empty>
      </div>
    </>
  );
}
