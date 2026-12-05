import { useEffect, useState } from "react";
import { api, loadSession, saveSession, setUnauthorisedHandler, type Session } from "./lib/api";
import { PAGES, parseHash, visiblePages, type Page } from "./lib/format";
import { Msg } from "./ui";
import Overview from "./pages/Overview";
import Customers from "./pages/Customers";
import Licences from "./pages/Licences";
import Devices from "./pages/Devices";
import Releases from "./pages/Releases";
import Audit from "./pages/Audit";
import Account from "./pages/Account";
import Users from "./pages/Users";

const TITLES: Record<Page, string> = { overview: "Overview", customers: "Customers", licences: "Licences", devices: "Devices", releases: "Releases", audit: "Audit log", account: "Account", users: "Admin users" };

function Login({ onIn }: { onIn: (s: Session) => void }) {
  const [username, setU] = useState(""); const [password, setP] = useState(""); const [otp, setO] = useState("");
  const [needOtp, setNeed] = useState(false); const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const r = await api<Session>("POST", "/auth/login", { username, password, ...(otp ? { otp } : {}) });
      saveSession(r); onIn(r);
    } catch (x) {
      const er = x as Error & { code?: string };
      if (er.code === "mfa_required") { setNeed(true); setErr(null); } else setErr(er.message);
    } finally { setBusy(false); }
  }
  return (
    <form className="card login" onSubmit={submit}>
      <h2>Medverse admin</h2>
      {err && <Msg kind="error">{err}</Msg>}
      <label>Username</label><input value={username} onChange={(e) => setU(e.target.value)} autoComplete="username" autoFocus required />
      <label>Password</label><input type="password" value={password} onChange={(e) => setP(e.target.value)} autoComplete="current-password" required />
      {needOtp && <><label>6-digit code from your authenticator app</label><input value={otp} onChange={(e) => setO(e.target.value)} inputMode="numeric" autoComplete="one-time-code" autoFocus required /></>}
      <button disabled={busy}>{busy ? "Signing in..." : "Sign in"}</button>
    </form>
  );
}

export default function App() {
  const [session, setSession] = useState<Session | null>(loadSession());
  const [route, setRoute] = useState(parseHash(window.location.hash));
  useEffect(() => { const f = () => setRoute(parseHash(window.location.hash)); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  useEffect(() => { setUnauthorisedHandler(() => { saveSession(null); setSession(null); }); }, []);
  if (!session) return <Login onIn={setSession} />;

  const pages = visiblePages(session.role);
  const needMfa = !!session.mfa_setup_required;
  const page: Page = needMfa ? "account" : pages.includes(route.page) ? route.page : "overview";
  async function logout() { try { await api("POST", "/auth/logout", {}); } catch { /* the session may already be gone */ } saveSession(null); setSession(null); }

  return (
    <>
      <header>
        <strong>Medverse admin</strong>
        <nav>{PAGES.filter((p) => pages.includes(p)).map((p) => <a key={p} href={`#/${p}`} className={p === page ? "on" : ""} aria-current={p === page ? "page" : undefined}>{TITLES[p]}</a>)}</nav>
        <span className="muted small">{session.username} ({session.role})</span>
        <button className="secondary" onClick={logout}>Sign out</button>
      </header>
      <main>
        {needMfa && <Msg kind="error">This server requires two-step sign-in. Set it up below; nothing else works until then.</Msg>}
        {page === "overview" && <Overview role={session.role} />}
        {page === "customers" && <Customers role={session.role} id={route.id} />}
        {page === "licences" && <Licences role={session.role} id={route.id} />}
        {page === "devices" && <Devices role={session.role} />}
        {page === "releases" && <Releases role={session.role} />}
        {page === "audit" && <Audit />}
        {page === "account" && <Account session={session} onChange={(s) => { saveSession(s); setSession(s); }} />}
        {page === "users" && <Users />}
      </main>
    </>
  );
}
