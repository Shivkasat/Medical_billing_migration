import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../lib/api";
import { useAuth } from "../auth/AuthContext";

// Port of the legacy login page (templates/client/login.html): same card, title, labels and red error box.
// Differences (tracker D16): the form posts JSON to /api/auth/login instead of a form POST + redirect, and the
// error comes from the response ("Access Denied", or the rate-limit message) instead of a flashed message.
// On success the guard (GuestOnly) moves the user on, so this page never navigates by itself.
export default function LoginPage() {
  const { login } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = "Sign in — Mobile Shop Manager";
  }, []);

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
    <div className="bg-light">
      <div className="container d-flex align-items-center justify-content-center" style={{ minHeight: "100vh" }}>
        <div className="card shadow-sm" style={{ maxWidth: 380, width: "100%" }}>
          <div className="card-body p-4">
            <h4 className="mb-3 text-center">Mobile Shop Manager</h4>

            {error && <div className="alert alert-danger py-2">{error}</div>}

            <form onSubmit={onSubmit}>
              <div className="mb-3">
                <label className="form-label" htmlFor="username">
                  Username
                </label>
                <input
                  id="username"
                  type="text"
                  name="username"
                  className="form-control"
                  required
                  autoFocus
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                />
              </div>
              <div className="mb-3">
                <label className="form-label" htmlFor="password">
                  Password
                </label>
                <input
                  id="password"
                  type="password"
                  name="password"
                  className="form-control"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
              <button type="submit" className="btn btn-primary w-100" disabled={busy}>
                Sign in
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
