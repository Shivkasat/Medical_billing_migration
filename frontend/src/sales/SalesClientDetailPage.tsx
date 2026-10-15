import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { confirmAction } from "../superadmin/saHooks";
import { useSalesAction } from "./salesHooks";
import { SALES_BASE, SALES_ROOT, money2, statusBadge, type SalesClient, type SalesCredentials, type SalesPayment } from "./salesTypes";

// Port of sales/client_detail.html: heading, owner / plan / status / expiry / commission block, Edit Details, three action
// cards (Renew Subscription [30 days], Assign Trial [14 days, confirm()], Send Login Credentials) and the payment history.
// Flask flashed the result and reloaded; here renew / assign-trial toast the server's message and refetch the page data,
// and "Prepare Message" opens the credentials page (the legacy POST response was that page).
interface Detail {
  client: SalesClient;
  payments: SalesPayment[];
  commission_earned: number;
}
type Msg = { message: string };

export default function SalesClientDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { busy, run } = useSalesAction();
  const base = `${SALES_BASE}/clients/${id}`;

  const q = useQuery({ queryKey: ["sales", "client", id], queryFn: () => api.get<Detail>(base) });
  useToastOnError(q);

  const [renewDays, setRenewDays] = useState("30");
  const [trialDays, setTrialDays] = useState("14");

  const client = q.data?.client;
  useEffect(() => {
    document.title = client?.shop_name ?? "Client";
  }, [client?.shop_name]);

  // 404 "Client not found." / 403 "Access Denied" (somebody else's client) — show the server's text.
  if (q.isError) return <div className="alert alert-warning">{q.error instanceof Error ? q.error.message : "Client not found."}</div>;
  if (!q.data || !client) return <div className="text-muted text-center py-5">Loading…</div>;
  const { payments, commission_earned } = q.data;

  const form = (e: FormEvent, fn: () => Promise<boolean>) => {
    e.preventDefault();
    void fn();
  };

  return (
    <>
      <h4>
        {client.shop_name} <small className="text-muted">{client.client_code}</small>
      </h4>
      <p>
        Owner: {client.owner_name} · Mobile: {client.mobile}
        <br />
        Plan: {client.plan_name} {client.is_trial && <span className="badge bg-warning">Trial</span>} · Status:{" "}
        <span className={`badge bg-${statusBadge(client.status, "danger")}`}>{client.status}</span>
        <br />
        Expiry: {client.subscription_expiry} ({client.days_until_expiry} days{client.is_expired ? " — EXPIRED" : ""})
        <br />
        Commission earned (this client): ₹{money2(commission_earned)}
      </p>
      <Link className="btn btn-sm btn-outline-primary mb-3" to={`${SALES_ROOT}/clients/${client.id}/edit`}>
        Edit Details
      </Link>

      <div className="row g-3 mb-3">
        <div className="col-md-4">
          <div className="card p-3">
            <strong>Renew Subscription</strong>
            <form
              className="d-flex gap-2 mt-2"
              onSubmit={(e) => form(e, () => run(() => api.post<Msg>(`${base}/renew`, { days: renewDays })))}
            >
              <input className="form-control" type="number" name="days" min={1} required value={renewDays} onChange={(e) => setRenewDays(e.target.value)} />
              <button className="btn btn-outline-success" disabled={busy}>Renew</button>
            </form>
          </div>
        </div>
        <div className="col-md-4">
          <div className="card p-3">
            <strong>Assign Trial</strong>
            <form
              className="d-flex gap-2 mt-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (!confirmAction("Move this client to Trial?")) return;
                void run(() => api.post<Msg>(`${base}/assign-trial`, { days: trialDays }));
              }}
            >
              <input className="form-control" type="number" name="days" min={1} required value={trialDays} onChange={(e) => setTrialDays(e.target.value)} />
              <button className="btn btn-outline-warning" disabled={busy}>Assign</button>
            </form>
          </div>
        </div>
        <div className="col-md-4">
          <div className="card p-3">
            <strong>Send Login Credentials</strong>
            <form
              className="mt-2"
              onSubmit={(e) =>
                form(e, () =>
                  run(
                    () => api.post<SalesCredentials & Partial<Msg>>(`${base}/send-credentials`),
                    (res) => navigate(`${SALES_ROOT}/clients/${client.id}/credentials`, { state: { credentials: res } }),
                  ),
                )
              }
            >
              <button className="btn btn-outline-secondary w-100" disabled={busy}>Prepare Message</button>
            </form>
          </div>
        </div>
      </div>

      <h6>Payment History</h6>
      <div className="table-responsive">
        <table className="table table-sm">
          <thead>
            <tr><th>Date</th><th>Amount</th><th>Plan</th><th>Renewal</th><th>Status</th></tr>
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
