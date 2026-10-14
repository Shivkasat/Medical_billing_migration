import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useToast } from "../ui/Toast";
import { SA_BASE, SA_ROOT, type SaClient, type SaPlan } from "./saTypes";

// Two legacy pages in one component:
//  * /clients/new       <- superadmin/new_client.html  (shop details, subscription, owner login; POST /api/superadmin/clients)
//  * /clients/:id/edit  <- superadmin/edit_client.html (details only; PUT /api/superadmin/clients/{id})
// Legacy flashed the error above the form and kept the page; here the error box shows the server text and the typed
// values stay. Success: create -> client list, edit -> client detail (both with the server's message as a toast).
interface NewData {
  plans: SaPlan[];
  sales_executives: { id: number; name: string; username: string }[];
}

interface FormState {
  shop_name: string;
  owner_name: string;
  mobile: string;
  email: string;
  address: string;
  gst_number: string;
  sales_executive_id: string;
  plan_id: string;
  subscription_expiry: string;
  is_trial: boolean;
  username: string;
  password: string;
}

const EMPTY: FormState = {
  shop_name: "", owner_name: "", mobile: "", email: "", address: "", gst_number: "",
  sales_executive_id: "", plan_id: "", subscription_expiry: "", is_trial: false, username: "", password: "",
};

export default function SaClientFormPage() {
  const { id } = useParams();
  const isEdit = id !== undefined;
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = isEdit ? "Edit client" : "Create Client";
  }, [isEdit]);

  const newData = useQuery({
    queryKey: ["sa", "clients", "new"],
    queryFn: () => api.get<NewData>(`${SA_BASE}/clients/new`),
    enabled: !isEdit,
  });
  const existing = useQuery({
    queryKey: ["sa", "client", id],
    queryFn: () => api.get<{ client: SaClient }>(`${SA_BASE}/clients/${id}`),
    enabled: isEdit,
  });
  useToastOnError(newData);
  useToastOnError(existing);

  // The <select> of the legacy form had no blank option: the first active plan is pre-selected.
  const firstPlan = newData.data?.plans[0]?.id;
  useEffect(() => {
    if (firstPlan !== undefined) setForm((f) => (f.plan_id ? f : { ...f, plan_id: String(firstPlan) }));
  }, [firstPlan]);

  const c = existing.data?.client;
  useEffect(() => {
    if (c) {
      setForm((f) => ({
        ...f,
        shop_name: c.shop_name, owner_name: c.owner_name, mobile: c.mobile,
        email: c.email ?? "", address: c.address ?? "", gst_number: c.gst_number ?? "",
      }));
    }
  }, [c]);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((f) => ({ ...f, [key]: value }));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    const details = {
      shop_name: form.shop_name, owner_name: form.owner_name, mobile: form.mobile,
      email: form.email, address: form.address, gst_number: form.gst_number,
    };
    try {
      const res = isEdit
        ? await api.put<{ message: string }>(`${SA_BASE}/clients/${id}`, details)
        : await api.post<{ message: string }>(`${SA_BASE}/clients`, {
            ...details,
            sales_executive_id: form.sales_executive_id,
            plan_id: form.plan_id,
            subscription_expiry: form.subscription_expiry,
            is_trial: form.is_trial,
            username: form.username,
            password: form.password,
          });
      toast(res.message, "success");
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] === "sa" && q.queryKey[1] !== "me" });
      navigate(isEdit ? `${SA_ROOT}/clients/${id}` : `${SA_ROOT}/clients`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server. Please try again.");
      setBusy(false);
    }
  }

  const input = (name: keyof FormState, label: string, opts: { required?: boolean; type?: string; wrap?: string } = {}) => (
    <div className={opts.wrap ?? "col-6"}>
      <label className="form-label" htmlFor={`f-${name}`}>
        {label}
        {opts.required ? " *" : ""}
      </label>
      <input
        id={`f-${name}`}
        className="form-control"
        name={name}
        type={opts.type ?? "text"}
        required={opts.required}
        value={form[name] as string}
        onChange={(e) => set(name, e.target.value as never)}
      />
    </div>
  );

  if (isEdit && existing.isError) return <div className="alert alert-warning">Client not found.</div>;

  return (
    <div style={{ maxWidth: isEdit ? 600 : 680 }} className="mx-auto">
      <Link className="btn btn-sm btn-outline-dark mb-3" to={isEdit ? `${SA_ROOT}/clients/${id}` : `${SA_ROOT}/clients`}>
        Back
      </Link>
      {error && <div className="alert alert-danger py-2">{error}</div>}
      <form className="card p-4" onSubmit={onSubmit}>
        {!isEdit && <h6 className="fw-bold mb-3">Shop Details</h6>}
        <div className="row g-2">
          {input("shop_name", "Shop Name", { required: true })}
          {input("owner_name", "Owner Name", { required: true })}
          {input("mobile", "Mobile", { required: true })}
          {input("email", "Email")}
          {input("address", "Address", { wrap: "col-12" })}
          {isEdit ? (
            input("gst_number", "GST Number", { wrap: "col-12" })
          ) : (
            <>
              {input("gst_number", "GST Number")}
              <div className="col-6">
                <label className="form-label" htmlFor="f-sales_executive_id">Assign Sales Executive</label>
                <select
                  id="f-sales_executive_id"
                  className="form-select"
                  value={form.sales_executive_id}
                  onChange={(e) => set("sales_executive_id", e.target.value)}
                >
                  <option value="">-- None (Direct Super Admin client) --</option>
                  {newData.data?.sales_executives.map((se) => (
                    <option key={se.id} value={se.id}>
                      {se.name} ({se.username})
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}
        </div>

        {!isEdit && (
          <>
            <h6 className="fw-bold mt-4 mb-3">Subscription</h6>
            <div className="row g-2">
              <div className="col-6">
                <label className="form-label" htmlFor="f-plan_id">Plan *</label>
                <select id="f-plan_id" className="form-select" required value={form.plan_id} onChange={(e) => set("plan_id", e.target.value)}>
                  {newData.data?.plans.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} (₹{p.price_monthly}/mo)
                    </option>
                  ))}
                </select>
              </div>
              {input("subscription_expiry", "Subscription Expiry", { required: true, type: "date" })}
              <div className="col-12">
                <div className="form-check">
                  <input className="form-check-input" type="checkbox" id="isTrial" checked={form.is_trial} onChange={(e) => set("is_trial", e.target.checked)} />
                  <label className="form-check-label" htmlFor="isTrial">Mark as Trial Account</label>
                </div>
              </div>
            </div>

            <h6 className="fw-bold mt-4 mb-3">Owner Login Credentials</h6>
            <div className="row g-2">
              {input("username", "Username", { required: true })}
              {input("password", "Password", { required: true, type: "password" })}
            </div>
          </>
        )}

        <button className="btn btn-primary w-100 mt-4" type="submit" disabled={busy}>
          {isEdit ? "Save Changes" : "Create Client"}
        </button>
      </form>
      {isEdit && (
        <p className="text-muted small mt-2">
          To change plan, password, or subscription expiry, use the action cards on the client's detail page instead.
        </p>
      )}
    </div>
  );
}
