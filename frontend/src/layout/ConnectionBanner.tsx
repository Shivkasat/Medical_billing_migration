import { useSyncExternalStore } from "react";
import { bannerFor } from "../lib/connection.ts";
import { getLanMonitor } from "../lib/lanMonitor.ts";

// Desktop bundle only (S4b): the strip above the tabs on a LAN Server session. Nothing is shown on a single PC (the monitor switches itself off).
export default function ConnectionBanner() {
  const m = getLanMonitor();
  const conn = useSyncExternalStore(m.subscribe, m.getConn);
  const b = bannerFor(conn);
  if (!b) return null;
  return (
    <div className={`alert alert-${b.level} py-1 px-2 small mb-2`} role="alert" data-testid="connection-banner">
      {b.text}
    </div>
  );
}
