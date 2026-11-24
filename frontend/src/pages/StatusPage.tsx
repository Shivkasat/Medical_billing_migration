import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";

// Temporary landing page: proves React -> Vite proxy -> FastAPI -> Postgres works.
// Replaced by the real client dashboard in Phase 5.
export default function StatusPage() {
  const health = useQuery({
    queryKey: ["healthz"],
    queryFn: () => api.get<{ status: string }>("/healthz"),
  });

  return (
    <div className="container py-5" style={{ maxWidth: 640 }}>
      <h1 className="h3 mb-4">Pharmacy Billing — React + FastAPI setup</h1>

      <div className="card mb-4">
        <div className="card-body">
          <h2 className="h6 text-uppercase text-muted">Backend connection</h2>
          {health.isPending && <span className="badge text-bg-secondary">checking…</span>}
          {health.isSuccess && (
            <span className="badge text-bg-success">backend OK — /healthz: {health.data.status}</span>
          )}
          {health.isError && (
            <>
              <span className="badge text-bg-danger">backend not reachable</span>
              <p className="small mt-2 mb-0">
                {health.error.message}. Is <code>uvicorn</code> running on port 8000, and is the
                database reachable?
              </p>
            </>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-body">
          <h2 className="h6 text-uppercase text-muted">Portals (placeholders)</h2>
          <ul className="mb-0">
            <li><Link to="/login">Client login</Link></li>
            {!__MEDVERSE_DESKTOP__ && <li><Link to="/superadmin/login">Super Admin</Link></li>}
            {!__MEDVERSE_DESKTOP__ && <li><Link to="/sales/login">Sales Executive</Link></li>}
          </ul>
        </div>
      </div>
    </div>
  );
}
