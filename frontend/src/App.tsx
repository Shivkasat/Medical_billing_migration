import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { GuestOnly, RequireAuth, RequireOwner, RequirePerm } from "./auth/guards";
import AppLayout from "./layout/AppLayout";
import { NAV_BUTTONS, NAV_TABS } from "./lib/nav";
import LoginPage from "./pages/LoginPage";
import Placeholder from "./pages/Placeholder";
const AuditLogsPage = lazy(() => import("./pages/AuditLogsPage"));
const BranchesPage = lazy(() => import("./pages/BranchesPage"));
const BillingPage = lazy(() => import("./pages/BillingPage"));
const ConfigPage = lazy(() => import("./pages/ConfigPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const EmployeesPage = lazy(() => import("./pages/EmployeesPage"));
const LedgerPage = lazy(() => import("./pages/LedgerPage"));
const SalesPage = lazy(() => import("./pages/SalesPage"));
const ProductsPage = lazy(() => import("./pages/ProductsPage"));
const PurchasesPage = lazy(() => import("./pages/PurchasesPage"));
const ReminderPage = lazy(() => import("./pages/RemindersPage"));
const ExpensesPage = lazy(() => import("./pages/ExpensesPage"));
const HistoryPage = lazy(() => import("./pages/HistoryPage"));
const ReportsPage = lazy(() => import("./pages/ReportsPage"));
const StatusPage = lazy(() => import("./pages/StatusPage"));
const SuperAdminApp = lazy(() => import("./superadmin/SuperAdminApp"));
const SalesApp = lazy(() => import("./sales/SalesApp"));
const WebsitePane = lazy(() => import("./pages/WebsitePane"));
const MarketingPage = lazy(() => import("./pages/MarketingPage"));

// Route map = the three portals of the old Flask app (tracker D10).
// Client portal (Step 7b/7c): everything under <RequireAuth> + <AppLayout>. Super Admin = Step 9a (src/superadmin/), Sales Executive = Step 9b (src/sales/).
const PAGES: Record<string, ReactNode> = {
  "/": <DashboardPage />,
  "/inventory": <ProductsPage />,
  "/billing": <BillingPage />,
  "/sales-history": <SalesPage />,
  "/history": <HistoryPage />,
  "/ledger": <LedgerPage />,
  "/purchases": <PurchasesPage />,
  "/reports": <ReportsPage />,
  "/expenses": <ExpensesPage />,
  "/reminders": <ReminderPage />,
  "/website": <WebsitePane />,
  "/marketing": <MarketingPage />,
  "/config": <ConfigPage />,
  "/employees": <EmployeesPage />,
  "/audit-logs": <AuditLogsPage />,
  "/branches": <BranchesPage />,
};

function screen(path: string): ReactNode {
  return PAGES[path] ?? <Placeholder title="Page not found" step="" />;
}

function guarded(path: string, perms: readonly string[]): ReactNode {
  return <RequirePerm anyOf={perms}>{screen(path)}</RequirePerm>;
}

export default function App() {
  return (
    <Suspense fallback={<div className="text-center text-muted py-5">Loading…</div>}>
      <Routes>
        <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
        <Route path="/status" element={<StatusPage />} />

        <Route element={<RequireAuth />}>
          <Route element={<AppLayout />}>
            <Route index element={screen("/")} />
            {NAV_TABS.filter((t) => t.to !== "/").map((t) => (
              <Route key={t.to} path={t.to.slice(1)} element={guarded(t.to, t.perms)} />
            ))}
            {/* The old Suppliers tab lives in Config now (Stockists pill); keep the old address working. */}
            <Route path="suppliers" element={<Navigate to="/config?tab=stockists" replace />} />
            {NAV_BUTTONS.map((b) => (
              <Route
                key={b.to}
                path={b.to.slice(1)}
                element={b.ownerOnly ? <RequireOwner>{screen(b.to)}</RequireOwner> : guarded(b.to, b.perms)}
              />
            ))}
          </Route>
        </Route>

        <Route path="/superadmin/*" element={<SuperAdminApp />} />
        <Route path="/sales/*" element={<SalesApp />} />
        <Route path="*" element={<Placeholder title="Page not found" step="" />} />
      </Routes>
    </Suspense>
  );
}
