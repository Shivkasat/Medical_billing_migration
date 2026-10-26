import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api } from "../lib/api";
import { plainDateParams, useDateFilter } from "../lib/dateFilter";
import { fc, r2 } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import type { PurchaseBillRow } from "../lib/purchaseBills";
import { useProductsAll, useSuppliersAll } from "../lib/queries";
import DateFilterControls from "../ui/DateFilterControls";
import PurchasePaymentModal from "../ui/PurchasePaymentModal";
import PurchaseBillForm, { type PurchaseRow } from "./PurchaseBillForm";

// History -> Purchase history: one row per wholesaler bill. Same date filter as Sales history (default Today; the date is the BILL date).
// A bill saved with a payment mode has a header (total / paid / status / balance, Pay button); older bills (no header) show "—".
// Edit opens Bill Entry with the saved lines; saving corrects stock and batches.
interface Bill { key: string; date: string; supplierId: number | null; invoiceNo: string; rows: PurchaseRow[]; total: number; header: PurchaseBillRow | null }
const PAGE = 25;

export default function PurchaseHistoryPane() {
  const { can } = useAuth();
  const canEdit = can("purchase.create");
  const df = useDateFilter("today");
  const { preset, setPreset, range } = df;
  const qs = plainDateParams(range).toString();
  const q = useQuery({
    queryKey: ["purchases", "list", range.from, range.to],
    queryFn: () => api.get<{ purchases: PurchaseRow[] }>(qs ? `/api/purchases?${qs}` : "/api/purchases"),
  });
  const heads = useQuery({
    queryKey: ["purchase-bills", "list", range.from, range.to],
    queryFn: () => api.get<{ bills: PurchaseBillRow[] }>(qs ? `/api/purchase-bills?${qs}` : "/api/purchase-bills"),
  });
  useToastOnError(q);
  useToastOnError(heads);
  const products = useProductsAll();
  const suppliers = useSuppliersAll();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Bill | null>(null);
  const [pay, setPay] = useState<{ id: number; invoice_no: string | null; balance: number } | null>(null);

  const supName = (id: number | null) => suppliers.data?.suppliers.find((s) => s.id === id)?.agency_name ?? "—";
  const bills = useMemo<Bill[]>(() => {
    const headById = new Map((heads.data?.bills ?? []).map((h) => [h.id, h]));
    const m = new Map<string, Bill>();
    for (const r of q.data?.purchases ?? []) {
      const inv = (r.supplier_invoice_no || "").trim();
      const key = r.bill_id ? `bill|${r.bill_id}` : inv ? `${r.supplier_id ?? 0}|${inv.toLowerCase()}|${r.date ?? ""}` : `row|${r.id}`;
      const amount = (r.quantity || 0) * (r.purchase_cost || 0) * (1 - (r.discount_percent || 0) / 100) * (1 + (r.gst_percent || 0) / 100);
      const b = m.get(key);
      if (b) { b.rows.push(r); b.total += amount; }
      else m.set(key, { key, date: r.date ?? "", supplierId: r.supplier_id, invoiceNo: inv, rows: [r], total: amount, header: r.bill_id ? headById.get(r.bill_id) ?? null : null });
    }
    return [...m.values()];
  }, [q.data, heads.data]);

  const term = search.trim().toLowerCase();
  const shown = bills.filter((b) => !term || b.invoiceNo.toLowerCase().includes(term) || supName(b.supplierId).toLowerCase().includes(term)
    || b.rows.some((r) => (r.product_name || "").toLowerCase().includes(term)));
  const pages = Math.max(1, Math.ceil(shown.length / PAGE));
  const slice = shown.slice((page - 1) * PAGE, page * PAGE);
  const amountOf = (b: Bill) => (b.header ? b.header.total : Math.round(b.total));
  const sum = r2(shown.reduce((s, b) => s + amountOf(b), 0));
  const due = r2(shown.reduce((s, b) => s + (b.header ? b.header.balance : 0), 0));
  const filtered = preset !== "all" || term !== "";
  const done = q.isSuccess && heads.isSuccess;

  if (editing) {
    return (
      <div className="card-s p-3">
        <div className="d-flex align-items-center gap-2 mb-3">
          <h6 className="fw-bold mb-0">Edit purchase bill {editing.invoiceNo && <span className="badge bg-secondary ms-1">{editing.invoiceNo}</span>}</h6>
          <button type="button" className="btn btn-sm btn-outline-secondary ms-auto" onClick={() => setEditing(null)}>Cancel</button>
        </div>
        <PurchaseBillForm products={products.data?.products ?? []} suppliers={suppliers.data?.suppliers ?? []} purchases={[]}
          edit={{ ids: editing.rows.map((r) => r.id), supplierId: editing.supplierId, invoiceNo: editing.invoiceNo, date: editing.date, rows: editing.rows, bill: editing.header }}
          onDone={() => setEditing(null)} />
      </div>
    );
  }

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-center">
          <div className="col-12 col-md-5"><h6 className="fw-bold mb-0">Purchase History</h6></div>
          <div className="col-12 col-md-7">
            <input className="form-control" placeholder="Search bill no / supplier / medicine…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
          </div>
        </div>
        <div className="row g-2 align-items-center mt-1">
          <DateFilterControls f={{ ...df, pickPreset: (p) => { df.pickPreset(p); setPage(1); } }} />
          {done && (
            <div className="col text-muted small text-md-end">
              {shown.length} {shown.length === 1 ? "bill" : "bills"} · {fc(sum)}{due > 0 && <> · due <span className="balance-due">{fc(due)}</span></>}
            </div>
          )}
        </div>
      </div>
      <div className="card-s p-3">
        <div className="table-responsive"><table className="table table-sm align-middle">
          <thead><tr><th>Date</th><th>Supplier</th><th>Bill no</th><th>Items</th><th className="text-end">Amount</th><th className="text-end">Paid</th><th>Status</th><th className="text-end">Balance</th><th className="text-center">Actions</th></tr></thead>
          <tbody>
            {slice.map((b) => (
              <tr key={b.key}>
                <td>{b.date}</td>
                <td>{supName(b.supplierId)}</td>
                <td className="fw-semibold">{b.invoiceNo || "—"}</td>
                <td><small>{b.rows.length} line(s): {b.rows.slice(0, 3).map((r) => r.product_name).join(", ")}{b.rows.length > 3 ? "…" : ""}</small></td>
                <td className="text-end">{fc(amountOf(b))}</td>
                <td className="text-end">{b.header ? fc(b.header.amount_paid) : "—"}</td>
                <td>{b.header ? <span className={`badge badge-${b.header.status}`}>{b.header.status}</span> : <small className="text-muted" title="Saved before payment tracking">—</small>}</td>
                <td className={`text-end ${b.header && b.header.balance > 0 ? "balance-due" : "balance-clear"}`}>{b.header && b.header.balance > 0 ? fc(b.header.balance) : "—"}</td>
                <td className="text-center" style={{ whiteSpace: "nowrap" }}>
                  {canEdit && <button type="button" className="btn btn-sm btn-outline-primary me-1" onClick={() => setEditing(b)}>Edit</button>}
                  {canEdit && b.header && b.header.balance > 0 && (
                    <button type="button" className="btn btn-sm btn-outline-success" onClick={() => setPay({ id: b.header!.id, invoice_no: b.header!.invoice_no, balance: b.header!.balance })}>Pay</button>
                  )}
                </td>
              </tr>))}
          </tbody>
        </table></div>
        {done && !slice.length && (
          <div className="text-center text-muted py-4">
            {filtered ? "No purchase bills found for this filter." : "No purchase bills found."}
            {preset !== "all" && <div className="mt-2"><button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => setPreset("all")}>Show all dates</button></div>}
          </div>
        )}
        <div className="d-flex align-items-center gap-2">
          <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
          <span className="small text-muted">Page {page} of {pages} · {shown.length} bills</span>
          <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      </div>
      {pay && <PurchasePaymentModal bill={pay} onClose={() => setPay(null)} />}
    </>
  );
}
