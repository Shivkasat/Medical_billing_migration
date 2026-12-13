import { useEffect, useState, type FormEvent } from "react";
import brandLogo from "../../../installer/branding/medivere.svg";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../auth/AuthContext";
import { DEFAULT_SHOP_NAME } from "../lib/nav";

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
  const [recovering, setRecovering] = useState(false);
  const [recoveryCode, setRecoveryCode] = useState("");
  const [notice, setNotice] = useState("");
  const localRecovery = __MEDVERSE_DESKTOP__ && ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);

  useEffect(() => {
    document.title = `Sign in — ${DEFAULT_SHOP_NAME}`;
  }, []);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (localRecovery && recovering) {
        await api.post("/api/license/recover-owner", { code: recoveryCode.trim(), username: username.trim(), password });
        setRecoveryCode("");
        setPassword("");
        setRecovering(false);
        setNotice("Shop login updated. Sign in with your new credentials.");
        setBusy(false);
      } else {
        await login(username, password);
      }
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
            <h4 className="d-flex align-items-center justify-content-center gap-2 mb-3">
              <img src={brandLogo} alt="" width={32} height={32} />
              {DEFAULT_SHOP_NAME}
            </h4>

            {error && <div className="alert alert-danger py-2">{error}</div>}
            {localRecovery && notice && <div role="status" className="alert alert-success py-2">{notice}</div>}

            <form onSubmit={onSubmit}>
              {localRecovery && recovering && <div className="mb-3">
                <label className="form-label" htmlFor="recovery-code">Recovery code</label>
                <textarea id="recovery-code" className="form-control" required maxLength={2048} value={recoveryCode} onChange={(e) => setRecoveryCode(e.target.value)} />
              </div>}
              <div className="mb-3">
                <label className="form-label" htmlFor="username">
                  {localRecovery && recovering ? "New owner username" : "Username"}
                </label>
                <input
                  id="username"
                  type="text"
                  name="username"
                  className="form-control"
                  required
                  minLength={localRecovery && recovering ? 3 : undefined}
                  maxLength={localRecovery && recovering ? 60 : undefined}
                  autoFocus
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                />
              </div>
              <div className="mb-3">
                <label className="form-label" htmlFor="password">
                  {localRecovery && recovering ? "New password" : "Password"}
                </label>
                <input
                  id="password"
                  type="password"
                  name="password"
                  className="form-control"
                  required
                  minLength={localRecovery && recovering ? 8 : undefined}
                  maxLength={localRecovery && recovering ? 200 : undefined}
                  autoComplete={localRecovery && recovering ? "new-password" : "current-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
              <button type="submit" className="btn btn-primary w-100" disabled={busy}>
                {localRecovery && recovering ? "Reset shop login" : "Sign in"}
              </button>
            </form>
            {localRecovery && <button type="button" className="btn btn-link px-0" disabled={busy} onClick={() => {
              setRecovering(!recovering); setUsername(""); setPassword(""); setRecoveryCode(""); setError(null); setNotice("");
            }}>{recovering ? "Back to sign in" : "Forgot shop login?"}</button>}
          </div>
        </div>
      </div>
    </div>
  );
}
