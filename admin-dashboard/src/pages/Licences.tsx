import { useState } from "react";
import { Action, Badge, Loaded, Msg, useLoad } from "../ui";
import { post } from "../lib/api";
import { canWrite, fmtDate, licenceTone, syncTone } from "../lib/format";
import { DESKTOP_LAUNCH } from "../config";

interface Lic { id: string; store_id?: string; key_hint: string; plan: string; term: string; device_limit: number; starts_at: string; expires_at: string; state: string; status: string; active_devices?: number; revoked_reason: string | null; revoked_at: string | null; offline_grace_days: number }
interface Dev { id: string; name: string; status: string; app_version: string | null; first_seen_at: string; last_seen_at: string; deactivated_at: string | null; deactivated_by: string | null }
interface Detail { licence: Lic; tenant: { id: string; store_id: string; name: string }; devices: Dev[]; activations: { at: string; action: string; result: string; error_code: string | null; app_version: string | null; ip: string | null }[] }

function OwnerRecovery({ deviceId }: { deviceId: string }) {
  const [recovery, setRecovery] = useState<{ code: string; expires_at: string } | null>(null);
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  return <div>
    {recovery ? <>
        <label>Single-use recovery code <textarea readOnly value={recovery.code} onFocus={(e) => e.target.select()} /></label>
        <p>Expires {fmtDate(recovery.expires_at)}. Enter it under Forgot shop login on this computer to set a new username and password.</p>
        <button type="button" onClick={() => setRecovery(null)}>Close</button>
      </> : <button type="button" disabled={busy} onClick={async () => {
        setBusy(true); setError("");
        try {
          setRecovery(await post<{ code: string; expires_at: string }>(`/devices/${deviceId}/owner-recovery`));
        } catch (err) { setError(err instanceof Error ? err.message : "Could not issue a recovery code."); }
        finally { setBusy(false); }
      }}>{busy ? "Generating code…" : "Recover username and password"}</button>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
// What the sync server reports per computer (S5e devices/status, owner view).
interface SyncDev { device_code: string; label?: string | null; health: string; app_version?: string | null; last_seen_at?: string | null; last_push_at?: string | null; pending_events?: number | null; lag_events?: number | null }

export default function Licences({ role, id }: { role: string; id: string | null }) {
  return id ? <One role={role} id={id} /> : <List role={role} />;
}

function List({ role }: { role: string }) {
  const [state, setState] = useState(""), [store, setStore] = useState("");
  const qs = `limit=100${state ? `&state=${state}` : ""}${store ? `&store_id=${encodeURIComponent(store)}` : ""}`;
  const st = useLoad<{ items: Lic[] }>(`/licences?${qs}`);
  return (
    <>
      <h2>Licences</h2>
      <div className="row">
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label="State"><option value="">All states</option><option value="active">Active</option><option value="expired">Expired</option><option value="revoked">Revoked</option><option value="not_started">Not started</option></select>
        <input placeholder="Store ID (exact)" value={store} onChange={(e) => setStore(e.target.value.trim())} />
      </div>
      <div className="card"><Loaded state={st}>{(d) => (
        <>
          <table><thead><tr><th>Shop</th><th>Key</th><th>Plan</th><th>State</th><th>Computers</th><th>Ends</th></tr></thead>
            <tbody>{d.items.map((l) => <tr key={l.id}><td><a href={`#/licences/${l.id}`}>{l.store_id}</a></td><td>{l.key_hint}</td><td>{l.plan} / {l.term}</td><td><Badge tone={licenceTone(l.state)}>{l.state.replace("_", " ")}</Badge></td><td>{l.active_devices ?? 0} / {l.device_limit}</td><td>{fmtDate(l.expires_at)}</td></tr>)}</tbody></table>
          {d.items.length === 0 && <p className="muted">No licences match.</p>}
        </>
      )}</Loaded></div>
      {canWrite(role, "owner") && <Create onDone={st.reload} />}
    </>
  );
}

function Create({ onDone }: { onDone: () => void }) {
  const [customer, setCustomer] = useState(""), [plan, setPlan] = useState("standard"), [term, setTerm] = useState("annual"), [tenant, setTenant] = useState("");
  const [msg, setMsg] = useState<{ k: "ok" | "error"; t: string } | null>(null), [key, setKey] = useState<string | null>(null);
  const customers = useLoad<{ items: { id: string; name: string }[] }>("/customers?limit=200");
  const tenants = useLoad<{ items: { id: string; store_id: string; name: string }[] }>(customer ? `/tenants?customer_id=${customer}&limit=200` : null);
  async function create(e: React.FormEvent) {
    e.preventDefault(); setMsg(null); setKey(null);
    try { const r = await post<{ license_key: string }>("/licences", { tenant_id: tenant, plan, term }); setKey(r.license_key); setMsg({ k: "ok", t: "Licence created. The key is shown only now: copy it and send it to the customer." }); onDone(); } catch (x) { setMsg({ k: "error", t: (x as Error).message }); }
  }
  return (
    <form className="card" onSubmit={create}>
      <h3>New licence</h3>
      {msg && <Msg kind={msg.k}>{msg.t}</Msg>}
      {key && <p><pre>{key}</pre></p>}
      <div className="row">
        <select value={customer} onChange={(e) => { setCustomer(e.target.value); setTenant(""); }} required aria-label="Customer"><option value="">Customer...</option>{customers.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        <select value={tenant} onChange={(e) => setTenant(e.target.value)} required aria-label="Shop"><option value="">Shop...</option>{tenants.data?.items.map((t) => <option key={t.id} value={t.id}>{t.store_id} {t.name}</option>)}</select>
        <select value={plan} onChange={(e) => setPlan(e.target.value)} aria-label="Plan"><option>starter</option><option>standard</option><option>pro</option></select>
        <select value={term} onChange={(e) => setTerm(e.target.value)} aria-label="Term"><option>annual</option><option>monthly</option></select>
        <button disabled={!tenant}>Create licence</button>
      </div>
    </form>
  );
}

function One({ role, id }: { role: string; id: string }) {
  const st = useLoad<Detail>(`/licences/${id}`);
  const [reason, setReason] = useState("");
  return (
    <>
      <p><a href="#/licences">&larr; Licences</a></p>
      <Loaded state={st}>{(d) => {
        const l = d.licence;
        return (
          <>
            <div className="card">
              <h2>{d.tenant.name} <span className="muted small">{d.tenant.store_id}</span></h2>
              <p><Badge tone={licenceTone(l.state)}>{l.state.replace("_", " ")}</Badge> {l.plan} / {l.term} · key {l.key_hint} · {l.active_devices ?? 0} of {l.device_limit} computers · works offline {l.offline_grace_days} days</p>
              <p className="muted">{fmtDate(l.starts_at)} to {fmtDate(l.expires_at)}{l.revoked_at ? ` · revoked ${fmtDate(l.revoked_at)}: ${l.revoked_reason ?? ""}` : ""}</p>
              {canWrite(role, "owner") && (
                <div className="row">
                  <Action label="Renew" run={() => post(`/licences/${l.id}/renew`, {})} confirmText={`Extend this licence by one ${l.term === "monthly" ? "month" : "year"}?`} onDone={st.reload} />
                  {l.status === "active" ? (
                    <>
                      <input placeholder="Reason (required to revoke)" value={reason} onChange={(e) => setReason(e.target.value)} />
                      <Action label="Revoke" danger disabled={!reason.trim()} run={() => post(`/licences/${l.id}/revoke`, { reason: reason.trim() })} confirmText="Every computer of this shop will stop working at its next check. Revoke?" onDone={st.reload} />
                    </>
                  ) : l.status === "revoked" ? <Action label="Reinstate" run={() => post(`/licences/${l.id}/reinstate`, {})} confirmText="Let this licence work again?" onDone={st.reload} /> : null}
                </div>
              )}
            </div>
            <div className="card"><h3>Computers</h3>
              <table><thead><tr><th>Name</th><th>Status</th><th>Version</th><th>Last seen</th><th /></tr></thead>
                <tbody>{d.devices.map((v) => <tr key={v.id}><td>{v.name}</td><td>{v.status}{v.deactivated_by ? ` (by ${v.deactivated_by})` : ""}</td><td>{v.app_version ?? "-"}</td><td>{fmtDate(v.last_seen_at)}</td>
                  <td>{v.status === "active" && canWrite(role, "support") && <Action label="Deactivate" danger run={() => post(`/devices/${v.id}/deactivate`, {})} confirmText={`Free the seat of ${v.name}? It stops syncing and must be activated again.`} onDone={st.reload} />}
                    {v.status === "active" && canWrite(role, "owner") && <OwnerRecovery deviceId={v.id} />}</td></tr>)}</tbody></table>
              {d.devices.length === 0 && <p className="muted">No computer has activated this licence yet.</p>}
            </div>
            {!DESKTOP_LAUNCH && role === "owner" && <SyncBlock store={d.tenant.store_id} />}
            <div className="card"><h3>Recent activity</h3>
              <table><thead><tr><th>When</th><th>What</th><th>Result</th><th>Version</th></tr></thead>
                <tbody>{d.activations.map((a, i) => <tr key={i}><td>{fmtDate(a.at)}</td><td>{a.action}</td><td>{a.result}{a.error_code ? ` (${a.error_code})` : ""}</td><td>{a.app_version ?? "-"}</td></tr>)}</tbody></table>
            </div>
          </>
        );
      }}</Loaded>
    </>
  );
}

// Sync health of one shop, asked from the sync server on demand (owner only). A failure here never hides the rest of the page.
function SyncBlock({ store }: { store: string }) {
  const [want, setWant] = useState(false);
  const st = useLoad<{ devices?: SyncDev[]; summary?: Record<string, number> }>(want ? `/fleet/sync/${store}` : null);
  return (
    <div className="card"><h3>Sync</h3>
      {!want ? <button className="secondary" onClick={() => setWant(true)}>Check sync status</button> : (
        <Loaded state={st}>{(d) => (
          <>
            <table><thead><tr><th>Computer</th><th>Health</th><th>Version</th><th>Last seen</th><th>Last upload</th><th>Waiting to upload</th><th>Behind by</th></tr></thead>
              <tbody>{(d.devices ?? []).map((x) => <tr key={x.device_code}><td>{x.label ?? x.device_code}</td><td><Badge tone={syncTone(x.health)}>{x.health}</Badge></td><td>{x.app_version ?? "-"}</td><td>{x.last_seen_at ? fmtDate(x.last_seen_at) : "never"}</td><td>{x.last_push_at ? fmtDate(x.last_push_at) : "never"}</td><td>{x.pending_events ?? "-"}</td><td>{x.lag_events ?? "-"}</td></tr>)}</tbody></table>
            {(d.devices ?? []).length === 0 && <p className="muted">The sync server knows no computer of this shop yet.</p>}
            <button className="secondary" onClick={st.reload}>Refresh</button>
          </>
        )}</Loaded>
      )}
      <p className="muted small">Taken live from the sync server; nothing is stored here.</p>
    </div>
  );
}
