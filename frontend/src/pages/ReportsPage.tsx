import { useState } from "react";
import { useAuth } from "../auth/AuthContext";
import { useLocation } from "react-router-dom";
import ExpiryPane from "./ExpiryPane";
import { BillwisePane, LowStockPane, SalesPane, ValuationPane } from "./SalesReportPanes";
import { ProfitPane } from "./ProfitPane";
import { GstPane } from "./GstPane";
import { StockMovementPane } from "./StockMovementPane";
import { AgeingPane } from "./AgeingPane";
import CashClosingPane from "./CashClosingPane";

// Port of the legacy Reports tab (templates/client/index.html): pills L141-L148 (perms as legacy).
// Step 8g: Expiry pill (+ Supplier Returns) now lives in ExpiryPane.tsx (shop-chosen window, supplier-wise return list).
// Step 8l: Sales / Bill-wise / Profit / Low Stock / Valuation, in SalesReportPanes.tsx. "Sales" is ONE pane with a Daily | Weekly | Monthly
// switch (it replaces the separate Daily and Monthly pills); the old navigation states "daily" / "monthly" still open it on that grouping.
// Module 2: GST pill (GstPane.tsx), same permission as Bill-wise (reports.daily).
// Module 3: Stock Movement pill (StockMovementPane.tsx: dead / slow stock + top sellers), perm inventory.view.
// Module 4: Ageing pill (AgeingPane.tsx: outstanding udhaar by bill age), perm reports.daily.
// The Dashboard expiry cards open the Expiry pill (navigation state).
type Rep = "sales" | "billwise" | "cash-closing" | "gst" | "ageing" | "profit" | "lowstock" | "movement" | "valuation" | "expiry";

const PILLS: readonly { rep: Rep; label: string; perms: readonly string[] }[] = [
  { rep: "sales", label: "Sales", perms: ["reports.daily", "reports.monthly"] },
  { rep: "billwise", label: "Bill-wise", perms: ["reports.daily"] },
  { rep: "cash-closing", label: "Cash Closing", perms: ["reports.daily"] },
  { rep: "gst", label: "GST", perms: ["reports.daily"] },
  { rep: "ageing", label: "Ageing", perms: ["reports.daily"] },
  { rep: "profit", label: "Profit", perms: ["reports.profit"] },
  { rep: "lowstock", label: "Low Stock", perms: ["inventory.view"] },
  { rep: "movement", label: "Stock Movement", perms: ["inventory.view"] },
  { rep: "valuation", label: "Valuation", perms: ["inventory.view"] },
  { rep: "expiry", label: "Expiry", perms: ["reports.expiry"] },
];

export default function ReportsPage() {
  const { canAny } = useAuth();
  const location = useLocation();
  const asked = (location.state as { rep?: string } | null)?.rep;
  const [rep, setRep] = useState<Rep>(asked === "daily" || asked === "monthly" || !asked ? "sales" : (asked as Rep));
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
      {rep === "cash-closing" ? (canAny(["reports.daily"]) && <CashClosingPane />) : rep === "expiry" ? <ExpiryPane /> : rep === "sales" ? <SalesPane initialGroup={asked === "monthly" ? "month" : "day"} /> : rep === "billwise" ? <BillwisePane /> : rep === "gst" ? <GstPane /> : rep === "ageing" ? <AgeingPane /> : rep === "profit" ? <ProfitPane /> : rep === "lowstock" ? <LowStockPane /> : rep === "movement" ? <StockMovementPane /> : <ValuationPane />}
    </>
  );
}
