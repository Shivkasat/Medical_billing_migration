import { useState } from "react";
import { Badge, Loaded, useLoad } from "../ui";
import { ago, fmtDate, licenceTone, standingLabel, standingTone } from "../lib/format";

interface Dev { device_id: string; name: string; status: string; app_version: string | null; standing: string; last_seen_at: string; days_since_seen: number; licence_id: string; licence_state: string; store_id: string; tenant_name: string; customer_name: string }

export default function Devices({ role }: { role: string }) {
  const [q, setQ] = useState(""), [version, setVersion] = useState(""), [stale, setStale] = useState(""), [status, setStatus] = useState("");
  const qs = `limit=200${q ? `&q=${encodeURIComponent(q)}` : ""}${version ? `&version=${encodeURIComponent(version)}` : ""}${stale ? `&stale_days=${stale}` : ""}${status ? `&status=${status}` : ""}`;
  const st = useLoad<{ items: Dev[]; latest_stable: string | null }>(`/fleet/devices?${qs}`);
  const denied = useLoad<{ items: { at: string; action: string; error_code: string | null; app_version: string | null; store_id: string | null; ip: string | null }[] }>(role === "viewer" ? null : "/fleet/denied?hours=24&limit=50");
  return (
    <>
      <h2>Computers</h2>
      <div className="row">
        <input placeholder="Search computer, shop, customer" value={q} onChange={(e) => setQ(e.target.value)} />
        <input placeholder="Exact version, e.g. 1.0.0" value={version} onChange={(e) => setVersion(e.target.value.trim())} />
        <select value={stale} onChange={(e) => setStale(e.target.value)} aria-label="Not seen for"><option value="">Seen any time</option><option value="7">Not seen for 7+ days</option><option value="14">Not seen for 14+ days</option><option value="30">Not seen for 30+ days</option></select>
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="">Any status</option><option value="active">Active</option><option value="deactivated">Deactivated</option></select>
      </div>
      <div className="card"><Loaded state={st}>{(d) => (
        <>
          <p className="muted small">Version and last seen are what each computer told the licence server at its last activation or check. Newest stable release known here: {d.latest_stable ?? "none registered"}.</p>
          <table><thead><tr><th>Computer</th><th>Shop / customer</th><th>Version</th><th>Last seen</th><th>Licence</th></tr></thead>
            <tbody>{d.items.map((x) => (
              <tr key={x.device_id}>
                <td>{x.name}{x.status !== "active" && <> <Badge tone="muted">{x.status}</Badge></>}</td>
                <td>{x.store_id}<br /><span className="muted small">{x.tenant_name} · {x.customer_name}</span></td>
                <td>{x.app_version ?? "-"} <Badge tone={standingTone(x.standing)}>{standingLabel(x.standing)}</Badge></td>
                <td title={fmtDate(x.last_seen_at)}>{ago(x.days_since_seen)}</td>
                <td><a href={`#/licences/${x.licence_id}`}><Badge tone={licenceTone(x.licence_state)}>{x.licence_state.replace("_", " ")}</Badge></a></td>
              </tr>))}</tbody></table>
          {d.items.length === 0 && <p className="muted">No computers match.</p>}
        </>
      )}</Loaded></div>
      {role !== "viewer" && (
        <div className="card"><h3>Refused requests, last 24 hours</h3>
          <Loaded state={denied}>{(d) => (
            <>
              <table><thead><tr><th>When</th><th>What</th><th>Why</th><th>Shop</th><th>Version</th></tr></thead>
                <tbody>{d.items.map((x, i) => <tr key={i}><td>{fmtDate(x.at)}</td><td>{x.action}</td><td>{x.error_code ?? "-"}</td><td>{x.store_id ?? "-"}</td><td>{x.app_version ?? "-"}</td></tr>)}</tbody></table>
              {d.items.length === 0 && <p className="muted">None.</p>}
            </>
          )}</Loaded>
        </div>
      )}
    </>
  );
}
