import { useState } from "react";
import { Action, Badge, Loaded, Msg, useLoad } from "../ui";
import { patch, post } from "../lib/api";
import { fmtDate } from "../lib/format";

interface U { id: string; username: string; role: string; is_active: boolean; last_login_at: string | null; mfa_enabled: boolean }

export default function Users() {
  const st = useLoad<{ items: U[] }>("/admin-users");
  const [u, setU] = useState(""), [p, setP] = useState(""), [role, setRole] = useState("viewer"), [msg, setMsg] = useState<{ k: "ok" | "error"; t: string } | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    try { await post("/admin-users", { username: u, password: p, role }); setMsg({ k: "ok", t: "Admin added. Tell them to change the password and set up two-step sign-in." }); setU(""); setP(""); st.reload(); } catch (x) { setMsg({ k: "error", t: (x as Error).message }); }
  }
  return (
    <>
      <h2>Admin users</h2>
      <div className="card"><Loaded state={st}>{(d) => (
        <table><thead><tr><th>User</th><th>Role</th><th>Active</th><th>Two-step</th><th>Last sign-in</th><th /></tr></thead>
          <tbody>{d.items.map((x) => (
            <tr key={x.id}><td>{x.username}</td><td>{x.role}</td><td>{x.is_active ? <Badge tone="ok">yes</Badge> : <Badge tone="bad">disabled</Badge>}</td><td>{x.mfa_enabled ? "on" : "off"}</td><td>{fmtDate(x.last_login_at)}</td>
              <td>
                <Action label={x.is_active ? "Disable" : "Enable"} danger={x.is_active} run={() => patch(`/admin-users/${x.id}`, { is_active: !x.is_active })} confirmText={x.is_active ? `${x.username} will be signed out and cannot sign in.` : `Let ${x.username} sign in again?`} onDone={st.reload} />{" "}
                {x.mfa_enabled && <Action label="Reset two-step" run={() => post(`/admin-users/${x.id}/reset-mfa`)} confirmText={`Remove ${x.username}'s second factor (lost phone)? Their sessions end.`} onDone={st.reload} />}
              </td></tr>))}</tbody></table>
      )}</Loaded></div>
      <form className="card" onSubmit={add}><h3>Add an admin</h3>{msg && <Msg kind={msg.k}>{msg.t}</Msg>}
        <div className="row"><input placeholder="Username" value={u} onChange={(e) => setU(e.target.value)} required /><input type="password" placeholder="Temporary password (12+ characters)" value={p} onChange={(e) => setP(e.target.value)} autoComplete="new-password" required />
          <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role"><option value="viewer">viewer (read only)</option><option value="support">support</option><option value="owner">owner</option></select><button>Add</button></div></form>
    </>
  );
}
