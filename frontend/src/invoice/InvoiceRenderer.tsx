import type { CSSProperties } from "react";
import { fc, fmtDT } from "../lib/format";
import { formatMedicineQuantity, gstByRate, type InvoiceData } from "../lib/sales";
import "./invoice.css";
import { amountInWords, type ExtendedSaleItem, type InvoiceTemplateConfig } from "./types";

function fmtExpiry(raw?: string | null): string {
  if (!raw) return "";
  const m = /^(\d{4})-(\d{2})/.exec(raw);
  return m ? `${m[2]}/${m[1].slice(2)}` : raw.slice(0, 7);
}

export function InvoiceRenderer({
  data,
  config,
}: {
  data: InvoiceData;
  config: InvoiceTemplateConfig;
}) {
  const { sale: s, items, payments, shop } = data;
  const returnCredits = payments.filter((payment) => payment.mode === "Return credit").reduce((sum, payment) => sum + payment.amount, 0);
  let returnParts: { kind: string; mode: string; amount: number }[] = [];
  try {
    const parts: unknown = JSON.parse(s.payment_splits || "[]");
    if (Array.isArray(parts)) returnParts = parts.filter((part) => part && ["return_credit", "refund_payout"].includes(part.kind));
  } catch { /* Older invoices may have no split record. */ }
  const tpl = config.template_id;
  const isDot = tpl.startsWith("dot-matrix");
  const isThermal = tpl.startsWith("thermal");
  const isGstPro = tpl === "gst-tax-pro";
  const preprinted = config.preprinted_mode && !isThermal;
  const st = (s.status || "paid").toUpperCase();
  const discLabel = s.discount_type === "percent" ? `Discount (${s.discount_value}%)` : "Discount";

  const regBits = [
    config.gstin ? `GSTIN: ${config.gstin}` : "",
    config.dl_no ? `D.L. No: ${config.dl_no}` : "",
    config.fssai_no ? `FSSAI: ${config.fssai_no}` : "",
  ].filter(Boolean);

  const sheetStyle: CSSProperties = {
    ["--inv-primary" as string]: config.primary_color,
    ["--inv-accent" as string]: config.accent_color,
    ...(preprinted ? { paddingTop: `${config.preprinted_top_mm}mm` } : {}),
  };

  const sheetCls = [
    "inv-sheet",
    `inv-tpl-${tpl}`,
    `inv-paper-${config.paper_size}`,
    `inv-scale-${config.font_scale}`,
    isDot ? "inv-is-dot" : "",
    isThermal ? "inv-is-thermal" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const logoEl =
    !preprinted && config.show_logo && config.logo_data_url ? (
      <img src={config.logo_data_url} alt="Shop Logo" className="inv-logo-img" />
    ) : null;

  const photoEl =
    !preprinted && !isThermal && config.show_shop_photo && config.shop_photo_data_url ? (
      <img src={config.shop_photo_data_url} alt="Shop" className="inv-shop-photo" />
    ) : null;

  const showBatch = config.show_batch_expiry && !isThermal;
  const showGst = config.show_gst_col && !isThermal;
  const gstAmt = s.gst_amount ?? 0;
  const gstPct = s.gst_percent ?? 0;
  const halfGst = Math.round((gstAmt / 2) * 100) / 100;
  const gstRows = s.gst_by_item ? gstByRate(items, (item) => item.item_gst_percent ?? 0, (item) => item.tax_amount ?? 0) : [];

  return (
    <div className={sheetCls} style={sheetStyle}>
      {/* Header */}
      {!preprinted && isThermal && (
        <div className="inv-th-hdr">
          {logoEl && <div className="mb-1">{logoEl}</div>}
          <div className="fw-bold" style={{ fontSize: "1.18em" }}>
            {shop.name}
          </div>
          {config.tagline && <div style={{ fontSize: "0.85em" }}>{config.tagline}</div>}
          <div style={{ fontSize: "0.85em" }}>{shop.address}</div>
          <div style={{ fontSize: "0.85em" }}>Ph: {shop.phone}</div>
          {regBits.length > 0 && <div style={{ fontSize: "0.8em", marginTop: 2 }}>{regBits.join(" | ")}</div>}
        </div>
      )}

      {!preprinted && isDot && (
        <div className="inv-dot-hdr">
          <div className="d-flex align-items-center justify-content-center gap-3">
            {logoEl}
            <div>
              <div className="fw-bold" style={{ fontSize: "1.35em", letterSpacing: 1 }}>
                {shop.name.toUpperCase()}
              </div>
              {config.tagline && <div style={{ fontSize: "0.9em" }}>{config.tagline}</div>}
              <div style={{ fontSize: "0.9em" }}>
                {shop.address} | Ph: {shop.phone}
              </div>
              {regBits.length > 0 && (
                <div className="fw-bold" style={{ fontSize: "0.85em", marginTop: 2 }}>
                  {regBits.join("  |  ")}
                </div>
              )}
            </div>
            {photoEl}
          </div>
        </div>
      )}

      {!preprinted && !isThermal && !isDot && (
        <div
          className={
            tpl === "minimal-clean"
              ? "inv-hdr-minimal"
              : isGstPro
                ? "inv-hdr-gst"
                : `inv-hdr-banner inv-tpl-${tpl}`
          }
          style={{
            flexDirection: config.logo_position === "right" ? "row-reverse" : "row",
            textAlign: config.logo_position === "center" ? "center" : "left",
            justifyContent: config.logo_position === "center" ? "center" : "space-between",
          }}
        >
          {config.logo_position !== "center" && logoEl}
          <div style={{ flex: 1 }}>
            {config.logo_position === "center" && logoEl && <div className="mb-1">{logoEl}</div>}
            <div className="fw-bold" style={{ fontSize: "1.4em", lineHeight: 1.2 }}>
              {shop.name}
            </div>
            {config.tagline && <div style={{ fontSize: "0.9em", opacity: 0.9 }}>{config.tagline}</div>}
            <div style={{ fontSize: "0.88em", opacity: 0.88, marginTop: 2 }}>
              {shop.address} &nbsp;•&nbsp; {shop.phone}
            </div>
            {regBits.length > 0 && (
              <div style={{ fontSize: "0.82em", fontWeight: 600, marginTop: 3, opacity: 0.95 }}>
                {regBits.join("   |   ")}
              </div>
            )}
          </div>
          {photoEl}
        </div>
      )}

      {/* Invoice & Customer Meta */}
      {isThermal ? (
        <div className="inv-th-meta">
          <div className="d-flex justify-content-between">
            <span>
              <strong>Bill:</strong> {s.invoice_no}
            </span>
            <span>{st}</span>
          </div>
          <div>
            <strong>Date:</strong> {fmtDT(s.sale_date)}
          </div>
          <div>
            <strong>Cust:</strong> {s.customer_name || "Walk-in"}
            {s.customer_phone ? ` (${s.customer_phone})` : ""}
          </div>
          {config.show_doctor && s.doctor_name && (
            <div>
              <strong>Dr:</strong> {s.doctor_name}
              {s.doctor_reg_no ? ` (${s.doctor_reg_no})` : ""}
            </div>
          )}
        </div>
      ) : (
        <div className={isDot ? "inv-dot-meta" : "inv-meta-box"}>
          <div>
            <div>
              <strong>{isGstPro ? "TAX INVOICE:" : "Invoice No:"}</strong> {s.invoice_no}{" "}
              {!isDot && <span className={`badge badge-${s.status || "paid"} ms-1`}>{st}</span>}
            </div>
            <div>
              <strong>Date:</strong> {fmtDT(s.sale_date)}
            </div>
            <div>
              <strong>Payment:</strong> {s.payment_mode || "-"}
            </div>
          </div>
          <div className="text-end">
            <div>
              <strong>Customer:</strong> {s.customer_name || "Walk-in"}
            </div>
            <div>
              <strong>Phone:</strong> {s.customer_phone || "-"}
            </div>
            {config.show_doctor && s.doctor_name && (
              <div>
                <strong>Doctor:</strong> {s.doctor_name}
                {s.doctor_reg_no ? ` (Reg. ${s.doctor_reg_no})` : ""}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Items Table */}
      <table className="inv-table">
        <thead>
          <tr>
            {!isThermal && <th style={{ width: 28, textAlign: "center" }}>#</th>}
            <th style={{ textAlign: "left" }}>Item</th>
            {showBatch && <th style={{ textAlign: "left" }}>Batch / Exp</th>}
            {showGst && <th style={{ textAlign: "right" }}>GST%</th>}
            <th style={{ textAlign: "right" }}>Qty</th>
            <th style={{ textAlign: "right" }}>Rate</th>
            <th style={{ textAlign: "right" }}>Total</th>
          </tr>
        </thead>
        <tbody>
          {items.map((rawIt, idx) => {
            const it = rawIt as ExtendedSaleItem;
            const batchExp = [it.batch_no, fmtExpiry(it.expiry_date)].filter(Boolean).join(" / ");
            return (
              <tr key={it.id ?? idx}>
                {!isThermal && <td style={{ textAlign: "center" }}>{idx + 1}</td>}
                <td>
                  <div className="fw-semibold">{it.product_name}</div>
                  {it.imei && <div style={{ fontSize: "0.82em", opacity: 0.78 }}>IMEI: {it.imei}</div>}
                  {config.show_barcode && it.barcode && !isThermal && (
                    <div style={{ fontSize: "0.8em", opacity: 0.72 }}>Code: {it.barcode}</div>
                  )}
                </td>
                {showBatch && <td style={{ fontSize: "0.88em" }}>{batchExp || "-"}</td>}
                {showGst && <td style={{ textAlign: "right" }}>{s.gst_by_item ? it.item_gst_percent || 0 : gstPct}%</td>}
                <td style={{ textAlign: "right" }}>{formatMedicineQuantity(it.quantity, it.tablets_per_strip)}</td>
                <td style={{ textAlign: "right" }}>{fc(it.unit_price)}</td>
                <td style={{ textAlign: "right", fontWeight: 600 }}>{fc(it.total_price)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {/* Totals & Notes */}
      <div className={isThermal ? "" : "inv-totals-wrap"}>
        {!isThermal && (
          <div style={{ flex: 1, fontSize: "0.88em" }}>
            {config.show_amount_words && (
              <div className="mb-1">
                <strong>Amount in Words:</strong> {amountInWords(s.grand_total ?? 0)}
              </div>
            )}
            {payments.length > 0 && (
              <div className="mt-1">
                <strong>Payments:</strong>{" "}
                {payments.map((p) => `${p.mode || "Pay"} ${fc(p.amount)}`).join(", ")}
              </div>
            )}
            {config.upi_id && (
              <div className="mt-1">
                <strong>UPI ID:</strong> {config.upi_id}
              </div>
            )}
            {config.bank_details && (
              <div className="mt-1" style={{ whiteSpace: "pre-line" }}>
                <strong>Bank:</strong> {config.bank_details}
              </div>
            )}
          </div>
        )}

        <table className="inv-totals-tbl" style={isThermal ? { width: "100%" } : undefined}>
          <tbody>
            <tr>
              <td>Subtotal</td>
              <td className="text-end">{fc(s.subtotal)}</td>
            </tr>
            <tr>
              <td>{discLabel}</td>
              <td className="text-end">-{fc(s.discount)}</td>
            </tr>
            {s.gst_by_item ? gstRows.map(([rate, tax]) => (
              <tr key={rate}><td>GST ({rate}%)</td><td className="text-end">{fc(tax)}</td></tr>
            )) : isGstPro && gstAmt > 0 ? (
              <>
                <tr>
                  <td>CGST ({gstPct / 2}%)</td>
                  <td className="text-end">+{fc(halfGst)}</td>
                </tr>
                <tr>
                  <td>SGST ({gstPct / 2}%)</td>
                  <td className="text-end">+{fc(Math.round((gstAmt - halfGst) * 100) / 100)}</td>
                </tr>
              </>
            ) : (
              <tr>
                <td>GST ({gstPct}%)</td>
                <td className="text-end">+{fc(gstAmt)}</td>
              </tr>
            )}
            <tr className="inv-grand-row">
              <td>Grand Total</td>
              <td className="text-end">{fc(s.grand_total)}</td>
            </tr>
            {data.balance > 0.005 && (
              <tr className="text-danger fw-bold">
                <td>Balance Due</td>
                <td className="text-end">{fc(data.balance)}</td>
              </tr>
            )}
            {returnCredits > 0 && <tr><td>Return credits applied</td><td className="text-end">{fc(returnCredits)}</td></tr>}
            {returnParts.map((part) => <tr key={part.kind}><td>{part.kind === "return_credit" ? "Due adjusted" : `${part.mode} refunded`}</td><td className="text-end">{fc(part.amount)}</td></tr>)}
          </tbody>
        </table>
      </div>

      {/* Footer */}
      {isThermal ? (
        <div className="text-center mt-2 pt-1" style={{ borderTop: "1px dashed #000", fontSize: "0.88em" }}>
          {config.upi_id && <div>UPI: {config.upi_id}</div>}
          <div className="fw-semibold mt-1">{config.footer_note || "Thank you!"}</div>
        </div>
      ) : (
        <div className="inv-footer-grid">
          <div style={{ flex: 1 }}>
            {config.terms_text && (
              <div className="mb-1" style={{ opacity: 0.82 }}>
                <strong>Terms & Conditions:</strong> {config.terms_text}
              </div>
            )}
            <div className="fw-semibold" style={{ color: isDot ? "#000" : config.primary_color }}>
              {config.footer_note || "Thank you for your business!"}
            </div>
          </div>
          {config.show_signature && (
            <div className="text-end" style={{ minWidth: 150 }}>
              <div style={{ fontSize: "0.85em", opacity: 0.8 }}>For {shop.name}</div>
              <div style={{ height: 26 }} />
              <div className="fw-semibold" style={{ borderTop: "1px solid #94a3b8", paddingTop: 2 }}>
                Authorised Signatory
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function InvoiceEmailPreview({
  data,
  config,
}: {
  data: InvoiceData;
  config: InvoiceTemplateConfig;
}) {
  const { shop, sale, items } = data;
  const isDot = config.template_id.startsWith("dot-matrix");
  const isThermal = config.template_id.startsWith("thermal");
  const primary = isDot || isThermal || config.template_id === "minimal-clean" ? "#111827" : config.primary_color;
  const subj = (config.email_subject_tpl || "Invoice {invoice_no} from {store_name}")
    .replace("{invoice_no}", sale.invoice_no)
    .replace("{store_name}", shop.name);
  const regBits = [
    config.gstin ? `GSTIN: ${config.gstin}` : "",
    config.dl_no ? `D.L. No: ${config.dl_no}` : "",
  ].filter(Boolean);

  return (
    <div style={{ background: "#f3f5f8", padding: 14, borderRadius: 8 }}>
      <div className="bg-white border rounded p-2 mb-2 small">
        <strong>Subject:</strong> {subj}
        <span className="badge text-bg-light border ms-2">Attachment: {sale.invoice_no}.pdf</span>
      </div>
      <div
        style={{
          maxWidth: isThermal ? 380 : 600,
          margin: "0 auto",
          background: "#fff",
          borderRadius: 8,
          overflow: "hidden",
          border: "1px solid #e5e7eb",
          fontFamily: isDot ? "'Courier New', Courier, monospace" : "Arial, sans-serif",
        }}
      >
        <div
          style={{
            background: isDot || config.template_id === "minimal-clean" ? "#fff" : primary,
            color: isDot || config.template_id === "minimal-clean" ? "#111" : "#fff",
            padding: "16px 18px",
            textAlign: "center",
            borderBottom: isDot
              ? "2px dashed #111"
              : config.template_id === "minimal-clean"
                ? `2px solid ${primary}`
                : `4px solid ${config.accent_color}`,
          }}
        >
          {config.show_logo && config.logo_data_url && (
            <img src={config.logo_data_url} alt="" style={{ maxHeight: 44, marginBottom: 6, borderRadius: 4 }} />
          )}
          <div style={{ fontSize: 18, fontWeight: 700 }}>{shop.name}</div>
          {config.tagline && <div style={{ fontSize: 12, opacity: 0.9 }}>{config.tagline}</div>}
          <div style={{ fontSize: 12, opacity: 0.88 }}>
            {shop.address} • {shop.phone}
          </div>
          {regBits.length > 0 && <div style={{ fontSize: 11, marginTop: 3 }}>{regBits.join(" | ")}</div>}
        </div>
        <div style={{ padding: 16, fontSize: 13 }}>
          {config.email_intro && <p className="text-muted mb-2">{config.email_intro}</p>}
          <div className="p-2 mb-2 rounded" style={{ background: "#f8fafc", border: "1px solid #e2e8f0" }}>
            <strong>Invoice:</strong> {sale.invoice_no} &nbsp;|&nbsp; <strong>Date:</strong> {fmtDT(sale.sale_date)}
            <br />
            <strong>Customer:</strong> {sale.customer_name || "Walk-in"}
          </div>
          <table className="table table-sm mb-2">
            <thead>
              <tr>
                <th>Item</th>
                <th className="text-end">Qty</th>
                <th className="text-end">Amount</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.id}>
                  <td>{it.product_name}</td>
                  <td className="text-end">{formatMedicineQuantity(it.quantity, it.tablets_per_strip)}</td>
                  <td className="text-end">{fc(it.total_price)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="d-flex justify-content-between fw-bold pt-2 border-top" style={{ color: primary }}>
            <span>Grand Total</span>
            <span>{fc(sale.grand_total)}</span>
          </div>
          {config.upi_id && <div className="small mt-2"><strong>UPI:</strong> {config.upi_id}</div>}
          <div className="mt-2 fw-semibold" style={{ color: primary }}>
            {config.footer_note} <span className="fw-normal text-muted">Your invoice PDF is attached.</span>
          </div>
        </div>
      </div>
    </div>
  );
}
