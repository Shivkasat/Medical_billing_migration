import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { SA_BASE, SA_ROOT, money2, type SaStats } from "./saTypes";

// Port of superadmin/dashboard.html: five client counters + five platform-wide totals + two buttons.
function Stat({ label, value, tone, col }: { label: string; value: string | number; tone?: string; col: string }) {
  return (
    <div className={col}>
      <div className="card p-3 text-center">
        <div className="text-muted small">{label}</div>
        <h4 className={tone}>{value}</h4>
      </div>
    </div>
  );
}

export default function SaDashboardPage() {
  useEffect(() => {
    document.title = "Super Admin Dashboard";
  }, []);
  const q = useQuery({ queryKey: ["sa", "dashboard"], queryFn: () => api.get<{ stats: SaStats }>(`${SA_BASE}/dashboard`) });
  useToastOnError(q);
  const s = q.data?.stats;
  const v = (n: number | undefined) => (s ? n ?? 0 : "…");

  return (
    <>
      <h6 className="text-muted mb-2">Clients</h6>
      <div className="row g-3 mb-4">
        <Stat col="col-6 col-md-2" label="Total" value={v(s?.total_clients)} />
        <Stat col="col-6 col-md-2" label="Active" tone="text-success" value={v(s?.active_clients)} />
        <Stat col="col-6 col-md-2" label="Suspended" tone="text-secondary" value={v(s?.suspended_clients)} />
        <Stat col="col-6 col-md-2" label="Trial" tone="text-warning" value={v(s?.trial_clients)} />
        <Stat col="col-6 col-md-2" label="Expired" tone="text-danger" value={v(s?.expired_clients)} />
      </div>

      <h6 className="text-muted mb-2">Platform-Wide Totals</h6>
      <div className="row g-3 mb-4">
        <Stat col="col-6 col-md-2" label="Total Users" value={v(s?.total_users)} />
        <Stat col="col-6 col-md-2" label="Total Products" value={v(s?.total_products)} />
        <Stat col="col-6 col-md-2" label="Total Bills" value={v(s?.total_bills)} />
        <Stat col="col-6 col-md-3" label="Today's Sales" value={s ? `₹${money2(s.today_sales)}` : "…"} />
        <Stat col="col-6 col-md-3" label="Monthly Revenue" value={s ? `₹${money2(s.monthly_revenue)}` : "…"} />
      </div>

      <Link className="btn btn-primary me-2" to={`${SA_ROOT}/clients`}>
        View Clients
      </Link>
      <Link className="btn btn-outline-primary" to={`${SA_ROOT}/clients/new`}>
        + Create Client
      </Link>
    </>
  );
}
