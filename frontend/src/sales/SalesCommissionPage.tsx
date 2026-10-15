import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useToastOnError } from "../lib/hooks";
import { SALES_BASE, money2, type SalesCommissionRow } from "./salesTypes";

// Port of sales/commission.html: rate + total card, then Date / Client / Plan / Payment Amount / Commission Earned.
interface Commission {
  commission_percent: number;
  total: number;
  rows: SalesCommissionRow[];
}

export default function SalesCommissionPage() {
  useEffect(() => {
    document.title = "Commission";
  }, []);
  const q = useQuery({ queryKey: ["sales", "commission"], queryFn: () => api.get<Commission>(`${SALES_BASE}/commission`) });
  useToastOnError(q);
  const d = q.data;

  return (
    <>
      <h4>Commission</h4>
      <div className="card p-3 mb-3 d-flex flex-row justify-content-between align-items-center" style={{ maxWidth: 600 }}>
        <div>
          <div className="text-muted small">Commission Rate</div>
          <h5 className="mb-0">{d ? `${d.commission_percent}%` : "…"}</h5>
        </div>
        <div className="text-end">
          <div className="text-muted small">Total Earned</div>
          <h4 className="mb-0 text-success">{d ? `₹${money2(d.total)}` : "…"}</h4>
        </div>
      </div>

      <div className="table-responsive">
        <table className="table table-sm">
          <thead>
            <tr>
              <th>Date</th>
              <th>Client</th>
              <th>Plan</th>
              <th>Payment Amount</th>
              <th>Commission Earned</th>
            </tr>
          </thead>
          <tbody>
            {d?.rows.map((r) => (
              <tr key={r.payment_id}>
                <td>{r.payment_date}</td>
                <td>{r.shop_name}</td>
                <td>{r.plan_name}</td>
                <td>₹{money2(r.amount)}</td>
                <td className="text-success fw-semibold">₹{money2(r.earned)}</td>
              </tr>
            ))}
            {d && d.rows.length === 0 && (
              <tr>
                <td colSpan={5} className="text-muted text-center">
                  No commission earned yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
