import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api } from "../lib/api";
import { useToast } from "../ui/Toast";

interface Identity { hostname: string; ips: string[]; port: number; tls: { ca_sha256?: string; server_not_after?: string } }
interface Session { id: string; user: string; device: string; ip: string; last_seen_at: string; this_device: boolean }

export default function LanPage() {
  const { user } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const version = useQuery({ queryKey: ["app-version"], queryFn: () => api.get<{ capabilities?: { lan: boolean } }>("/api/app-version") });
  const enabled = !!user?.is_owner && !!version.data?.capabilities?.lan;
  const identity = useQuery({ queryKey: ["lan", "details"], queryFn: () => api.get<Identity>("/api/lan/identity"), enabled });
  const sessions = useQuery({ queryKey: ["lan", "sessions"], queryFn: () => api.get<{ sessions: Session[] }>("/api/lan/sessions"), enabled });
  const revoke = useMutation({
    mutationFn: (id: string) => api.post(id === "all" ? "/api/lan/sessions/logout-all" : `/api/lan/sessions/${encodeURIComponent(id)}/revoke`),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["lan", "sessions"] }); toast("Signed-in devices updated.", "success"); },
    onError: (error: Error) => toast(error.message, "error"),
  });
  if (!user?.is_owner) return <p className="text-muted">Only the shop owner can manage LAN devices.</p>;
  if (version.isPending) return <p>Loading…</p>;
  if (!enabled) return <p className="text-muted">LAN details are available on a LAN Server installation.</p>;
  const info = identity.data;
  return <>
    <h3 className="mb-3">LAN server details</h3>
    {(identity.error || sessions.error) && <div className="alert alert-danger">{identity.error?.message || sessions.error?.message}</div>}
    <section className="card mb-3"><div className="card-body">
      <p>Server: <strong>{info?.hostname}</strong> · HTTPS port {info?.port}</p>
      <p>Addresses: {info?.ips?.join(", ") || "—"}</p>
      <p className="mb-1">Compare this fingerprint on the other PC before approving its certificate:</p>
      <code className="text-break">{info?.tls.ca_sha256 || "Unavailable"}</code>
      <p className="small text-muted mt-2 mb-0">Server certificate valid until {info?.tls.server_not_after || "—"}. Keep the server PC clock correct.</p>
    </div></section>
    <section className="card"><div className="card-body">
      <div className="d-flex justify-content-between gap-2 mb-3"><h5>Signed-in devices</h5>
        <button className="btn btn-sm btn-outline-danger" disabled={revoke.isPending} onClick={() => { if (window.confirm("Sign out every other device? Saved bills remain safe.")) revoke.mutate("all"); }}>Sign out other devices</button></div>
      <div className="table-responsive"><table className="table table-sm"><thead><tr><th>User</th><th>Device</th><th>Address</th><th>Last seen</th><th /></tr></thead>
        <tbody>{sessions.data?.sessions.map(s => <tr key={s.id}><td>{s.user}</td><td>{s.device}{s.this_device && " (this device)"}</td><td>{s.ip}</td><td>{s.last_seen_at ? new Date(s.last_seen_at).toLocaleString() : "—"}</td><td>{!s.this_device && <button className="btn btn-sm btn-outline-danger" disabled={revoke.isPending} onClick={() => { if (window.confirm(`Sign out ${s.device}?`)) revoke.mutate(s.id); }}>Sign out</button>}</td></tr>)}</tbody></table></div>
    </div></section>
  </>;
}
