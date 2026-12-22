import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../auth/AuthContext";

interface Job { id: string; type: string; state: string; stage?: string; error?: string; created_utc: string }
interface Status {
  automatic: boolean; last_success?: string; last_verified?: string; next_due?: string;
  overdue: boolean; state?: string; error?: string; portable_enabled: boolean;
  external_configured: boolean; external: { state?: string; error?: string };
  maintenance: boolean; busy: boolean; jobs: Job[];
  portable: { state?: string; error?: string }; storage_bytes: number; manual_limit: number;
  incomplete_backups: number;
}
interface Backup { id: string; created_utc: string; reason: string; size_bytes: number; verified: boolean; coverage: string; portable: boolean; revision: string; drill_verified_utc?: string }
interface Preview { shop_name?: string; app_version?: string; backup_id: string; created_utc: string; tables: number; confirmation: string; warning: string }
const base = "/api/desktop-backups";
const when = (value?: string) => value ? new Date(value).toLocaleString() : "Not yet";

export function BackupWarning() {
  const { user } = useAuth();
  const query = useQuery({ queryKey: ["desktop-backups", "status"], queryFn: () => api.get<Status>(base + "/status"),
    enabled: __MEDVERSE_DESKTOP__ && !!user?.is_owner, refetchInterval: 30000, retry: false });
  const state = query.data;
  if (!state || (!state.overdue && state.state !== "failed" && !state.maintenance && state.external.state !== "pending" && state.portable.state !== "failed")) return null;
  return <div className="alert alert-warning py-2 mb-3" role="status">
    {state.maintenance ? "Recovery maintenance: billing is paused. " : state.overdue ? "Your local backup is overdue. " : state.state === "failed" ? "The last backup failed. " : state.portable.state === "failed" ? "Portable recovery protection needs attention. " : "Your external backup copy is pending. "}
    Open Settings → Backup &amp; Recovery.
  </div>;
}

export default function BackupRecoveryPane() {
  const cache = useQueryClient();
  const status = useQuery({ queryKey: ["desktop-backups", "status"], queryFn: () => api.get<Status>(base + "/status"), refetchInterval: 5000, retry: false });
  const history = useQuery({ queryKey: ["desktop-backups", "history"], queryFn: () => api.get<{ backups: Backup[] }>(base), retry: false, enabled: !!status.data });
  const drives = useQuery({ queryKey: ["desktop-backups", "destinations"], queryFn: () => api.get<{ destinations: { id: string; label: string }[] }>(base + "/destinations"), retry: false, enabled: !!status.data });
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [selected, setSelected] = useState("");
  const [drive, setDrive] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirmation, setConfirmation] = useState("");
  const [restoring, setRestoring] = useState(false);
  const lastCompleted = status.data?.jobs.find(j => j.state === "succeeded")?.id;
  useEffect(() => { if (lastCompleted) void cache.invalidateQueries({ queryKey: ["desktop-backups", "history"] }); }, [lastCompleted, cache]);
  useEffect(() => {
    if (!restoring || !status.error || !("status" in status.error) || status.error.status !== 403) return;
    // Recovery invalidates old sessions; reloading also drops all stale query
    // caches and bill-form state before the owner signs in again.
    window.location.assign("/login");
  }, [restoring, status.error]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const refresh = () => cache.invalidateQueries({ queryKey: ["desktop-backups"] });
  const action = async (run: () => Promise<void>) => {
    setBusy(true); setError(""); setMessage("");
    try { await run(); await refresh(); } catch (err) { setError(errorMessage(err)); } finally { setBusy(false); }
  };
  const job = (type: "backup" | "drill", backup_id?: string) => action(async () => {
    await api.post(base + "/jobs", { type, backup_id });
    setMessage(type === "backup" ? "Backup started. You can keep billing." : "Restore drill started in a separate database. Your live data is unchanged.");
  });
  if (status.isPending) return <p>Loading backup status…</p>;
  if (status.error) return <div className="alert alert-warning">{errorMessage(status.error)}<button className="btn btn-link" onClick={() => void refresh()}>Retry</button></div>;
  const state = status.data!;
  const running = state.maintenance || state.busy || state.jobs.some(j => ["queued", "running"].includes(j.state));
  return <section aria-label="Backup and recovery">
    {error && <div className="alert alert-danger" role="alert">{error}</div>}
    {message && <div className="alert alert-info" role="status">{message}</div>}
    <div className={`alert ${state.overdue || state.state === "failed" || state.maintenance ? "alert-warning" : "alert-success"}`}>
      <strong>{state.maintenance ? "Recovery maintenance — billing paused" : state.state === "failed" ? "Backup needs attention" : state.overdue ? "Backup overdue" : "Local backup is up to date"}</strong>
      {state.error && <div>{state.error}</div>}
    </div>
    <dl className="row mb-3">
      <dt className="col-sm-5">Last local backup</dt><dd className="col-sm-7">{when(state.last_success)}</dd>
      <dt className="col-sm-5">Archive verified</dt><dd className="col-sm-7">{when(state.last_verified)}</dd>
      <dt className="col-sm-5">Next due</dt><dd className="col-sm-7">{when(state.next_due)} · checked every 30 minutes while this PC is on</dd>
      <dt className="col-sm-5">External protection</dt><dd className="col-sm-7">{state.external.state === "verified" ? "Encrypted copy verified" : state.external_configured ? "Copy pending / drive unavailable" : "Not configured — backups on this PC cannot protect against losing it"}</dd>
      <dt className="col-sm-5">Local backup storage</dt><dd className="col-sm-7">{(state.storage_bytes / 1048576).toFixed(1)} MB · up to {state.manual_limit} owner-created manual backups</dd>
    </dl>
    <div className="d-flex gap-2 mb-3"><button className="btn btn-brand" disabled={busy || running} onClick={() => void job("backup")}>Back up now</button><button className="btn btn-outline-secondary" onClick={() => void refresh()}>Refresh history</button></div>
    <p className="text-muted small">Automatic local backups use the existing PostgreSQL service. To configure an external drive, installation administration sets the destination on this PC; the service tests its write and read access. No paid cloud storage is required.</p>
    {state.portable.state === "failed" && <div className="alert alert-warning">{state.portable.error}</div>}
    {state.incomplete_backups > 0 && <div className="alert alert-warning">{state.incomplete_backups} backup archive(s) have missing or invalid manifests. They are excluded from successful history and need support review.</div>}
    {state.portable_enabled && <div className="border rounded p-3 mb-3"><h6>External backup drive</h6>
      <p>Connect a removable USB drive to the shop server. Encrypted backups are written to its MediverseBackups folder; the saved recovery key must be kept separately.</p>
      <label className="form-label" htmlFor="backupDrive">Removable drive</label><select id="backupDrive" className="form-select mb-2" value={drive} onChange={e => setDrive(e.target.value)}><option value="">Select a drive</option>{drives.data?.destinations.map(d => <option key={d.id} value={d.id}>{d.label}</option>)}</select>
      <button className="btn btn-link px-0" onClick={() => void drives.refetch()}>Refresh drives</button>
      <label className="form-label d-block" htmlFor="backupDrivePassword">Owner password</label><input id="backupDrivePassword" type="password" autoComplete="current-password" className="form-control mb-2" value={password} onChange={e => setPassword(e.target.value)} />
      <button className="btn btn-outline-primary" disabled={busy || running || !drive || !password} onClick={() => void action(async () => { await api.post(base + "/destination", { destination_id: drive, password }); setPassword(""); setMessage("Drive configured and read/write probe passed. Create a backup to verify the encrypted external copy."); })}>Use this drive</button>
      {!drives.data?.destinations.length && <small className="text-muted d-block mt-2">No removable drive detected. For an external SSD or approved network folder, use the administrator backup-config command.</small>}
    </div>}
    {!state.portable_enabled && <div className="border rounded p-3 mb-3">
      <h6>Protect against losing this PC</h6><p>Create an encryption recovery key, save it separately, then make a new backup. Keep both the encrypted backup and key outside this PC.</p>
      <label className="form-label" htmlFor="backupOwnerPassword">Owner password</label>
      <input id="backupOwnerPassword" className="form-control mb-2" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} />
      <button className="btn btn-outline-primary" disabled={busy || !password || running} onClick={() => void action(async () => {
        const response = await api.post<{ key: string }>(base + "/recovery-key", { password }); setKey(response.key); setPassword("");
      })}>Create recovery key</button>
    </div>}
    {key && <div className="alert alert-warning"><strong>Save this key now. It is shown once.</strong><textarea className="form-control my-2" readOnly value={key} aria-label="Recovery key" /><button className="btn btn-outline-dark" onClick={() => {
      const url = URL.createObjectURL(new Blob([key + "\n"], { type: "text/plain" })); const link = document.createElement("a"); link.href = url; link.download = "Mediverse-recovery-key.txt"; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    }}>Save key file</button><button className="btn btn-link" onClick={() => setKey("")}>I saved a separate copy</button></div>}
    <h6>Backup history</h6>
    {history.error && <p className="text-danger">{errorMessage(history.error)}</p>}
    <div className="table-responsive"><table className="table table-sm align-middle"><thead><tr><th>Created</th><th>Reason / size</th><th>Verification</th><th>Actions</th></tr></thead><tbody>
      {history.data?.backups.map(b => <tr key={b.id}><td>{when(b.created_utc)}</td><td>{b.reason}<br />{(b.size_bytes / 1048576).toFixed(1)} MB</td><td>{b.verified ? "Verified when created" : "Verification required"}<br /><small>{b.coverage === "catalog-and-content" ? "Full catalog inventory" : "Legacy verification"}</small>{b.drill_verified_utc && <small className="d-block">Restore tested: {when(b.drill_verified_utc)}</small>}</td><td><div className="d-flex flex-wrap gap-1">
        {b.portable && <a className="btn btn-sm btn-outline-secondary" href={`${base}/${encodeURIComponent(b.id)}/portable`}>Encrypted copy</a>}
        <button className="btn btn-sm btn-outline-secondary" disabled={busy || running || !b.verified || b.coverage !== "catalog-and-content"} onClick={() => void job("drill", b.id)}>Test restore</button>
        <button className="btn btn-sm btn-outline-danger" disabled={busy || running || !b.verified || b.coverage !== "catalog-and-content"} onClick={() => { setSelected(b.id); setPreview(null); setConfirmation(""); setPassword(""); }}>Restore…</button>
      </div></td></tr>)}
      {history.data?.backups.length === 0 && <tr><td colSpan={4}>No completed backups. Create one now.</td></tr>}
    </tbody></table></div>
    {selected && <div className="border border-danger rounded p-3 mb-3"><h6>Replace current shop data</h6>
      <p>All counters must sign in again after recovery. Data recorded after the selected backup time will be lost. Your current database and a safety backup are retained.</p>
      <label className="form-label" htmlFor="restorePassword">Owner password</label><input id="restorePassword" type="password" className="form-control mb-2" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} />
      <button className="btn btn-outline-secondary" disabled={busy || !password} onClick={() => void action(async () => setPreview(await api.post<Preview>(base + "/restore-preview", { backup_id: selected, password, confirmation: "" })))}>Preview recovery point</button>
      {preview && <><p className="mt-3">{preview.shop_name || "This shop"} · {when(preview.created_utc)} · {preview.tables} tables{preview.app_version ? ` · App ${preview.app_version}` : ""}. {preview.warning}</p><label className="form-label" htmlFor="restoreConfirm">Type: <code>{preview.confirmation}</code></label><input id="restoreConfirm" className="form-control mb-2" value={confirmation} onChange={e => setConfirmation(e.target.value)} /><button className="btn btn-danger" disabled={busy || confirmation !== preview.confirmation || !password} onClick={() => void action(async () => {
        await api.post(base + "/restore", { backup_id: selected, password, confirmation }); setRestoring(true); setPassword(""); setSelected(""); setMessage("Recovery requested. This window may disconnect while the service restarts. Reconnect and check the operation result.");
      })}>Restore this backup</button></>}
      <button className="btn btn-link" onClick={() => { setSelected(""); setPassword(""); setPreview(null); }}>Cancel</button>
    </div>}
    <h6>Recent operations</h6>{state.jobs.length === 0 ? <p className="text-muted">No owner operations yet.</p> : <ul className="list-group">{state.jobs.map(j => <li key={j.id} className="list-group-item"><strong>{j.type}</strong> · {j.state}{j.stage ? ` · ${j.stage}` : ""}<small className="d-block text-muted">{when(j.created_utc)}</small>{j.error && <span className="text-danger">{j.error}</span>}</li>)}</ul>}
  </section>;
}
