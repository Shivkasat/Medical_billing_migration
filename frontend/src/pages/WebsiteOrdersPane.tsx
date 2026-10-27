import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { useToast } from "../ui/Toast";

// Website -> Online orders. Workflow: placed -> (Confirm | Reject) -> Ready -> "Create bill" (existing billing: stock is deducted only here).
// Placed / confirmed / ready orders RESERVE stock so the website cannot oversell. No payment is collected online.
interface Summary { id: number; order_number: string; status: string; fulfilment_type: string; customer_name: string; customer_phone: string; grand_total: string; has_rx_items: boolean; sale_id: number | null; created_at: string | null }
interface Item { product_id: number | null; name: string; pack_size: string; quantity: number; unit_price: string; discount_amount: string; line_total: string; offer_title: string | null; requires_prescription: boolean; stock_qty: number | null; can_fulfil_from_stock: boolean }
interface Detail extends Summary {
  delivery_address: string | null; delivery_pincode: string | null; notes: string | null; rx_acknowledged: boolean; rejection_reason: string | null;
  totals: { subtotal: string; discount_total: string; delivery_fee: string; grand_total: string; tax_included: string };
  items: Item[]; events: { event_type: string; to_status: string | null; actor_type: string; actor_label: string | null; note: string | null; at: string | null }[];
  allowed_next: string[]; can_convert: boolean;
}
const COLORS: Record<string, string> = { placed: "warning", confirmed: "primary", ready: "info", completed: "success", rejected: "danger", cancelled: "secondary" };
const NEXT_LABEL: Record<string, string> = { confirmed: "Confirm", rejected: "Reject", ready: "Mark ready", cancelled: "Cancel order" };

export default function WebsiteOrdersPane() {
  const { can } = useAuth();
  const canAct = can("website.orders_manage");
  const canConvert = canAct && can("billing.create");   // converting makes a bill
  const toast = useToast();
  const qc = useQueryClient();
  const [status, setStatus] = useState("open");
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const list = useQuery({
    queryKey: ["website", "orders", status, q],
    queryFn: () => api.get<{ orders: Summary[]; total: number; new_count: number }>(`/api/storefront/admin/orders?status=${status}&q=${encodeURIComponent(q.trim())}`),
    refetchInterval: 20000,
  });
  useToastOnError(list);
  const detail = useQuery({ queryKey: ["website", "order", sel], enabled: sel !== null, queryFn: () => api.get<{ order: Detail }>(`/api/storefront/admin/orders/${sel}`) });
  const refresh = () => { void qc.invalidateQueries({ queryKey: ["website", "orders"] }); void qc.invalidateQueries({ queryKey: ["website", "order"] }); void qc.invalidateQueries({ queryKey: ["products"] }); void qc.invalidateQueries({ queryKey: ["sales"] }); };

  const setSt = useMutation({
    mutationFn: (v: { id: number; status: string; note?: string }) => api.post(`/api/storefront/admin/orders/${v.id}/status`, { status: v.status, note: v.note ?? "" }),
    onSuccess: () => { toast("Order updated.", "success"); refresh(); },
    onError: (e) => toast(errorMessage(e), "error"),
  });
  const [bill, setBill] = useState({ payment_mode: "Cash", is_due: false, rx: false, doctor_name: "", doctor_reg_no: "" });
  const convert = useMutation({
    mutationFn: (id: number) => api.post<{ invoice_no: string }>(`/api/storefront/admin/orders/${id}/convert`, { payment_mode: bill.payment_mode, is_due: bill.is_due, prescription_checked: bill.rx, doctor_name: bill.doctor_name, doctor_reg_no: bill.doctor_reg_no }),
    onSuccess: (d) => { toast(`Bill ${d.invoice_no} created. Stock updated.`, "success"); refresh(); },
    onError: (e) => toast(errorMessage(e), "error"),
  });

  const o = detail.data?.order;
  function act(next: string) {
    if (!o) return;
    let note = "";
    if (next === "rejected") { const r = window.prompt("Reason shown to the customer (optional):", ""); if (r === null) return; note = r; }
    else if (next === "cancelled" && !window.confirm("Cancel this order? Reserved stock is released.")) return;
    setSt.mutate({ id: o.id, status: next, note });
  }

  return (
    <div className="row g-3">
      <div className="col-12 col-lg-6"><div className="card card-body">
        <div className="d-flex gap-2 mb-2 flex-wrap">
          <select className="form-select w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="open">Open orders</option><option value="placed">New (placed)</option><option value="confirmed">Confirmed</option><option value="ready">Ready</option>
            <option value="completed">Completed</option><option value="rejected">Rejected</option><option value="cancelled">Cancelled</option><option value="">All</option>
          </select>
          <input className="form-control w-auto" placeholder="Search order / name / phone" value={q} onChange={(e) => setQ(e.target.value)} />
          {!!list.data?.new_count && <span className="badge text-bg-warning align-self-center">{list.data.new_count} new</span>}
        </div>
        <div className="table-responsive"><table className="table table-sm table-hover align-middle">
          <thead><tr><th>Order</th><th>Customer</th><th className="text-end">Total</th><th>Status</th></tr></thead>
          <tbody>
            {list.data?.orders.map((r) => (
              <tr key={r.id} className={sel === r.id ? "table-active" : ""} style={{ cursor: "pointer" }} onClick={() => setSel(r.id)}>
                <td>{r.order_number}<div className="small text-muted">{fmtDT(r.created_at)} · {r.fulfilment_type}{r.has_rx_items ? " · Rx" : ""}</div></td>
                <td>{r.customer_name}<div className="small text-muted">{r.customer_phone}</div></td>
                <td className="text-end">{fc(r.grand_total)}</td>
                <td><span className={`badge text-bg-${COLORS[r.status] ?? "secondary"}`}>{r.status}</span></td>
              </tr>))}
            {list.data && !list.data.orders.length && <tr><td colSpan={4} className="text-center text-muted">No orders.</td></tr>}
          </tbody>
        </table></div>
      </div></div>

      <div className="col-12 col-lg-6">
        {!o ? <div className="text-muted">Select an order to see details.</div> : (
          <div className="card card-body">
            <div className="d-flex align-items-center gap-2"><h6 className="mb-0">{o.order_number}</h6><span className={`badge text-bg-${COLORS[o.status] ?? "secondary"}`}>{o.status}</span><span className="badge text-bg-light border">{o.fulfilment_type}</span></div>
            <div className="mt-2"><strong>{o.customer_name}</strong> · {o.customer_phone}</div>
            {o.delivery_address && <div className="small">📍 {o.delivery_address}{o.delivery_pincode ? ` – ${o.delivery_pincode}` : ""}</div>}
            {o.notes && <div className="small fst-italic">“{o.notes}”</div>}
            {o.has_rx_items && <div className="alert alert-warning py-1 small my-2">Contains prescription medicines (customer {o.rx_acknowledged ? "agreed to show" : "did not confirm"} a prescription). Check it before handing over.</div>}
            <table className="table table-sm mt-2"><tbody>
              {o.items.map((i, k) => (
                <tr key={k}><td>{i.name}{i.requires_prescription && <span className="badge text-bg-danger ms-1">Rx</span>}<div className="small text-muted">{i.pack_size} {i.offer_title ? `· ${i.offer_title}` : ""}</div></td>
                  <td>× {i.quantity}</td><td className="text-end">{fc(i.line_total)}</td>
                  <td>{!["completed", "rejected", "cancelled"].includes(o.status) && !i.can_fulfil_from_stock && <span className="badge text-bg-danger" title={`Stock now: ${i.stock_qty}`}>low stock</span>}</td></tr>))}
              {Number(o.totals.discount_total) > 0 && <tr><td colSpan={2}>Offers</td><td className="text-end">−{fc(o.totals.discount_total)}</td><td /></tr>}
              {Number(o.totals.delivery_fee) > 0 && <tr><td colSpan={2}>Delivery</td><td className="text-end">{fc(o.totals.delivery_fee)}</td><td /></tr>}
              <tr><th colSpan={2}>Total (collect on {o.fulfilment_type === "delivery" ? "delivery" : "pickup"})</th><th className="text-end">{fc(o.totals.grand_total)}</th><td /></tr>
            </tbody></table>
            {o.rejection_reason && <div className="small text-danger">Rejected: {o.rejection_reason}</div>}
            {canAct && o.allowed_next.length > 0 && <div className="d-flex gap-2 flex-wrap mb-2">
              {o.allowed_next.map((n) => <button key={n} type="button" className={`btn btn-sm btn-${n === "confirmed" ? "success" : n === "ready" ? "primary" : "outline-danger"}`} disabled={setSt.isPending} onClick={() => act(n)}>{NEXT_LABEL[n] ?? n}</button>)}
            </div>}
            {canConvert && o.can_convert && (
              <div className="border rounded p-2 mb-2">
                <strong className="small">Create bill (deducts stock through normal billing)</strong>
                <div className="d-flex gap-2 flex-wrap mt-1 align-items-center">
                  <select className="form-select form-select-sm w-auto" value={bill.payment_mode} onChange={(e) => setBill({ ...bill, payment_mode: e.target.value })}>{["Cash", "UPI", "Card", "Due"].map((m) => <option key={m}>{m}</option>)}</select>
                  {o.has_rx_items && <>
                    <input className="form-control form-control-sm w-auto" placeholder="Doctor name" value={bill.doctor_name} onChange={(e) => setBill({ ...bill, doctor_name: e.target.value })} />
                    <label className="small"><input type="checkbox" className="form-check-input me-1" checked={bill.rx} onChange={(e) => setBill({ ...bill, rx: e.target.checked })} />Prescription checked</label>
                  </>}
                  <button type="button" className="btn btn-sm btn-success" disabled={convert.isPending || (o.has_rx_items && !bill.rx)} onClick={() => convert.mutate(o.id)}>Create bill</button>
                </div>
                <div className="form-text">Payment mode is only recorded on the bill (cash / UPI taken by you at handover). Nothing is collected online.</div>
              </div>)}
            {o.sale_id && <div className="small">Billed — see Sales history (bill id {o.sale_id}).</div>}
            <details><summary className="small">History</summary>
              {o.events.map((e, k) => <div key={k} className="small text-muted">{fmtDT(e.at)} · {e.event_type}{e.to_status ? ` → ${e.to_status}` : ""} · {e.actor_label ?? e.actor_type}{e.note ? ` · ${e.note}` : ""}</div>)}
            </details>
          </div>)}
      </div>
    </div>
  );
}
