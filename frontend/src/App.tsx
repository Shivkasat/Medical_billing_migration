import type { ReactNode } from "react";
import { Route, Routes } from "react-router-dom";
import { GuestOnly, RequireAuth, RequirePerm } from "./auth/guards";
import AppLayout from "./layout/AppLayout";
import { NAV_BUTTONS, NAV_TABS } from "./lib/nav";
import ComingSoon from "./pages/ComingSoon";
import LoginPage from "./pages/LoginPage";
import Placeholder from "./pages/Placeholder";
import StatusPage from "./pages/StatusPage";

// Route map = the three portals of the old Flask app (tracker D10).
// Client portal (Step 7b/7c): everything under <RequireAuth> + <AppLayout>; each screen is a stand-in until
// its Phase-5 step (8c-8m) replaces it. Super Admin / Sales stay placeholders until Steps 9a / 9b.
const SCREENS: Record<string, { title: string; step: string }> = {
  "/": { title: "Dashboard", step: "Step 4o (backend) + 8l" },
  "/inventory": { title: "Inventory", step: "Step 8e" },
  "/billing": { title: "Billing", step: "Step 4i (backend) + 8h" },
  "/sales-history": { title: "Sales", step: "Step 4j (backend) + 8i" },
  "/ledger": { title: "Ledger", step: "Step 4m (backend) + 8j" },
  "/suppliers": { title: "Suppliers", step: "Step 8d" },
  "/purchases": { title: "Purchases", step: "Step 8f" },
  "/reports": { title: "Reports (incl. Expiry + Supplier Returns)", step: "Step 8g (+ 4p backend for the other reports)" },
  "/employees": { title: "Employees & Roles", step: "Step 5a/5b (backend) + 8m" },
  "/audit-logs": { title: "Audit Logs", step: "Step 4r (backend) + 8m" },
  "/settings": { title: "Shop Settings", step: "Step 8c" },
};

function screen(path: string): ReactNode {
  const s = SCREENS[path];
  return <ComingSoon title={s.title} step={s.step} />;
}

function guarded(path: string, perms: readonly string[]): ReactNode {
  return <RequirePerm anyOf={perms}>{screen(path)}</RequirePerm>;
}

export default function App() {
  return (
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
  );
}
