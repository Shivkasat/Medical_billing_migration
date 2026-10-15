import { useEffect, useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { ApiError } from "../lib/api";
import { useSales } from "./SalesAuth";
import { SALES_ROOT } from "./salesTypes";

// Port of sales/login.html: light page, "Sales Executive Login", red error box, Username / Password, "Sign in".
// Differences (tracker D27): JSON login instead of a form POST + redirect; the error text comes from the response
// ("Access Denied" / the rate-limit message) instead of a flashed message. Already signed in -> the dashboard
// (or the page the executive was heading to).
interface FromState {
  from?: { pathname?: string };
}

export default function SalesLoginPage() {
  const { status, login } = useSales();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Sales Login";
  }, []);

  if (status === "authenticated") {
    const from = (location.state as FromState | null)?.from?.pathname;
    return <Navigate to={from?.startsWith(SALES_ROOT) && from !== `${SALES_ROOT}/login` ? from : `${SALES_ROOT}/dashboard`} replace />;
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
    <div className="bg-light" style={{ minHeight: "100vh" }}>
      <div className="container py-5" style={{ maxWidth: 380 }}>
        <h4>Sales Executive Login</h4>
        {error && <div className="alert alert-danger">{error}</div>}
        <form onSubmit={onSubmit}>
          <input
            className="form-control mb-2"
            name="username"
            placeholder="Username"
            aria-label="Username"
            required
            autoFocus
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
          <input
            className="form-control mb-2"
            type="password"
            name="password"
            placeholder="Password"
            aria-label="Password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <button className="btn btn-primary w-100" type="submit" disabled={busy}>
            Sign in
          </button>
        </form>
      </div>
    </div>
  );
}
