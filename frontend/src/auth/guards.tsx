import type { ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";

// Client-portal route guards (Step 7b). UX only — the real enforcement is server-side
// (require_client / require_permission); this just keeps people off screens they cannot use.
// Super Admin / Sales portal guards come with Steps 9a / 9b (their backends do not exist yet).

interface FromState {
  from?: { pathname?: string };
}

function fromPath(state: unknown): string {
  return (state as FromState | null)?.from?.pathname ?? "/";
}

function Spinner() {
  return (
    <div className="d-flex align-items-center justify-content-center" style={{ minHeight: "100vh" }}>
      <div className="spinner-border text-secondary" role="status" aria-label="Loading" />
    </div>
  );
}

/** Wraps every client-portal screen: not logged in -> /login (remembering where the user was going). */
export function RequireAuth() {
  const { status, error, retry } = useAuth();
  const location = useLocation();

  if (status === "loading") return <Spinner />;
  if (status === "error") {
    return (
      <div className="container py-5" style={{ maxWidth: 480 }}>
        <div className="alert alert-danger">
          Could not reach the server{error ? `: ${error}` : "."}
        </div>
        <button type="button" className="btn btn-brand" onClick={retry}>
          Try again
        </button>
      </div>
    );
  }
  if (status === "anonymous") return <Navigate to="/login" replace state={{ from: location }} />;
  return <Outlet />;
}

/** /login: already signed in -> straight to the page the user was heading to (or the dashboard). */
export function GuestOnly({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();

  if (status === "loading") return <Spinner />;
  if (status === "authenticated") return <Navigate to={fromPath(location.state)} replace />;
  return <>{children}</>;
}

/** Screens whose backend checks TenantUser.is_owner (not a permission code): only the shop owner gets in. UX only. */
export function RequireOwner({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user?.is_owner) return <div className="alert alert-warning">Access Denied</div>;
  return <>{children}</>;
}

/** Legacy data-perm="a b": the screen needs ANY of the listed permission codes. */
export function RequirePerm({ anyOf, children }: { anyOf: readonly string[]; children: ReactNode }) {
  const { canAny } = useAuth();
  if (!canAny(anyOf)) return <div className="alert alert-warning">Access Denied</div>;
  return <>{children}</>;
}
