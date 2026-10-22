import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { api } from "../lib/api";
import { fc, fmtDT, r2, todayStr } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { saleBalance, type SaleRow } from "../lib/sales";
import InvoiceModal from "../ui/InvoiceModal";
import PaymentModal from "../ui/PaymentModal";

// Port of the legacy Sales tab (templates/client/index.html: markup L336-L354, JS loadSales L1725-L1760): search
// 280 ms after the last keystroke, status / balance columns, View invoice (print / WhatsApp / refund / repeat) and
// Record Payment for rows that still owe money. CSV link = GET /api/export/sales-csv (Step 4q).
// Date filter: opens on TODAY's bills; presets + custom range. Dates are local days; the browser time-zone offset goes
// along so the server turns them into the right UTC range (backend core/date_filter.py).
type Preset = "today" | "yesterday" | "7d" | "month" | "all" | "custom";
const PRESETS: { key: Preset; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "yesterday", label: "Yesterday" },
  { key: "7d", label: "Last 7 days" },
  { key: "month", label: "This month" },
  { key: "all", label: "All time" },
  { key: "custom", label: "Custom range" },
];

const ymd = (d: Date): string => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const daysAgo = (n: number): string => {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return ymd(d);
};

/** Local-day range ("" = open end) for a preset; recomputed on every render so a page left open past midnight rolls over. */
function rangeFor(p: Preset, from: string, to: string): { from: string; to: string } {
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

function dateParams(r: { from: string; to: string }): URLSearchParams {
  const p = new URLSearchParams();
  if (r.from) p.set("date_from", r.from);
  if (r.to) p.set("date_to", r.to);
  if (r.from || r.to) p.set("tz_offset", String(new Date().getTimezoneOffset()));
  return p;
}

export default function SalesPage() {
  const navigate = useNavigate();
  const canEditBill = useAuth().can("billing.edit");
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [preset, setPreset] = useState<Preset>("today");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const range = rangeFor(preset, customFrom, customTo);
  const dp = dateParams(range);
  const listParams = new URLSearchParams(dp);
  if (q) listParams.set("q", q);
  const qs = listParams.toString();
  const sales = useQuery({
    queryKey: ["sales", "list", q, range.from, range.to],
    queryFn: () => api.get<{ sales: SaleRow[] }>(qs ? `/api/sales?${qs}` : "/api/sales"),
  });
  useToastOnError(sales);
  const [invoiceId, setInvoiceId] = useState<number | null>(null);
  const [pay, setPay] = useState<{ id: number; invoice_no: string; balance: number } | null>(null);
  const rows = sales.data?.sales ?? [];
  const total = r2(rows.reduce((sum, s) => sum + (s.grand_total || 0), 0));
  const filtered = preset !== "all" || q !== "";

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

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-5">
            <h6 className="fw-bold mb-0">Sales History</h6>
          </div>
          <div className="col-7 col-md-4">
            <input className="form-control" placeholder="Search invoice / customer…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <div className="col-5 col-md-3 text-end">
            <a href={dp.toString() ? `/api/export/sales-csv?${dp.toString()}` : "/api/export/sales-csv"} className="btn btn-outline-secondary w-100">
              CSV
            </a>
          </div>
        </div>
        <div className="row g-2 align-items-center mt-1">
          <div className="col-12 col-sm-4 col-md-3">
            <select className="form-select" aria-label="Date filter" value={preset} onChange={(e) => pickPreset(e.target.value as Preset)}>
              {PRESETS.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>
          {preset === "custom" && (
            <>
              <div className="col-6 col-sm-4 col-md-3">
                <input type="date" className="form-control" aria-label="From date" value={customFrom} max={todayStr()} onChange={(e) => changeFrom(e.target.value)} />
              </div>
              <div className="col-6 col-sm-4 col-md-3">
                <input type="date" className="form-control" aria-label="To date" value={customTo} max={todayStr()} onChange={(e) => changeTo(e.target.value)} />
              </div>
            </>
          )}
          {sales.isSuccess && (
            <div className="col text-muted small text-md-end">
              {rows.length} {rows.length === 1 ? "bill" : "bills"} · {fc(total)}
            </div>
          )}
        </div>
      </div>
      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Date</th>
                <th>Customer</th>
                <th>Payment</th>
                <th>Total</th>
                <th>Status</th>
                <th>Balance</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => {
                const st = s.status || "paid";
                const balance = saleBalance(s);
                return (
                  <tr key={s.id}>
                    <td className="fw-semibold">{s.invoice_no}</td>
                    <td>
                      <small>{fmtDT(s.sale_date)}</small>
                    </td>
                    <td>{s.customer_name || "Walk-in"}</td>
                    <td>
                      <span className="badge bg-secondary">{s.payment_mode}</span>
                    </td>
                    <td>{fc(s.grand_total || 0)}</td>
                    <td>
                      <span className={`badge badge-${st}`}>{st}</span>
                    </td>
                    <td className={balance > 0 ? "balance-due" : "balance-clear"}>{balance > 0 ? fc(balance) : "—"}</td>
                    <td className="text-center" style={{ whiteSpace: "nowrap" }}>
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" onClick={() => setInvoiceId(s.id)}>
                        View
                      </button>
                      {canEditBill && (s.grand_total || 0) > 0 && !s.invoice_no.startsWith("REF-") && !(s.notes || "").includes("Refunded") && (
                        <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => navigate("/billing", { state: { editSaleId: s.id } })}>
                          Edit
                        </button>
                      )}
                      {balance > 0 && (
                        <button type="button" className="btn btn-sm btn-outline-success" onClick={() => setPay({ id: s.id, invoice_no: s.invoice_no, balance })}>
                          Pay
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {sales.isSuccess && rows.length === 0 && (
          <div className="text-muted text-center py-4">
            {filtered ? "No bills found for this filter." : "No sales yet."}
            {preset !== "all" && (
              <div className="mt-2">
                <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setPreset("all")}>
                  Show all dates
                </button>
              </div>
            )}
          </div>
        )}
      </div>
      {invoiceId !== null && (
        <InvoiceModal
          saleId={invoiceId}
          onClose={() => setInvoiceId(null)}
          onOpen={setInvoiceId}
          onRepeat={(id) => navigate("/billing", { state: { repeatSaleId: id } })}
        />
      )}
      {pay && <PaymentModal sale={pay} onClose={() => setPay(null)} />}
    </>
  );
}
