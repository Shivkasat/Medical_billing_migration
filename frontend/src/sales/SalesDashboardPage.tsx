import { useEffect } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { SALES_BASE, SALES_ROOT, money2, type SalesClientRow } from "./salesTypes";

// Port of sales/dashboard.html: "My Clients — Commission total: ₹x" (links to the commission page), "+ New Client",
// table Shop / Code / Plan / Status / View.
interface Dash {
  commission_percent: number;
  commission_total: number;
  clients: SalesClientRow[];
}

export default function SalesDashboardPage() {
  useEffect(() => {
    document.title = "Sales Dashboard";
  }, []);
  const q = useQuery({ queryKey: ["sales", "dashboard"], queryFn: () => api.get<Dash>(`${SALES_BASE}/dashboard`) });
  useToastOnError(q);
  const d = q.data;

  return (
    <>
      <h4>
        My Clients —{" "}
        <Link to={`${SALES_ROOT}/commission`}>Commission total: {d ? `₹${money2(d.commission_total)}` : "…"}</Link>
      </h4>
      <Link className="btn btn-primary mb-3" to={`${SALES_ROOT}/clients/new`}>
        + New Client
      </Link>
      <div className="table-responsive">
        <table className="table">
          <thead>
            <tr>
              <th>Shop</th>
              <th>Code</th>
              <th>Plan</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {d?.clients.map((c) => (
              <tr key={c.id}>
                <td>{c.shop_name}</td>
                <td>{c.client_code}</td>
                <td>{c.plan_name}</td>
                <td>{c.status}</td>
                <td>
                  <Link to={`${SALES_ROOT}/clients/${c.id}`}>View</Link>
                </td>
              </tr>
            ))}
            {d && d.clients.length === 0 && (
              <tr>
                <td colSpan={5} className="text-muted text-center">
                  No clients yet.
                </td>
              </tr>
            )}
            {!d && !q.isError && (
              <tr>
                <td colSpan={5} className="text-muted text-center">
                  Loading…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
