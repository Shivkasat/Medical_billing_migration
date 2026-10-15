import { lazy, useEffect, useState } from "react";
import { Link, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useToast } from "../ui/Toast";
import { SalesAuthProvider, useSales } from "./SalesAuth";
import SalesLoginPage from "./SalesLoginPage";
import { SALES_ROOT } from "./salesTypes";

const SalesDashboardPage = lazy(() => import("./SalesDashboardPage"));
const SalesClientFormPage = lazy(() => import("./SalesClientFormPage"));
const SalesClientDetailPage = lazy(() => import("./SalesClientDetailPage"));
const SalesCredentialsPage = lazy(() => import("./SalesCredentialsPage"));
const SalesCommissionPage = lazy(() => import("./SalesCommissionPage"));

// Sales Executive portal (Step 9b). SPA routes under /sales (tracker D10) — the paths of the legacy Flask pages:
//   login · dashboard · clients/new · clients/:id · clients/:id/edit · clients/:id/credentials · commission.
// UX guard only — every /api/sales-exec/* call is checked again on the server (require_sales_exec + the IDOR guard).
function Spinner() {
  return (
    <div className="d-flex align-items-center justify-content-center" style={{ minHeight: "100vh" }}>
      <div className="spinner-border text-secondary" role="status" aria-label="Loading" />
    </div>
  );
}

function RequireSales() {
  const { status, error, retry } = useSales();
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
  if (status === "anonymous") return <Navigate to={`${SALES_ROOT}/login`} replace state={{ from: location }} />;
  return <Outlet />;
}

// Legacy pages have no navbar: "← Dashboard" on the left and a Logout button on the right of every inner page
// (the dashboard itself only had a Logout link). Same here, plus the executive's name.
function SalesLayout() {
  const { user, logout } = useSales();
  const toast = useToast();
  const navigate = useNavigate();
  const onDashboard = useLocation().pathname.replace(/\/+$/, "") === `${SALES_ROOT}/dashboard`;
  const [busy, setBusy] = useState(false);

  async function onLogout() {
    setBusy(true);
    try {
      await logout();
      navigate(`${SALES_ROOT}/login`, { replace: true });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Request failed.", "error");
      setBusy(false);
    }
  }

  return (
    <div className="container py-4">
      <div className="d-flex justify-content-between align-items-center mb-3">
        {onDashboard ? (
          <span className="text-muted small">{user?.name}</span>
        ) : (
          <Link to={`${SALES_ROOT}/dashboard`} className="text-decoration-none">
            &larr; Dashboard
          </Link>
        )}
        <button type="button" className="btn btn-sm btn-outline-secondary" onClick={onLogout} disabled={busy}>
          Logout
        </button>
      </div>
      <Outlet />
    </div>
  );
}

function NotFound() {
  useEffect(() => {
    document.title = "Page not found";
  }, []);
  return <div className="alert alert-warning">Page not found.</div>;
}

export default function SalesApp() {
  return (
    <SalesAuthProvider>
      <Routes>
        <Route path="login" element={<SalesLoginPage />} />
        <Route element={<RequireSales />}>
          <Route element={<SalesLayout />}>
            <Route index element={<Navigate to="dashboard" replace />} />
            <Route path="dashboard" element={<SalesDashboardPage />} />
            <Route path="clients/new" element={<SalesClientFormPage />} />
            <Route path="clients/:id" element={<SalesClientDetailPage />} />
            <Route path="clients/:id/edit" element={<SalesClientFormPage />} />
            <Route path="clients/:id/credentials" element={<SalesCredentialsPage />} />
            <Route path="commission" element={<SalesCommissionPage />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="login" replace />} />
      </Routes>
    </SalesAuthProvider>
  );
}
