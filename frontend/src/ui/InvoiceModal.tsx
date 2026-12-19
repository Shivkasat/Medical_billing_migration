import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "../auth/AuthContext";
import { InvoiceRenderer } from "../invoice/InvoiceRenderer";
import {
  DEFAULT_INVOICE_CONFIG,
  PAPER_OPTIONS,
  type InvoiceTemplateConfig,
  type InvoiceTemplateId,
  type InvoiceTemplateMeta,
  type PaperSize,
} from "../invoice/types";
import { api, errorMessage } from "../lib/api";
import { fc, fmtDT, waPhone } from "../lib/format";
import { useToastOnError } from "../lib/hooks";
import { formatMedicineQuantity, gstByRate, type InvoiceData, type SaleItemRow } from "../lib/sales";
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
  const navigate = useNavigate();
  const tplQ = useQuery({
    queryKey: ["invoice-templates", "config"],
    queryFn: () => api.get<{ config: InvoiceTemplateConfig; templates: InvoiceTemplateMeta[] }>("/api/invoice-templates/config"),
  });
  const [overrideTpl, setOverrideTpl] = useState<InvoiceTemplateId | null>(null);
  const [overridePaper, setOverridePaper] = useState<PaperSize | null>(null);
  const activeConfig = useMemo<InvoiceTemplateConfig>(() => {
    const base = { ...DEFAULT_INVOICE_CONFIG, ...(tplQ.data?.config ?? {}) };
    return {
      ...base,
      ...(overrideTpl ? { template_id: overrideTpl } : {}),
      ...(overridePaper ? { paper_size: overridePaper } : {}),
    };
  }, [tplQ.data, overrideTpl, overridePaper]);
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
    for (const it of items) txt += `${it.product_name} x${formatMedicineQuantity(it.quantity, it.tablets_per_strip)} = ${fc(it.total_price)}\n`;
    const taxes = sale.gst_by_item ? gstByRate(items, (item) => item.item_gst_percent ?? 0, (item) => item.tax_amount ?? 0) : [[sale.gst_percent ?? 0, sale.gst_amount ?? 0]];
    const taxText = taxes.map(([rate, amount]) => `GST (${rate}%): ${fc(amount)}`).join("\n");
    txt += `\nSubtotal: ${fc(sale.subtotal)}\n${dl}: -${fc(sale.discount)}\n${taxText}\n*Grand Total: ${fc(sale.grand_total)}*\nPayment: ${sale.payment_mode}\n\nThank you!`;
    const phone = waPhone(sale.customer_phone);
    window.open(phone ? `https://wa.me/${phone}?text=${encodeURIComponent(txt)}` : `https://wa.me/?text=${encodeURIComponent(txt)}`, "_blank", "noopener,noreferrer");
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
          {can("billing.view") && (
            <a
              className={`btn btn-outline-secondary${!d ? " disabled" : ""}`}
              href={d ? `/api/invoice-templates/pdf/${d.sale.id}?template_id=${encodeURIComponent(activeConfig.template_id)}&paper_size=${encodeURIComponent(activeConfig.paper_size)}` : "#"}
              download
            >
              PDF
            </a>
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
            <button type="button" className="btn btn-outline-danger" disabled={!d || !d.items.some((item) => (item.refundable_quantity ?? item.quantity) > 0)} onClick={() => setRefunding(true)}>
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
        {d && (
          <div className="no-print d-flex flex-wrap align-items-center gap-2 mb-2 p-2 rounded bg-light border">
            <span className="small fw-semibold">Template:</span>
            <select
              className="form-select form-select-sm w-auto"
              value={activeConfig.template_id}
              onChange={(e) => {
                const tid = e.target.value as InvoiceTemplateId;
                setOverrideTpl(tid);
                const meta = tplQ.data?.templates?.find((t) => t.id === tid);
                if (meta) setOverridePaper(meta.paper_default);
              }}
            >
              {(tplQ.data?.templates ?? []).map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.category})
                </option>
              ))}
            </select>
            <select
              className="form-select form-select-sm w-auto"
              value={activeConfig.paper_size}
              onChange={(e) => setOverridePaper(e.target.value as PaperSize)}
            >
              {PAPER_OPTIONS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
            {can("settings.view") && (
              <button
                type="button"
                className="btn btn-sm btn-outline-primary ms-auto"
                onClick={() => {
                  onClose();
                  navigate("/config?tab=invoice-templates");
                }}
              >
                Customize Templates
              </button>
            )}
          </div>
        )}
        <div id="printArea">
          <div className="invoice-box p-1">{d ? <InvoiceRenderer data={d} config={activeConfig} /> : <div className="text-muted text-center py-3">{q.isError ? "Could not load the invoice." : "Loading…"}</div>}</div>
        </div>
      </div>
    </Modal>
  );
}

function RefundModal({ data, onClose, onDone }: { data: InvoiceData; onClose: () => void; onDone: (refundSaleId: number) => void }) {
  const toast = useToast();
  const [qty, setQty] = useState<Record<number, string>>(() => Object.fromEntries(data.items.map((it) => [it.id, String(it.refundable_quantity ?? it.quantity)])));
  const [reason, setReason] = useState("Customer Return");
  const [refundMode, setRefundMode] = useState("Cash");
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
      const d = await api.post<{ refund_sale_id: number; invoice_no: string; refund_amount: number; credit_adjustment: number; payout_amount: number; payout_mode: string }>(`/api/sales/${data.sale.id}/refund`, {
        items,
        reason: reason.trim() || "Customer Return",
        refund_mode: refundMode,
      });
      toast(`${d.invoice_no}: ${fc(d.credit_adjustment)} adjusted against due; ${fc(d.payout_amount)} refunded by ${d.payout_mode}.`, "success");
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
                Qty sold: {formatMedicineQuantity(it.quantity, it.tablets_per_strip)} · {fc(it.unit_price)} each
              </small>
            </div>
            <input
              type="number"
              className="form-control form-control-sm w-auto"
              style={{ maxWidth: 80 }}
              min={0}
              max={it.refundable_quantity ?? it.quantity}
              aria-label={it.tablets_per_strip ? `Tablets to refund for ${it.product_name}` : `Units to refund for ${it.product_name}`}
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
          <label className="form-label mt-3" htmlFor="refundMode">Pay any refund by</label>
          <select id="refundMode" className="form-select" value={refundMode} onChange={(event) => setRefundMode(event.target.value)}>
            {["Cash", "UPI", "Card", "Bank"].map((mode) => <option key={mode}>{mode}</option>)}
          </select>
          <div className="form-text">Returns first reduce this invoice's outstanding balance. Only the remainder is paid out.</div>
        </div>
      </div>
    </Modal>
  );
}
