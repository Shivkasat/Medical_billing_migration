import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";

// Port of the legacy audit_logs.html (Step 8m): Time / User / Action / Details / IP, newest first, last 200 rows.
// Owner only — the server answers 403 "Only the shop owner can view audit logs." to everyone else (Flask: flash + redirect);
// for a non-owner the request is not even sent and the same sentence is shown.
interface AuditRow {
  id: number;
  created_at: string | null;
  user_label: string | null;
  action: string;
  details: string | null;
  ip_address: string | null;
}

export default function AuditLogsPage() {
  const { user } = useAuth();
  const isOwner = !!user?.is_owner;
  const logs = useQuery({
    queryKey: ["audit-logs"],
    queryFn: () => api.get<{ logs: AuditRow[] }>("/api/audit-logs"),
    enabled: isOwner,
  });
  useToastOnError(logs);

  if (!isOwner) return <div className="alert alert-warning">Only the shop owner can view audit logs.</div>;
  const rows = logs.data?.logs;

  return (
    <div className="card-s p-3">
      <h6 className="fw-bold mb-3">
        Audit Logs <span className="text-muted fw-normal small">(last 200)</span>
      </h6>
      <div className="table-responsive">
        <table className="table table-sm align-middle mb-0">
          <thead>
            <tr>
              <th>Time</th>
              <th>User</th>
              <th>Action</th>
              <th>Details</th>
              <th>IP</th>
            </tr>
          </thead>
          <tbody>
            {rows?.map((l) => (
              <tr key={l.id}>
                <td>
                  <small>{fmtDT(l.created_at)}</small>
                </td>
                <td>{l.user_label || "—"}</td>
                <td>
                  <code>{l.action}</code>
                </td>
                <td>
                  <small>{l.details || ""}</small>
                </td>
                <td>
                  <small className="text-muted">{l.ip_address || ""}</small>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows && rows.length === 0 && <div className="text-muted text-center py-4">No activity recorded yet.</div>}
    </div>
  );
}
