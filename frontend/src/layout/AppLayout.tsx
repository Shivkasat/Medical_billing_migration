import { useEffect, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api } from "../lib/api";
import { DEFAULT_SHOP_NAME, NAV_BUTTONS, NAV_TABS, SETTINGS_PERMS } from "../lib/nav";
import { useToast } from "../ui/Toast";
import SettingsModal from "./SettingsModal";

interface SettingsResponse {
  settings: { name: string; address: string; phone: string };
}

// Shell of the client portal = legacy navbar (L113-L125) + main tabs (L130-L139) + footer bar (L506).
// The Settings button opens the Shop Settings modal (Step 8c), like the legacy gear button.
// Tab / button visibility follows the legacy data-perm rules (lib/nav.ts).
export default function AppLayout() {
  const { user, canAny, logout } = useAuth();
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
      if (returnToken) {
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
            <span className="text-white-50 small me-2 d-none d-md-inline">
              {user?.name} · {user?.role_name}
            </span>
            {NAV_BUTTONS.filter((b) => canAny(b.perms)).map((b) => (
              <NavLink key={b.to} to={b.to} className="btn btn-sm btn-outline-light me-1" title={b.label}>
                {b.label}
              </NavLink>
            ))}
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
        <Outlet />
      </div>

      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}

      <div className="footer-bar">{shopName} · v3</div>
    </>
  );
}
