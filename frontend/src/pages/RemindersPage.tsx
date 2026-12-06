import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import type { Campaign, LogRow } from "../lib/reminders";
import { useToast } from "../ui/Toast";
import { AutomationTab } from "./RemindersAutomation";
import { CampaignsTab, HistoryTab } from "./RemindersCampaigns";
import { Badge, Empty } from "./RemindersCommon";
import CustomersTab from "./RemindersCustomers";

// Payment reminders: dashboard + email setup, outstanding customers (bulk / selected / scheduled), campaigns, automation, history.
// Backend: routers/notifications.py. Sending is done by the background worker (`python -m app.worker`), never inside a request.
interface Summary {
  customers: number;
  total_outstanding: number;
  missing_email: number;
  email_30d: { queued: number; sent: number; delivered: number; failed: number; skipped: number };
  upcoming: Campaign[];
  recent: LogRow[];
  automation_on: boolean;
  mode: string;
  mode_text: string;
}
interface Cfg {
  mode: string;
  mode_text: string;
  enabled: boolean;
  configured: boolean;
  from_address: string;
  from_name: string;
  webhook_ready: boolean;
  unsubscribe_ready: boolean;
}

const TABS = [
  ["dashboard", "Dashboard"],
  ["customers", "Outstanding customers"],
  ["campaigns", "Campaigns"],
  ["automation", "Automation & templates"],
  ["history", "History"],
] as const;
type TabId = (typeof TABS)[number][0];

export default function RemindersPage() {
  const [tab, setTab] = useState<TabId>("dashboard");
  return (
    <div>
      <h4 className="mb-3">Payment reminders</h4>
      <ul className="nav nav-pills mb-3 flex-wrap gap-1">
        {TABS.map(([id, label]) => (
          <li className="nav-item" key={id}>
            <button type="button" className={`nav-link${tab === id ? " active" : ""}`} onClick={() => setTab(id)}>{label}</button>
          </li>
        ))}
      </ul>
      {tab === "dashboard" && <Dashboard />}
      {tab === "customers" && <CustomersTab onSent={() => setTab("campaigns")} />}
      {tab === "campaigns" && <CampaignsTab />}
      {tab === "automation" && <AutomationTab />}
      {tab === "history" && <HistoryTab />}
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="col-6 col-md-3">
      <div className="card h-100"><div className="card-body py-2">
        <div className="small text-muted">{label}</div>
        <div className="fs-5 fw-semibold">{value}</div>
        {sub && <div className="small text-muted">{sub}</div>}
      </div></div>
    </div>
  );
}

function Dashboard() {
  const { can } = useAuth();
  const toast = useToast();
  const sum = useQuery({ queryKey: ["reminders", "summary"], queryFn: () => api.get<Summary>("/api/reminders/summary"), refetchInterval: 15000 });
  const cfg = useQuery({ queryKey: ["reminders", "email-config"], queryFn: () => api.get<Cfg>("/api/email/config") });
  const gmail = useQuery({ queryKey: ["reminders", "gmail"], queryFn: () => api.get<{
    available: boolean; connected: boolean; address: string | null; connected_at: string | null; desktop: boolean; can_connect_here: boolean;
    daily_limit: number; used: number; remaining: number; next_slot_at: string | null;
    policy_enabled: boolean; monthly_used: number; monthly_limit: number | null;
    auto_invoice: boolean; allow_auto_invoice: boolean;
  }>("/api/email/gmail"), refetchInterval: 15000 });
  const [gmailBusy, setGmailBusy] = useState(false);
  useToastOnError(sum);
  const [to, setTo] = useState("");
  const [testing, setTesting] = useState(false);
  const d = sum.data;

  async function updateGmail(action: "connect" | "disconnect") {
    setGmailBusy(true);
    try {
      if (action === "connect") {
        const result = await api.post<{ url: string }>("/api/email/gmail/connect");
        const url = new URL(result.url);
        if (url.origin !== "https://accounts.google.com") throw new Error("Invalid Google authorization address.");
        if (gmail.data?.desktop) {
          const bridge = (window as Window & { pywebview?: { api?: { open_google_consent?: (url: string) => Promise<boolean> } } }).pywebview;
          if (bridge) {
            if (!await bridge.api?.open_google_consent?.(url.href)) throw new Error("The system browser could not be opened.");
            toast("Finish Google sign-in in your browser, then return to Medverse.", "success");
          } else {
            window.location.assign(url.href);
          }
        } else {
          window.location.assign(url.href);
        }
      } else {
        const result = await api.post<{ revoked: boolean }>("/api/email/gmail/disconnect");
        await Promise.all([gmail.refetch(), cfg.refetch()]);
        toast(result.revoked ? "Gmail disconnected." : "Gmail disconnected here. Manage any remaining access in your Google account.", "success");
      }
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setGmailBusy(false);
    }
  }

  async function setAutomaticInvoices(enabled: boolean) {
    setGmailBusy(true);
    try {
      await api.put("/api/email/gmail/automatic-invoices", { enabled });
      await gmail.refetch();
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setGmailBusy(false);
    }
  }

  async function test() {
    setTesting(true);
    try {
      const r = await api.post<{ checks: { name: string; ok: boolean }[]; test: { sent: boolean; message: string } | null }>("/api/email/config/validate", { to: to.trim() || undefined });
      const bad = r.checks.filter((c) => !c.ok).map((c) => c.name);
      if (r.test) toast(r.test.message, r.test.sent ? "success" : "warning");
      else toast(bad.length ? `Not ready: ${bad.join(", ")}` : "Server email settings look complete.", bad.length ? "warning" : "success");
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setTesting(false);
    }
  }

  if (!d) return <Empty text="Loading…" />;
  return (
    <>
    {gmail.data?.available && <section className="card mb-3"><div className="card-body">
      <h5>Email configuration</h5>
      {!gmail.data.policy_enabled && <p role="status">Gmail is disabled by your administrator.</p>}
      {new URLSearchParams(window.location.search).get("gmail") === "failed" && <p role="alert">Google connection failed. Try connecting again.</p>}
      <p>{gmail.data.connected ? `Connected to ${gmail.data.address}` : gmail.data.address ? "Reconnect Gmail to resume sending." : "Connect the pharmacy's Gmail account."}</p>
      {gmail.data.connected && gmail.data.connected_at && <p className="text-muted">Connected {fmtDT(gmail.data.connected_at)}</p>}
      {gmail.data.address && <p>{gmail.data.used} of {gmail.data.daily_limit} used in the last 24 hours. {gmail.data.remaining} remaining.</p>}
      {gmail.data.address && <p>{gmail.data.monthly_used} used this month{gmail.data.monthly_limit ? ` of ${gmail.data.monthly_limit}` : ""}.</p>}
      {gmail.data.used >= gmail.data.daily_limit * 0.8 && <p role="status" className="text-warning-emphasis">
        {gmail.data.remaining === 0 ? "Sending limit reached." : gmail.data.used >= gmail.data.daily_limit * 0.9 ? "At least 90% of your sending allowance is used." : "At least 80% of your sending allowance is used."}
        {gmail.data.next_slot_at && ` Next slot ${fmtDT(gmail.data.next_slot_at)}.`}
      </p>}
      {!gmail.data.can_connect_here && <p>Open Medverse on the LAN host computer to connect or reconnect Gmail.</p>}
      {can("notifications.manage") && <div className="d-flex gap-2">
        <button type="button" className="btn btn-primary" disabled={gmailBusy || !gmail.data.can_connect_here || !gmail.data.policy_enabled} onClick={() => updateGmail("connect")}>
          {gmail.data.address ? "Reconnect Gmail" : "Connect Gmail"}
        </button>
        {gmail.data.connected && <button type="button" className="btn btn-outline-danger" disabled={gmailBusy} onClick={() => updateGmail("disconnect")}>Disconnect</button>}
      </div>}
      {gmail.data.connected && can("notifications.manage") && <label className="form-check mt-3">
        <input type="checkbox" className="form-check-input" checked={gmail.data.auto_invoice}
          disabled={gmailBusy || (!gmail.data.allow_auto_invoice && !gmail.data.auto_invoice)} onChange={(e) => setAutomaticInvoices(e.target.checked)} />
        Automatically email new invoices to saved customer addresses
      </label>}
    </div></section>}
    <div>
      <div className={`alert ${d.mode === "live" ? "alert-success" : "alert-warning"} py-2`}>{d.mode_text}</div>
      <div className="row g-2 mb-3">
        <Stat label="Customers with balance" value={d.customers} sub={`${d.missing_email} without a valid email`} />
        <Stat label="Total outstanding" value={fc(d.total_outstanding)} />
        <Stat label="Emails queued" value={d.email_30d.queued} sub={`${d.email_30d.sent} sent (30 days)`} />
        <Stat label="Delivered / failed" value={`${d.email_30d.delivered} / ${d.email_30d.failed}`} sub={`${d.email_30d.skipped} skipped`} />
      </div>
      <div className="row g-3">
        <div className="col-12 col-lg-6">
          <div className="card h-100"><div className="card-body">
            <h6>Email setup</h6>
            {cfg.data && (
              <ul className="small mb-2">
                <li>Sender: {cfg.data.from_address ? `${cfg.data.from_name} <${cfg.data.from_address}>` : <span className="text-danger">not set</span>}</li>
                <li>Provider key: {cfg.data.configured ? "configured on the server" : <span className="text-danger">missing</span>}</li>
                <li>Delivery tracking (webhook): {cfg.data.webhook_ready ? "ready" : <span className="text-warning">not set up – statuses stop at “sent”</span>}</li>
                <li>Unsubscribe link: {cfg.data.unsubscribe_ready ? "ready" : <span className="text-warning">PUBLIC_BASE_URL not set</span>}</li>
              </ul>
            )}
            {can("notifications.manage") && (
              <div className="input-group input-group-sm">
                <input type="email" className="form-control" placeholder="send a test email to…" aria-label="Test email address" value={to} onChange={(e) => setTo(e.target.value)} />
                <button type="button" className="btn btn-outline-primary" disabled={testing} onClick={() => void test()}>{to.trim() ? "Send test" : "Check setup"}</button>
              </div>
            )}
            <div className="small text-muted mt-2">API keys live only in the server's environment file – never in the browser or database.</div>
          </div></div>
        </div>
        <div className="col-12 col-lg-6">
          <div className="card h-100"><div className="card-body">
            <h6>Upcoming scheduled campaigns {d.automation_on && <span className="badge text-bg-success ms-1">automation on</span>}</h6>
            {d.upcoming.length === 0 ? <div className="small text-muted">Nothing scheduled.</div> : d.upcoming.map((c) => (
              <div key={c.id} className="small d-flex gap-2"><Badge status={c.status} /> {c.name} <span className="text-muted ms-auto">{fmtDT(c.scheduled_at)}</span></div>
            ))}
          </div></div>
        </div>
        <div className="col-12">
          <div className="card"><div className="card-body">
            <h6>Recent activity</h6>
            {d.recent.length === 0 ? <div className="small text-muted">No emails sent yet.</div> : d.recent.map((l) => (
              <div key={l.id} className="small d-flex gap-2 flex-wrap">
                <Badge status={l.status} /> <span>{l.kind}</span> <span>{l.customer_name ?? l.to}</span>
                <span className="text-muted ms-auto">{fmtDT(l.created_at)}</span>
              </div>
            ))}
          </div></div>
        </div>
      </div>
    </div>
    </>
  );
}
