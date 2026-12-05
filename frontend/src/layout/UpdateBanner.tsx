import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { availableBanner, type UpdateResult } from "../lib/update";

// Desktop bundle, owner only (S6c): "a new version is available". Asked every 30 minutes. It only informs: nothing is installed from here.
export default function UpdateBanner() {
  const q = useQuery<UpdateResult, Error>({
    queryKey: ["update", "last-result"],
    queryFn: () => api.get<UpdateResult>("/api/update/last-result"),
    refetchInterval: 30 * 60 * 1000,
    retry: false,
  });
  const b = availableBanner(q.data);
  if (!b) return null;
  return (
    <div className="alert alert-info py-1 px-2 small mb-2 d-flex justify-content-between align-items-center" role="status">
      <span>{b.text}</span>
      <Link to="/update" className="alert-link ms-3 text-nowrap">Details</Link>
    </div>
  );
}
