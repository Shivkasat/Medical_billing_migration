import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useToast } from "../ui/Toast";
import { SA_BASE, SA_ROOT, type SaExec } from "./saTypes";

// superadmin/new_sales_exec.html (/sales-executives/new, POST) and edit_sales_exec.html (/sales-executives/:id/edit, PUT)
// in one component. Edit: the username is shown disabled, the password field is "leave blank to keep". Errors (duplicate
// username 409 ...) appear in the red box above the form and the typed values stay. Success -> the list, with a toast.
export default function SaExecutiveFormPage() {
  const { id } = useParams();
  const isEdit = id !== undefined;
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();

  const [name, setName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [email, setEmail] = useState("");
  const [mobile, setMobile] = useState("");
  const [commission, setCommission] = useState("0");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = isEdit ? "Edit Sales Executive" : "New Sales Executive";
  }, [isEdit]);

  const existing = useQuery({
    queryKey: ["sa", "executive", id],
    queryFn: () => api.get<{ executive: SaExec }>(`${SA_BASE}/sales-executives/${id}`),
    enabled: isEdit,
  });
  useToastOnError(existing);

  const e = existing.data?.executive;
  useEffect(() => {
    if (e) {
      setName(e.name);
      setUsername(e.username);
      setEmail(e.email ?? "");
      setMobile(e.mobile ?? "");
      setCommission(String(e.commission_percent));
    }
  }, [e]);

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = isEdit
        ? await api.put<{ message: string }>(`${SA_BASE}/sales-executives/${id}`, { name, email, mobile, commission_percent: commission, password })
        : await api.post<{ message: string }>(`${SA_BASE}/sales-executives`, { name, username, password, email, mobile, commission_percent: commission });
      toast(res.message, "success");
      await queryClient.invalidateQueries({ predicate: (q) => q.queryKey[0] === "sa" && q.queryKey[1] !== "me" });
      navigate(`${SA_ROOT}/sales-executives`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server. Please try again.");
      setBusy(false);
    }
  }

  if (isEdit && existing.isError) return <div className="alert alert-warning">Sales executive not found.</div>;

  return (
    <div style={{ maxWidth: 500 }} className="mx-auto">
      <Link className="btn btn-sm btn-outline-dark mb-3" to={`${SA_ROOT}/sales-executives`}>
        Back
      </Link>
      {error && <div className="alert alert-danger py-2">{error}</div>}
      <form className="card p-4" onSubmit={onSubmit}>
        <div className="mb-2">
          <label className="form-label" htmlFor="x-username">Username{isEdit ? "" : " *"}</label>
          <input id="x-username" className="form-control" name="username" required={!isEdit} disabled={isEdit} value={username} onChange={(ev) => setUsername(ev.target.value)} />
        </div>
        <div className="mb-2">
          <label className="form-label" htmlFor="x-name">Full Name *</label>
          <input id="x-name" className="form-control" name="name" required value={name} onChange={(ev) => setName(ev.target.value)} />
        </div>
        {!isEdit && (
          <div className="mb-2">
            <label className="form-label" htmlFor="x-password">Password *</label>
            <input id="x-password" className="form-control" type="password" name="password" required value={password} onChange={(ev) => setPassword(ev.target.value)} />
          </div>
        )}
        <div className="mb-2">
          <label className="form-label" htmlFor="x-email">Email</label>
          <input id="x-email" className="form-control" name="email" value={email} onChange={(ev) => setEmail(ev.target.value)} />
        </div>
        <div className="mb-2">
          <label className="form-label" htmlFor="x-mobile">Mobile</label>
          <input id="x-mobile" className="form-control" name="mobile" value={mobile} onChange={(ev) => setMobile(ev.target.value)} />
        </div>
        <div className={isEdit ? "mb-2" : "mb-3"}>
          <label className="form-label" htmlFor="x-commission">Commission %</label>
          <input id="x-commission" className="form-control" type="number" step="0.01" min={0} name="commission_percent" value={commission} onChange={(ev) => setCommission(ev.target.value)} />
        </div>
        {isEdit && (
          <div className="mb-3">
            <label className="form-label" htmlFor="x-password">New Password</label>
            <input id="x-password" className="form-control" type="password" name="password" placeholder="Leave blank to keep current password" value={password} onChange={(ev) => setPassword(ev.target.value)} />
          </div>
        )}
        <button className="btn btn-primary w-100" type="submit" disabled={busy}>
          {isEdit ? "Save Changes" : "Create Sales Executive"}
        </button>
      </form>
    </div>
  );
}
