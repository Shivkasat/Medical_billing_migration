import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { fc, fmtDT } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { saleBalance, type SaleRow } from "../lib/sales";
import InvoiceModal from "../ui/InvoiceModal";
import PaymentModal from "../ui/PaymentModal";

// Port of the legacy Sales tab (templates/client/index.html: markup L336-L354, JS loadSales L1725-L1760): search
// 280 ms after the last keystroke, status / balance columns, View invoice (print / WhatsApp / refund / repeat) and
// Record Payment for rows that still owe money. CSV link = GET /api/export/sales-csv (Step 4q).
export default function SalesPage() {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const sales = useQuery({
    queryKey: ["sales", "list", q],
    queryFn: () => api.get<{ sales: SaleRow[] }>(q ? `/api/sales?q=${encodeURIComponent(q)}` : "/api/sales"),
  });
  useToastOnError(sales);
  const [invoiceId, setInvoiceId] = useState<number | null>(null);
  const [pay, setPay] = useState<{ id: number; invoice_no: string; balance: number } | null>(null);
  const rows = sales.data?.sales ?? [];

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
            <a href="/api/export/sales-csv" className="btn btn-outline-secondary w-100">
              CSV
            </a>
          </div>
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
        {sales.isSuccess && rows.length === 0 && <div className="text-muted text-center py-4">No sales yet.</div>}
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
