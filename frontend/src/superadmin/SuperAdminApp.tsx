import { lazy, useEffect, useState } from "react";
import { Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useToast } from "../ui/Toast";
import { SuperAdminAuthProvider, useSuperAdmin } from "./SuperAdminAuth";
import { SA_ROOT } from "./saTypes";
import SaLoginPage from "./SaLoginPage";

const SaDashboardPage = lazy(() => import("./SaDashboardPage"));
const SaClientsPage = lazy(() => import("./SaClientsPage"));
const SaClientFormPage = lazy(() => import("./SaClientFormPage"));
const SaClientDetailPage = lazy(() => import("./SaClientDetailPage"));
const SaExecutivesPage = lazy(() => import("./SaExecutivesPage"));
const SaExecutiveFormPage = lazy(() => import("./SaExecutiveFormPage"));
const SaBroadcastsPage = lazy(() => import("./SaBroadcastsPage"));
const SaLogsPage = lazy(() => import("./SaLogsPage"));

// Super Admin portal (Step 9a). SPA routes under /superadmin (tracker D10) — the paths of the legacy Flask pages:
//   login · dashboard · clients · clients/new · clients/:id · clients/:id/edit · sales-executives · sales-executives/new ·
//   sales-executives/:id/edit · broadcasts · logs.
// UX guard only — every /api/superadmin/* call is checked again on the server (require_superadmin).
function Spinner() {
  return (
    <div className="d-flex align-items-center justify-content-center" style={{ minHeight: "100vh" }}>
      <div className="spinner-border text-secondary" role="status" aria-label="Loading" />
    </div>
  );
}

function RequireSuperAdmin() {
  const { status, error, retry } = useSuperAdmin();
  const location = useLocation();
  if (status === "loading") return <Spinner />;
  if (status === "error") {
    return (
      <div className="container py-5" style={{ maxWidth: 480 }}>
        <div className="alert alert-danger">Could not reach the server{error ? `: ${error}` : "."}</div>
        <button type="button" className="btn btn-dark" onClick={retry}>
          Try again
        </button>
      </div>
    );
  }
  if (status === "anonymous") return <Navigate to={`${SA_ROOT}/login`} replace state={{ from: location }} />;
  return <Outlet />;
}

// Legacy navbar (dashboard.html): dark bar, brand "Super Admin", Clients / Sales Executives / Broadcasts / Audit Logs / Logout.
const LINKS = [
  { to: `${SA_ROOT}/dashboard`, label: "Dashboard" },
  { to: `${SA_ROOT}/clients`, label: "Clients" },
  { to: `${SA_ROOT}/sales-executives`, label: "Sales Executives" },
  { to: `${SA_ROOT}/broadcasts`, label: "Broadcasts" },
  { to: `${SA_ROOT}/logs`, label: "Audit Logs" },
] as const;

function SaLayout() {
  const { user, logout } = useSuperAdmin();
  const toast = useToast();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);

  async function onLogout() {
    setBusy(true);
    try {
      await logout();
      navigate(`${SA_ROOT}/login`, { replace: true });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Request failed.", "error");
      setBusy(false);
    }
  }

  return (
    <div className="bg-light" style={{ minHeight: "100vh" }}>
      <nav className="navbar navbar-dark bg-dark px-3 flex-wrap">
        <span className="navbar-brand">Super Admin</span>
        <div>
          <span className="text-white-50 small me-2 d-none d-md-inline">{user?.username}</span>
          {LINKS.map((l) => (
            <NavLink
              key={l.to}
              to={l.to}
              className={({ isActive }) => `btn btn-sm me-2 ${isActive ? "btn-light" : "btn-outline-light"}`}
            >
              {l.label}
            </NavLink>
          ))}
          <button type="button" className="btn btn-sm btn-outline-danger" onClick={onLogout} disabled={busy}>
            Logout
          </button>
        </div>
      </nav>
      <div className="container mt-4 pb-5">
        <Outlet />
      </div>
    </div>
  );
}

function NotFound() {
  useEffect(() => {
    document.title = "Page not found";
  }, []);
  return <div className="alert alert-warning">Page not found.</div>;
}

export default function SuperAdminApp() {
  return (
    <SuperAdminAuthProvider>
      <Routes>
        <Route path="login" element={<SaLoginPage />} />
        <Route element={<RequireSuperAdmin />}>
          <Route element={<SaLayout />}>
            <Route index element={<Navigate to="dashboard" replace />} />
            <Route path="dashboard" element={<SaDashboardPage />} />
            <Route path="clients" element={<SaClientsPage />} />
            <Route path="clients/new" element={<SaClientFormPage />} />
            <Route path="clients/:id" element={<SaClientDetailPage />} />
            <Route path="clients/:id/edit" element={<SaClientFormPage />} />
            <Route path="sales-executives" element={<SaExecutivesPage />} />
            <Route path="sales-executives/new" element={<SaExecutiveFormPage />} />
            <Route path="sales-executives/:id/edit" element={<SaExecutiveFormPage />} />
            <Route path="broadcasts" element={<SaBroadcastsPage />} />
            <Route path="logs" element={<SaLogsPage />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Route>
      </Routes>
    </SuperAdminAuthProvider>
  );
}
