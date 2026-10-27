import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { confirmAction, useSaAction } from "./saHooks";
import { SA_BASE } from "./saTypes";

// Super Admin view of ONE client's branches (D37): read-only overview + branch limit + switch a branch on / off.
// The OWNER creates branches (within the limit set here); the Super Admin never creates or edits them.
// Backend: routers/superadmin_branches.py. Every action is audited in the platform log.
interface SaBranch {
  id: number;
  name: string;
  code: string;
  address: string | null;
  phone: string | null;
  status: string;
  is_default: boolean;
  user_count: number;
  bill_count: number;
}
interface Overview {
  branches: SaBranch[];
  limit: { used: number; max: number; override: number | null; plan_max: number };
  total_branches: number;
  active_branches: number;
}
type Msg = { message?: string };

export default function SaBranchesCard({ clientId }: { clientId: number }) {
  const base = `${SA_BASE}/clients/${clientId}`;
  const { busy, run } = useSaAction();
  const q = useQuery({ queryKey: ["sa", "client", String(clientId), "branches"], queryFn: () => api.get<Overview>(`${base}/branches`) });
  useToastOnError(q);
  const [limit, setLimit] = useState("");

  if (!q.data) return <div className="card p-3 mb-3 text-muted">Loading branches…</div>;
  const { branches, limit: lim } = q.data;

  return (
    <div className="card p-3 mb-3">
      <div className="d-flex flex-wrap align-items-center gap-2 mb-2">
        <h6 className="fw-bold mb-0">Branches</h6>
        <span className="badge text-bg-secondary">
          {lim.used} / {lim.max} active
        </span>
        <span className="text-muted small">
          Limit: {lim.override !== null ? `set by you (${lim.override})` : `from plan (${lim.plan_max})`}
        </span>
        <form
          className="d-flex gap-1 ms-auto"
          onSubmit={(e) => {
            e.preventDefault();
            const n = Number(limit);
            if (!Number.isInteger(n) || n < 1) return;
            void run(() => api.put<Msg>(`${base}/branch-limit`, { max_branches: n }), () => setLimit(""));
          }}
        >
          <input className="form-control form-control-sm" style={{ width: 90 }} type="number" min={1} max={1000} placeholder="New limit" value={limit} onChange={(e) => setLimit(e.target.value)} />
          <button className="btn btn-sm btn-dark" disabled={busy || !limit}>Set</button>
          {lim.override !== null && (
            <button type="button" className="btn btn-sm btn-outline-secondary" disabled={busy} onClick={() => void run(() => api.put<Msg>(`${base}/branch-limit`, { max_branches: null }))}>
              Use plan
            </button>
          )}
        </form>
      </div>
      <div className="table-responsive">
        <table className="table table-sm align-middle mb-0">
          <thead>
            <tr><th>Branch</th><th>Address / phone</th><th>Status</th><th className="text-end">Staff</th><th className="text-end">Bills</th><th /></tr>
          </thead>
          <tbody>
            {branches.map((b) => (
              <tr key={b.id} className={b.status === "active" ? "" : "text-muted"}>
                <td><strong>{b.name}</strong> <span className="text-muted small">({b.code})</span>{b.is_default && <span className="badge text-bg-primary ms-1">Default</span>}</td>
                <td className="small">{b.address || "—"}{b.phone ? ` · ${b.phone}` : ""}</td>
                <td>{b.status === "active" ? "Active" : "Inactive"}</td>
                <td className="text-end">{b.user_count}</td>
                <td className="text-end">{b.bill_count}</td>
                <td className="text-end">
                  {b.status === "active" && !b.is_default && (
                    <button type="button" className="btn btn-sm btn-outline-danger" disabled={busy} onClick={() => confirmAction(`Deactivate branch ${b.name}? Its history is kept.`) && void run(() => api.post<Msg>(`${base}/branches/${b.id}/deactivate`))}>Deactivate</button>
                  )}
                  {b.status !== "active" && (
                    <button type="button" className="btn btn-sm btn-outline-success" disabled={busy} onClick={() => void run(() => api.post<Msg>(`${base}/branches/${b.id}/activate`))}>Activate</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
