import { Badge, Loaded, Msg, useLoad } from "../ui";
import { standingLabel, standingTone } from "../lib/format";
import { DESKTOP_LAUNCH } from "../config";

interface Summary { customers: number; tenants: number; licences_active: number; licences_expired: number; licences_revoked: number; devices_active: number }
interface Over { devices_stale: number; stale_days: number; licences_expiring_30d: number; denied_24h: number; sync_pushes_pending: number; sync_pushes_failing: number }
interface Vers { items: { version: string | null; devices: number; standing: string }[]; latest_stable: string | null; min_supported: string | null; note: string }

function Stat({ n, label, tone }: { n: number; label: string; tone?: "warn" | "bad" }) {
  return <div className="stat"><b className={n > 0 && tone ? tone : ""}>{n}</b><span className="muted small">{label}</span></div>;
}

export default function Overview({ role }: { role: string }) {
  const s = useLoad<Summary>("/summary"), o = useLoad<Over>("/fleet/overview"), v = useLoad<Vers>("/fleet/versions");
  return (
    <>
      <h2>Overview</h2>
      <Loaded state={s}>{(d) => <div className="grid"><Stat n={d.customers} label="customers" /><Stat n={d.tenants} label="shops" /><Stat n={d.licences_active} label="active licences" /><Stat n={d.licences_expired} label="expired licences" /><Stat n={d.licences_revoked} label="revoked licences" /><Stat n={d.devices_active} label="active computers" /></div>}</Loaded>
      <Loaded state={o}>{(d) => (
        <>
          <div className="grid">
            <Stat n={d.devices_stale} label={`computers not seen for ${d.stale_days}+ days`} tone="warn" />
            <Stat n={d.licences_expiring_30d} label="licences ending in 30 days" tone="warn" />
            <Stat n={d.denied_24h} label="refused requests (24 h)" tone="warn" />
            {!DESKTOP_LAUNCH && <Stat n={d.sync_pushes_pending} label="status changes waiting for the sync server" tone="warn" />}
            {!DESKTOP_LAUNCH && <Stat n={d.sync_pushes_failing} label="of them failing" tone="bad" />}
          </div>
          {d.sync_pushes_failing > 0 && <Msg kind="error">Some revocations could not be delivered to the sync server yet. They are retried automatically; if this stays, check the sync server address and that the deliver-sync-pushes job runs.</Msg>}
        </>
      )}</Loaded>
      <div className="card">
        <h3>Installed versions</h3>
        <Loaded state={v}>{(d) => (
          <>
            <p className="muted small">Latest stable release registered here: <b>{d.latest_stable ?? "none yet"}</b>{d.min_supported ? <> (minimum supported {d.min_supported})</> : null}. {d.note}</p>
            <table><thead><tr><th>Version</th><th>Computers</th><th>Status</th></tr></thead>
              <tbody>{d.items.map((i) => <tr key={String(i.version)}><td>{i.version ?? "(not reported)"}</td><td>{i.devices}</td><td><Badge tone={standingTone(i.standing)}>{standingLabel(i.standing)}</Badge></td></tr>)}</tbody></table>
            {d.items.length === 0 && <p className="muted">No active computers yet.</p>}
            {role !== "owner" && null}
          </>
        )}</Loaded>
      </div>
    </>
  );
}
