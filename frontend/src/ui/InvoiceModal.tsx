import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT, waPhone } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import type { InvoiceData, SaleItemRow } from "../lib/sales";
import EmailInvoiceModal from "./EmailInvoiceModal";
import Modal from "./Modal";
import { useToast } from "./Toast";

// Port of the legacy invoice view + print + WhatsApp + refund (templates/client/index.html: #invoiceModal L686-L701,
// #refundModal L713-L728, JS viewInvoice L1636-L1687, print / WhatsApp L1689-L1703, refund L1705-L1722).
// Shared by Billing, Sales history and the Customer ledger. `onOpen(id)` switches to another invoice (after a refund the
// legacy page opens the new REF- invoice); `onRepeat(id)` is the legacy "Repeat" button.
export default function InvoiceModal({
  saleId,
  onClose,
  onOpen,
  onRepeat,
}: {
  saleId: number;
  onClose: () => void;
  onOpen: (id: number) => void;
  onRepeat: (id: number) => void;
}) {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const q = useQuery({ queryKey: ["sales", "detail", saleId], queryFn: () => api.get<InvoiceData>(`/api/sales/${saleId}`) });
  useToastOnError(q);
  const [refunding, setRefunding] = useState(false);
  const toast = useToast();
  const [sending, setSending] = useState(false);
  const [emailing, setEmailing] = useState(false);

  if (refunding && q.data) {
    return (
      <RefundModal
        data={q.data}
        onClose={() => setRefunding(false)}
        onDone={(refundSaleId) => {
          setRefunding(false);
          void queryClient.invalidateQueries({ queryKey: ["sales"] });
          void queryClient.invalidateQueries({ queryKey: ["customers"] });
          void queryClient.invalidateQueries({ queryKey: ["products"] }); // legacy: productsCache = []
          onOpen(refundSaleId);
        }}
      />
    );
  }

  function whatsapp(d: InvoiceData) {
    const { shop, sale, items } = d;
    const dl = sale.discount_type === "percent" ? `Discount(${sale.discount_value}%)` : "Discount";
    let txt = `*${shop.name}*\n${shop.address}\n\nInvoice: ${sale.invoice_no}\nDate: ${fmtDT(sale.sale_date)}\nCustomer: ${sale.customer_name || "Walk-in"}\n\n`;
    for (const it of items) txt += `${it.product_name} x${it.quantity} = ${fc(it.total_price)}\n`;
    txt += `\nSubtotal: ${fc(sale.subtotal)}\n${dl}: -${fc(sale.discount)}\nGST(${sale.gst_percent}%): +${fc(sale.gst_amount)}\n*Grand Total: ${fc(sale.grand_total)}*\nPayment: ${sale.payment_mode}\n\nThank you!`;
    const phone = waPhone(sale.customer_phone);
    window.open(phone ? `https://wa.me/${phone}?text=${encodeURIComponent(txt)}` : `https://wa.me/?text=${encodeURIComponent(txt)}`, "_blank");
  }

  // Sends the bill through the shop's connected WhatsApp number. Meta only allows that within 24 h of the customer's own
  // message, so the server may answer "sent: false" with the reason; the manual WhatsApp button always works.
  async function sendViaBot(d: InvoiceData) {
    setSending(true);
    try {
      const r = await api.post<{ sent: boolean; reason: string; message: string }>(`/api/whatsapp/send-invoice/${d.sale.id}`);
      toast(r.message, r.sent ? "success" : "warning");
    } catch (e) {
      toast(errorMessage(e), "error");
    } finally {
      setSending(false);
    }
  }

  const d = q.data;
  return (
    <Modal
      size="lg"
      title="Invoice"
      onClose={onClose}
      footer={
        <div className="no-print d-flex gap-2 flex-wrap">
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
          {can("billing.print") && (
            <button type="button" className="btn btn-brand" disabled={!d} onClick={() => window.print()}>
              Print
            </button>
          )}
          <button type="button" className="btn btn-success" disabled={!d} onClick={() => d && whatsapp(d)}>
            WhatsApp
          </button>
          {can("billing.whatsapp_invoice") && (
            <button
              type="button"
              className="btn btn-outline-success"
              disabled={!d || sending || !d.sale.customer_phone}
              title="Sends the bill automatically from the shop's WhatsApp number (works if the customer messaged the shop in the last 24 hours)"
              onClick={() => d && void sendViaBot(d)}
            >
              {sending ? "Sending…" : "Send via bot"}
            </button>
          )}
          {can("notifications.invoice_email") && (
            <button type="button" className="btn btn-outline-primary" disabled={!d || (d.sale.grand_total ?? 0) <= 0} onClick={() => setEmailing(true)}>
              Email
            </button>
          )}
          {can("billing.delete") && (
            <button type="button" className="btn btn-outline-danger" disabled={!d} onClick={() => setRefunding(true)}>
              Refund
            </button>
          )}
          <button type="button" className="btn btn-outline-warning" disabled={!d} onClick={() => onRepeat(saleId)}>
            Repeat
          </button>
        </div>
      }
    >
      {emailing && d && <EmailInvoiceModal saleId={d.sale.id} hasPhone={!!d.sale.customer_phone} onClose={() => setEmailing(false)} />}
      <div className="modal-body">
        <div id="printArea">
          <div className="invoice-box p-3">{d ? <InvoiceBody d={d} /> : <div className="text-muted text-center py-3">{q.isError ? "Could not load the invoice." : "Loading…"}</div>}</div>
        </div>
      </div>
    </Modal>
  );
}

function InvoiceBody({ d }: { d: InvoiceData }) {
  const { sale: s, items, payments, shop } = d;
  const st = s.status || "paid";
  const discLabel = s.discount_type === "percent" ? `Discount (${s.discount_value}%)` : "Discount";
  return (
    <>
      <div className="text-center mb-3">
        <h4 className="fw-bold">{shop.name}</h4>
        <div className="text-muted small">
          {shop.address} | {shop.phone}
        </div>
      </div>
      <hr />
      <div className="row mb-2">
        <div className="col-6">
          <strong>Invoice:</strong> {s.invoice_no}
          <span className={`badge badge-${st} ms-2`}>{st.toUpperCase()}</span>
          <br />
          <strong>Date:</strong> {fmtDT(s.sale_date)}
        </div>
        <div className="col-6 text-end">
          <strong>Customer:</strong> {s.customer_name || "Walk-in"}
          <br />
          <strong>Phone:</strong> {s.customer_phone || "-"}
          {s.doctor_name && (
            <>
              <br />
              <strong>Doctor:</strong> {s.doctor_name}
              {s.doctor_reg_no ? ` (Reg. ${s.doctor_reg_no})` : ""}
            </>
          )}
        </div>
      </div>
      <table className="table table-sm table-bordered mt-2">
        <thead className="table-light">
          <tr>
            <th>#</th>
            <th>Product</th>
            <th className="text-end">GST%</th>
            <th className="text-end">Qty</th>
            <th className="text-end">Price</th>
            <th className="text-end">Total</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it, i) => (
            <tr key={it.id}>
              <td>{i + 1}</td>
              <td>
                {it.product_name}
                {it.imei ? (
                  <>
                    <br />
                    <small>IMEI:{it.imei}</small>
                  </>
                ) : null}
                {it.barcode ? (
                  <>
                    <br />
                    <small>🔲{it.barcode}</small>
                  </>
                ) : null}
              </td>
              <td className="text-end">{it.item_gst_percent || 0}%</td>
              <td className="text-end">{it.quantity}</td>
              <td className="text-end">{fc(it.unit_price)}</td>
              <td className="text-end">{fc(it.total_price)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row">
        <div className="col-md-6 offset-md-6">
          <table className="table table-sm mb-0">
            <tbody>
              <tr>
                <td>Subtotal</td>
                <td className="text-end">{fc(s.subtotal)}</td>
              </tr>
              <tr>
                <td>{discLabel}</td>
                <td className="text-end">-{fc(s.discount)}</td>
              </tr>
              <tr>
                <td>GST ({s.gst_percent}%)</td>
                <td className="text-end">+{fc(s.gst_amount)}</td>
              </tr>
              <tr className="fw-bold fs-5">
                <td>Grand Total</td>
                <td className="text-end">{fc(s.grand_total)}</td>
              </tr>
              <tr>
                <td>Payment</td>
                <td className="text-end">{s.payment_mode}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
      {payments.length > 0 && (
        <>
          <hr />
          <div className="fw-semibold mb-1">Payments Received:</div>
          {payments.map((p) => (
            <div key={p.id} className="d-flex justify-content-between small">
              <span>
                {p.mode} · {p.paid_at}
              </span>
              <span>{fc(p.amount)}</span>
            </div>
          ))}
          {d.balance > 0 && (
            <div className="d-flex justify-content-between fw-bold text-danger mt-1">
              <span>Balance Due</span>
              <span>{fc(d.balance)}</span>
            </div>
          )}
        </>
      )}
      <hr />
      <div className="text-center text-muted small">Thank you for shopping with us!</div>
    </>
  );
}

function RefundModal({ data, onClose, onDone }: { data: InvoiceData; onClose: () => void; onDone: (refundSaleId: number) => void }) {
  const toast = useToast();
  const [qty, setQty] = useState<Record<number, string>>(() => Object.fromEntries(data.items.map((it) => [it.id, String(it.quantity)])));
  const [reason, setReason] = useState("Customer Return");
  const [busy, setBusy] = useState(false);

  async function submit() {
    const items = data.items
      .map((it: SaleItemRow) => ({ sale_item_id: it.id, quantity: Number.parseInt(qty[it.id] ?? String(it.quantity), 10) }))
      .filter((it) => it.quantity > 0);
    // Differs from legacy: with every quantity at 0 the legacy page sent items:[] and the server then refunded the
    // WHOLE sale (`data.get("items") or <all lines>`). Stop that here instead of refunding money by accident.
    if (!items.length) {
      toast("Enter a refund quantity for at least one item.", "error");
      return;
    }
    setBusy(true);
    try {
      const d = await api.post<{ refund_sale_id: number; invoice_no: string; refund_amount: number }>(`/api/sales/${data.sale.id}/refund`, {
        items,
        reason: reason.trim() || "Customer Return",
      });
      toast(`Refund ${d.invoice_no} — ₹${d.refund_amount} processed.`, "success");
      onDone(d.refund_sale_id);
    } catch (e) {
      toast(errorMessage(e), "error");
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Refund / Return"
      titleClassName="text-danger"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-danger" disabled={busy} onClick={() => void submit()}>
            Process Refund
          </button>
        </>
      }
    >
      <div className="modal-body">
        {data.items.map((it) => (
          <div key={it.id} className="d-flex justify-content-between align-items-center border-bottom py-2">
            <div>
              <strong>{it.product_name}</strong>
              <br />
              <small>
                Qty sold: {it.quantity} · {fc(it.unit_price)} each
              </small>
            </div>
            <input
              type="number"
              className="form-control form-control-sm w-auto"
              style={{ maxWidth: 80 }}
              min={0}
              max={it.quantity}
              value={qty[it.id] ?? ""}
              onChange={(e) => setQty({ ...qty, [it.id]: e.target.value })}
            />
          </div>
        ))}
        <div className="mt-3">
          <label className="form-label" htmlFor="refundReason">
            Reason
          </label>
          <input id="refundReason" className="form-control" value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
      </div>
    </Modal>
  );
}
