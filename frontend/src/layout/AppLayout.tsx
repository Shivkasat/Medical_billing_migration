import { lazy, Suspense, useEffect, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { BranchProvider, useBranch } from "../branch/BranchContext";
import { api } from "../lib/api";
import { DEFAULT_SHOP_NAME, NAV_BUTTONS, NAV_TABS, SETTINGS_PERMS } from "../lib/nav";
import { useToast } from "../ui/Toast";
import SettingsModal from "./SettingsModal";

// Desktop-only (S3c): licence strip. Not in the cloud bundle.
const LicenceBanner = __MEDVERSE_DESKTOP__ ? lazy(() => import("./LicenceBanner")) : null;
const ConnectionBanner = __MEDVERSE_DESKTOP__ ? lazy(() => import("./ConnectionBanner")) : null;
const UpdateBanner = __MEDVERSE_DESKTOP__ ? lazy(() => import("./UpdateBanner")) : null;   // S6c

interface SettingsResponse {
  settings: { name: string; address: string; phone: string };
}

// Shell of the client portal = legacy navbar (L113-L125) + main tabs (L130-L139) + footer bar (L506).
// The Settings button opens the Shop Settings modal (Step 8c), like the legacy gear button.
// Tab / button visibility follows the legacy data-perm rules (lib/nav.ts).
// D37 / D38: every client screen runs inside the branch context (active branch -> X-Branch-Id header on api calls).
export default function AppLayout() {
  return (
    <BranchProvider>
      <Shell />
    </BranchProvider>
  );
}

function Shell() {
  const { user, canAny, logout } = useAuth();
  const { ready, branches, active, isAll, isOwner, setActive } = useBranch();
  const toast = useToast();
  const navigate = useNavigate();
  const [loggingOut, setLoggingOut] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  useEffect(() => {
    document.title = "Mobile Shop Manager v3"; // legacy <title> (index.html L6)
  }, []);

  // Legacy init (L3315): shop name from GET /api/settings goes into the header and the footer.
  const settings = useQuery({
    queryKey: ["shop", "settings"],
    queryFn: () => api.get<SettingsResponse>("/api/settings"),
  });
  const shopName = settings.data?.settings.name || (settings.isSuccess ? "Mobile Shop Manager" : DEFAULT_SHOP_NAME);

  async function onLogout() {
    setLoggingOut(true);
    try {
      const returnToken = await logout();
      if (!__MEDVERSE_DESKTOP__ && returnToken) {
        // Support mode (D18 / D29): the Super Admin's way back — the browser itself goes to the one-time return URL,
        // which sets sa_session and redirects to /superadmin/dashboard.
        window.location.assign(`/api/superadmin/support-return/${encodeURIComponent(returnToken)}`);
        return;
      }
      navigate("/login", { replace: true });
    } catch (err) {
      toast(err instanceof Error ? err.message : "Request failed.", "error");
      setLoggingOut(false);
    }
  }

  return (
    <>
      <nav className="navbar navbar-dark navbar-custom shadow-sm sticky-top">
        <div className="container-fluid">
          <span className="navbar-brand h1 mb-0">{shopName}</span>
          <div>
            {(branches.length > 1 || (isOwner && branches.length > 0)) && (
              <select
                className="form-select form-select-sm d-inline-block w-auto me-2"
                title="Active branch"
                aria-label="Active branch"
                value={isAll ? "all" : active?.id ?? ""}
                onChange={(e) => setActive(e.target.value === "all" ? "all" : Number(e.target.value))}
              >
                {isOwner && branches.length > 1 && <option value="all">All branches</option>}
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            )}
            <span className="text-white-50 small me-2 d-none d-md-inline">
              {user?.name} · {user?.role_name}
            </span>
            {NAV_BUTTONS.filter((b) => (b.ownerOnly ? !!user?.is_owner : canAny(b.perms))).map((b) => (
              <NavLink key={b.to} to={b.to} className="btn btn-sm btn-outline-light me-1" title={b.label}>
                {b.label}
              </NavLink>
            ))}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
              <NavLink to="/licence" className="btn btn-sm btn-outline-light me-1" title="Licence">
                Licence
              </NavLink>
            )}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
              <NavLink to="/sync" className="btn btn-sm btn-outline-light me-1" title="Sync">
                Sync
              </NavLink>
            )}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
              <NavLink to="/update" className="btn btn-sm btn-outline-light me-1" title="Updates">
                Updates
              </NavLink>
            )}
            {canAny(SETTINGS_PERMS) && (
              <button type="button" className="btn btn-sm btn-outline-light me-1" title="Settings" onClick={() => setSettingsOpen(true)}>
                Settings
              </button>
            )}
            <button type="button" className="btn btn-sm btn-outline-light" onClick={onLogout} disabled={loggingOut}>
              Logout
            </button>
          </div>
        </div>
      </nav>

      <div className="container-fluid px-2 px-md-4 mt-3">
        <ul className="nav nav-tabs mb-3 flex-nowrap overflow-auto" style={{ borderBottom: "1px solid #e5e7eb" }}>
          {NAV_TABS.filter((t) => canAny(t.perms)).map((t) => (
            <li className="nav-item" key={t.to}>
              <NavLink to={t.to} end={t.end} className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}>
                {t.label}
              </NavLink>
            </li>
          ))}
        </ul>
        {ConnectionBanner && <Suspense fallback={null}><ConnectionBanner /></Suspense>}
        {LicenceBanner && <Suspense fallback={null}><LicenceBanner /></Suspense>}
        {UpdateBanner && !!user?.is_owner && <Suspense fallback={null}><UpdateBanner /></Suspense>}
        {isAll && (
          <div className="alert alert-info py-1 px-2 small mb-2">
            Showing <strong>all branches</strong> together. To bill, add stock or purchase, choose one branch in the top bar.
          </div>
        )}
        {ready ? <Outlet key={isAll ? "all" : active?.id ?? 0} /> : <div className="text-center text-muted py-5">Loading…</div>}
      </div>

      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}

      <div className="footer-bar">{shopName} · v3</div>
    </>
  );
}
