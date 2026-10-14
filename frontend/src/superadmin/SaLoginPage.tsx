import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { ApiError } from "../lib/api";
import { useSuperAdmin } from "./SuperAdminAuth";
import { SA_ROOT } from "./saTypes";

// Port of superadmin/login.html: dark page, white card, "Super Admin Sign In", placeholder inputs, red error box.
// Differences (tracker D28): JSON login instead of a form POST + redirect; the error text comes from the response
// ("Access Denied" / the rate-limit message) instead of a flashed message. Already signed in -> straight to the dashboard
// (or the page the admin was heading to).
interface FromState {
  from?: { pathname?: string };
}

export default function SaLoginPage() {
  const { status, login } = useSuperAdmin();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Admin Sign In";
  }, []);

  if (status === "authenticated") {
    const from = (location.state as FromState | null)?.from?.pathname;
    return <Navigate to={from?.startsWith(SA_ROOT) ? from : `${SA_ROOT}/dashboard`} replace />;
  }

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(username, password);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div style={{ position: "fixed", inset: 0, background: "#111827", display: "flex", alignItems: "center", overflow: "auto" }}>
      <div className="container" style={{ maxWidth: 380 }}>
        <div className="card shadow-lg border-0 p-4">
          <h5 className="mb-3 text-center">Super Admin Sign In</h5>
          {error && <div className="alert alert-danger py-2">{error}</div>}
          <form onSubmit={onSubmit}>
            <div className="mb-2">
              <input
                className="form-control"
                name="username"
                placeholder="Username"
                aria-label="Username"
                required
                autoFocus
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
            <div className="mb-3">
              <input
                className="form-control"
                type="password"
                name="password"
                placeholder="Password"
                aria-label="Password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            <button className="btn btn-dark w-100" type="submit" disabled={busy}>
              Sign In
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
