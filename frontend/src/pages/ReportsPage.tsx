import { useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { useLocation } from "react-router-dom";
import ExpiryPane from "./ExpiryPane";
import { DailyPane, LowStockPane, MonthlyPane, ValuationPane } from "./SalesReportPanes";
import { ProfitPane } from "./ProfitPane";

// Port of the legacy Reports tab (templates/client/index.html): pills L141-L148 (perms as legacy).
// Step 8g: Expiry pill (+ Supplier Returns) now lives in ExpiryPane.tsx (shop-chosen window, supplier-wise return list).
// Step 8l: Daily / Monthly / Profit / Low Stock / Valuation (backend 4p), in SalesReportPanes.tsx. Legacy opens on "Daily";
// the Dashboard expiry cards open it on Expiry (navigation state).
type Rep = "daily" | "monthly" | "profit" | "lowstock" | "valuation" | "expiry";

const PILLS: readonly { rep: Rep; label: string; perms: readonly string[] }[] = [
  { rep: "daily", label: "Daily", perms: ["reports.daily"] },
  { rep: "monthly", label: "Monthly", perms: ["reports.monthly"] },
  { rep: "profit", label: "Profit", perms: ["reports.profit"] },
  { rep: "lowstock", label: "Low Stock", perms: ["inventory.view"] },
  { rep: "valuation", label: "Valuation", perms: ["inventory.view"] },
  { rep: "expiry", label: "Expiry", perms: ["reports.expiry"] },
];

export default function ReportsPage() {
  const { canAny } = useAuth();
  const location = useLocation();
  const [rep, setRep] = useState<Rep>((location.state as { rep?: Rep } | null)?.rep ?? "daily");
  return (
    <>
      <ul className="nav nav-pills mb-3 flex-wrap gap-1">
        {PILLS.filter((p) => canAny(p.perms)).map((p) => (
          <li className="nav-item" key={p.rep}>
            <button type="button" className={`nav-link${rep === p.rep ? " active" : ""}`} onClick={() => setRep(p.rep)}>
              {p.label}
            </button>
          </li>
        ))}
      </ul>
      {rep === "expiry" ? <ExpiryPane /> : rep === "daily" ? <DailyPane /> : rep === "monthly" ? <MonthlyPane /> : rep === "profit" ? <ProfitPane /> : rep === "lowstock" ? <LowStockPane /> : <ValuationPane />}
    </>
  );
}
