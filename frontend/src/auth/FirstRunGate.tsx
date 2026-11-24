import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { needsFirstRun, type LicenceStatus } from "../lib/licence";

export const LICENCE_STATUS_KEY = ["licence", "status"] as const;

/**
 * Desktop bundle only (local-first step S3c). Before anything else the app asks the local service whether this PC has a shop yet.
 * No shop = first run: every address leads to /activate (licence key + shop details). A shop exists: /activate leads to /login.
 * A service that does not answer shows a message with a retry button instead of an empty page.
 */
export default function FirstRunGate({ children }: { children: ReactNode }) {
  const location = useLocation();
  const q = useQuery<LicenceStatus, Error>({
    queryKey: LICENCE_STATUS_KEY,
    queryFn: () => api.get<LicenceStatus>("/api/license/status"),
    retry: 2,
    refetchOnWindowFocus: false,
  });
  if (q.isPending) {
    return (
      <div className="d-flex align-items-center justify-content-center" style={{ minHeight: "100vh" }}>
        <div className="spinner-border text-secondary" role="status" aria-label="Loading" />
      </div>
    );
  }
  if (q.isError) {
    return (
      <div className="container py-5" style={{ maxWidth: 480 }}>
        <div className="alert alert-danger">Medverse could not reach its service on this computer: {q.error.message}</div>
        <button type="button" className="btn btn-brand" onClick={() => void q.refetch()}>Try again</button>
      </div>
    );
  }
  const first = needsFirstRun(q.data);
  if (first && location.pathname !== "/activate") return <Navigate to="/activate" replace />;
  if (!first && location.pathname === "/activate") return <Navigate to="/login" replace />;
  return <>{children}</>;
}
