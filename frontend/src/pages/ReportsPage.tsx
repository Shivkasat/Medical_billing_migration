import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import { useLocation } from "react-router-dom";
import { DailyPane, LowStockPane, MonthlyPane, ProfitPane, ValuationPane } from "./SalesReportPanes";

// Port of the legacy Reports tab (templates/client/index.html): pills L141-L148 (perms as legacy), expiry pane
// L476-L501, #returnModal L580-L609; JS loadExpiryReport L3211-L3231, loadPurchaseReturns L3233-L3246,
// openReturnModal L3248-L3258, save L3260-L3277.
// Step 8g: Expiry pill (+ Supplier Returns). Step 8l: Daily / Monthly / Profit / Low Stock / Valuation (backend 4p),
// in SalesReportPanes.tsx. Legacy opens on "Daily"; the Dashboard expiry cards open it on Expiry (navigation state).
type Rep = "daily" | "monthly" | "profit" | "lowstock" | "valuation" | "expiry";

const PILLS: readonly { rep: Rep; label: string; perms: readonly string[] }[] = [
  { rep: "daily", label: "Daily", perms: ["reports.daily"] },
  { rep: "monthly", label: "Monthly", perms: ["reports.monthly"] },
  { rep: "profit", label: "Profit", perms: ["reports.profit"] },
  { rep: "lowstock", label: "Low Stock", perms: ["inventory.view"] },
  { rep: "valuation", label: "Valuation", perms: ["inventory.view"] },
  { rep: "expiry", label: "Expiry", perms: ["reports.expiry"] },
];

interface ExpiryBatch {
  id: number;
  product_id: number;
  batch_no: string;
  expiry_date: string | null;
  qty_remaining: number;
  product_name: string | null;
  days_left: number;
  value: number;
  status: "expired" | "critical" | "warning" | "notice";
}
interface ExpiryResponse {
  report: ExpiryBatch[];
  total_value: number;
}
interface PurchaseReturn {
  id: number;
  product_name: string | null;
  batch_no: string | null;
  quantity: number;
  total_value: number | null;
  reason: string;
  credit_note_no: string | null;
  status: string;
  return_date: string | null;
}

export default function ReportsPage() {
  const { canAny } = useAuth();
  const location = useLocation();
  const [rep, setRep] = useState<Rep>((location.state as { rep?: Rep } | null)?.rep ?? "daily");
  return (
    <>
      <ul className="nav nav-pills mb-3 flex-wrap gap-1">
        {PILLS.filter((p) => canAny(p.perms)).map((p) => (
          <li className="nav-item" key={p.rep}>
            <button type="button" className={`nav-link${rep === p.rep ? " active" : ""}`} onClick={() => setRep(p.rep)}>
              {p.label}
            </button>
          </li>
        ))}
      </ul>
      {rep === "expiry" ? <ExpiryPane /> : rep === "daily" ? <DailyPane /> : rep === "monthly" ? <MonthlyPane /> : rep === "profit" ? <ProfitPane /> : rep === "lowstock" ? <LowStockPane /> : <ValuationPane />}
    </>
  );
}

function ExpiryPane() {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [days, setDays] = useState("90");
  const [ret, setRet] = useState<ExpiryBatch | null>(null);

  const expiry = useQuery({
    queryKey: ["reports", "expiry", days],
    queryFn: () => api.get<ExpiryResponse>(`/api/reports/expiring-stock?days=${days}`),
  });
  const returns = useQuery({
    queryKey: ["purchase-returns"],
    queryFn: () => api.get<{ returns: PurchaseReturn[] }>("/api/purchase-returns"),
    enabled: can("purchase.view"), // legacy: the card is hidden without purchase.view; the endpoint needs it
  });
  useToastOnError(expiry);
  useToastOnError(returns);

  const rows = expiry.data?.report;
  const canReturn = can("purchase.return");

  return (
    <>
      <div className="row g-2 mb-3 align-items-center">
        <div className="col-auto">
          <label className="form-label mb-0 small" htmlFor="expiryDaysSelect">Show batches expiring within</label>
        </div>
        <div className="col-auto">
          <select id="expiryDaysSelect" className="form-select form-select-sm" style={{ width: "auto" }} value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="30">30 days</option>
            <option value="60">60 days</option>
            <option value="90">90 days</option>
            <option value="180">180 days</option>
          </select>
        </div>
        <div className="col-auto">
          <span className="text-muted small">
            Total value at risk: <strong>{fc(expiry.data?.total_value)}</strong>
          </span>
        </div>
      </div>
      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Product</th>
                <th>Batch</th>
                <th>Expiry</th>
                <th>Days Left</th>
                <th>Qty</th>
                <th>Value</th>
                {canReturn && <th className="text-center">Action</th>}
              </tr>
            </thead>
            <tbody>
              {rows?.map((b) => {
                const cls = b.status === "expired" ? "text-danger fw-bold" : b.status === "critical" ? "text-danger" : b.status === "warning" ? "text-warning" : "text-muted";
                const dl = b.status === "expired" ? `Expired ${Math.abs(b.days_left)}d ago` : `${b.days_left}d left`;
                return (
                  <tr key={b.id}>
                    <td className="fw-semibold">{b.product_name}</td>
                    <td>
                      <small>{b.batch_no}</small>
                    </td>
                    <td>
                      <small>{b.expiry_date || "-"}</small>
                    </td>
                    <td className={cls}>{dl}</td>
                    <td>{b.qty_remaining}</td>
                    <td>{fc(b.value)}</td>
                    {canReturn && (
                      <td className="text-center">
                        <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setRet(b)}>
                          Return
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {rows && rows.length === 0 && <div className="text-muted text-center py-3">Nothing expiring in this window. 🎉</div>}
      </div>

      {can("purchase.view") && (
        <div className="card-s p-3 mt-3">
          <h6 className="fw-bold mb-2">Supplier Returns</h6>
          <div className="table-responsive">
            <table className="table table-sm table-hover mb-0">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Product</th>
                  <th>Batch</th>
                  <th>Qty</th>
                  <th>Value</th>
                  <th>Reason</th>
                  <th>Credit Note</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {returns.data?.returns.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <small>{r.return_date}</small>
                    </td>
                    <td className="fw-semibold">{r.product_name}</td>
                    <td>
                      <small>{r.batch_no || "-"}</small>
                    </td>
                    <td>{r.quantity}</td>
                    <td>{fc(r.total_value)}</td>
                    <td>
                      <small>{r.reason}</small>
                    </td>
                    <td>
                      <small>{r.credit_note_no || "-"}</small>
                    </td>
                    <td>{r.status === "credited" ? <span className="badge bg-success">Credited</span> : <span className="badge bg-secondary">Pending</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {returns.data && returns.data.returns.length === 0 && <div className="text-muted text-center py-2 small">No returns logged yet.</div>}
        </div>
      )}

      {ret && (
        <ReturnModal
          batch={ret}
          onClose={() => setRet(null)}
          onDone={async () => {
            setRet(null);
            await Promise.all([
              queryClient.invalidateQueries({ queryKey: ["products"] }),
              queryClient.invalidateQueries({ queryKey: ["reports", "expiry"] }),
              queryClient.invalidateQueries({ queryKey: ["purchase-returns"] }),
            ]);
          }}
        />
      )}
    </>
  );
}

function ReturnModal({ batch, onClose, onDone }: { batch: ExpiryBatch; onClose: () => void; onDone: () => Promise<void> }) {
  const toast = useToast();
  const [qty, setQty] = useState(String(batch.qty_remaining));
  const [reason, setReason] = useState(batch.status === "expired" ? "Expired" : "Near Expiry");
  const [credit, setCredit] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);

  async function onSave() {
    const quantity = parseInt(qty) || 0;
    if (quantity <= 0) {
      toast("Enter a valid quantity.", "error");
      return;
    }
    setSaving(true);
    try {
      await api.post("/api/purchase-returns", { batch_id: batch.id, quantity, reason, credit_note_no: credit.trim(), notes: notes.trim() });
      toast("Return logged & stock updated.");
      await onDone();
    } catch (err) {
      toast(errorMessage(err), "error");
      setSaving(false);
    }
  }

  return (
    <Modal
      title="Return to Supplier"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
            Log Return
          </button>
        </>
      }
    >
      <div className="modal-body">
        <p className="mb-2 fw-semibold">
          {batch.product_name} — Batch {batch.batch_no} (Exp: {batch.expiry_date || "-"})
        </p>
        <p className="mb-3 small text-muted">
          Available in this batch: <strong>{batch.qty_remaining}</strong>
        </p>
        <Field id="returnQty" label="Quantity to Return *" wrap="mb-2" type="number" min="1" max={batch.qty_remaining} value={qty} onChange={(e) => setQty(e.target.value)} />
        <div className="mb-2">
          <label className="form-label" htmlFor="returnReason">Reason</label>
          <select id="returnReason" className="form-select" value={reason} onChange={(e) => setReason(e.target.value)}>
            <option>Near Expiry</option>
            <option>Expired</option>
            <option>Damaged</option>
            <option>Wrong Item</option>
            <option>Other</option>
          </select>
        </div>
        <Field id="returnCreditNote" label="Credit Note No." wrap="mb-2" placeholder="Optional — add now or later" value={credit} onChange={(e) => setCredit(e.target.value)} />
        <Field id="returnNotes" label="Notes" wrap="mb-2" placeholder="Optional" value={notes} onChange={(e) => setNotes(e.target.value)} />
      </div>
    </Modal>
  );
}
