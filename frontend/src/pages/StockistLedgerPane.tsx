import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { useSort } from "../lib/useSort";
import SortTh from "../ui/SortTh";
import { api } from "../lib/api";
import { fc, r2 } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import type { StockistLedgerEntry, StockistRow } from "../lib/purchaseBills";
import type { Supplier } from "../lib/queries";
import Modal from "../ui/Modal";
import PurchasePaymentModal from "../ui/PurchasePaymentModal";

// Ledger -> Stockist: twin of the Customer ledger. List = every stockist (Config -> Stockists) with bills / billed / paid / due;
// "Ledger" opens the bills of one stockist with their payments, the bill lines, and Record Payment. Only bills saved from Bill Entry
// with a payment mode are here (older bills have no payment record). Search filters the loaded list in the browser.
export default function StockistLedgerPane() {
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim().toLowerCase());
  const list = useQuery({ queryKey: ["purchase-bills", "stockists"], queryFn: () => api.get<{ stockists: StockistRow[] }>("/api/purchase-bills/stockists") });
  useToastOnError(list);
  const [open, setOpen] = useState<StockistRow | null>(null);
  const all = list.data?.stockists ?? [];
  const found = q ? all.filter((s) => s.agency_name.toLowerCase().includes(q) || (s.mobile || "").includes(q)) : all;
  const { sort, toggle, apply } = useSort<"bills" | "billed" | "paid" | "due">();
  const rows = apply(found, (s, k) => (k === "bills" ? s.total_bills : k === "billed" ? s.total_amount : k === "paid" ? s.total_paid : s.total_due) || 0);
  const totalDue = r2(all.reduce((sum, s) => sum + (s.total_due || 0), 0));

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-4">
            <h6 className="fw-bold mb-0">Stockist Ledger</h6>
          </div>
          <div className="col-7 col-md-5">
            <input className="form-control" placeholder="Search stockist name / mobile…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          {list.isSuccess && (
            <div className="col-5 col-md-3 text-muted small text-end">
              To pay: <strong className={totalDue > 0 ? "balance-due" : "balance-clear"}>{fc(totalDue)}</strong>
            </div>
          )}
        </div>
      </div>
      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Stockist</th>
                <th>Mobile</th>
                <SortTh label="Bills" active={sort?.key === "bills"} dir={sort?.dir} onClick={() => toggle("bills")} />
                <SortTh label="Total Billed" active={sort?.key === "billed"} dir={sort?.dir} onClick={() => toggle("billed")} />
                <SortTh label="Paid" active={sort?.key === "paid"} dir={sort?.dir} onClick={() => toggle("paid")} />
                <SortTh label="Total Due" active={sort?.key === "due"} dir={sort?.dir} onClick={() => toggle("due")} />
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => {
                const due = r2(s.total_due || 0);
                return (
                  <tr key={s.id}>
                    <td className="fw-semibold">{s.agency_name}</td>
                    <td>{s.mobile || "-"}</td>
                    <td>{s.total_bills}</td>
                    <td>{fc(s.total_amount)}</td>
                    <td>{fc(s.total_paid)}</td>
                    <td className={due > 0 ? "balance-due" : "balance-clear"}>{due > 0 ? fc(due) : "—"}</td>
                    <td className="text-center">
                      <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => setOpen(s)}>
                        Ledger
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {list.isSuccess && rows.length === 0 && <div className="text-muted text-center py-4">No stockists found. Add them in Config → Stockists.</div>}
      </div>
      {open && <StockistLedgerModal stockist={open} onClose={() => setOpen(null)} />}
    </>
  );
}

interface LedgerResponse {
  supplier: Supplier;
  ledger: StockistLedgerEntry[];
  total_billed: number;
  total_paid: number;
  total_due: number;
}

function StockistLedgerModal({ stockist, onClose }: { stockist: StockistRow; onClose: () => void }) {
  const canPay = useAuth().can("purchase.create");
  const q = useQuery({
    queryKey: ["purchase-bills", "ledger", stockist.id],
    queryFn: () => api.get<LedgerResponse>(`/api/purchase-bills/stockists/${stockist.id}/ledger`),
  });
  useToastOnError(q);
  const [pay, setPay] = useState<{ id: number; invoice_no: string | null; balance: number } | null>(null);
  const [shown, setShown] = useState<number | null>(null);   // bill whose lines are expanded
  const d = q.data;
  return (
    <>
      <Modal
        size="lg"
        title={
          <>
            {stockist.agency_name} ·{" "}
            {d && <span className={d.total_due > 0 ? "balance-due" : "balance-clear"}>{d.total_due > 0 ? `To pay: ${fc(d.total_due)}` : "No dues"}</span>}
          </>
        }
        onClose={onClose}
        footer={
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        }
      >
        <div className="modal-body">
          {d && d.ledger.length > 0 && (
            <div className="text-muted small mb-2">
              Billed {fc(d.total_billed)} · Paid {fc(d.total_paid)} · Due {fc(d.total_due)}
            </div>
          )}
          {d && d.ledger.length === 0 && <div className="text-muted text-center py-3">No purchase bills with payment details yet.</div>}
          {d?.ledger.map((b) => (
            <div key={b.id} className="border rounded p-2 mb-2">
              <div className="d-flex justify-content-between align-items-start">
                <div>
                  <strong>{b.invoice_no || `Bill #${b.id}`}</strong> <span className={`badge badge-${b.status} ms-1`}>{b.status}</span>
                  <br />
                  <small className="text-muted">
                    {b.bill_date} · {b.payment_mode}
                  </small>
                </div>
                <div className="text-end">
                  <div className="fw-bold">{fc(b.total)}</div>
                  {b.balance > 0 ? <div className="balance-due small">Due: {fc(b.balance)}</div> : <div className="balance-clear small">Paid ✓</div>}
                </div>
              </div>
              {b.payments.length > 0 && (
                <div className="mt-1 pt-1 border-top">
                  {b.payments.map((p) => (
                    <div key={p.id} className="d-flex justify-content-between small text-muted">
                      <span>
                        {p.mode} · {(p.paid_at || "").slice(0, 10)}
                        {p.note ? ` · ${p.note}` : ""}
                      </span>
                      <span>{fc(p.amount)}</span>
                    </div>
                  ))}
                </div>
              )}
              {shown === b.id && (
                <div className="mt-1 pt-1 border-top small">
                  {b.items.map((l) => (
                    <div key={l.id} className="d-flex justify-content-between text-muted">
                      <span>
                        {l.product_name} {l.batch_no ? `· ${l.batch_no}` : ""} · {l.quantity}
                        {l.free_qty ? `+${l.free_qty}` : ""} × {fc(l.purchase_cost)}
                        {l.discount_percent ? ` · ${l.discount_percent}% disc` : ""}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              <div className="mt-1">
                {b.balance > 0 && canPay && (
                  <button type="button" className="btn btn-sm btn-outline-success me-1" onClick={() => setPay({ id: b.id, invoice_no: b.invoice_no, balance: b.balance })}>
                    Record Payment ({fc(b.balance)} due)
                  </button>
                )}
                <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => setShown(shown === b.id ? null : b.id)}>
                  {shown === b.id ? "Hide items" : "View items"}
                </button>
              </div>
            </div>
          ))}
        </div>
      </Modal>
      {pay && <PurchasePaymentModal bill={pay} onClose={() => setPay(null)} />}
    </>
  );
}
