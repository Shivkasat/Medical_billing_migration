import { useState } from "react";
import { Loaded, useLoad } from "../ui";
import { fmtDate } from "../lib/format";

interface Row { id: number; at: string; actor_type: string; actor_id: string | null; action: string; entity_type: string | null; entity_id: string | null; detail: Record<string, unknown> | null; ip: string | null }

export default function Audit() {
  const [action, setAction] = useState(""), [before, setBefore] = useState<number | null>(null);
  const st = useLoad<{ items: Row[] }>(`/audit-log?limit=50${action ? `&action=${encodeURIComponent(action)}` : ""}${before ? `&before_id=${before}` : ""}`);
  return (
    <>
      <h2>Audit log</h2>
      <div className="row"><input placeholder="Action, e.g. licence.revoke" value={action} onChange={(e) => { setAction(e.target.value.trim()); setBefore(null); }} /></div>
      <div className="card"><Loaded state={st}>{(d) => (
        <>
          <table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>On</th><th>Detail</th><th>IP</th></tr></thead>
            <tbody>{d.items.map((r) => <tr key={r.id}><td>{fmtDate(r.at)}</td><td>{r.actor_type}</td><td>{r.action}</td><td>{r.entity_type ?? ""} {r.entity_id ? r.entity_id.slice(0, 8) : ""}</td><td><pre>{r.detail ? JSON.stringify(r.detail) : ""}</pre></td><td>{r.ip ?? ""}</td></tr>)}</tbody></table>
          {d.items.length === 0 && <p className="muted">Nothing.</p>}
          <div className="row">{before && <button className="secondary" onClick={() => setBefore(null)}>Newest</button>}{d.items.length === 50 && <button className="secondary" onClick={() => setBefore(d.items[d.items.length - 1].id)}>Older</button>}</div>
        </>
      )}</Loaded></div>
      <p className="muted small">Entries cannot be edited or deleted. No licence key, device secret, password or token is ever written here.</p>
    </>
  );
}
