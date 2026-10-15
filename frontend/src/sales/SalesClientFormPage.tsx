import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useToast } from "../ui/Toast";
import { SALES_BASE, SALES_ROOT, type SalesClient, type SalesPlan } from "./salesTypes";

// Two legacy pages in one component:
//  * /clients/new       <- sales/new_client.html  (placeholder inputs, plan <select>, expiry date, owner login, Trial checkbox)
//  * /clients/:id/edit  <- sales/edit_client.html (labelled contact fields only; plan / status / expiry are not editable here)
// Legacy flashed the error above the form and kept the page; here the red box shows the server text and the typed values
// stay. Success: create -> dashboard, edit -> client detail (both with the server's message as a toast).
interface FormState {
  shop_name: string;
  owner_name: string;
  mobile: string;
  email: string;
  address: string;
  gst_number: string;
  plan_id: string;
  subscription_expiry: string;
  username: string;
  password: string;
  is_trial: boolean;
}

const EMPTY: FormState = {
  shop_name: "", owner_name: "", mobile: "", email: "", address: "", gst_number: "",
  plan_id: "", subscription_expiry: "", username: "", password: "", is_trial: false,
};

export default function SalesClientFormPage() {
  const { id } = useParams();
  const isEdit = id !== undefined;
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const plans = useQuery({
    queryKey: ["sales", "clients", "new"],
    queryFn: () => api.get<{ plans: SalesPlan[] }>(`${SALES_BASE}/clients/new`),
    enabled: !isEdit,
  });
  const existing = useQuery({
    queryKey: ["sales", "client", id],
    queryFn: () => api.get<{ client: SalesClient }>(`${SALES_BASE}/clients/${id}`),
    enabled: isEdit,
  });
  useToastOnError(plans);

  const c = existing.data?.client;
  useEffect(() => {
    document.title = isEdit ? `Edit ${c?.shop_name ?? "client"}` : "New Client";
  }, [isEdit, c?.shop_name]);

  // The <select> of the legacy form had no blank option: the first active plan is pre-selected.
  const firstPlan = plans.data?.plans[0]?.id;
  useEffect(() => {
    if (firstPlan !== undefined) setForm((f) => (f.plan_id ? f : { ...f, plan_id: String(firstPlan) }));
  }, [firstPlan]);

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
        ? await api.put<{ message: string }>(`${SALES_BASE}/clients/${id}`, details)
        : await api.post<{ message: string }>(`${SALES_BASE}/clients`, {
            ...details,
            plan_id: form.plan_id,
            subscription_expiry: form.subscription_expiry,
            username: form.username,
            password: form.password,
            is_trial: form.is_trial,
          });
      toast(res.message, "success");
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] === "sales" && q.queryKey[1] !== "me" });
      navigate(isEdit ? `${SALES_ROOT}/clients/${id}` : `${SALES_ROOT}/dashboard`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server. Please try again.");
      setBusy(false);
    }
  }

  if (isEdit && existing.isError) {
    return <div className="alert alert-warning">{existing.error instanceof Error ? existing.error.message : "Client not found."}</div>;
  }

  const text = (name: keyof FormState, placeholder: string, required = false, type = "text") => (
    <input
      className="form-control mb-2"
      name={name}
      type={type}
      placeholder={placeholder}
      aria-label={placeholder}
      required={required}
      value={form[name] as string}
      onChange={(e) => set(name, e.target.value as never)}
    />
  );
  const labelled = (name: keyof FormState, label: string, required = false, last = false) => (
    <div className={last ? "mb-3" : "mb-2"}>
      <label className="form-label" htmlFor={`s-${name}`}>
        {label}
        {required ? " *" : ""}
      </label>
      <input id={`s-${name}`} className="form-control" name={name} required={required} value={form[name] as string} onChange={(e) => set(name, e.target.value as never)} />
    </div>
  );

  if (isEdit) {
    return (
      <>
        <h4>Edit {c?.shop_name ?? ""}</h4>
        {error && <div className="alert alert-danger">{error}</div>}
        <form className="card p-4" style={{ maxWidth: 520 }} onSubmit={onSubmit}>
          {labelled("shop_name", "Shop Name", true)}
          {labelled("owner_name", "Owner Name", true)}
          {labelled("mobile", "Mobile", true)}
          {labelled("email", "Email")}
          {labelled("address", "Address")}
          {labelled("gst_number", "GST Number", false, true)}
          <button className="btn btn-primary w-100" type="submit" disabled={busy || !c}>
            Save Changes
          </button>
        </form>
      </>
    );
  }

  return (
    <div style={{ maxWidth: 600 }}>
      <h4>New Client</h4>
      {error && <div className="alert alert-danger">{error}</div>}
      <form onSubmit={onSubmit}>
        {text("shop_name", "Shop name", true)}
        {text("owner_name", "Owner name", true)}
        {text("mobile", "Mobile", true)}
        {text("email", "Email")}
        {text("address", "Address")}
        {text("gst_number", "GST number")}
        <select className="form-control mb-2" name="plan_id" aria-label="Plan" required value={form.plan_id} onChange={(e) => set("plan_id", e.target.value)}>
          {plans.data?.plans.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        {text("subscription_expiry", "Subscription expiry", true, "date")}
        {text("username", "Owner login username", true)}
        {text("password", "Owner login password", true, "password")}
        <label className="form-check-label">
          <input type="checkbox" name="is_trial" className="form-check-input" checked={form.is_trial} onChange={(e) => set("is_trial", e.target.checked)} /> Trial
        </label>
        <button className="btn btn-primary w-100 mt-2" type="submit" disabled={busy}>
          Create Client
        </button>
      </form>
    </div>
  );
}
