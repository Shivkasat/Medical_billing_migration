import { lazy, Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import brandLogo from "../../../installer/branding/medivere.svg";
import { useAuth } from "../auth/AuthContext";
import { BranchProvider, useBranch } from "../branch/BranchContext";
import { api } from "../lib/api";
import { DEFAULT_SHOP_NAME, NAV_BUTTONS, NAV_TABS, SETTINGS_PERMS, type NavTab } from "../lib/nav";
import { useToast } from "../ui/Toast";
import SettingsModal from "./SettingsModal";

// Desktop-only (S3c): licence strip. Not in the cloud bundle.
const LicenceBanner = __MEDVERSE_DESKTOP__ ? lazy(() => import("./LicenceBanner")) : null;
const BackupWarning = __MEDVERSE_DESKTOP__ ? lazy(() => import("../pages/BackupRecoveryPane").then(m => ({ default: m.BackupWarning }))) : null;
const ConnectionBanner = __MEDVERSE_DESKTOP__ ? lazy(() => import("./ConnectionBanner")) : null;
const UpdateBanner = __MEDVERSE_DESKTOP__ ? lazy(() => import("./UpdateBanner")) : null;   // S6c

interface SettingsResponse {
  settings: { name: string; address: string; phone: string };
}

const PRIMARY_MOBILE_ORDER = ["/billing", "/print", "/", "/inventory", "/purchases"];

function TabIcon({ to }: { to: string }): ReactNode {
  const props = { width: 20, height: 20, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  switch (to) {
    case "/":
      return <svg {...props}><rect x="3" y="3" width="7" height="9" rx="1" /><rect x="14" y="3" width="7" height="5" rx="1" /><rect x="14" y="12" width="7" height="9" rx="1" /><rect x="3" y="16" width="7" height="5" rx="1" /></svg>;
    case "/billing":
      return <svg {...props}><path d="M4 2h16v20l-3-2-2 2-3-2-3 2-2-2-3 2V2z" /><path d="M8 7h8M8 11h8M8 15h5" /></svg>;
    case "/print":
      return <svg {...props}><path d="M6 9V3h12v6M6 17H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2" /><path d="M6 14h12v7H6zM6 12h1" /></svg>;
    case "/inventory":
      return <svg {...props}><path d="M21 8l-9-5-9 5v8l9 5 9-5V8z" /><path d="M3.3 8.2L12 13l8.7-4.8M12 22V13" /></svg>;
    case "/purchases":
      return <svg {...props}><path d="M6 2L3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z" /><path d="M3 6h18M16 10a4 4 0 0 1-8 0" /></svg>;
    case "/history":
      return <svg {...props}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 3" /></svg>;
    case "/ledger":
      return <svg {...props}><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" /></svg>;
    case "/expenses":
      return <svg {...props}><rect x="2" y="5" width="20" height="14" rx="2" /><path d="M2 10h20" /></svg>;
    case "/reports":
      return <svg {...props}><path d="M3 3v18h18" /><path d="M7 15l4-4 4 3 5-6" /></svg>;
    case "/reminders":
      return <svg {...props}><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.73 21a2 2 0 0 1-3.46 0" /></svg>;
    case "/website":
      return <svg {...props}><circle cx="12" cy="12" r="9" /><path d="M3.6 9h16.8M3.6 15h16.8M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" /></svg>;
    case "/config":
      return <svg {...props}><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" /></svg>;
    default:
      return <svg {...props}><circle cx="12" cy="12" r="4" /></svg>;
  }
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
  const location = useLocation();
  const [loggingOut, setLoggingOut] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    document.title = DEFAULT_SHOP_NAME;
  }, []);

  useEffect(() => {
    setMoreOpen(false);
    setMenuOpen(false);
  }, [location.pathname]);

  // Legacy init (L3315): shop name from GET /api/settings goes into the header and the footer.
  const settings = useQuery({
    queryKey: ["shop", "settings"],
    queryFn: () => api.get<SettingsResponse>("/api/settings"),
  });
  const shopName = settings.data?.settings.name.trim() || DEFAULT_SHOP_NAME;
  const hasCustomShopName = shopName.toLowerCase() !== DEFAULT_SHOP_NAME.toLowerCase();
  const { data: build } = useQuery({
    queryKey: ["app-version"],
    queryFn: () => api.get<{ version: string; capabilities?: { sync: boolean; lan: boolean } }>("/api/app-version"),
    staleTime: Infinity,
  });

  const visibleTabs = useMemo(() => NAV_TABS.filter((t) => canAny(t.perms)), [canAny]);
  const visibleButtons = useMemo(() => NAV_BUTTONS.filter((b) => (b.ownerOnly ? !!user?.is_owner : canAny(b.perms))), [canAny, user?.is_owner]);

  const { primaryTabs, overflowTabs } = useMemo(() => {
    const picked: NavTab[] = [];
    for (const path of PRIMARY_MOBILE_ORDER) {
      const found = visibleTabs.find((t) => t.to === path);
      if (found && picked.length < 4) picked.push(found);
    }
    for (const t of visibleTabs) {
      if (picked.length >= 4) break;
      if (!picked.some((p) => p.to === t.to)) picked.push(t);
    }
    const overflow = visibleTabs.filter((t) => !picked.some((p) => p.to === t.to));
    return { primaryTabs: picked, overflowTabs: overflow };
  }, [visibleTabs]);

  const isOverflowActive = overflowTabs.some((t) => (t.end ? location.pathname === t.to : location.pathname.startsWith(t.to)));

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
        <div className="container-fluid flex-nowrap gap-2">
          <span className="navbar-brand app-brand mb-0">
            <img src={brandLogo} alt="" width={28} height={28} />
            <span>{DEFAULT_SHOP_NAME}</span>
            {hasCustomShopName && (
              <>
                <span className="app-brand-separator" aria-hidden="true">·</span>
                <span className="app-brand-shop" title={shopName}>{shopName}</span>
              </>
            )}
          </span>
          <div className="d-flex align-items-center gap-1 flex-shrink-0">
            {(branches.length > 1 || (isOwner && branches.length > 0)) && (
              <select
                className="form-select form-select-sm d-inline-block w-auto navbar-branch-select"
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

            {/* Desktop top-bar actions */}
            <div className="d-none d-md-flex align-items-center gap-1 ms-1">
              <span className="text-white-50 small me-1">
                {user?.name} · {user?.role_name}
              </span>
              {visibleButtons.map((b) => (
                <NavLink key={b.to} to={b.to} className="btn btn-sm btn-outline-light" title={b.label}>
                  {b.label}
                </NavLink>
              ))}
              {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
                <NavLink to="/licence" className="btn btn-sm btn-outline-light" title="Licence">
                  Licence
                </NavLink>
              )}
              {__MEDVERSE_DESKTOP__ && !!user?.is_owner && build?.capabilities?.lan && <NavLink to="/lan" className="btn btn-sm btn-outline-light">LAN details</NavLink>}
              {__MEDVERSE_DESKTOP__ && !!user?.is_owner && build?.capabilities?.sync && (
                <NavLink to="/sync" className="btn btn-sm btn-outline-light" title="Sync">
                  Sync
                </NavLink>
              )}
              {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
                <NavLink to="/update" className="btn btn-sm btn-outline-light" title="Updates">
                  Updates
                </NavLink>
              )}
              {canAny(SETTINGS_PERMS) && (
                <button type="button" className="btn btn-sm btn-outline-light" title="Settings" onClick={() => setSettingsOpen(true)}>
                  Settings
                </button>
              )}
              <button type="button" className="btn btn-sm btn-outline-light" onClick={onLogout} disabled={loggingOut}>
                Logout
              </button>
            </div>

            {/* Mobile menu button */}
            <button
              type="button"
              className="btn btn-sm btn-outline-light d-md-none d-inline-flex align-items-center justify-content-center"
              aria-label="Open menu"
              onClick={() => { setMoreOpen(false); setMenuOpen(true); }}
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
                <path d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
          </div>
        </div>
      </nav>

      <div className="container-fluid px-3 px-md-4 mt-3">
        {/* Desktop horizontal tabs */}
        <ul className="nav nav-tabs mb-3 flex-nowrap overflow-auto d-none d-md-flex" style={{ borderBottom: "1px solid #e5e7eb" }}>
          {visibleTabs.map((t) => (
            <li className="nav-item" key={t.to}>
              <NavLink to={t.to} end={t.end} className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}>
                {t.label}
              </NavLink>
            </li>
          ))}
        </ul>

        {ConnectionBanner && <Suspense fallback={null}><ConnectionBanner /></Suspense>}
        {LicenceBanner && <Suspense fallback={null}><LicenceBanner /></Suspense>}
        {BackupWarning && <Suspense fallback={null}><BackupWarning /></Suspense>}
        {UpdateBanner && !!user?.is_owner && <Suspense fallback={null}><UpdateBanner /></Suspense>}
        {isAll && (
          <div className="alert alert-info py-2 px-3 small mb-2">
            Showing <strong>all branches</strong> together. To bill, add stock or purchase, choose one branch in the top bar.
          </div>
        )}
        {ready ? <Outlet key={isAll ? "all" : active?.id ?? 0} /> : <div className="text-center text-muted py-5">Loading…</div>}
      </div>

      {/* Mobile bottom navigation bar */}
      <nav className="mobile-bottom-nav d-md-none" aria-label="Mobile navigation">
        {primaryTabs.map((t) => (
          <NavLink
            key={t.to}
            to={t.to}
            end={t.end}
            className={({ isActive }) => `mobile-bottom-item${isActive ? " active" : ""}`}
          >
            <TabIcon to={t.to} />
            <span>{t.label}</span>
          </NavLink>
        ))}
        {overflowTabs.length > 0 && (
          <button
            type="button"
            className={`mobile-bottom-item${moreOpen || isOverflowActive ? " active" : ""}`}
            onClick={() => { setMenuOpen(false); setMoreOpen((v) => !v); }}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
              <circle cx="5" cy="12" r="2" />
              <circle cx="12" cy="12" r="2" />
              <circle cx="19" cy="12" r="2" />
            </svg>
            <span>More</span>
          </button>
        )}
      </nav>

      {/* Mobile "More" tabs sheet */}
      {moreOpen && (
        <>
          <div className="mobile-menu-backdrop d-md-none" onClick={() => setMoreOpen(false)} />
          <div className="mobile-sheet d-md-none" role="dialog" aria-label="More sections">
            <div className="mobile-sheet-handle" />
            <div className="d-flex align-items-center justify-content-between mb-3">
              <span className="fw-bold">All Sections</span>
              <button type="button" className="btn-close" aria-label="Close" onClick={() => setMoreOpen(false)} />
            </div>
            <div className="mobile-sheet-grid">
              {overflowTabs.map((t) => (
                <NavLink
                  key={t.to}
                  to={t.to}
                  end={t.end}
                  className={({ isActive }) => `mobile-sheet-tile${isActive ? " active" : ""}`}
                >
                  <TabIcon to={t.to} />
                  <span>{t.label}</span>
                </NavLink>
              ))}
            </div>
          </div>
        </>
      )}

      {/* Mobile account & admin sheet */}
      {menuOpen && (
        <>
          <div className="mobile-menu-backdrop d-md-none" onClick={() => setMenuOpen(false)} />
          <div className="mobile-sheet d-md-none" role="dialog" aria-label="Menu">
            <div className="mobile-sheet-handle" />
            <div className="d-flex align-items-center justify-content-between mb-3">
              <div>
                <div className="fw-bold">{user?.name}</div>
                <div className="small text-muted">{user?.role_name}</div>
              </div>
              <button type="button" className="btn-close" aria-label="Close" onClick={() => setMenuOpen(false)} />
            </div>

            {visibleButtons.map((b) => (
              <NavLink
                key={b.to}
                to={b.to}
                className={({ isActive }) => `mobile-account-item${isActive ? " active" : ""}`}
              >
                <span>{b.label}</span>
                <span className="text-muted">›</span>
              </NavLink>
            ))}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
              <NavLink to="/licence" className={({ isActive }) => `mobile-account-item${isActive ? " active" : ""}`}>
                <span>Licence</span>
                <span className="text-muted">›</span>
              </NavLink>
            )}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && build?.capabilities?.lan && <NavLink to="/lan" className="mobile-account-item">LAN details</NavLink>}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && build?.capabilities?.sync && (
              <NavLink to="/sync" className={({ isActive }) => `mobile-account-item${isActive ? " active" : ""}`}>
                <span>Sync</span>
                <span className="text-muted">›</span>
              </NavLink>
            )}
            {__MEDVERSE_DESKTOP__ && !!user?.is_owner && (
              <NavLink to="/update" className={({ isActive }) => `mobile-account-item${isActive ? " active" : ""}`}>
                <span>Updates</span>
                <span className="text-muted">›</span>
              </NavLink>
            )}
            {canAny(SETTINGS_PERMS) && (
              <button
                type="button"
                className="mobile-account-item"
                onClick={() => { setMenuOpen(false); setSettingsOpen(true); }}
              >
                <span>Settings</span>
                <span className="text-muted">›</span>
              </button>
            )}
            <button
              type="button"
              className="btn btn-outline-danger w-100 mt-2"
              onClick={onLogout}
              disabled={loggingOut}
            >
              {loggingOut ? "Logging out…" : "Logout"}
            </button>
          </div>
        </>
      )}

      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}

      <div className="footer-bar d-none d-md-block">
        {shopName}{build?.version && ` · v${build.version}`}
      </div>
    </>
  );
}
