import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, waPhone } from "../lib/format";
import { loadExpiryPrefs, saveExpiryPrefs } from "../lib/expiryPrefs";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { useSuppliersAll } from "../lib/queries";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Reports > Expiry. The window (any number of days), the colour bands and the supplier filter are the shop's own choice,
// nothing is hard-coded. "By supplier" turns the list into a ready return list per supplier: copy it, send it on WhatsApp
// (opens the pharmacist's own chat, free) or download it as CSV. Logging the actual return still happens one batch at a
// time through the Return button (it changes stock, so it is never done in bulk by accident).
interface ExpiryBatch {
  id: number;
  product_id: number;
  supplier_id: number | null;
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
  expired_count: number;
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
interface Group {
  key: string;
  name: string;
  mobile: string | null;
  rows: ExpiryBatch[];
  value: number;
}

const PRESETS = [30, 60, 90, 180, 365];
const NO_SUPPLIER = "No supplier recorded";

function parseWhole(text: string, min: number, max: number): number | null {
  const t = text.trim();
  if (!/^\d+$/.test(t)) return null;
  const n = Number(t);
  return n >= min && n <= max ? n : null;
}

function listText(name: string, rows: ExpiryBatch[]): string {
  const lines = rows.map((b, i) => `${i + 1}. ${b.product_name ?? "-"} | Batch ${b.batch_no} | Exp ${b.expiry_date ?? "-"} | Qty ${b.qty_remaining} | ${fc(b.value)}`);
  const total = rows.reduce((s, b) => s + b.value, 0);
  return `Return / replacement request\nTo: ${name}\n\n${lines.join("\n")}\n\nTotal value: ${fc(total)}\nPlease arrange pickup / credit note. Thank you.`;
}

function csvCell(v: unknown, isText = false): string {
  let s = String(v ?? "");
  if (isText && /^[=+\-@]/.test(s)) s = "'" + s; // stop spreadsheet formulas in product / supplier names
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function downloadCsv(filename: string, rows: { supplier: string; b: ExpiryBatch }[]) {
  const head = ["Supplier", "Product", "Batch", "Expiry", "Days left", "Qty", "Value", "Status"];
  const body = rows.map(({ supplier, b }) =>
    [csvCell(supplier, true), csvCell(b.product_name, true), csvCell(b.batch_no, true), csvCell(b.expiry_date), csvCell(b.days_left), csvCell(b.qty_remaining), csvCell(b.value), csvCell(b.status)].join(","),
  );
  const blob = new Blob(["﻿" + [head.join(","), ...body].join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function statusCell(b: ExpiryBatch) {
  const cls = b.status === "expired" ? "text-danger fw-bold" : b.status === "critical" ? "text-danger" : b.status === "warning" ? "text-warning" : "text-muted";
  const label = b.status === "expired" ? `Expired ${Math.abs(b.days_left)}d ago` : `${b.days_left}d left`;
  return <td className={cls}>{label}</td>;
}

function BatchTable({ rows, canReturn, onReturn, supplierName }: { rows: ExpiryBatch[]; canReturn: boolean; onReturn: (b: ExpiryBatch) => void; supplierName?: (b: ExpiryBatch) => string }) {
  return (
    <div className="table-responsive">
      <table className="table table-hover align-middle mb-0">
        <thead>
          <tr>
            <th>Product</th>
            {supplierName && <th>Supplier</th>}
            <th>Batch</th>
            <th>Expiry</th>
            <th>Days Left</th>
            <th>Qty</th>
            <th>Value</th>
            {canReturn && <th className="text-center">Action</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((b) => (
            <tr key={b.id}>
              <td className="fw-semibold">{b.product_name}</td>
              {supplierName && (
                <td>
                  <small>{supplierName(b)}</small>
                </td>
              )}
              <td>
                <small>{b.batch_no}</small>
              </td>
              <td>
                <small>{b.expiry_date || "-"}</small>
              </td>
              {statusCell(b)}
              <td>{b.qty_remaining}</td>
              <td>{fc(b.value)}</td>
              {canReturn && (
                <td className="text-center">
                  <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => onReturn(b)}>
                    Return
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function ExpiryPane() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const initial = useMemo(loadExpiryPrefs, []);
  const [daysText, setDaysText] = useState(String(initial.days));
  const [critText, setCritText] = useState(String(initial.critical));
  const [warnText, setWarnText] = useState(String(initial.warning));
  const [includeExpired, setIncludeExpired] = useState(initial.includeExpired);
  const [supplier, setSupplier] = useState(""); // "" = all, "none" = no supplier, else a supplier id
  const [view, setView] = useState<"list" | "supplier">("list");
  const [ret, setRet] = useState<ExpiryBatch | null>(null);

  const days = parseWhole(daysText, 1, 730);
  const crit = parseWhole(critText, 0, 730);
  const warn = parseWhole(warnText, 0, 730);
  const valid = days !== null && crit !== null && warn !== null;

  useEffect(() => {
    if (days !== null && crit !== null && warn !== null) saveExpiryPrefs({ days, critical: crit, warning: Math.max(crit, warn), includeExpired });
  }, [days, crit, warn, includeExpired]);

  const qs =
    days !== null && crit !== null && warn !== null
      ? new URLSearchParams({ days: String(days), critical_days: String(crit), warning_days: String(warn), include_expired: includeExpired ? "1" : "0", ...(supplier ? { supplier_id: supplier } : {}) }).toString()
      : "";
  const debouncedQs = useDebounced(qs, 350);

  const suppliersQ = useSuppliersAll();
  const expiry = useQuery({
    queryKey: ["reports", "expiry", debouncedQs],
    queryFn: () => api.get<ExpiryResponse>(`/api/reports/expiring-stock?${debouncedQs}`),
    enabled: debouncedQs !== "",
  });
  const returns = useQuery({
    queryKey: ["purchase-returns"],
    queryFn: () => api.get<{ returns: PurchaseReturn[] }>("/api/purchase-returns"),
    enabled: can("purchase.view"), // the endpoint needs it
  });
  useToastOnError(expiry);
  useToastOnError(returns);

  const suppliers = suppliersQ.data?.suppliers;
  const supplierById = useMemo(() => new Map((suppliers ?? []).map((s) => [s.id, s])), [suppliers]);
  const nameOf = (b: ExpiryBatch) => (b.supplier_id == null ? NO_SUPPLIER : (supplierById.get(b.supplier_id)?.agency_name ?? `Supplier #${b.supplier_id}`));

  const rows = expiry.data?.report;
  const canReturn = can("purchase.return");

  const groups = useMemo<Group[]>(() => {
    const m = new Map<string, Group>();
    for (const b of rows ?? []) {
      const key = b.supplier_id == null ? "none" : String(b.supplier_id);
      let g = m.get(key);
      if (!g) {
        const s = b.supplier_id == null ? undefined : supplierById.get(b.supplier_id);
        g = { key, name: b.supplier_id == null ? NO_SUPPLIER : (s?.agency_name ?? `Supplier #${b.supplier_id}`), mobile: s?.mobile ?? null, rows: [], value: 0 };
        m.set(key, g);
      }
      g.rows.push(b);
      g.value += b.value;
    }
    return [...m.values()].sort((a, b) => b.value - a.value);
  }, [rows, supplierById]);

  async function copyList(g: Group) {
    try {
      await navigator.clipboard.writeText(listText(g.name, g.rows));
      toast("List copied.");
    } catch {
      toast("Could not copy. Use the WhatsApp or CSV button instead.", "error");
    }
  }

  function sendList(g: Group) {
    const phone = waPhone(g.mobile);
    if (!phone) {
      toast("This supplier has no mobile number saved. Add it in Suppliers, or use Copy list.", "error");
      return;
    }
    window.open(`https://wa.me/${phone}?text=${encodeURIComponent(listText(g.name, g.rows))}`, "_blank");
  }

  const stamp = new Date().toISOString().slice(0, 10);

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="row g-2 align-items-end">
          <div className="col-12 col-lg-auto">
            <label className="form-label mb-1 small" htmlFor="expiryDays">
              Show batches expiring within (days)
            </label>
            <div className="d-flex flex-wrap gap-1 align-items-center">
              <input id="expiryDays" type="number" min={1} max={730} className={`form-control form-control-sm${days === null ? " is-invalid" : ""}`} style={{ width: 90 }} value={daysText} onChange={(e) => setDaysText(e.target.value)} />
              {PRESETS.map((p) => (
                <button key={p} type="button" className={`btn btn-sm ${days === p ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setDaysText(String(p))}>
                  {p}
                </button>
              ))}
            </div>
          </div>
          <div className="col-6 col-lg-auto">
            <label className="form-label mb-1 small" htmlFor="expirySupplier">
              Supplier
            </label>
            <select id="expirySupplier" className="form-select form-select-sm" value={supplier} onChange={(e) => setSupplier(e.target.value)}>
              <option value="">All suppliers</option>
              <option value="none">{NO_SUPPLIER}</option>
              {suppliers?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.agency_name}
                </option>
              ))}
            </select>
          </div>
          <div className="col-6 col-lg-auto">
            <div className="form-check mb-1">
              <input id="expiryIncludeExpired" type="checkbox" className="form-check-input" checked={includeExpired} onChange={(e) => setIncludeExpired(e.target.checked)} />
              <label className="form-check-label small" htmlFor="expiryIncludeExpired">
                Include already expired
              </label>
            </div>
          </div>
          <div className="col-12 col-lg-auto ms-lg-auto">
            <div className="btn-group btn-group-sm" role="group" aria-label="View">
              <button type="button" className={`btn ${view === "list" ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setView("list")}>
                All batches
              </button>
              <button type="button" className={`btn ${view === "supplier" ? "btn-brand" : "btn-outline-secondary"}`} onClick={() => setView("supplier")}>
                By supplier (return list)
              </button>
            </div>
          </div>
        </div>
        <div className="row g-2 align-items-end mt-1">
          <div className="col-auto">
            <label className="form-label mb-1 small" htmlFor="expiryCrit">
              Red when days left ≤
            </label>
            <input id="expiryCrit" type="number" min={0} max={730} className={`form-control form-control-sm${crit === null ? " is-invalid" : ""}`} style={{ width: 80 }} value={critText} onChange={(e) => setCritText(e.target.value)} />
          </div>
          <div className="col-auto">
            <label className="form-label mb-1 small" htmlFor="expiryWarn">
              Orange when days left ≤
            </label>
            <input id="expiryWarn" type="number" min={0} max={730} className={`form-control form-control-sm${warn === null ? " is-invalid" : ""}`} style={{ width: 80 }} value={warnText} onChange={(e) => setWarnText(e.target.value)} />
          </div>
          <div className="col-auto small text-muted pb-1">Grey after that. Your choice is remembered on this computer and used by the Dashboard card too.</div>
        </div>
        {!valid && <div className="text-danger small mt-2">Enter whole numbers: window 1–730 days, colour limits 0–730.</div>}
      </div>

      <div className="d-flex flex-wrap gap-3 align-items-center mb-2">
        <span className="text-muted small">
          Batches: <strong>{rows?.length ?? 0}</strong>
        </span>
        <span className="text-muted small">
          Total value at risk: <strong>{fc(expiry.data?.total_value)}</strong>
        </span>
        <span className="text-muted small">
          Already expired: <strong>{expiry.data?.expired_count ?? 0}</strong>
        </span>
        <button type="button" className="btn btn-sm btn-outline-secondary ms-auto" disabled={!rows || rows.length === 0} onClick={() => rows && downloadCsv(`expiry-list-${stamp}.csv`, rows.map((b) => ({ supplier: nameOf(b), b })))}>
          Download CSV
        </button>
      </div>

      {view === "list" ? (
        <div className="card-s p-3">
          <BatchTable rows={rows ?? []} canReturn={canReturn} onReturn={setRet} supplierName={nameOf} />
          {rows && rows.length === 0 && <div className="text-muted text-center py-3">Nothing expiring in this window. 🎉</div>}
        </div>
      ) : (
        <>
          {groups.map((g) => (
            <div className="card-s p-3 mb-3" key={g.key}>
              <div className="d-flex flex-wrap gap-2 align-items-center mb-2">
                <div>
                  <h6 className="fw-bold mb-0">{g.name}</h6>
                  <small className="text-muted">
                    {g.rows.length} batch{g.rows.length === 1 ? "" : "es"} · {fc(g.value)}
                    {g.mobile ? ` · ${g.mobile}` : ""}
                  </small>
                </div>
                <div className="ms-auto d-flex flex-wrap gap-1">
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => void copyList(g)}>
                    Copy list
                  </button>
                  <button type="button" className="btn btn-sm btn-success" onClick={() => sendList(g)} title="Opens your WhatsApp with the list ready; you press Send">
                    WhatsApp
                  </button>
                  <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => downloadCsv(`return-${g.name.replace(/[^\w-]+/g, "_")}-${stamp}.csv`, g.rows.map((b) => ({ supplier: g.name, b })))}>
                    CSV
                  </button>
                </div>
              </div>
              <BatchTable rows={g.rows} canReturn={canReturn} onReturn={setRet} />
            </div>
          ))}
          {rows && rows.length === 0 && <div className="card-s p-3 text-muted text-center py-3">Nothing expiring in this window. 🎉</div>}
        </>
      )}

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
              queryClient.invalidateQueries({ queryKey: ["dashboard"] }),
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
