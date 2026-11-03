import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, todayStr } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import ConfirmDeleteModal from "../ui/ConfirmDeleteModal";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import { DateRange, Pager, usePaging, useResetPage, validSpan, type PageInfo, type Span } from "./ReportControls";

// Expenses tab (module 5). API: routers/expenses.py (definitions: backend/app/core/expenses.py). Shop spending that is NOT stock
// (rent, salary, electricity...). It feeds Net Profit in Reports > Profit. Stock purchases belong in Purchases, not here, or they
// would be counted twice. View = expense.view, Add = expense.create, Edit = expense.edit, Delete = expense.delete.
interface Expense {
  id: number;
  expense_date: string;
  category: string;
  amount: number;
  payment_mode: string;
  note: string;
  created_by: string;
}
interface Data extends PageInfo {
  rows: Expense[];
  summary: { amount: number; count: number; by_category: { category: string; amount: number; count: number }[] };
}
interface Cats {
  categories: string[];
  modes: string[];
}
interface FormState {
  id: number | null; // null = Add
  expense_date: string;
  category: string;
  amount: string;
  payment_mode: string;
  note: string;
}

const emptyForm = (): FormState => ({ id: null, expense_date: todayStr(), category: "", amount: "", payment_mode: "Cash", note: "" });
const dShort = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

export default function ExpensesPage() {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [span, setSpan] = useState<Span>({ from: todayStr().slice(0, 8) + "01", to: todayStr() }); // this month
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const text = useDebounced(search.trim());
  const { page, setPage, pageSize, setPageSize } = usePaging();
  useResetPage(setPage, [span.from, span.to, category, text, pageSize]);
  const [form, setForm] = useState<FormState | null>(null);
  const [saving, setSaving] = useState(false);
  const [del, setDel] = useState<Expense | null>(null);
  const [deleting, setDeleting] = useState(false);

  const params = new URLSearchParams();
  if (span.from) params.set("date_from", span.from);
  if (span.to) params.set("date_to", span.to);
  if (category) params.set("category", category);
  if (text) params.set("q", text);
  const exportQs = params.toString();
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  const q = useQuery({
    queryKey: ["expenses", params.toString()],
    queryFn: () => api.get<Data>(`/api/expenses?${params.toString()}`),
    enabled: validSpan(span),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);
  const cats = useQuery({ queryKey: ["expense-categories"], queryFn: () => api.get<Cats>("/api/expenses/categories") });
  const d = q.data;
  const s = d?.summary;
  const rows = d?.rows ?? [];
  const top = s?.by_category[0];

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ["expenses"] });
    await queryClient.invalidateQueries({ queryKey: ["expense-categories"] });
    await queryClient.invalidateQueries({ queryKey: ["reports"] }); // Net Profit changed
  }

  async function onSave() {
    if (!form) return;
    setSaving(true);
    try {
      const payload = { expense_date: form.expense_date, category: form.category, amount: form.amount, payment_mode: form.payment_mode, note: form.note };
      if (form.id !== null) {
        await api.put(`/api/expenses/${form.id}`, payload);
        toast("Expense updated.");
      } else {
        await api.post("/api/expenses", payload);
        toast("Expense added.");
      }
      setForm(null);
      await refresh();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  }

  async function onConfirmDelete() {
    if (!del) return;
    setDeleting(true);
    try {
      await api.delete(`/api/expenses/${del.id}`);
      toast("Expense deleted.");
      setDel(null);
      await refresh();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(false);
    }
  }

  const set = (k: keyof FormState) => (e: { target: { value: string } }) => setForm((f) => (f ? { ...f, [k]: e.target.value } : f));

  return (
    <>
      <div className="card-s p-3 mb-3">
        <div className="d-flex flex-wrap align-items-end gap-2">
          <h6 className="fw-bold mb-0 me-2 align-self-center">Expenses</h6>
          <DateRange value={span} onChange={setSpan} />
          <select className="form-select form-select-sm" style={{ width: "auto" }} aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {cats.data?.categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <input type="search" className="form-control form-control-sm" style={{ maxWidth: 200 }} placeholder="Search note…" aria-label="Search expenses" value={search} onChange={(e) => setSearch(e.target.value)} />
          <div className="d-flex gap-2 ms-auto">
            <a className={`btn btn-sm btn-outline-secondary${validSpan(span) ? "" : " disabled"}`} href={`/api/expenses/export?${exportQs}`}>
              CSV
            </a>
            {can("expense.create") && (
              <button type="button" className="btn btn-sm btn-brand" onClick={() => setForm(emptyForm())}>
                + Add expense
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="row g-2 mb-3">
        <div className="col-6 col-md-4">
          <div className="stat-card bg-g5">
            <div className="lbl">Total spent</div>
            <h3 style={{ fontSize: "1.15rem" }}>{fc(s?.amount)}</h3>
            <div className="small opacity-75">{s?.count ?? 0} entries</div>
          </div>
        </div>
        <div className="col-6 col-md-4">
          <div className="stat-card bg-g3">
            <div className="lbl">Biggest category</div>
            <h3 style={{ fontSize: "1.15rem" }}>{top ? top.category : "-"}</h3>
            <div className="small opacity-75">{top ? fc(top.amount) : "no expenses"}</div>
          </div>
        </div>
        <div className="col-12 col-md-4">
          <div className="card-s p-2 h-100">
            {s?.by_category.slice(0, 5).map((c) => (
              <div key={c.category} className="d-flex align-items-center gap-2 small mb-1">
                <span style={{ width: 120 }} className="text-truncate">
                  {c.category}
                </span>
                <div className="flex-grow-1 bg-light rounded" style={{ height: 8 }}>
                  <div className="bg-danger rounded" style={{ height: 8, width: `${s.amount ? Math.max(2, (c.amount / s.amount) * 100) : 0}%` }} />
                </div>
                <span>{fc(c.amount)}</span>
              </div>
            ))}
            {s && s.by_category.length === 0 && <div className="text-muted small text-center py-2">Nothing yet.</div>}
          </div>
        </div>
      </div>

      <div className="card-s p-3">
        <div className="table-responsive">
          <table className="table table-hover align-middle mb-0">
            <thead>
              <tr>
                <th>Date</th>
                <th>Category</th>
                <th>Note</th>
                <th>Paid by</th>
                <th className="text-end">Amount</th>
                <th className="text-center">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((e) => (
                <tr key={e.id}>
                  <td>{dShort(e.expense_date)}</td>
                  <td className="fw-semibold">{e.category}</td>
                  <td>
                    {e.note || "-"}
                    {e.created_by && <small className="text-muted d-block">added by {e.created_by}</small>}
                  </td>
                  <td>{e.payment_mode}</td>
                  <td className="text-end fw-semibold">{fc(e.amount)}</td>
                  <td className="text-center text-nowrap">
                    {can("expense.edit") && (
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-primary me-1"
                        onClick={() => setForm({ id: e.id, expense_date: e.expense_date, category: e.category, amount: String(e.amount), payment_mode: e.payment_mode, note: e.note })}
                      >
                        Edit
                      </button>
                    )}
                    {can("expense.delete") && (
                      <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => setDel(e)}>
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {q.isSuccess && rows.length === 0 && <div className="text-muted text-center py-4">{text || category ? "No expenses match these filters." : "No expenses in this period."}</div>}
        <Pager info={d} noun="expenses" onPage={setPage} onPageSize={setPageSize} />
        <small className="text-muted d-block mt-2">
          Enter money you spend on the shop itself (rent, salary, electricity, transport...). Do not enter stock you buy for resale: that is recorded in Purchases and is already
          counted when the goods are sold. Expenses reduce Net Profit in Reports &gt; Profit.
        </small>
      </div>

      {form && (
        <Modal
          title={form.id !== null ? "Edit Expense" : "Add Expense"}
          onClose={() => setForm(null)}
          footer={
            <>
              <button type="button" className="btn btn-secondary" onClick={() => setForm(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-brand" onClick={onSave} disabled={saving}>
                Save
              </button>
            </>
          }
        >
          <div className="modal-body">
            <form onSubmit={(e) => e.preventDefault()}>
              <div className="row g-2 mb-2">
                <Field id="expDate" label="Date *" type="date" wrap="col-6" value={form.expense_date} onChange={set("expense_date")} />
                <Field id="expAmount" label="Amount (₹) *" type="number" min="0" step="0.01" inputMode="decimal" wrap="col-6" value={form.amount} onChange={set("amount")} />
              </div>
              <div className="row g-2 mb-2">
                <Field id="expCategory" label="Category *" list="expCategoryList" wrap="col-6" value={form.category} onChange={set("category")} />
                <div className="col-6">
                  <label className="form-label" htmlFor="expMode">
                    Paid by
                  </label>
                  <select id="expMode" className="form-select" value={form.payment_mode} onChange={set("payment_mode")}>
                    {(cats.data?.modes ?? ["Cash", "UPI", "Card", "Bank Transfer", "Cheque", "Other"]).map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <datalist id="expCategoryList">
                {cats.data?.categories.map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
              <Field id="expNote" label="Note" wrap="mb-2" as="textarea" rows={2} value={form.note} onChange={set("note")} />
              <small className="text-muted">Not for stock bought for resale: use Purchases for that.</small>
            </form>
          </div>
        </Modal>
      )}

      {del && <ConfirmDeleteModal name={`${del.category} ${fc(del.amount)} (${dShort(del.expense_date)})`} busy={deleting} onConfirm={onConfirmDelete} onClose={() => setDel(null)} />}
    </>
  );
}
