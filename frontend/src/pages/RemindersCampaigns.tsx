import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { qs, SKIP_TEXT, type Campaign, type LogRow } from "../lib/reminders";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import { Badge, Empty, Pager } from "./RemindersCommon";

const ACTIVE = ["queued", "processing", "scheduled", "awaiting_approval"];

export function CampaignsTab() {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<Campaign | null>(null);
  const [sched, setSched] = useState<Campaign | null>(null);
  const q = useQuery({
    queryKey: ["reminders", "campaigns", page],
    queryFn: () => api.get<{ campaigns: Campaign[]; total: number; page_size: number }>(`/api/reminders/campaigns${qs({ page })}`),
    refetchInterval: (query) => (query.state.data?.campaigns.some((c) => ACTIVE.includes(c.status)) ? 5000 : false),
  });
  useToastOnError(q);
  const rows = q.data?.campaigns ?? [];

  async function act(c: Campaign, action: "cancel" | "approve") {
    if (action === "cancel" && !window.confirm(`Cancel "${c.name}"? Messages not sent yet will be skipped.`)) return;
    try {
      await api.post(`/api/reminders/campaigns/${c.id}/${action}`);
      toast(action === "cancel" ? "Campaign cancelled." : "Campaign approved.", "success");
      void qc.invalidateQueries({ queryKey: ["reminders"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  return (
    <div>
      <div className="table-responsive">
        <table className="table table-sm align-middle">
          <thead>
            <tr>
              <th>Campaign</th><th>Status</th><th>Channels</th><th>When</th>
              <th className="text-end">Queued</th><th className="text-end">Sent</th><th className="text-end">Delivered</th>
              <th className="text-end">Failed</th><th className="text-end">Skipped</th><th />
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => {
              const n = c.counts;
              return (
                <tr key={c.id}>
                  <td>{c.name}{c.kind === "automation" && <span className="badge text-bg-light border ms-1">auto</span>}</td>
                  <td><Badge status={c.status} /></td>
                  <td>{[c.email && "Email", c.whatsapp && "WhatsApp"].filter(Boolean).join(" + ")}</td>
                  <td>{fmtDT(c.scheduled_at ?? c.created_at)}</td>
                  <td className="text-end">{(n?.queued ?? 0) + (n?.processing ?? 0)}</td>
                  <td className="text-end">{n?.sent ?? 0}</td>
                  <td className="text-end">{n?.delivered ?? 0}</td>
                  <td className="text-end">{(n?.failed ?? 0) + (n?.bounced ?? 0) + (n?.complained ?? 0)}</td>
                  <td className="text-end">{n?.skipped ?? 0}</td>
                  <td className="text-nowrap">
                    <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => setOpen(c)}>Results</button>
                    {can("notifications.send") && c.status === "draft" && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" onClick={() => setSched(c)}>Schedule / send</button>
                    )}
                    {can("notifications.send") && c.status === "scheduled" && (
                      <button type="button" className="btn btn-sm btn-outline-primary me-1" onClick={() => setSched(c)}>Reschedule</button>
                    )}
                    {can("notifications.manage") && c.status === "awaiting_approval" && (
                      <button type="button" className="btn btn-sm btn-success me-1" onClick={() => void act(c, "approve")}>Approve</button>
                    )}
                    {can("notifications.send") && ACTIVE.concat("draft").includes(c.status) && (
                      <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => void act(c, "cancel")}>Cancel</button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {q.isLoading && <Empty text="Loading…" />}
        {q.data && rows.length === 0 && <Empty text="No campaigns yet. Send or schedule a reminder from the Outstanding customers tab." />}
      </div>
      {q.data && <Pager page={page} total={q.data.total} size={q.data.page_size} onPage={setPage} />}
      {open && <ResultsModal campaign={open} onClose={() => setOpen(null)} />}
      {sched && (
        <ScheduleModal
          campaign={sched}
          onClose={() => setSched(null)}
          onDone={() => {
            setSched(null);
            void qc.invalidateQueries({ queryKey: ["reminders"] });
          }}
        />
      )}
    </div>
  );
}

interface Rcpt {
  id: number;
  name: string;
  phone: string;
  channel: string;
  status: string;
  skip_reason: string | null;
  amount: number | null;
  attempts: number;
  error: string | null;
  to: string | null;
  next_attempt_at: string | null;
}

function ResultsModal({ campaign, onClose }: { campaign: Campaign; onClose: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const q = useQuery({
    queryKey: ["reminders", "recipients", campaign.id, status, page],
    queryFn: () => api.get<{ recipients: Rcpt[]; total: number; page_size: number }>(`/api/reminders/campaigns/${campaign.id}/recipients${qs({ status, page })}`),
    refetchInterval: ACTIVE.includes(campaign.status) ? 5000 : false,
  });
  useToastOnError(q);
  async function retry(r: Rcpt) {
    try {
      await api.post(`/api/reminders/recipients/${r.id}/retry`);
      toast("Queued for retry.", "success");
      void qc.invalidateQueries({ queryKey: ["reminders"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }
  return (
    <Modal size="xl" title={`Results – ${campaign.name}`} onClose={onClose} footer={<button type="button" className="btn btn-secondary" onClick={onClose}>Close</button>}>
      <div className="modal-body">
        <select className="form-select form-select-sm w-auto mb-2" aria-label="Filter by status" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All</option>
          {["pending", "processing", "sent", "delivered", "failed", "bounced", "complained", "skipped"].map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <div className="table-responsive">
          <table className="table table-sm align-middle">
            <thead><tr><th>Customer</th><th>Channel</th><th>To</th><th className="text-end">Amount</th><th>Status</th><th>Detail</th><th /></tr></thead>
            <tbody>
              {(q.data?.recipients ?? []).map((r) => (
                <tr key={r.id}>
                  <td>{r.name} <span className="text-muted small">{r.phone}</span></td>
                  <td>{r.channel}</td>
                  <td>{r.to ?? "—"}</td>
                  <td className="text-end">{fc(r.amount)}</td>
                  <td><Badge status={r.status} /></td>
                  <td className="small">
                    {r.skip_reason ? SKIP_TEXT[r.skip_reason] ?? r.skip_reason : r.error}
                    {r.status === "pending" && r.next_attempt_at ? ` – retry ${fmtDT(r.next_attempt_at)}` : ""}
                  </td>
                  <td>{can("notifications.send") && r.status === "failed" && <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => void retry(r)}>Retry</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {q.data && q.data.recipients.length === 0 && <Empty text="Nothing here." />}
        </div>
        {q.data && <Pager page={page} total={q.data.total} size={q.data.page_size} onPage={setPage} />}
      </div>
    </Modal>
  );
}

function ScheduleModal({ campaign, onClose, onDone }: { campaign: Campaign; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [when, setWhen] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true);
    try {
      const body = { schedule_at: when ? new Date(when).toISOString() : null, confirm_large: confirm };
      if (campaign.status === "scheduled") await api.put(`/api/reminders/campaigns/${campaign.id}`, { schedule_at: body.schedule_at });
      else await api.post(`/api/reminders/campaigns/${campaign.id}/schedule`, body);
      toast(when ? "Scheduled." : "Queued for sending.", "success");
      onDone();
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title={`${campaign.status === "scheduled" ? "Reschedule" : "Schedule / send"} – ${campaign.name}`} onClose={onClose}
      footer={<><button type="button" className="btn btn-secondary" onClick={onClose}>Close</button><button type="button" className="btn btn-brand" disabled={busy} onClick={() => void go()}>{when ? "Save schedule" : "Send now"}</button></>}>
      <div className="modal-body">
        <Field id="sch" label="Send at (empty = now)" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
        <div className="form-check mt-2">
          <input id="schc" className="form-check-input" type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
          <label className="form-check-label" htmlFor="schc">I confirm sending to a large audience if asked</label>
        </div>
        <div className="small text-muted mt-2">Balances are re-checked when the campaign runs; customers who paid in full are skipped.</div>
      </div>
    </Modal>
  );
}

export function HistoryTab() {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [f, setF] = useState({ kind: "", channel: "", status: "", q: "" });
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["reminders", "history", f, page],
    queryFn: () => api.get<{ items: LogRow[]; total: number; page_size: number }>(`/api/notifications/history${qs({ ...f, page })}`),
  });
  useToastOnError(q);
  const set = (k: keyof typeof f, v: string) => { setF((p) => ({ ...p, [k]: v })); setPage(1); };
  async function retry(l: LogRow) {
    try {
      await api.post(`/api/notifications/${l.id}/retry`);
      toast("Retried.", "success");
      void qc.invalidateQueries({ queryKey: ["reminders"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }
  return (
    <div>
      <div className="row g-2 mb-2">
        <Field id="hq" wrap="col-12 col-md-4" label="Search name / phone / address" value={f.q} onChange={(e) => set("q", e.target.value)} />
        {([["kind", "Type", ["invoice", "reminder", "test"]], ["channel", "Channel", ["email", "whatsapp"]], ["status", "Status", ["queued", "sending", "sent", "delivered", "bounced", "complained", "failed", "skipped"]]] as const).map(([k, label, opts]) => (
          <div className="col-4 col-md-2" key={k}>
            <label className="form-label" htmlFor={`h${k}`}>{label}</label>
            <select id={`h${k}`} className="form-select" value={f[k]} onChange={(e) => set(k, e.target.value)}>
              <option value="">All</option>
              {opts.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          </div>
        ))}
      </div>
      <div className="table-responsive">
        <table className="table table-sm align-middle">
          <thead><tr><th>When</th><th>Type</th><th>Channel</th><th>Customer</th><th>To</th><th>Subject</th><th>Status</th><th>Detail</th><th /></tr></thead>
          <tbody>
            {(q.data?.items ?? []).map((l) => (
              <tr key={l.id}>
                <td>{fmtDT(l.created_at)}</td><td>{l.kind}</td><td>{l.channel}</td>
                <td>{l.customer_name ?? "—"}</td><td>{l.to ?? "—"}</td><td className="small">{l.subject}</td>
                <td><Badge status={l.status} /></td>
                <td className="small">{l.error ? SKIP_TEXT[l.error] ?? l.error : l.delivered_at ? `delivered ${fmtDT(l.delivered_at)}` : ""}</td>
                <td>{can("notifications.invoice_email") && l.kind === "invoice" && l.status === "failed" && <button type="button" className="btn btn-sm btn-outline-primary" onClick={() => void retry(l)}>Retry</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {q.data && q.data.items.length === 0 && <Empty text="No notifications yet." />}
      </div>
      {q.data && <Pager page={page} total={q.data.total} size={q.data.page_size} onPage={setPage} />}
    </div>
  );
}
