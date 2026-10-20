import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import type { ReminderSettings, Rule } from "../lib/reminders";
import Field from "../ui/Field";
import Modal from "../ui/Modal";
import { useToast } from "../ui/Toast";
import { Empty } from "./RemindersCommon";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const TRIGGER_TEXT = { before_due: "days before due date", on_due: "on the due date", after_due: "days after due date" } as const;

interface SettingsResp {
  settings: ReminderSettings;
  defaults: Record<"en" | "hi", { subject: string; greeting: string; body: string; signature: string }>;
  placeholders: string[];
}

export function AutomationTab() {
  const { can } = useAuth();
  const manage = can("notifications.manage");
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["reminders", "settings"], queryFn: () => api.get<SettingsResp>("/api/reminders/settings") });
  const rules = useQuery({ queryKey: ["reminders", "rules"], queryFn: () => api.get<{ rules: Rule[] }>("/api/reminders/rules") });
  useToastOnError(q);
  useToastOnError(rules);
  const [s, setS] = useState<ReminderSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [ruleEdit, setRuleEdit] = useState<Partial<Rule> | null>(null);
  const [prev, setPrev] = useState<{ subject: string; html: string } | null>(null);
  useEffect(() => {
    if (q.data) setS(q.data.settings);
  }, [q.data]);
  if (!s || !q.data) return <Empty text="Loading…" />;
  const def = q.data.defaults[s.language];
  const set = <K extends keyof ReminderSettings>(k: K, v: ReminderSettings[K]) => setS({ ...s, [k]: v });

  async function save() {
    if (!s) return;
    setBusy(true);
    try {
      await api.put("/api/reminders/settings", { ...s });
      toast("Settings saved.", "success");
      void qc.invalidateQueries({ queryKey: ["reminders"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setBusy(false);
    }
  }
  async function preview() {
    if (!s) return;
    try {
      setPrev(await api.post("/api/reminders/preview", { language: s.language, templates: { subject: s.subject, greeting: s.greeting, body: s.body, signature: s.signature } }));
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }
  async function ruleAction(r: Rule, action: "pause" | "resume" | "delete") {
    if (action === "delete" && !window.confirm(`Delete rule "${r.name}"?`)) return;
    try {
      if (action === "delete") await api.delete(`/api/reminders/rules/${r.id}`);
      else await api.post(`/api/reminders/rules/${r.id}/${action}`);
      void qc.invalidateQueries({ queryKey: ["reminders", "rules"] });
    } catch (e) {
      toast(errorMessage(e), "error");
    }
  }

  return (
    <div className="row g-3">
      <div className="col-12 col-xl-6">
        <div className="card"><div className="card-body">
          <h6>Automatic reminders</h6>
          <div className="form-check form-switch mb-2">
            <input id="aon" className="form-check-input" type="checkbox" disabled={!manage} checked={s.automation_on} onChange={(e) => set("automation_on", e.target.checked)} />
            <label className="form-check-label" htmlFor="aon">Enable automatic payment reminders</label>
          </div>
          <div className="row g-2">
            <Field id="acd" wrap="col-6" label="Credit days (due date = bill date + days)" type="number" min={0} disabled={!manage} value={String(s.credit_days)} onChange={(e) => set("credit_days", Number(e.target.value) || 0)} />
            <div className="col-6">
              <label className="form-label" htmlFor="alg">Language</label>
              <select id="alg" className="form-select" disabled={!manage} value={s.language} onChange={(e) => set("language", e.target.value as "en" | "hi")}>
                <option value="en">English</option><option value="hi">हिन्दी</option>
              </select>
            </div>
            <Field id="atz" wrap="col-6" label="Store timezone" disabled={!manage} value={s.timezone} onChange={(e) => set("timezone", e.target.value)} />
            <Field id="ast" wrap="col-6" label="Preferred send time" type="time" disabled={!manage} value={s.send_time} onChange={(e) => set("send_time", e.target.value)} />
            <Field id="aqs" wrap="col-6" label="Quiet hours from" type="time" disabled={!manage} value={s.quiet_start} onChange={(e) => set("quiet_start", e.target.value)} />
            <Field id="aqe" wrap="col-6" label="Quiet hours until" type="time" disabled={!manage} value={s.quiet_end} onChange={(e) => set("quiet_end", e.target.value)} />
            <Field id="amr" wrap="col-4" label="Max reminders / customer" type="number" min={1} disabled={!manage} value={String(s.max_reminders)} onChange={(e) => set("max_reminders", Number(e.target.value) || 1)} />
            <Field id="amg" wrap="col-4" label="Min gap (days)" type="number" min={0} disabled={!manage} value={String(s.min_gap_days)} onChange={(e) => set("min_gap_days", Number(e.target.value) || 0)} />
            <Field id="adl" wrap="col-4" label="Max per day" type="number" min={1} disabled={!manage} value={String(s.daily_limit)} onChange={(e) => set("daily_limit", Number(e.target.value) || 1)} />
          </div>
          <div className="mt-2 small">Active days:</div>
          <div className="d-flex flex-wrap gap-2 mb-2">
            {DAYS.map((d, i) => (
              <div className="form-check" key={d}>
                <input id={`ad${i}`} className="form-check-input" type="checkbox" disabled={!manage} checked={s.active_days.includes(i)}
                  onChange={(e) => set("active_days", e.target.checked ? [...s.active_days, i].sort() : s.active_days.filter((x) => x !== i))} />
                <label className="form-check-label" htmlFor={`ad${i}`}>{d}</label>
              </div>
            ))}
          </div>
          {([["channel_email", "Send by Email"], ["channel_whatsapp", "Send by WhatsApp (inside Meta's 24 h window only)"], ["require_approval", "Ask me to approve each automatic campaign before it is sent"], ["attach_invoices", "Attach invoice PDFs (max 5)"]] as const).map(([k, label]) => (
            <div className="form-check" key={k}>
              <input id={`as${k}`} className="form-check-input" type="checkbox" disabled={!manage} checked={s[k]} onChange={(e) => set(k, e.target.checked)} />
              <label className="form-check-label" htmlFor={`as${k}`}>{label}</label>
            </div>
          ))}
          <div className="small text-muted mt-2">Automatic sending stops by itself when the balance reaches zero or the maximum number of reminders is reached.</div>
        </div></div>
      </div>

      <div className="col-12 col-xl-6">
        <div className="card"><div className="card-body">
          <h6>Message template</h6>
          <Field id="tsub" label="Subject" disabled={!manage} placeholder={def.subject} value={s.subject} onChange={(e) => set("subject", e.target.value)} />
          <Field id="tgre" label="Greeting" disabled={!manage} placeholder={def.greeting} value={s.greeting} onChange={(e) => set("greeting", e.target.value)} />
          <Field id="tbod" as="textarea" rows={6} label="Message" disabled={!manage} placeholder={def.body} value={s.body} onChange={(e) => set("body", e.target.value)} />
          <Field id="tsig" as="textarea" rows={3} label="Signature" disabled={!manage} placeholder={def.signature} value={s.signature} onChange={(e) => set("signature", e.target.value)} />
          <div className="form-text">Empty = default text (shown in grey). Placeholders: {q.data.placeholders.map((p) => `{${p}}`).join(" ")}. Text only – HTML is not allowed.</div>
          <div className="mt-2 d-flex gap-2">
            <button type="button" className="btn btn-outline-secondary" onClick={() => void preview()}>Preview</button>
            {manage && <button type="button" className="btn btn-brand" disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save settings"}</button>}
          </div>
          {prev && <iframe title="Reminder preview" sandbox="" srcDoc={prev.html} className="mt-2" style={{ width: "100%", height: 320, border: "1px solid #dee2e6", borderRadius: 6 }} />}
        </div></div>
      </div>

      <div className="col-12">
        <div className="card"><div className="card-body">
          <div className="d-flex align-items-center mb-2">
            <h6 className="mb-0">Automatic reminder rules</h6>
            {manage && <button type="button" className="btn btn-sm btn-outline-primary ms-auto" onClick={() => setRuleEdit({ trigger: "after_due", offset_days: 3, channel: "email", name: "" })}>Add rule</button>}
          </div>
          <div className="table-responsive">
            <table className="table table-sm align-middle mb-0">
              <thead><tr><th>Name</th><th>Trigger</th><th>Repeat</th><th>Channel</th><th>Next check</th><th>Status</th><th /></tr></thead>
              <tbody>
                {(rules.data?.rules ?? []).map((r) => (
                  <tr key={r.id}>
                    <td>{r.name}</td>
                    <td>{r.trigger === "on_due" ? TRIGGER_TEXT.on_due : `${r.offset_days} ${TRIGGER_TEXT[r.trigger]}`}</td>
                    <td>{r.repeat_days ? `every ${r.repeat_days} days` : "—"}</td>
                    <td>{r.channel}</td>
                    <td>{r.next_check_at ? fmtDT(r.next_check_at) : "—"}</td>
                    <td>{r.enabled ? <span className="badge text-bg-success">active</span> : <span className="badge text-bg-secondary">paused</span>}</td>
                    <td className="text-nowrap">
                      {manage && (<>
                        <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => setRuleEdit(r)}>Edit</button>
                        <button type="button" className="btn btn-sm btn-outline-secondary me-1" onClick={() => void ruleAction(r, r.enabled ? "pause" : "resume")}>{r.enabled ? "Pause" : "Resume"}</button>
                        <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => void ruleAction(r, "delete")}>Delete</button>
                      </>)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rules.data && rules.data.rules.length === 0 && <Empty text="No rules yet. Example: 3 days after the due date, by email." />}
          </div>
        </div></div>
      </div>
      {ruleEdit && <RuleModal rule={ruleEdit} onClose={() => setRuleEdit(null)} onSaved={() => { setRuleEdit(null); void qc.invalidateQueries({ queryKey: ["reminders", "rules"] }); }} />}
    </div>
  );
}

function RuleModal({ rule, onClose, onSaved }: { rule: Partial<Rule>; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [name, setName] = useState(rule.name ?? "");
  const [trigger, setTrigger] = useState<Rule["trigger"]>(rule.trigger ?? "after_due");
  const [offset, setOffset] = useState(String(rule.offset_days ?? 3));
  const [repeat, setRepeat] = useState(rule.repeat_days ? String(rule.repeat_days) : "");
  const [channel, setChannel] = useState<Rule["channel"]>(rule.channel ?? "email");
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    const body = { name, trigger, offset_days: trigger === "on_due" ? 0 : Number(offset) || 0, repeat_days: trigger === "after_due" && repeat ? Number(repeat) : null, channel };
    try {
      if (rule.id) await api.put(`/api/reminders/rules/${rule.id}`, body);
      else await api.post("/api/reminders/rules", body);
      onSaved();
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal title={rule.id ? "Edit rule" : "Add rule"} onClose={onClose}
      footer={<><button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button><button type="button" className="btn btn-brand" disabled={busy} onClick={() => void save()}>Save</button></>}>
      <div className="modal-body">
        <Field id="rn" label="Rule name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. 7 days overdue" />
        <div className="row g-2 mt-1">
          <div className="col-6">
            <label className="form-label" htmlFor="rt">Trigger</label>
            <select id="rt" className="form-select" value={trigger} onChange={(e) => setTrigger(e.target.value as Rule["trigger"])}>
              <option value="before_due">Before due date</option><option value="on_due">On due date</option><option value="after_due">After due date</option>
            </select>
          </div>
          {trigger !== "on_due" && <Field id="ro" wrap="col-6" label="Days" type="number" min={trigger === "before_due" ? 1 : 0} value={offset} onChange={(e) => setOffset(e.target.value)} />}
          {trigger === "after_due" && <Field id="rr" wrap="col-6" label="Then repeat every (days, optional)" type="number" min={1} value={repeat} onChange={(e) => setRepeat(e.target.value)} />}
          <div className="col-6">
            <label className="form-label" htmlFor="rc">Channel</label>
            <select id="rc" className="form-select" value={channel} onChange={(e) => setChannel(e.target.value as Rule["channel"])}>
              <option value="email">Email</option><option value="whatsapp">WhatsApp</option><option value="both">Both</option>
            </select>
          </div>
        </div>
        <div className="form-text mt-2">Bills have no due date of their own: due date = bill date + the “credit days” setting.</div>
      </div>
    </Modal>
  );
}
