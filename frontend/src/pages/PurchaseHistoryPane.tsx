import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api } from "../lib/api";
import { fc } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { useProductsAll, useSuppliersAll } from "../lib/queries";
import PurchaseBillForm, { type PurchaseRow } from "./PurchaseBillForm";

// History -> Purchase history: one row per wholesaler bill (lines that share supplier + bill number + date; a purchase saved
// without a bill number is its own row). Edit opens Bill Entry with the saved lines; saving corrects stock and batches.
interface Bill { key: string; date: string; supplierId: number | null; invoiceNo: string; rows: PurchaseRow[]; total: number }
const PAGE = 25;

export default function PurchaseHistoryPane() {
  const { can } = useAuth();
  const canEdit = can("purchase.create");
  const q = useQuery({ queryKey: ["purchases", "list"], queryFn: () => api.get<{ purchases: PurchaseRow[] }>("/api/purchases") });
  useToastOnError(q);
  const products = useProductsAll();
  const suppliers = useSuppliersAll();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Bill | null>(null);

  const supName = (id: number | null) =>  suppliers.data?.suppliers.find((s) => s.id === id)?.agency_name ?? "—";
  const bills = useMemo<Bill[]>(() => {
    const m = new Map<string, Bill>();
    for (const r of q.data?.purchases ?? []) {
      const inv = (r.supplier_invoice_no || "").trim();
      const key = inv ? `${r.supplier_id ?? 0}|${inv.toLowerCase()}|${r.date ?? ""}` : `row|${r.id}`;
      const amount = (r.quantity || 0) * (r.purchase_cost || 0) * (1 - (r.discount_percent || 0) / 100) * (1 + (r.gst_percent || 0) / 100);
      const b = m.get(key);
      if (b) { b.rows.push(r); b.total += amount; }
      else m.set(key, { key, date: r.date ?? "", supplierId: r.supplier_id, invoiceNo: inv, rows: [r], total: amount });
    }
    return [...m.values()];
  }, [q.data]);

  const term = search.trim().toLowerCase();
  const shown = bills.filter((b) => !term || b.invoiceNo.toLowerCase().includes(term) || supName(b.supplierId).toLowerCase().includes(term)
    || b.rows.some((r) => (r.product_name || "").toLowerCase().includes(term)));
  const pages = Math.max(1, Math.ceil(shown.length / PAGE));
  const slice = shown.slice((page - 1) * PAGE, page * PAGE);

  if (editing) {
    return (
      <div className="card-s p-3">
        <div className="d-flex align-items-center gap-2 mb-3">
          <h6 className="fw-bold mb-0">Edit purchase bill {editing.invoiceNo && <span className="badge bg-secondary ms-1">{editing.invoiceNo}</span>}</h6>
          <button type="button" className="btn btn-sm btn-outline-secondary ms-auto" onClick={() => setEditing(null)}>Cancel</button>
        </div>
        <PurchaseBillForm products={products.data?.products ?? []} suppliers={suppliers.data?.suppliers ?? []} purchases={[]}
          edit={{ ids: editing.rows.map((r) => r.id), supplierId: editing.supplierId, invoiceNo: editing.invoiceNo, date: editing.date, rows: editing.rows }}
          onDone={() => setEditing(null)} />
      </div>
    );
  }

  return (
    <div className="card-s p-3">
      <div className="d-flex flex-wrap gap-2 mb-3">
        <input className="form-control" style={{ maxWidth: 320 }} placeholder="Search bill no / supplier / medicine…" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} />
      </div>
      <div className="table-responsive"><table className="table table-sm align-middle">
        <thead><tr><th>Date</th><th>Supplier</th><th>Bill no</th><th>Items</th><th className="text-end">Amount (approx.)</th><th className="text-center">Actions</th></tr></thead>
        <tbody>
          {slice.map((b) => (
            <tr key={b.key}>
              <td>{b.date}</td>
              <td>{supName(b.supplierId)}</td>
              <td className="fw-semibold">{b.invoiceNo || "—"}</td>
              <td><small>{b.rows.length} line(s): {b.rows.slice(0, 3).map((r) => r.product_name).join(", ")}{b.rows.length > 3 ? "…" : ""}</small></td>
              <td className="text-end">{fc(Math.round(b.total))}</td>
              <td className="text-center">{canEdit && <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => setEditing(b)}>Edit</button>}</td>
            </tr>))}
          {q.isSuccess && !slice.length && <tr><td colSpan={6} className="text-center text-muted py-4">No purchase bills found.</td></tr>}
        </tbody>
      </table></div>
      <div className="d-flex align-items-center gap-2">
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Prev</button>
        <span className="small text-muted">Page {page} of {pages} · {shown.length} bills</span>
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </div>
  );
}
