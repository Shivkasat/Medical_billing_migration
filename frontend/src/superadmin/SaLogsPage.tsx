import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { SA_BASE, type SaLog } from "./saTypes";

// Port of superadmin/audit_logs.html: Time / Actor / Action / Target Client / Details / IP, 50 per page, newest first,
// « Previous / Page N / Next ». The page number lives in the URL (?page=), as in Flask.
interface Data {
  logs: SaLog[];
  page: number;
  has_next: boolean;
  has_prev: boolean;
}

export default function SaLogsPage() {
  const [params, setParams] = useSearchParams();
  const parsed = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isFinite(parsed) && parsed > 1 ? parsed : 1; // Flask: max(int(page), 1)

  useEffect(() => {
    document.title = "Audit Logs";
  }, []);

  const q = useQuery({
    queryKey: ["sa", "logs", page],
    queryFn: () => api.get<Data>(`${SA_BASE}/logs?page=${page}`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(q);

  const go = (p: number) => setParams(p > 1 ? { page: String(p) } : {});
  const d = q.data;

  return (
    <>
      <div className="table-responsive">
        <table className="table table-sm bg-white">
          <thead>
            <tr><th>Time</th><th>Actor</th><th>Action</th><th>Target Client</th><th>Details</th><th>IP</th></tr>
          </thead>
          <tbody>
            {d?.logs.map((l) => (
              <tr key={l.id}>
                <td><small>{fmtDT(l.created_at)}</small></td>
                <td>
                  <span className={`badge bg-${l.actor_type === "super_admin" ? "dark" : "primary"}`}>{l.actor_type}</span>{" "}
                  {l.actor_label || l.actor_id}
                </td>
                <td><code>{l.action}</code></td>
                <td>{l.target_client_id || "—"}</td>
                <td><small>{l.details || ""}</small></td>
                <td><small className="text-muted">{l.ip_address || ""}</small></td>
              </tr>
            ))}
            {d && d.logs.length === 0 && (
              <tr><td colSpan={6} className="text-muted text-center">No audit log entries yet.</td></tr>
            )}
            {!d && (
              <tr><td colSpan={6} className="text-muted text-center">Loading…</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="d-flex justify-content-between">
        {d?.has_prev ? (
          <button className="btn btn-sm btn-outline-secondary" onClick={() => go(page - 1)}>&laquo; Previous</button>
        ) : (
          <span />
        )}
        <span className="text-muted small align-self-center">Page {page}</span>
        {d?.has_next ? (
          <button className="btn btn-sm btn-outline-secondary" onClick={() => go(page + 1)}>Next &raquo;</button>
        ) : (
          <span />
        )}
      </div>
    </>
  );
}
