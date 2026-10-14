import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { useSaAction } from "./saHooks";
import { SA_BASE, SA_ROOT, type SaExec } from "./saTypes";

// Port of superadmin/sales_executives.html: search (GET ?q=), "+ Create Sales Executive", table with Edit and
// Deactivate / Activate (no confirm in the legacy page either).
export default function SaExecutivesPage() {
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const [input, setInput] = useState(q);
  const { busy, run } = useSaAction();

  useEffect(() => {
    document.title = "Sales Executives";
  }, []);

  const list = useQuery({
    queryKey: ["sa", "executives", q],
    queryFn: () => api.get<{ executives: SaExec[] }>(q ? `${SA_BASE}/sales-executives?q=${encodeURIComponent(q)}` : `${SA_BASE}/sales-executives`),
    placeholderData: keepPreviousData,
  });
  useToastOnError(list);

  function onSearch(e: FormEvent) {
    e.preventDefault();
    const next = input.trim();
    setParams(next ? { q: next } : {});
  }

  const execs = list.data?.executives;

  return (
    <>
      <div className="d-flex justify-content-between align-items-center mb-3 flex-wrap gap-2">
        <form className="d-flex" onSubmit={onSearch}>
          <input className="form-control me-2" name="q" placeholder="Search..." style={{ width: 260 }} value={input} onChange={(e) => setInput(e.target.value)} />
          <button className="btn btn-outline-secondary">Search</button>
        </form>
        <Link className="btn btn-primary" to={`${SA_ROOT}/sales-executives/new`}>
          + Create Sales Executive
        </Link>
      </div>

      <div className="table-responsive">
        <table className="table table-bordered bg-white">
          <thead>
            <tr><th>Name</th><th>Username</th><th>Mobile</th><th>Commission %</th><th>Status</th><th>Actions</th></tr>
          </thead>
          <tbody>
            {execs?.map((e) => (
              <tr key={e.id}>
                <td>{e.name}</td>
                <td>{e.username}</td>
                <td>{e.mobile || "—"}</td>
                <td>{e.commission_percent}%</td>
                <td>
                  <span className={`badge bg-${e.is_active ? "success" : "secondary"}`}>{e.is_active ? "Active" : "Inactive"}</span>
                </td>
                <td className="text-nowrap">
                  <Link className="btn btn-sm btn-outline-primary me-1" to={`${SA_ROOT}/sales-executives/${e.id}/edit`}>
                    Edit
                  </Link>
                  {e.is_active ? (
                    <button className="btn btn-sm btn-outline-danger" disabled={busy} onClick={() => run(() => api.post<{ message: string }>(`${SA_BASE}/sales-executives/${e.id}/deactivate`))}>
                      Deactivate
                    </button>
                  ) : (
                    <button className="btn btn-sm btn-outline-success" disabled={busy} onClick={() => run(() => api.post<{ message: string }>(`${SA_BASE}/sales-executives/${e.id}/activate`))}>
                      Activate
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {execs && execs.length === 0 && (
              <tr><td colSpan={6} className="text-muted text-center">No sales executives yet.</td></tr>
            )}
            {!execs && (
              <tr><td colSpan={6} className="text-muted text-center">Loading…</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
