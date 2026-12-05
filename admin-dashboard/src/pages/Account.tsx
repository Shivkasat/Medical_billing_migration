import { useState } from "react";
import { Msg, Action } from "../ui";
import { post, type Session } from "../lib/api";
import { useLoad } from "../ui";

interface Me { username: string; role: string; mfa_enabled: boolean; mfa_available: boolean; mfa_required: boolean }

export default function Account({ session, onChange }: { session: Session; onChange: (s: Session) => void }) {
  const me = useLoad<Me>("/auth/me");
  const [cur, setCur] = useState(""), [neu, setNeu] = useState(""), [pm, setPm] = useState<{ k: "ok" | "error"; t: string } | null>(null);
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null), [code, setCode] = useState(""), [mm, setMm] = useState<{ k: "ok" | "error"; t: string } | null>(null);
  const [dpass, setDpass] = useState(""), [dcode, setDcode] = useState("");
  async function changePw(e: React.FormEvent) {
    e.preventDefault();
    try { await post("/auth/change-password", { current_password: cur, new_password: neu }); setPm({ k: "ok", t: "Password changed. Other sessions were signed out." }); setCur(""); setNeu(""); } catch (x) { setPm({ k: "error", t: (x as Error).message }); }
  }
  async function start() { setMm(null); try { setSetup(await post("/auth/mfa/setup")); } catch (x) { setMm({ k: "error", t: (x as Error).message }); } }
  async function enable(e: React.FormEvent) {
    e.preventDefault();
    try { await post("/auth/mfa/enable", { code }); setSetup(null); setCode(""); setMm({ k: "ok", t: "Two-step sign-in is on." }); me.reload(); onChange({ ...session, mfa_enabled: true, mfa_setup_required: false }); } catch (x) { setMm({ k: "error", t: (x as Error).message }); }
  }
  const d = me.data;
  return (
    <>
      <h2>Account</h2>
      <p className="muted">{session.username} · role {session.role}</p>
      <form className="card" onSubmit={changePw}>
        <h3>Change password</h3>{pm && <Msg kind={pm.k}>{pm.t}</Msg>}
        <div className="row"><input type="password" placeholder="Current password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" required /><input type="password" placeholder="New password (12+ characters)" value={neu} onChange={(e) => setNeu(e.target.value)} autoComplete="new-password" required /><button>Change</button></div>
      </form>
      <div className="card">
        <h3>Two-step sign-in</h3>
        {mm && <Msg kind={mm.k}>{mm.t}</Msg>}
        {me.error && <Msg kind="error">{me.error}</Msg>}
        {d && !d.mfa_available && <p className="muted">Not available: this server has no LICENSE_MFA_KEY.</p>}
        {d && d.mfa_available && !d.mfa_enabled && !setup && <><p>Adds a 6-digit code from an authenticator app to every sign-in.{d.mfa_required ? " This server requires it." : ""}</p><button onClick={start}>Set up</button></>}
        {setup && (
          <form onSubmit={enable}>
            <p>1. In your authenticator app add an account with this key (or the link below). It is shown only now.</p>
            <pre>{setup.secret}</pre><p className="small"><a href={setup.otpauth_uri}>Open in an authenticator app</a></p>
            <p>2. Type the 6-digit code it shows:</p>
            <div className="row"><input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" required /><button>Turn on</button></div>
          </form>
        )}
        {d?.mfa_enabled && (
          <>
            <p>Two-step sign-in is <b>on</b>. Other sessions were signed out when it was turned on.</p>
            {!d.mfa_required && (
              <div className="row"><input type="password" placeholder="Password" value={dpass} onChange={(e) => setDpass(e.target.value)} /><input placeholder="Current 6-digit code" value={dcode} onChange={(e) => setDcode(e.target.value)} inputMode="numeric" />
                <Action label="Turn off" danger disabled={!dpass || !dcode} run={() => post("/auth/mfa/disable", { password: dpass, code: dcode })} confirmText="Sign-ins will need only the password again. Turn off?" onDone={() => { setDpass(""); setDcode(""); me.reload(); onChange({ ...session, mfa_enabled: false }); }} /></div>
            )}
          </>
        )}
        <p className="muted small">Lost your phone? An owner can reset your two-step sign-in under Admin users.</p>
      </div>
    </>
  );
}
