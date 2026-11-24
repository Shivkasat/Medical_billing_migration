import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../lib/api";
import { activationBody, EMPTY_SHOP_FORM, normaliseKey, validateShopForm, type ShopForm } from "../lib/licence";
import { LICENCE_STATUS_KEY } from "../auth/FirstRunGate";

// Desktop bundle only (S3c). First run: licence key + the shop owner's details -> POST /api/license/activate. The service checks the key with the
// licence server, then creates the shop with the shop id from the licence. The password never leaves this computer.
const FIELDS: { name: keyof ShopForm; label: string; type?: string; placeholder?: string; auto?: string }[] = [
  { name: "licenseKey", label: "Licence key", placeholder: "MVLK-XXXXX-XXXXX-XXXXX-XXXXX", auto: "off" },
  { name: "shopName", label: "Shop name" },
  { name: "ownerName", label: "Owner name" },
  { name: "mobile", label: "Mobile number", type: "tel" },
  { name: "email", label: "Email (optional)", type: "email" },
  { name: "username", label: "Owner username", auto: "username" },
  { name: "password", label: "Password (8 or more characters)", type: "password", auto: "new-password" },
  { name: "password2", label: "Repeat password", type: "password", auto: "new-password" },
];

export default function ActivationPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [form, setForm] = useState<ShopForm>(EMPTY_SHOP_FORM);
  const [errors, setErrors] = useState<Partial<Record<keyof ShopForm, string>>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    document.title = "Activate Medverse";
  }, []);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setServerError(null);
    const found = validateShopForm(form);
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      await api.post("/api/license/activate", activationBody(form));
      await qc.invalidateQueries({ queryKey: LICENCE_STATUS_KEY });
      setForm(EMPTY_SHOP_FORM);                      // do not keep the password in memory longer than needed
      setDone(true);
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : "Could not reach the Medverse service on this computer. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="container py-5" style={{ maxWidth: 480 }}>
        <div className="alert alert-success">Medverse is activated and your shop is ready.</div>
        <button type="button" className="btn btn-brand" onClick={() => navigate("/login", { replace: true })}>Sign in</button>
      </div>
    );
  }

  return (
    <div className="bg-light">
      <div className="container d-flex align-items-center justify-content-center py-4" style={{ minHeight: "100vh" }}>
        <div className="card shadow-sm" style={{ maxWidth: 460, width: "100%" }}>
          <div className="card-body p-4">
            <h4 className="mb-1 text-center">Activate Medverse</h4>
            <p className="text-muted small text-center">The first activation needs the internet and a licence key from your vendor.</p>
            {serverError && <div className="alert alert-danger py-2" role="alert">{serverError}</div>}
            <form onSubmit={onSubmit} noValidate>
              {FIELDS.map((f) => (
                <div className="mb-3" key={f.name}>
                  <label className="form-label" htmlFor={f.name}>{f.label}</label>
                  <input
                    id={f.name}
                    name={f.name}
                    type={f.type ?? "text"}
                    className={`form-control${errors[f.name] ? " is-invalid" : ""}`}
                    placeholder={f.placeholder}
                    autoComplete={f.auto}
                    autoFocus={f.name === "licenseKey"}
                    value={form[f.name]}
                    onChange={(ev) => setForm({ ...form, [f.name]: f.name === "licenseKey" ? ev.target.value.toUpperCase() : ev.target.value })}
                    onBlur={() => f.name === "licenseKey" && setForm((cur) => ({ ...cur, licenseKey: normaliseKey(cur.licenseKey) }))}
                  />
                  {errors[f.name] && <div className="invalid-feedback">{errors[f.name]}</div>}
                </div>
              ))}
              <button type="submit" className="btn btn-brand w-100" disabled={busy}>
                {busy ? "Activating…" : "Activate"}
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
