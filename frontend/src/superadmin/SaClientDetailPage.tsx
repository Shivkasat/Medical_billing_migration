import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import SaBranchesCard from "./SaBranchesCard";
import SaWebsiteCard from "./SaWebsiteCard";
import SaGmailCard from "./SaGmailCard";
import { confirmAction, useSaAction } from "./saHooks";
import { SA_BASE, SA_ROOT, money2, statusBadge, type SaClient, type SaPayment, type SaPlan } from "./saTypes";

// Port of superadmin/client_detail.html: details card + Edit Details, six action cards (reset owner password, change plan,
// extend subscription, convert trial -> paid [trial clients only], support tools, account status) and the payment history.
// Flask flashed the result and reloaded; here every action toasts the server's message and refetches the page data.
interface Detail {
  client: SaClient;
  payments: SaPayment[];
  plans: SaPlan[];
}
type Msg = { message: string };

export default function SaClientDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { busy, run } = useSaAction();
  const base = `${SA_BASE}/clients/${id}`;

  const q = useQuery({ queryKey: ["sa", "client", id], queryFn: () => api.get<Detail>(base) });
  useToastOnError(q);

  const [newPassword, setNewPassword] = useState("");
  const [planId, setPlanId] = useState("");
  const [extendDays, setExtendDays] = useState("30");
  const [convPlan, setConvPlan] = useState("");
  const [convDays, setConvDays] = useState("30");
  const [resetCode, setResetCode] = useState("");

  const client = q.data?.client;
  const plans = q.data?.plans;
  const payments = q.data?.payments ?? [];
  const paidPlans = plans?.filter((p) => p.name !== "Trial"); // template: `for p in plans if p.name != 'Trial'`

  useEffect(() => {
    document.title = client?.shop_name ?? "Client";
  }, [client?.shop_name]);

  // A <select> shows its current plan, or the first option when that plan is not in the (active-only) list — like the HTML one.
  useEffect(() => {
    if (!client || !plans) return;
    setPlanId(String(plans.some((p) => p.id === client.plan_id) ? client.plan_id : (plans[0]?.id ?? "")));
  }, [client, plans]);
  useEffect(() => {
    if (paidPlans) setConvPlan((cur) => (cur && paidPlans.some((p) => String(p.id) === cur) ? cur : String(paidPlans[0]?.id ?? "")));
  }, [plans]);

  if (q.isError) return <div className="alert alert-warning">Client not found.</div>;
  if (!client || !plans) return <div className="text-muted text-center py-5">Loading…</div>;

  const form = (e: FormEvent, fn: () => Promise<boolean>) => {
    e.preventDefault();
    void fn();
  };

  return (
    <>
      <div className="d-flex align-items-center mb-3 gap-2">
        <Link className="btn btn-sm btn-outline-dark" to={`${SA_ROOT}/clients`}>
          Back to Clients
        </Link>
        <h5 className="mb-0">{client.shop_name}</h5>
      </div>

      <div className="card p-3 mb-3">
        <div className="d-flex justify-content-between align-items-start">
          <div className="row flex-grow-1">
            <div className="col-6">
              <p className="mb-1"><strong>Client Code:</strong> {client.client_code}</p>
              <p className="mb-1"><strong>Owner:</strong> {client.owner_name}</p>
              <p className="mb-1"><strong>Mobile:</strong> {client.mobile}</p>
              <p className="mb-1"><strong>Email:</strong> {client.email || "—"}</p>
              <p className="mb-1"><strong>GST:</strong> {client.gst_number || "—"}</p>
            </div>
            <div className="col-6">
              <p className="mb-1">
                <strong>Plan:</strong> {client.plan_name} {client.is_trial && <span className="badge bg-warning">Trial</span>}
              </p>
              <p className="mb-1">
                <strong>Status:</strong> <span className={`badge bg-${statusBadge(client.status, "danger")}`}>{client.status}</span>
              </p>
              <p className="mb-1">
                <strong>Subscription Expiry:</strong> {client.subscription_expiry} ({client.days_until_expiry} days
                {client.is_expired ? " — EXPIRED" : ""})
              </p>
              <p className="mb-1"><strong>Sales Executive:</strong> {client.sales_executive_name || "—"}</p>
              <p className="mb-1"><strong>Created:</strong> {fmtDT(client.created_at)}</p>
            </div>
          </div>
          <Link className="btn btn-sm btn-outline-primary ms-3" to={`${SA_ROOT}/clients/${client.id}/edit`}>
            Edit Details
          </Link>
        </div>
      </div>

      <div className="row g-3">
        <div className="col-md-6">
          <div className="card p-3 h-100">
            <h6 className="fw-bold">Reset Owner Password</h6>
            <form
              onSubmit={(e) =>
                form(e, () => run(() => api.post<Msg>(`${base}/reset-password`, { new_password: newPassword }), () => setNewPassword("")))
              }
            >
              <div className="input-group">
                <input
                  className="form-control"
                  type="text"
                  name="new_password"
                  placeholder="New password"
                  required
                  minLength={4}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                />
                <button className="btn btn-outline-danger" disabled={busy}>Reset</button>
              </div>
            </form>
          </div>
        </div>

        <div className="col-md-6">
          <div className="card p-3 h-100">
            <h6 className="fw-bold">Change Plan</h6>
            <form className="d-flex gap-2" onSubmit={(e) => form(e, () => run(() => api.post<Msg>(`${base}/change-plan`, { plan_id: planId })))}>
              <select className="form-select" name="plan_id" value={planId} onChange={(e) => setPlanId(e.target.value)}>
                {plans.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
              <button className="btn btn-outline-primary" disabled={busy}>Change</button>
            </form>
          </div>
        </div>

        <div className="col-md-6">
          <div className="card p-3 h-100">
            <h6 className="fw-bold">Extend Subscription</h6>
            <form className="d-flex gap-2" onSubmit={(e) => form(e, () => run(() => api.post<Msg>(`${base}/extend-subscription`, { days: extendDays })))}>
              <input className="form-control" type="number" name="days" placeholder="Days" min={1} required value={extendDays} onChange={(e) => setExtendDays(e.target.value)} />
              <button className="btn btn-outline-success" disabled={busy}>Extend</button>
            </form>
          </div>
        </div>

        {client.is_trial && (
          <div className="col-md-6">
            <div className="card p-3 h-100">
              <h6 className="fw-bold">Convert Trial → Paid</h6>
              <form
                className="d-flex gap-2"
                onSubmit={(e) => form(e, () => run(() => api.post<Msg>(`${base}/convert-trial`, { plan_id: convPlan, days: convDays })))}
              >
                <select className="form-select" name="plan_id" value={convPlan} onChange={(e) => setConvPlan(e.target.value)}>
                  {paidPlans?.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
                <input className="form-control" type="number" name="days" min={1} title="Days" style={{ maxWidth: 90 }} value={convDays} onChange={(e) => setConvDays(e.target.value)} />
                <button className="btn btn-outline-warning" disabled={busy}>Convert</button>
              </form>
            </div>
          </div>
        )}

        <div className="col-md-6">
          <div className="card p-3 h-100">
            <h6 className="fw-bold">Support</h6>
            <button
              type="button"
              className="btn btn-outline-secondary w-100 mb-2"
              disabled={busy}
              onClick={() => {
                if (!confirmAction("Enter support mode as this client's owner? This action is logged.")) return;
                // Flask redirected the browser; a fetch() cannot, so the server returns the one-time URL and the browser
                // navigates to it (D17 / D29): it sets client_session and 302s to "/".
                void run(() => api.post<Msg & { url: string }>(`${base}/login-as`), (res) => window.location.assign(res.url));
              }}
            >
              Login as Client (Support Mode)
            </button>
            <button
              type="button"
              className="btn btn-outline-danger w-100"
              disabled={busy}
              onClick={() => {
                if (!confirmAction("Force logout all active sessions for this client?")) return;
                void run(() => api.post<Msg>(`${base}/force-logout`));
              }}
            >
              Force Logout All Users
            </button>
          </div>
        </div>

        <div className="col-md-6">
          <div className="card p-3 h-100">
            <h6 className="fw-bold">Account Status</h6>
            {client.status !== "suspended" ? (
              <button type="button" className="btn btn-outline-warning w-100 mb-2" disabled={busy} onClick={() => run(() => api.post<Msg>(`${base}/suspend`))}>
                Suspend Client
              </button>
            ) : (
              <button type="button" className="btn btn-outline-success w-100 mb-2" disabled={busy} onClick={() => run(() => api.post<Msg>(`${base}/activate`))}>
                Activate Client
              </button>
            )}
            <button
              type="button"
              className="btn btn-outline-danger w-100"
              disabled={busy}
              onClick={() => {
                if (!confirmAction(`Permanently delete ${client.shop_name}? This cannot be undone.`)) return;
                void run(() => api.post<Msg>(`${base}/delete`), () => navigate(`${SA_ROOT}/clients`, { replace: true }), false);
              }}
            >
              Delete Client Permanently
            </button>
          </div>
        </div>

        <div className="col-md-6">
          <div className="card p-3 h-100 border-danger">
            <h6 className="fw-bold text-danger">Reset Client Data</h6>
            <p className="small text-muted mb-2">
              Deletes ALL of this shop's data (bills, products, stock, customers, suppliers, expenses, staff, website, settings…).
              Only the client record, subscription, payments and the owner login are kept. This cannot be undone.
            </p>
            <form
              className="d-flex gap-2"
              onSubmit={(e) =>
                form(e, async () => {
                  if (!confirmAction(`Reset ALL data of ${client.shop_name}? This cannot be undone.`)) return false;
                  return run(() => api.post<Msg>(`${base}/reset-data`, { confirm_code: resetCode.trim() }), () => setResetCode(""));
                })
              }
            >
              <input
                className="form-control"
                name="confirm_code"
                placeholder={`Type ${client.client_code} to confirm`}
                autoComplete="off"
                value={resetCode}
                onChange={(e) => setResetCode(e.target.value)}
              />
              <button className="btn btn-danger" disabled={busy || resetCode.trim().toUpperCase() !== client.client_code.toUpperCase()}>
                Reset
              </button>
            </form>
          </div>
        </div>
      </div>

      <SaBranchesCard clientId={client.id} />
      <SaGmailCard key={client.id} clientId={client.id} />

      <SaWebsiteCard clientId={client.id} />

      <h6 className="fw-bold mt-4">Payment History</h6>
      <div className="table-responsive">
        <table className="table table-sm bg-white">
          <thead>
            <tr><th>Date</th><th>Amount</th><th>Plan</th><th>Renewal Date</th><th>Status</th></tr>
          </thead>
          <tbody>
            {payments.map((p) => (
              <tr key={p.id}>
                <td>{p.payment_date}</td>
                <td>₹{money2(p.amount)}</td>
                <td>{p.plan_name}</td>
                <td>{p.renewal_date}</td>
                <td>{p.status}</td>
              </tr>
            ))}
            {payments.length === 0 && (
              <tr><td colSpan={5} className="text-muted text-center">No payments recorded yet.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
