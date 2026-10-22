import { useState } from "react";
import { useAuth } from "../auth/AuthContext";
import PurchaseHistoryPane from "./PurchaseHistoryPane";
import SalesPage from "./SalesPage";

// History tab: Sales history and Purchase history side by side. Each has an Edit button that opens the normal bill screen
// (Billing for sales, Bill Entry for purchases) filled with the saved bill; the button there says "Save changes".
export default function HistoryPage() {
  const { can } = useAuth();
  const showSales = can("billing.view");
  const showPurchases = can("purchase.view");
  const [tab, setTab] = useState<"sales" | "purchases">(showSales ? "sales" : "purchases");
  return (
    <>
      <ul className="nav nav-pills mb-3">
        {showSales && <li className="nav-item"><button type="button" className={`nav-link${tab === "sales" ? " active" : ""}`} onClick={() => setTab("sales")}>Sales history</button></li>}
        {showPurchases && <li className="nav-item"><button type="button" className={`nav-link${tab === "purchases" ? " active" : ""}`} onClick={() => setTab("purchases")}>Purchase history</button></li>}
      </ul>
      {tab === "sales" && showSales && <SalesPage />}
      {tab === "purchases" && showPurchases && <PurchaseHistoryPane />}
    </>
  );
}
