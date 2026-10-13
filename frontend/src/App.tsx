import { lazy, Suspense, type ReactNode } from "react";
import { Route, Routes } from "react-router-dom";
import { GuestOnly, RequireAuth, RequirePerm } from "./auth/guards";
import AppLayout from "./layout/AppLayout";
import { NAV_BUTTONS, NAV_TABS } from "./lib/nav";
import ComingSoon from "./pages/ComingSoon";
import LoginPage from "./pages/LoginPage";
import Placeholder from "./pages/Placeholder";
const BillingPage = lazy(() => import("./pages/BillingPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const LedgerPage = lazy(() => import("./pages/LedgerPage"));
const SalesPage = lazy(() => import("./pages/SalesPage"));
const ProductsPage = lazy(() => import("./pages/ProductsPage"));
const PurchasesPage = lazy(() => import("./pages/PurchasesPage"));
const ReportsPage = lazy(() => import("./pages/ReportsPage"));
const SuppliersPage = lazy(() => import("./pages/SuppliersPage"));
const StatusPage = lazy(() => import("./pages/StatusPage"));

// Route map = the three portals of the old Flask app (tracker D10).
// Client portal (Step 7b/7c): everything under <RequireAuth> + <AppLayout>; each screen is a stand-in until
// its Phase-5 step (8c-8m) replaces it. Super Admin / Sales stay placeholders until Steps 9a / 9b.
const SCREENS: Record<string, { title: string; step: string }> = {
  "/": { title: "Dashboard", step: "Step 8l" },
  "/inventory": { title: "Inventory", step: "Step 8e" },
  "/billing": { title: "Billing", step: "Step 8h" },
  "/sales-history": { title: "Sales", step: "Step 8i" },
  "/ledger": { title: "Ledger", step: "Step 8j" },
  "/suppliers": { title: "Suppliers", step: "Step 8d" }, // built — see PAGES
  "/purchases": { title: "Purchases", step: "Step 8f" },
  "/reports": { title: "Reports (incl. Expiry + Supplier Returns)", step: "Step 8g + 8l" },
  "/employees": { title: "Employees & Roles", step: "Step 5a/5b (backend) + 8m" },
  "/audit-logs": { title: "Audit Logs", step: "Step 4r (backend) + 8m" },
};

// Screens that are really built (replace their stand-in): Inventory (8e), Suppliers (8d), Purchases (8f, manual
// form), Reports (8g: only the Expiry pill + Supplier Returns). Settings (8c) is a modal in AppLayout.
const PAGES: Record<string, ReactNode> = {
  "/": <DashboardPage />,
  "/inventory": <ProductsPage />,
  "/billing": <BillingPage />,
  "/sales-history": <SalesPage />,
  "/ledger": <LedgerPage />,
  "/suppliers": <SuppliersPage />,
  "/purchases": <PurchasesPage />,
  "/reports": <ReportsPage />,
};

function screen(path: string): ReactNode {
  if (PAGES[path]) return PAGES[path];
  const s = SCREENS[path];
  return <ComingSoon title={s.title} step={s.step} />;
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
            {NAV_BUTTONS.map((b) => (
              <Route key={b.to} path={b.to.slice(1)} element={guarded(b.to, b.perms)} />
            ))}
          </Route>
        </Route>

        <Route path="/superadmin/*" element={<Placeholder title="Super Admin portal" step="Step 9a" />} />
        <Route path="/sales/*" element={<Placeholder title="Sales portal" step="Step 9b" />} />
        <Route path="*" element={<Placeholder title="Page not found" step="" />} />
      </Routes>
    </Suspense>
  );
}
