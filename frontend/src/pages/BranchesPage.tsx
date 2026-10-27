import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useBranch, type BranchInfo, type BranchList } from "../branch/BranchContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";

// Owner-only screen (D37 / D38): branches of THIS shop, who works where, per-branch summary, and stock transfers between
// branches. Backend: routers/branches.py (owner-only writes) + routers/stock_transfers.py. A branch is never deleted —
// "Deactivate" keeps its history. The branch limit is set by ShivBilling (Super Admin), shown here as used / max.

interface Summary {
  branch: BranchInfo;
  today: { bills: number; total: number };
  month: { bills: number; total: number };
  all_time: { bills: number; total: number };
}
interface UserRow {
  id: number;
  name: string;
  username: string;
  status: string;
  assigned: boolean;
}
interface Transfer {
  id: number;
  from_branch: string | null;
  to_branch: string | null;
  product_name: string;
  quantity: number;
  note: string | null;
  created_by: string | null;
  created_at: string | null;
}
interface ProductLite {
  id: number;
  name: string;
}

export default function BranchesPage() {
  const toast = useToast();
  const qc = useQueryClient();
  const { active } = useBranch();
  const list = useQuery({ queryKey: ["branches", "list"], queryFn: () => api.get<BranchList>("/api/branches") });
  useToastOnError(list);
  const [form, setForm] = useState<{ id: number | null; name: string; code: string; address: string; phone: string } | null>(null);
  const [users, setUsers] = useState<{ branch: BranchInfo; rows: UserRow[] } | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [busy, setBusy] = useState(false);

  const branches = list.data?.branches ?? [];
  const limit = list.data?.limit;
  const atLimit = !!limit && limit.used >= limit.max;
  const refresh = () => qc.invalidateQueries({ queryKey: ["branches"] });

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      const r = (await fn()) as { message?: string } | undefined;
      if (r?.message) toast(r.message, "success");
      await refresh();
      return true;
    } catch (e) {
      toast(errorMessage(e), "error");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!form) return;
    const body = { name: form.name, code: form.code, address: form.address, phone: form.phone };
    const ok = await run(() => (form.id ? api.put(`/api/branches/${form.id}`, body) : api.post("/api/branches", body)));
    if (ok) setForm(null);
  }

  async function openUsers(b: BranchInfo) {
    try {
      const r = await api.get<{ users: UserRow[] }>(`/api/branches/${b.id}/users`);
      setUsers({ branch: b, rows: r.users });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  async function saveUsers() {
    if (!users) return;
    const ids = users.rows.filter((u) => u.assigned).map((u) => u.id);
    const ok = await run(() => api.put(`/api/branches/${users.branch.id}/users`, { user_ids: ids }));
    if (ok) setUsers(null);
  }

  async function openSummary(b: BranchInfo) {
    try {
      setSummary(await api.get<Summary>(`/api/branches/${b.id}/summary`));
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  return (
    <>
      <div className="d-flex align-items-center flex-wrap gap-2 mb-3">
        <h5 className="mb-0">Branches</h5>
        {limit && (
          <span className={`badge ${atLimit ? "text-bg-warning" : "text-bg-secondary"}`} title="Active branches / allowed by your plan">
            {limit.used} / {limit.max} active
          </span>
        )}
        <div className="ms-auto">
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={atLimit}
            title={atLimit ? "Branch limit reached. Ask ShivBilling support to raise it." : ""}
            onClick={() => setForm({ id: null, name: "", code: "", address: "", phone: "" })}
          >
            + Add branch
          </button>
        </div>
      </div>
      {atLimit && <div className="alert alert-warning py-2">Your branch limit is reached. Ask ShivBilling support to raise it.</div>}

      <div className="table-responsive">
        <table className="table table-sm align-middle">
          <thead>
            <tr>
              <th>Branch</th>
              <th>Address / phone</th>
              <th>Status</th>
              <th className="text-end">Staff</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {branches.map((b) => (
              <tr key={b.id} className={b.status === "active" ? "" : "text-muted"}>
                <td>
                  <strong>{b.name}</strong> <span className="text-muted small">({b.code})</span>
                  {b.is_default && <span className="badge text-bg-primary ms-1">Default</span>}
                  {active?.id === b.id && <span className="badge text-bg-success ms-1">Working here</span>}
                </td>
                <td className="small">
                  {b.address || "—"}
                  {b.phone ? ` · ${b.phone}` : ""}
                </td>
                <td>{b.status === "active" ? "Active" : "Inactive"}</td>
                <td className="text-end">{b.user_count ?? 0}</td>
                <td className="text-end text-nowrap">
                  <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => openSummary(b)}>
                    Summary
                  </button>
                  <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => setForm({ id: b.id, name: b.name, code: b.code, address: b.address ?? "", phone: b.phone ?? "" })}>
                    Edit
                  </button>
                  <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => openUsers(b)}>
                    Staff
                  </button>
                  {b.status === "active" && !b.is_default && (
                    <button type="button" className="btn btn-sm btn-outline-secondary me-1" disabled={busy} onClick={() => run(() => api.post(`/api/branches/${b.id}/make-default`))}>
                      Make default
                    </button>
                  )}
                  {b.status === "active" && !b.is_default && (
                    <button type="button" className="btn btn-sm btn-outline-danger" disabled={busy} onClick={() => window.confirm(`Deactivate ${b.name}? Its bills and stock history are kept.`) && run(() => api.post(`/api/branches/${b.id}/deactivate`))}>
                      Deactivate
                    </button>
                  )}
                  {b.status !== "active" && (
                    <button type="button" className="btn btn-sm btn-outline-success" disabled={busy || atLimit} onClick={() => run(() => api.post(`/api/branches/${b.id}/activate`))}>
                      Activate
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {list.isSuccess && branches.length === 0 && (
              <tr>
                <td colSpan={5} className="text-center text-muted py-3">
                  No branches yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <TransferCard branches={branches.filter((b) => b.status === "active")} onDone={refresh} />

      {form && (
        <Modal
          title={form.id ? "Edit branch" : "Add branch"}
          onClose={() => setForm(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setForm(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-primary" disabled={busy || !form.name.trim() || (!form.id && !form.code.trim())} onClick={save}>
                Save
              </button>
            </>
          }
        >
          <div className="modal-body">
            <Field id="br-name" wrap="mb-2" label="Branch name *" value={form.name} maxLength={120} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            {!form.id && <Field id="br-code" wrap="mb-2" label="Short code * (letters / digits, e.g. CIVIL)" value={form.code} maxLength={20} onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })} />}
            <Field id="br-addr" wrap="mb-2" as="textarea" rows={2} label="Address" value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} />
            <Field id="br-phone" wrap="mb-2" label="Phone" value={form.phone} maxLength={20} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          </div>
        </Modal>
      )}

      {users && (
        <Modal
          title={`Staff of ${users.branch.name}`}
          onClose={() => setUsers(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setUsers(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={saveUsers}>
                Save
              </button>
            </>
          }
        >
          <div className="modal-body">
            <p className="small text-muted">
              The owner can use every branch. An employee with no branch ticked anywhere works only in the default branch.
            </p>
            {users.rows.length === 0 && <p className="text-muted">No employees yet. Add them under Employees &amp; Roles.</p>}
            {users.rows.map((u) => (
              <div className="form-check" key={u.id}>
                <input
                  className="form-check-input"
                  type="checkbox"
                  id={`bu-${u.id}`}
                  checked={u.assigned}
                  onChange={(e) => setUsers({ ...users, rows: users.rows.map((r) => (r.id === u.id ? { ...r, assigned: e.target.checked } : r)) })}
                />
                <label className="form-check-label" htmlFor={`bu-${u.id}`}>
                  {u.name} <span className="text-muted small">@{u.username}{u.status !== "active" ? " (inactive)" : ""}</span>
                </label>
              </div>
            ))}
          </div>
        </Modal>
      )}

      {summary && (
        <Modal title={`${summary.branch.name} — sales`} onClose={() => setSummary(null)} footer={<button type="button" className="btn btn-secondary" onClick={() => setSummary(null)}>Close</button>}>
          <div className="modal-body">
            <table className="table table-sm mb-0">
              <thead>
                <tr>
                  <th />
                  <th className="text-end">Bills</th>
                  <th className="text-end">Amount</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["Today", summary.today],
                    ["This month", summary.month],
                    ["All time", summary.all_time],
                  ] as const
                ).map(([label, v]) => (
                  <tr key={label}>
                    <td>{label}</td>
                    <td className="text-end">{v.bills}</td>
                    <td className="text-end">{fc(v.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small text-muted mt-2 mb-0">Refund bills are counted with a minus sign.</p>
          </div>
        </Modal>
      )}
    </>
  );
}

function TransferCard({ branches, onDone }: { branches: BranchInfo[]; onDone: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [pid, setPid] = useState("");
  const [qty, setQty] = useState("1");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const products = useQuery({ queryKey: ["products", "transfer"], queryFn: () => api.get<{ products: ProductLite[] }>("/api/products") });
  const transfers = useQuery({ queryKey: ["stock-transfers"], queryFn: () => api.get<{ transfers: Transfer[] }>("/api/stock-transfers") });
  useToastOnError(transfers);

  async function submit() {
    setBusy(true);
    try {
      const r = await api.post<{ message: string }>("/api/stock-transfers", {
        from_branch_id: Number(from),
        to_branch_id: Number(to),
        product_id: Number(pid),
        quantity: Number(qty),
        note,
      });
      toast(r.message, "success");
      setQty("1");
      setNote("");
      await Promise.all([qc.invalidateQueries({ queryKey: ["stock-transfers"] }), qc.invalidateQueries({ queryKey: ["products"] }), onDone()]);
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setBusy(false);
    }
  }

  const valid = from && to && from !== to && pid && Number(qty) > 0 && Number.isInteger(Number(qty));
  return (
    <div className="card mt-4">
      <div className="card-header">Move stock between branches</div>
      <div className="card-body">
        {branches.length < 2 ? (
          <p className="text-muted mb-0">Add a second branch to move stock between branches.</p>
        ) : (
          <div className="row g-2 align-items-end">
            <div className="col-6 col-md-2">
              <label className="form-label" htmlFor="tr-from">From</label>
              <select id="tr-from" className="form-select" value={from} onChange={(e) => setFrom(e.target.value)}>
                <option value="">Select…</option>
                {branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
              </select>
            </div>
            <div className="col-6 col-md-2">
              <label className="form-label" htmlFor="tr-to">To</label>
              <select id="tr-to" className="form-select" value={to} onChange={(e) => setTo(e.target.value)}>
                <option value="">Select…</option>
                {branches.filter((b) => String(b.id) !== from).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
              </select>
            </div>
            <div className="col-12 col-md-3">
              <label className="form-label" htmlFor="tr-prod">Medicine</label>
              <select id="tr-prod" className="form-select" value={pid} onChange={(e) => setPid(e.target.value)}>
                <option value="">Select…</option>
                {(products.data?.products ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </div>
            <div className="col-4 col-md-1">
              <label className="form-label" htmlFor="tr-qty">Qty</label>
              <input id="tr-qty" className="form-control" type="number" min={1} value={qty} onChange={(e) => setQty(e.target.value)} />
            </div>
            <div className="col-8 col-md-3">
              <label className="form-label" htmlFor="tr-note">Note</label>
              <input id="tr-note" className="form-control" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
            <div className="col-12 col-md-1 d-grid">
              <button type="button" className="btn btn-primary" disabled={busy || !valid} onClick={submit}>Move</button>
            </div>
          </div>
        )}
        {(transfers.data?.transfers.length ?? 0) > 0 && (
          <div className="table-responsive mt-3">
            <table className="table table-sm mb-0">
              <thead>
                <tr><th>When</th><th>Medicine</th><th className="text-end">Qty</th><th>From → To</th><th>By</th><th>Note</th></tr>
              </thead>
              <tbody>
                {transfers.data!.transfers.map((t) => (
                  <tr key={t.id}>
                    <td>{fmtDT(t.created_at)}</td>
                    <td>{t.product_name}</td>
                    <td className="text-end">{t.quantity}</td>
                    <td>{t.from_branch ?? "—"} → {t.to_branch ?? "—"}</td>
                    <td>{t.created_by ?? ""}</td>
                    <td>{t.note ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
