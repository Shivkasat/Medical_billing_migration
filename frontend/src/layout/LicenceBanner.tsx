import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { bannerFor, type LicenceStatus } from "../lib/licence";
import { LICENCE_STATUS_KEY } from "../auth/FirstRunGate";

// Desktop bundle only (S3c): the strip above the tabs. Re-asked every 5 minutes; never blocks anything itself (the server enforces read-only).
export default function LicenceBanner() {
  const q = useQuery<LicenceStatus, Error>({
    queryKey: LICENCE_STATUS_KEY,
    queryFn: () => api.get<LicenceStatus>("/api/license/status"),
    refetchInterval: 5 * 60 * 1000,
  });
  const b = bannerFor(q.data);
  if (!b) return null;
  return (
    <div className={`alert alert-${b.level} py-1 px-2 small mb-2 d-flex justify-content-between align-items-center`} role="status">
      <span>{b.text}</span>
      <Link to="/licence" className="alert-link ms-3 text-nowrap">Licence details</Link>
    </div>
  );
}
