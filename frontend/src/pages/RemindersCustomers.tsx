import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT } from "../lib/format";
import { useDebounced, useToastOnError } from "../lib/hooks";
import { newKey, qs, type CustRow, type Estimate, type Totals } from "../lib/reminders";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import { Empty, Pager } from "./RemindersCommon";

// Outstanding customers: search + filters, select (single / all matching), edit e-mail, preview, send now / schedule / draft.
interface ListResp {
  rows: CustRow[];
  total: number;
  page: number;
  page_size: number;
  totals: Totals;
}
interface Preview {
  subject: string;
  html: string;
  sample: boolean;
  customer: { name: string; phone: string; total: number };
}
const STATUS_TEXT: Record<CustRow["status"], string> = {
  opted_out: "unsubscribed",
  scheduled: "scheduled",
  no_email: "no email",
  reminded: "reminded",
  never_reminded: "never reminded",
};

export default function CustomersTab({ onSent }: { onSent: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [f, setF] = useState({ q: "", has_email: "", reminded: "", min_balance: "", min_overdue: "" });
  const [page, setPage] = useState(1);
  const [sel, setSel] = useState<Record<string, number>>({});
  const [send, setSend] = useState<{ audience: "all" | "selected"; phones: string[] } | null>(null);
  const [edit, setEdit] = useState<CustRow | null>(null);
  const dq = useDebounced(f.q.trim());
  const params = { q: dq, has_email: f.has_email, reminded: f.reminded, min_balance: f.min_balance, min_overdue: f.min_overdue };
  const list = useQuery({ queryKey: ["reminders", "customers", params, page], queryFn: () => api.get<ListResp>(`/api/reminders/customers${qs({ ...params, page })}`) });
  useToastOnError(list);
  const rows = list.data?.rows ?? [];
  const selPhones = Object.keys(sel);
  const selBalance = Object.values(sel).reduce((a, b) => a + b, 0);
  const canSend = can("notifications.send");

  function setFilter(k: keyof typeof f, v: string) {
    setF((p) => ({ ...p, [k]: v }));
    setPage(1);
  }
  function toggle(r: CustRow) {
    setSel((p) => {
      const n = { ...p };
      if (n[r.phone] !== undefined) delete n[r.phone];
      else n[r.phone] = r.total;
      return n;
    });
  }
  const pageAll = rows.length > 0 && rows.every((r) => sel[r.phone] !== undefined);
  function togglePage() {
    setSel((p) => {
      const n = { ...p };
      for (const r of rows) {
        if (pageAll) delete n[r.phone];
        else n[r.phone] = r.total;
      }
      return n;
    });
  }
  async function selectAllMatching() {
    try {
      const r = await api.get<{ phones: string[]; balances: Record<string, number>; truncated: boolean }>(`/api/reminders/customers${qs({ ...params, ids_only: true })}`);
      setSel(r.balances);
      toast(`${r.phones.length} customers selected${r.truncated ? " (limit reached)" : ""}.`, r.truncated ? "warning" : "success");
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  return (
    <div>
      <div className="row g-2 mb-2">
        <Field id="rq" wrap="col-12 col-md-4" label="Search name / phone / email" value={f.q} onChange={(e) => setFilter("q", e.target.value)} />
        <div className="col-6 col-md-2">
          <label className="form-label" htmlFor="rhe">Email</label>
          <select id="rhe" className="form-select" value={f.has_email} onChange={(e) => setFilter("has_email", e.target.value)}>
            <option value="">All</option>
            <option value="true">Has valid email</option>
            <option value="false">Missing / invalid</option>
          </select>
        </div>
        <div className="col-6 col-md-2">
          <label className="form-label" htmlFor="rrm">Reminders</label>
          <select id="rrm" className="form-select" value={f.reminded} onChange={(e) => setFilter("reminded", e.target.value)}>
            <option value="">All</option>
            <option value="never">Never reminded</option>
            <option value="recent">Reminded last 7 days</option>
            <option value="ever">Reminded before</option>
          </select>
        </div>
        <Field id="rmb" wrap="col-6 col-md-2" label="Min balance ₹" type="number" min={0} value={f.min_balance} onChange={(e) => setFilter("min_balance", e.target.value)} />
        <Field id="rmo" wrap="col-6 col-md-2" label="Min days overdue" type="number" value={f.min_overdue} onChange={(e) => setFilter("min_overdue", e.target.value)} />
      </div>

      <div className="d-flex flex-wrap gap-2 align-items-center mb-2">
        {canSend && (
          <button type="button" className="btn btn-brand" disabled={!list.data || list.data.totals.customers === 0} onClick={() => setSend({ audience: "all", phones: [] })}>
            Send Reminder to All Outstanding Customers
          </button>
        )}
        {canSend && (
          <button type="button" className="btn btn-outline-primary" disabled={selPhones.length === 0} onClick={() => setSend({ audience: "selected", phones: selPhones })}>
            Send to selected ({selPhones.length})
          </button>
        )}
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={!list.data || list.data.total === 0} onClick={() => void selectAllMatching()}>
          Select all matching filters{list.data ? ` (${list.data.total})` : ""}
        </button>
        <button type="button" className="btn btn-sm btn-outline-secondary" disabled={selPhones.length === 0} onClick={() => setSel({})}>
          Clear selection
        </button>
        <span className="ms-auto small">
          Selected: <b>{selPhones.length}</b> · {fc(selBalance)}
        </span>
      </div>
      {list.data && (
        <div className="small text-muted mb-2">
          {list.data.totals.customers} customers · {fc(list.data.totals.balance)} outstanding · {list.data.totals.with_email} with email · {list.data.totals.missing_email} missing / invalid email
        </div>
      )}

      <div className="table-responsive">
        <table className="table table-sm align-middle">
          <thead>
            <tr>
              <th><input type="checkbox" aria-label="Select page" checked={pageAll} onChange={togglePage} /></th>
              <th>Customer</th>
              <th>Phone</th>
              <th>Email</th>
              <th className="text-end">Outstanding</th>
              <th className="text-end">Invoices</th>
              <th>Oldest</th>
              <th className="text-end">Days overdue</th>
              <th>Last reminder</th>
              <th>Next</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.phone}>
                <td><input type="checkbox" aria-label={`Select ${r.name}`} checked={sel[r.phone] !== undefined} onChange={() => toggle(r)} /></td>
                <td>{r.name}</td>
                <td>{r.phone}</td>
                <td>
                  {r.email ? <span className={r.email_valid ? "" : "text-danger"}>{r.email}</span> : <span className="text-muted">—</span>}{" "}
                  {!r.email_valid && <span className="badge text-bg-warning">{r.email ? "invalid" : "missing"}</span>}{" "}
                  {can("notifications.invoice_email") && (
                    <button type="button" className="btn btn-link btn-sm p-0" onClick={() => setEdit(r)}>
                      edit
                    </button>
                  )}
                </td>
                <td className="text-end">{fc(r.total)}</td>
                <td className="text-end">{r.invoice_count}</td>
                <td>{r.oldest_invoice_date}</td>
                <td className="text-end">{r.days_overdue > 0 ? r.days_overdue : "—"}</td>
                <td>{r.last_reminder_at ? fmtDT(r.last_reminder_at) : "—"}</td>
                <td>{r.next_reminder_at ? fmtDT(r.next_reminder_at) : "—"}</td>
                <td><span className="badge text-bg-light border">{STATUS_TEXT[r.status]}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.isLoading && <Empty text="Loading…" />}
        {list.data && rows.length === 0 && <Empty text="No customers with an outstanding balance match these filters." />}
      </div>
      {list.data && <Pager page={page} total={list.data.total} size={list.data.page_size} onPage={setPage} />}

      {edit && (
        <EmailEditModal
          row={edit}
          onClose={() => setEdit(null)}
          onSaved={() => {
            setEdit(null);
            void queryClient.invalidateQueries({ queryKey: ["reminders"] });
          }}
        />
      )}
      {send && (
        <SendModal
          audience={send.audience}
          phones={send.phones}
          onClose={() => setSend(null)}
          onDone={() => {
            setSend(null);
            setSel({});
            void queryClient.invalidateQueries({ queryKey: ["reminders"] });
            onSent();
          }}
        />
      )}
    </div>
  );
}

function EmailEditModal({ row, onClose, onSaved }: { row: CustRow; onClose: () => void; onSaved: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const [email, setEmail] = useState(row.email ?? "");
  const [optOut, setOptOut] = useState(row.email_opt_out);
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    try {
      const body: Record<string, unknown> = { phone: row.phone, email: email.trim() };
      if (can("notifications.manage")) body.email_opt_out = optOut;
      await api.put("/api/email/contacts", body);
      toast("Saved.", "success");
      onSaved();
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={`Email – ${row.name}`}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-brand" disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save"}</button>
        </>
      }
    >
      <div className="modal-body">
        <Field id="ce" label="Email address (leave empty to remove)" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        {can("notifications.manage") && (
          <div className="form-check mt-2">
            <input id="coo" className="form-check-input" type="checkbox" checked={optOut} onChange={(e) => setOptOut(e.target.checked)} />
            <label className="form-check-label" htmlFor="coo">Customer unsubscribed – never send reminders</label>
          </div>
        )}
      </div>
    </Modal>
  );
}

function SendModal({ audience, phones, onClose, onDone }: { audience: "all" | "selected"; phones: string[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const key = useRef(newKey());
  const [est, setEst] = useState<Estimate | null>(null);
  const [email, setEmail] = useState(true);
  const [wa, setWa] = useState(false);
  const [name, setName] = useState("");
  const [tpl, setTpl] = useState({ subject: "", greeting: "", body: "", signature: "" });
  const [showTpl, setShowTpl] = useState(false);
  const [attach, setAttach] = useState(false);
  const [when, setWhen] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [prev, setPrev] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);

  async function loadPreview() {
    try {
      setPrev(await api.post<Preview>("/api/reminders/preview", { phone: audience === "selected" ? phones[0] : undefined, templates: tpl }));
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }
  useEffect(() => {
    api.post<Estimate>("/api/reminders/estimate", { audience, phones })
      .then(setEst)
      .catch((e) => toast(errorMessage(e), "error"));
    void loadPreview();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submit(draft: boolean) {
    if (!email && !wa) {
      toast("Choose Email, WhatsApp or both.", "warning");
      return;
    }
    if (!draft && est?.requires_confirmation && !confirm) {
      toast(`Tick the confirmation: this goes to ${est.customers} customers.`, "warning");
      return;
    }
    setBusy(true);
    try {
      await api.post("/api/reminders/campaigns", {
        name: name.trim() || (audience === "all" ? "All outstanding customers" : "Selected customers"),
        audience,
        phones,
        channels: { email, whatsapp: wa },
        templates: tpl,
        attach_invoices: attach,
        schedule_at: when ? new Date(when).toISOString() : null,
        save_as_draft: draft,
        confirm_large: confirm,
        idempotency_key: key.current,
      });
      toast(draft ? "Saved as draft." : when ? "Reminder scheduled." : "Reminders queued – the worker is sending them.", "success");
      onDone();
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      size="lg"
      title={audience === "all" ? "Send reminder to all outstanding customers" : `Send reminder to ${phones.length} selected customers`}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-outline-secondary" disabled={busy} onClick={() => void submit(true)}>Save as draft</button>
          <button type="button" className="btn btn-brand" disabled={busy || !est || est.customers === 0} onClick={() => void submit(false)}>
            {busy ? "Working…" : when ? "Schedule" : "Send now"}
          </button>
        </>
      }
    >
      <div className="modal-body">
        {!est ? (
          <Empty text="Checking customers…" />
        ) : (
          <div className="alert alert-light border py-2">
            <b>{est.customers}</b> customers with an outstanding balance · <b>{fc(est.total_outstanding)}</b>
            <br />
            <span className="text-success">{est.with_email} can receive email</span> ·{" "}
            <span className={est.missing_email ? "text-danger" : ""}>{est.missing_email} missing / invalid email (skipped)</span>
            {est.opted_out > 0 && <> · {est.opted_out} unsubscribed (skipped)</>}
            <br />
            <span className="small text-muted">Balances are checked again right before each message; customers who paid in full are skipped automatically.</span>
          </div>
        )}

        <div className="d-flex gap-3 mb-2">
          <div className="form-check">
            <input id="sm1" className="form-check-input" type="checkbox" checked={email} onChange={(e) => setEmail(e.target.checked)} />
            <label className="form-check-label" htmlFor="sm1">Email</label>
          </div>
          <div className="form-check">
            <input id="sm2" className="form-check-input" type="checkbox" checked={wa} onChange={(e) => setWa(e.target.checked)} />
            <label className="form-check-label" htmlFor="sm2">WhatsApp {est ? `(${est.whatsapp_possible} valid numbers; only inside Meta's 24 h window)` : ""}</label>
          </div>
          <div className="form-check">
            <input id="sm3" className="form-check-input" type="checkbox" checked={attach} onChange={(e) => setAttach(e.target.checked)} />
            <label className="form-check-label" htmlFor="sm3">Attach invoice PDFs (max 5)</label>
          </div>
        </div>

        <div className="row g-2">
          <Field id="sn" wrap="col-12 col-md-6" label="Campaign name (optional)" value={name} onChange={(e) => setName(e.target.value)} />
          <Field id="sw" wrap="col-12 col-md-6" label="Schedule send (leave empty = send now)" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
        </div>

        <button type="button" className="btn btn-link btn-sm px-0 mt-2" onClick={() => setShowTpl((v) => !v)}>
          {showTpl ? "Hide" : "Customise"} subject / greeting / message / signature
        </button>
        {showTpl && (
          <div className="border rounded p-2 mb-2">
            <Field id="ts" label="Subject" value={tpl.subject} onChange={(e) => setTpl({ ...tpl, subject: e.target.value })} placeholder="empty = shop default" />
            <Field id="tg" label="Greeting" value={tpl.greeting} onChange={(e) => setTpl({ ...tpl, greeting: e.target.value })} />
            <Field id="tb" as="textarea" rows={4} label="Message" value={tpl.body} onChange={(e) => setTpl({ ...tpl, body: e.target.value })} />
            <Field id="tsg" as="textarea" rows={2} label="Signature" value={tpl.signature} onChange={(e) => setTpl({ ...tpl, signature: e.target.value })} />
            <div className="form-text">Placeholders: {"{customer_name} {store_name} {store_contact_details} {outstanding_amount} {pending_invoice_count} {oldest_invoice_date} {days_overdue}"}</div>
            <button type="button" className="btn btn-sm btn-outline-secondary mt-1" onClick={() => void loadPreview()}>Refresh preview</button>
          </div>
        )}

        {prev && (
          <div className="mt-2">
            <div className="small text-muted">
              Preview{prev.sample ? " (sample data – no outstanding customer)" : ` for ${prev.customer.name}`}: <b>{prev.subject}</b>
            </div>
            <iframe title="Email preview" sandbox="" srcDoc={prev.html} style={{ width: "100%", height: 340, border: "1px solid #dee2e6", borderRadius: 6 }} />
          </div>
        )}

        {est?.requires_confirmation && (
          <div className="form-check mt-3">
            <input id="scf" className="form-check-input" type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
            <label className="form-check-label text-danger" htmlFor="scf">
              I confirm sending to {est.customers} customers (more than {est.confirm_threshold}).
            </label>
          </div>
        )}
        <div className="small text-muted mt-2">Sending happens in the background, in small batches. Track it on the Campaigns tab.</div>
      </div>
    </Modal>
  );
}
