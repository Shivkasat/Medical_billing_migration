"""
Rich template-aware Invoice Email HTML & ReportLab PDF builder.
Supports 10 templates (A4/Laser, GST Tax Pro, Dot-Matrix 80-Col & Pre-Printed, Thermal 80mm & 58mm),
embedded shop logo / shop photo (base64 data URLs), GSTIN, Drug License No, Batch/Expiry, Doctor info,
Indian Amount in Words, UPI ID, and Terms.
"""
from __future__ import annotations

import base64
import io
import re
from datetime import date, datetime
from html import escape
from typing import Any

from app.core.billing import display_quantity
from app.core.invoice_templates import DEFAULT_INVOICE_CONFIG, amount_in_words
from app.core.sale_tax import invoice_tax_rows
from app.core.return_settlement import credit_total, refund_breakdown


def _paid_label(sale):
    return "Paid / adjusted" if credit_total(getattr(sale, "payments", []) or []) > 0 else "Paid"


def _settlement_summary(sale, paid_total):
    return refund_breakdown(sale) or [(_paid_label(sale), paid_total)]

_DATA_URL_BODY = re.compile(r"^data:image/(?:png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=]+)$")


def _latin(s: Any) -> str:
    return str(s if s is not None else "").encode("latin-1", "replace").decode("latin-1")


def _money(v: Any) -> str:
    return f"{float(v or 0):,.2f}"


def _fmt_date(d: Any) -> str:
    if isinstance(d, datetime):
        d = d.date()
    return d.strftime("%d %b %Y") if isinstance(d, date) else ""


def _fmt_expiry(d: Any) -> str:
    if isinstance(d, datetime):
        d = d.date()
    if isinstance(d, date):
        return d.strftime("%m/%y")
    s = str(d or "").strip()
    return s[:7] if s else ""


def _contact_line(shop: dict) -> str:
    parts = [str(shop.get("address") or "").strip(), str(shop.get("phone") or "").strip()]
    return ", ".join(p for p in parts if p)


def _cfg(shop: dict) -> dict[str, Any]:
    out = dict(DEFAULT_INVOICE_CONFIG)
    raw = shop.get("invoice_config")
    if isinstance(raw, dict):
        out.update({k: v for k, v in raw.items() if v is not None})
    return out


def _invoice_no(sale: Any) -> str:
    return str(getattr(sale, "invoice_no", None) or f"INV-{getattr(sale, 'id', '')}")


def _decode_image(data_url: str):
    """Decode a base64 data URL into a ReportLab-ready BytesIO PNG/JPEG stream."""
    if not data_url:
        return None
    m = _DATA_URL_BODY.match(data_url.strip())
    if not m:
        return None
    try:
        from PIL import Image as PILImage

        raw = base64.b64decode(m.group(1), validate=True)
        im = PILImage.open(io.BytesIO(raw))
        if im.mode in ("RGBA", "P"):
            bg = PILImage.new("RGB", im.size, (255, 255, 255))
            if im.mode == "P":
                im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        buf.seek(0)
        return buf, im.size
    except Exception:
        return None


def render_invoice_email_rich(shop: dict, sale: Any, items: list[Any], paid_total: float, has_pdf: bool = True) -> tuple[str, str, str]:
    """Render template-aware invoice email (subject, html, text)."""
    cfg = _cfg(shop)
    tpl_id = cfg.get("template_id", "classic-medical")
    is_dot = tpl_id.startswith("dot-matrix")
    is_thermal = tpl_id.startswith("thermal")
    primary = "#111827" if (is_dot or is_thermal or tpl_id == "minimal-clean") else str(cfg.get("primary_color") or "#0f4c81")
    accent = "#4b5563" if (is_dot or is_thermal) else str(cfg.get("accent_color") or "#0ea5e9")

    inv_no = _invoice_no(sale)
    store_name = str(shop.get("name") or "")
    balance = round(float(sale.grand_total or 0) - float(paid_total or 0), 2)

    subj_tpl = str(cfg.get("email_subject_tpl") or "Invoice {invoice_no} from {store_name}")
    subject = re.sub(
        r"[\r\n]+",
        " ",
        subj_tpl.replace("{invoice_no}", inv_no).replace("{store_name}", store_name),
    ).strip()[:200] or f"Invoice {inv_no} from {store_name}"[:200]

    logo_url = str(shop.get("logo_url") or "")
    logo_html = (
        f'<img src="{escape(logo_url, quote=True)}" alt="" height="48" '
        f'style="display:block;margin:0 auto 8px;max-height:48px;border:0">'
        if logo_url.startswith("https://")
        else ""
    )

    tagline = str(cfg.get("tagline") or "").strip()
    gstin = str(cfg.get("gstin") or "").strip()
    dl_no = str(cfg.get("dl_no") or "").strip()
    fssai = str(cfg.get("fssai_no") or "").strip()
    reg_bits = [x for x in (f"GSTIN: {gstin}" if gstin else "", f"D.L. No: {dl_no}" if dl_no else "", f"FSSAI: {fssai}" if fssai else "") if x]
    reg_line = " &nbsp;|&nbsp; ".join(escape(b) for b in reg_bits)

    show_batch = bool(cfg.get("show_batch_expiry", True))
    show_gst = bool(cfg.get("show_gst_col", True))
    show_doc = bool(cfg.get("show_doctor", True))

    font_family = "'Courier New',Courier,monospace" if is_dot else "Arial,Helvetica,sans-serif"
    max_w = "420px" if is_thermal else "640px"

    # Header block
    if is_dot:
        header_html = (
            f'<tr><td style="padding:16px 18px;border-bottom:2px dashed #111;text-align:center">'
            f'<div style="font-size:19px;font-weight:bold;letter-spacing:0.5px">{escape(store_name)}</div>'
            f'{f"<div style=font-size:12px;margin-top:2px>{escape(tagline)}</div>" if tagline else ""}'
            f'<div style="font-size:12px;margin-top:4px">{escape(_contact_line(shop))}</div>'
            f'{f"<div style=font-size:11px;margin-top:4px>{reg_line}</div>" if reg_line else ""}'
            f'</td></tr>'
        )
    elif tpl_id == "minimal-clean":
        header_html = (
            f'<tr><td style="padding:18px 20px;border-bottom:2px solid {escape(primary)};background:#ffffff;color:#111827">'
            f'{logo_html}'
            f'<div style="font-size:20px;font-weight:bold">{escape(store_name)}</div>'
            f'{f"<div style=font-size:12px;color:#4b5563>{escape(tagline)}</div>" if tagline else ""}'
            f'<div style="font-size:12px;color:#4b5563;margin-top:4px">{escape(_contact_line(shop))}</div>'
            f'{f"<div style=font-size:11px;color:#6b7280;margin-top:4px>{reg_line}</div>" if reg_line else ""}'
            f'</td></tr>'
        )
    else:
        header_html = (
            f'<tr><td align="center" style="background:{escape(primary)};color:#ffffff;padding:18px 16px;'
            f'border-bottom:4px solid {escape(accent)}">'
            f'{logo_html}'
            f'<div style="font-size:21px;font-weight:bold">{escape(store_name)}</div>'
            f'{f"<div style=font-size:12px;opacity:.92;margin-top:2px>{escape(tagline)}</div>" if tagline else ""}'
            f'<div style="font-size:12px;opacity:.9;margin-top:4px">{escape(_contact_line(shop))}</div>'
            f'{f"<div style=font-size:11px;opacity:.88;margin-top:4px>{reg_line}</div>" if reg_line else ""}'
            f'</td></tr>'
        )

    intro = str(cfg.get("email_intro") or "").strip()
    intro_html = f'<p style="margin:0 0 12px;color:#374151;font-size:13px">{escape(intro)}</p>' if intro else ""

    doc_name = str(getattr(sale, "doctor_name", None) or "").strip()
    doc_reg = str(getattr(sale, "doctor_reg_no", None) or "").strip()
    doc_html = (
        f'<br><b>Doctor:</b> {escape(doc_name)}{f" (Reg. {escape(doc_reg)})" if doc_reg else ""}'
        if (show_doc and doc_name)
        else ""
    )

    meta_html = (
        f'<table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:12px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px">'
        f'<tr><td style="padding:10px 12px;font-size:13px;line-height:1.5">'
        f'<b>Invoice:</b> {escape(inv_no)} &nbsp;|&nbsp; <b>Date:</b> {escape(_fmt_date(sale.sale_date))}<br>'
        f'<b>Customer:</b> {escape(str(sale.customer_name or "Walk-in"))}'
        f'{f" ({escape(str(sale.customer_phone))})" if getattr(sale, "customer_phone", None) else ""}'
        f'{doc_html}</td></tr></table>'
    )

    # Items table
    th_bg = "#ffffff" if is_dot else "#f1f5f9"
    border_css = "1px dashed #666" if is_dot else "1px solid #e2e8f0"
    headers = ["Item"]
    if show_batch and not is_thermal:
        headers.append("Batch/Exp")
    if show_gst and not is_thermal:
        headers.append("GST%")
    headers += ["Qty", "Rate", "Amount"]

    th_cells = []
    for idx, h in enumerate(headers):
        align = "right" if idx >= (len(headers) - 3) else "left"
        th_cells.append(f'<th style="padding:7px 8px;border-bottom:{border_css};background:{th_bg};font-size:12px;text-align:{align}">{escape(h)}</th>')
    rows_html = ["<tr>" + "".join(th_cells) + "</tr>"]

    for it in items:
        cells = [f'<td style="padding:6px 8px;border-bottom:{border_css};font-size:13px">{escape(str(it.product_name))}</td>']
        if show_batch and not is_thermal:
            b = str(getattr(it, "batch_no", None) or "")
            ex = _fmt_expiry(getattr(it, "expiry_date", None))
            be = " / ".join(x for x in (b, ex) if x) or "-"
            cells.append(f'<td style="padding:6px 8px;border-bottom:{border_css};font-size:11px;color:#475569">{escape(be)}</td>')
        if show_gst and not is_thermal:
            gst_p = float(getattr(it, "item_gst_percent", 0) or 0)
            cells.append(f'<td style="padding:6px 8px;border-bottom:{border_css};font-size:12px;text-align:right">{gst_p:g}%</td>')
        cells.append(f'<td style="padding:6px 8px;border-bottom:{border_css};font-size:13px;text-align:right">{escape(display_quantity(it))}</td>')
        cells.append(f'<td style="padding:6px 8px;border-bottom:{border_css};font-size:13px;text-align:right">{escape(_money(it.unit_price))}</td>')
        cells.append(f'<td style="padding:6px 8px;border-bottom:{border_css};font-size:13px;text-align:right;font-weight:bold">{escape(_money(it.total_price))}</td>')
        rows_html.append("<tr>" + "".join(cells) + "</tr>")

    def _tline(label: str, val: str, bold: bool = False, color: str = "") -> str:
        w = "font-weight:bold;font-size:14px;" if bold else "font-size:13px;"
        c = f"color:{color};" if color else ""
        return f'<tr><td style="padding:3px 8px;{w}{c}">{escape(label)}</td><td align="right" style="padding:3px 8px;{w}{c}">{escape(val)}</td></tr>'

    totals_html = (
        _tline("Subtotal", "₹" + _money(sale.subtotal))
        + _tline("Discount", "-₹" + _money(sale.discount))
        + "".join(_tline(f"GST ({rate:g}%)", "₹" + _money(amount)) for rate, amount in invoice_tax_rows(sale, items))
        + _tline("Grand Total", "₹" + _money(sale.grand_total), bold=True, color=primary)
        + "".join(_tline(label, "₹" + _money(amount)) for label, amount in _settlement_summary(sale, paid_total))
        + (_tline("Balance Due", "₹" + _money(balance), bold=True, color="#dc2626") if balance > 0.005 else "")
    )

    extra_notes = []
    if cfg.get("show_amount_words", True):
        extra_notes.append(f'<div style="font-size:11px;color:#475569;margin-top:8px"><b>Amount in words:</b> {escape(amount_in_words(float(sale.grand_total or 0)))}</div>')
    if cfg.get("upi_id"):
        extra_notes.append(f'<div style="font-size:12px;color:#0f172a;margin-top:6px"><b>UPI ID:</b> {escape(str(cfg["upi_id"]))}</div>')
    if cfg.get("terms_text"):
        extra_notes.append(f'<div style="font-size:11px;color:#64748b;margin-top:8px"><b>Terms:</b> {escape(str(cfg["terms_text"]))}</div>')

    footer_note = str(cfg.get("footer_note") or "Thank you for your purchase!").strip()
    attach_note = " Your invoice PDF is attached." if has_pdf else ""

    inner = (
        f'{intro_html}{meta_html}'
        f'<div style="overflow-x:auto"><table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">{"".join(rows_html)}</table></div>'
        f'<table width="100%" cellpadding="0" cellspacing="0" style="margin-top:10px;border-top:{border_css};padding-top:6px">{totals_html}</table>'
        f'{"".join(extra_notes)}'
        f'<p style="margin:14px 0 0;font-size:13px;font-weight:600;color:{escape(primary)}">{escape(footer_note)}'
        f'<span style="font-weight:normal;color:#475569">{escape(attach_note)}</span></p>'
    )

    html = (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        f'<body style="margin:0;padding:0;background:#f3f5f8;font-family:{font_family};color:#1f2933">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f5f8"><tr><td align="center" style="padding:16px 8px">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:{max_w};background:#ffffff;border-radius:8px;overflow:hidden;border:1px solid #e5e7eb">'
        f'{header_html}'
        f'<tr><td style="padding:18px 18px;font-size:14px;line-height:1.5">{inner}</td></tr>'
        f'<tr><td style="padding:10px 18px;background:#f8fafc;color:#6b7785;font-size:11px;text-align:center">{escape(store_name)}</td></tr>'
        '</table></td></tr></table></body></html>'
    )

    text_lines = [
        store_name,
        _contact_line(shop),
        *(reg_bits),
        "",
        f"Invoice: {inv_no}",
        f"Date: {_fmt_date(sale.sale_date)}",
        f"Customer: {sale.customer_name or 'Walk-in'}",
        "",
    ]
    text_lines += [f"{it.product_name} x{display_quantity(it)} = Rs.{_money(it.total_price)}" for it in items]
    text_lines += [f"GST ({rate:g}%): Rs.{_money(amount)}" for rate, amount in invoice_tax_rows(sale, items)]
    text_lines += ["", f"Grand Total: Rs.{_money(sale.grand_total)}"]
    text_lines += [f"{label}: Rs.{_money(amount)}" for label, amount in _settlement_summary(sale, paid_total)]
    if balance > 0.005:
        text_lines.append(f"Balance Due: Rs.{_money(balance)}")
    if cfg.get("upi_id"):
        text_lines.append(f"UPI: {cfg['upi_id']}")
    text_lines += ["", footer_note]
    return subject, html, "\n".join(text_lines)


def build_invoice_pdf_rich(shop: dict, sale: Any, items: list[Any], paid_total: float) -> bytes:
    """Build a ReportLab PDF matching the configured template, paper size, logo/photo, and medical/tax fields."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, A5
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    cfg = _cfg(shop)
    tpl_id = str(cfg.get("template_id") or "classic-medical")
    paper = str(cfg.get("paper_size") or "A4")
    is_dot = tpl_id.startswith("dot-matrix") or paper in ("dot-80", "dot-a5")
    is_thermal = tpl_id.startswith("thermal") or paper in ("thermal-80", "thermal-58")
    is_58 = tpl_id == "thermal-58mm" or paper == "thermal-58"

    if is_thermal:
        w_mm = 58 if is_58 else 80
        est_h = max(140, 95 + len(items) * 11)
        pagesize = (w_mm * mm, est_h * mm)
        margin = 3 * mm if is_58 else 4 * mm
    elif paper in ("A5", "dot-a5"):
        pagesize = A5
        margin = 10 * mm
    else:
        pagesize = A4
        margin = 14 * mm

    usable_w = pagesize[0] - 2 * margin
    primary_hex = "#000000" if (is_dot or is_thermal or tpl_id == "minimal-clean") else str(cfg.get("primary_color") or "#0f4c81")
    accent_hex = "#333333" if (is_dot or is_thermal) else str(cfg.get("accent_color") or "#0ea5e9")
    primary_col = colors.HexColor(primary_hex)
    accent_col = colors.HexColor(accent_hex)

    font_reg = "Courier" if is_dot else "Helvetica"
    font_bold = "Courier-Bold" if is_dot else "Helvetica-Bold"
    scale_delta = -1 if cfg.get("font_scale") == "compact" else (1 if cfg.get("font_scale") == "large" else 0)
    base_fs = (7.5 if is_58 else (8.5 if is_thermal else 9.0)) + scale_delta

    ss = getSampleStyleSheet()
    st_normal = ParagraphStyle("InvNormal", parent=ss["Normal"], fontName=font_reg, fontSize=base_fs, leading=base_fs + 3)
    st_small = ParagraphStyle("InvSmall", parent=st_normal, fontSize=max(6.5, base_fs - 1.5), leading=max(8.5, base_fs + 1), textColor=colors.HexColor("#334155") if not is_dot else colors.black)
    st_bold = ParagraphStyle("InvBold", parent=st_normal, fontName=font_bold)
    st_right = ParagraphStyle("InvRight", parent=st_normal, alignment=TA_RIGHT)
    st_center = ParagraphStyle("InvCenter", parent=st_normal, alignment=TA_CENTER)
    st_title = ParagraphStyle(
        "InvTitle",
        parent=st_normal,
        fontName=font_bold,
        fontSize=base_fs + (3 if is_thermal else 6),
        leading=base_fs + (6 if is_thermal else 9),
        textColor=colors.white if (not is_dot and not is_thermal and tpl_id not in ("minimal-clean", "gst-tax-pro")) else primary_col,
        alignment=TA_CENTER if is_thermal else TA_LEFT,
    )

    inv_no = _invoice_no(sale)
    buf = io.BytesIO()
    top_margin = (int(cfg.get("preprinted_top_mm") or 25) * mm) if cfg.get("preprinted_mode") else margin
    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=top_margin,
        bottomMargin=margin,
        title=_latin(f"Invoice {inv_no}"),
    )

    story: list[Any] = []
    preprinted = bool(cfg.get("preprinted_mode"))

    # Logo / Shop Photo decoding
    logo_rl = None
    if not preprinted and cfg.get("show_logo", True) and cfg.get("logo_data_url"):
        dec = _decode_image(str(cfg["logo_data_url"]))
        if dec:
            img_buf, (iw, ih) = dec
            max_h = 12 * mm if is_thermal else 18 * mm
            max_w = 24 * mm if is_thermal else 32 * mm
            ratio = min(max_w / max(iw, 1), max_h / max(ih, 1))
            logo_rl = RLImage(img_buf, width=iw * ratio, height=ih * ratio)

    photo_rl = None
    if not preprinted and not is_thermal and cfg.get("show_shop_photo") and cfg.get("shop_photo_data_url"):
        dec = _decode_image(str(cfg["shop_photo_data_url"]))
        if dec:
            img_buf, (iw, ih) = dec
            ratio = min(26 * mm / max(iw, 1), 18 * mm / max(ih, 1))
            photo_rl = RLImage(img_buf, width=iw * ratio, height=ih * ratio)

    # Header section
    if not preprinted:
        store_name = _latin(shop.get("name") or "")
        tagline = _latin(cfg.get("tagline") or "")
        contact = _latin(_contact_line(shop))
        gstin = _latin(cfg.get("gstin") or "")
        dl_no = _latin(cfg.get("dl_no") or "")
        fssai = _latin(cfg.get("fssai_no") or "")
        reg_parts = [x for x in (f"GSTIN: {gstin}" if gstin else "", f"D.L. No: {dl_no}" if dl_no else "", f"FSSAI: {fssai}" if fssai else "") if x]
        reg_text = " | ".join(reg_parts)

        if is_thermal:
            if logo_rl:
                logo_rl.hAlign = "CENTER"
                story += [logo_rl, Spacer(1, 2 * mm)]
            story.append(Paragraph(f"<b>{escape(store_name)}</b>", st_title))
            if tagline:
                story.append(Paragraph(escape(tagline), st_center))
            if contact:
                story.append(Paragraph(escape(contact), ParagraphStyle("ThC", parent=st_small, alignment=TA_CENTER)))
            if reg_text:
                story.append(Paragraph(escape(reg_text), ParagraphStyle("ThR", parent=st_small, alignment=TA_CENTER)))
            story.append(Spacer(1, 2 * mm))
        elif is_dot or tpl_id in ("minimal-clean", "gst-tax-pro"):
            text_color = primary_col if not is_dot else colors.black
            hdr_p = [Paragraph(f"<b>{escape(store_name)}</b>", ParagraphStyle("HdrN", parent=st_title, textColor=text_color))]
            if tagline:
                hdr_p.append(Paragraph(escape(tagline), st_small))
            if contact:
                hdr_p.append(Paragraph(escape(contact), st_small))
            if reg_text:
                hdr_p.append(Paragraph(f"<b>{escape(reg_text)}</b>", st_small))

            if logo_rl or photo_rl:
                row = []
                widths = []
                if logo_rl:
                    row.append(logo_rl)
                    widths.append(34 * mm)
                row.append(hdr_p)
                widths.append(usable_w - (34 * mm if logo_rl else 0) - (28 * mm if photo_rl else 0))
                if photo_rl:
                    row.append(photo_rl)
                    widths.append(28 * mm)
                ht = Table([row], colWidths=widths)
                ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
                story.append(ht)
            else:
                story += hdr_p
            story.append(Spacer(1, 3 * mm))
        else:
            # Colored banner header (classic-medical, modern-emerald, royal-navy, warm-amber)
            st_sub_w = ParagraphStyle("SubW", parent=st_small, textColor=colors.HexColor("#f1f5f9"))
            hdr_p = [Paragraph(f"<b>{escape(store_name)}</b>", st_title)]
            if tagline:
                hdr_p.append(Paragraph(escape(tagline), st_sub_w))
            if contact:
                hdr_p.append(Paragraph(escape(contact), st_sub_w))
            if reg_text:
                hdr_p.append(Paragraph(f"<b>{escape(reg_text)}</b>", st_sub_w))

            row = []
            widths = []
            if logo_rl:
                row.append(logo_rl)
                widths.append(34 * mm)
            row.append(hdr_p)
            widths.append(usable_w - (34 * mm if logo_rl else 0) - (28 * mm if photo_rl else 0))
            if photo_rl:
                row.append(photo_rl)
                widths.append(28 * mm)
            ht = Table([row], colWidths=widths)
            ht.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), primary_col),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("LINEBELOW", (0, 0), (-1, -1), 2.5, accent_col),
            ]))
            story += [ht, Spacer(1, 4 * mm)]

    # Invoice & Customer Meta
    inv_label = "TAX INVOICE" if tpl_id == "gst-tax-pro" else "INVOICE"
    cust_name = _latin(getattr(sale, "customer_name", None) or "Walk-in")
    cust_phone = _latin(getattr(sale, "customer_phone", None) or "-")
    doc_name = _latin(getattr(sale, "doctor_name", None) or "")
    doc_reg = _latin(getattr(sale, "doctor_reg_no", None) or "")
    doc_line = f"<br/><b>Doctor:</b> {escape(doc_name)}{f' (Reg. {escape(doc_reg)})' if doc_reg else ''}" if (cfg.get("show_doctor", True) and doc_name) else ""

    if is_thermal:
        story.append(Paragraph(f"<b>{inv_label}:</b> {escape(_latin(inv_no))}", st_normal))
        story.append(Paragraph(f"<b>Date:</b> {escape(_fmt_date(sale.sale_date))}", st_small))
        story.append(Paragraph(f"<b>Cust:</b> {escape(cust_name)} ({escape(cust_phone)})", st_small))
        if doc_line:
            story.append(Paragraph(doc_line.replace("<br/>", ""), st_small))
        story.append(Spacer(1, 2 * mm))
    else:
        left_meta = Paragraph(
            f"<b>{inv_label}:</b> {escape(_latin(inv_no))}<br/>"
            f"<b>Date:</b> {escape(_fmt_date(sale.sale_date))}<br/>"
            f"<b>Payment:</b> {escape(_latin(getattr(sale, 'payment_mode', None) or '-'))}",
            st_normal,
        )
        right_meta = Paragraph(
            f"<b>Customer:</b> {escape(cust_name)}<br/>"
            f"<b>Phone:</b> {escape(cust_phone)}{doc_line}",
            ParagraphStyle("MetaR", parent=st_normal, alignment=TA_RIGHT),
        )
        mt = Table([[left_meta, right_meta]], colWidths=[usable_w * 0.5, usable_w * 0.5])
        mt.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.black if is_dot else colors.HexColor("#cbd5e1")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story += [mt, Spacer(1, 3 * mm)]

    # Items Table
    show_batch = bool(cfg.get("show_batch_expiry", True)) and not is_thermal
    show_gst = bool(cfg.get("show_gst_col", True)) and not is_thermal

    if is_thermal:
        cols = [usable_w * 0.46, usable_w * 0.14, usable_w * 0.18, usable_w * 0.22]
        data = [["Item", "Qty", "Rate", "Amt"]]
        for it in items:
            data.append([
                Paragraph(escape(_latin(it.product_name)), st_small),
                display_quantity(it),
                _money(it.unit_price),
                _money(it.total_price),
            ])
        it_tbl = Table(data, colWidths=cols, repeatRows=1)
        it_tbl.setStyle(TableStyle([
            ("FONTNAME", (0, 0), (-1, 0), font_bold),
            ("FONTNAME", (0, 1), (-1, -1), font_reg),
            ("FONTSIZE", (0, 0), (-1, -1), max(6.5, base_fs - 1)),
            ("LINEABOVE", (0, 0), (-1, 0), 0.75, colors.black),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, colors.black),
            ("LINEBELOW", (0, -1), (-1, -1), 0.75, colors.black),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 1),
            ("RIGHTPADDING", (0, 0), (-1, -1), 1),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
    else:
        hdr = ["#", "Item"]
        ratios = [0.06, 0.42]
        if show_batch:
            hdr.append("Batch/Exp")
            ratios.append(0.16)
        if show_gst:
            hdr.append("GST%")
            ratios.append(0.08)
        hdr += ["Qty", "Rate", "Amount"]
        ratios += [0.08, 0.10, 0.10]
        total_r = sum(ratios)
        cols = [usable_w * (r / total_r) for r in ratios]

        data = [hdr]
        for idx, it in enumerate(items, 1):
            row: list[Any] = [str(idx), Paragraph(escape(_latin(it.product_name)), st_normal)]
            if show_batch:
                b = _latin(getattr(it, "batch_no", None) or "")
                ex = _fmt_expiry(getattr(it, "expiry_date", None))
                row.append(" / ".join(x for x in (b, ex) if x) or "-")
            if show_gst:
                row.append(f"{float(getattr(it, 'item_gst_percent', 0) or 0):g}%")
            row += [display_quantity(it), _money(it.unit_price), _money(it.total_price)]
            data.append(row)

        it_tbl = Table(data, colWidths=cols, repeatRows=1)
        tbl_styles = [
            ("FONTNAME", (0, 0), (-1, 0), font_bold),
            ("FONTNAME", (0, 1), (-1, -1), font_reg),
            ("FONTSIZE", (0, 0), (-1, -1), max(7.5, base_fs - 0.5)),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("ALIGN", (0, 0), (0, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if is_dot:
            tbl_styles += [
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.black),
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black),
                ("LINEBELOW", (0, -1), (-1, -1), 0.8, colors.black),
            ]
        else:
            hdr_bg = colors.HexColor("#f1f5f9") if tpl_id in ("minimal-clean", "gst-tax-pro") else primary_col
            hdr_fg = colors.black if tpl_id in ("minimal-clean", "gst-tax-pro") else colors.white
            tbl_styles += [
                ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
                ("TEXTCOLOR", (0, 0), (-1, 0), hdr_fg),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
            ]
        it_tbl.setStyle(TableStyle(tbl_styles))

    story += [it_tbl, Spacer(1, 3 * mm)]

    # Totals
    balance = round(float(sale.grand_total or 0) - float(paid_total or 0), 2)
    t_rows = [
        ["Subtotal", f"Rs.{_money(sale.subtotal)}"],
        ["Discount", f"-Rs.{_money(sale.discount)}"],
    ]
    for rate, tax in invoice_tax_rows(sale, items):
        if tpl_id == "gst-tax-pro" and tax:
            half_g = round(tax / 2, 2)
            t_rows.append([f"CGST ({rate / 2:g}%)", f"Rs.{_money(half_g)}"])
            t_rows.append([f"SGST ({rate / 2:g}%)", f"Rs.{_money(tax - half_g)}"])
        else:
            t_rows.append([f"GST ({rate:g}%)", f"Rs.{_money(tax)}"])

    grand_idx = len(t_rows)
    t_rows.append(["Grand Total", f"Rs.{_money(sale.grand_total)}"])
    t_rows.extend([[label, f"Rs.{_money(amount)}"] for label, amount in _settlement_summary(sale, paid_total)])
    if balance > 0.005:
        t_rows.append(["Balance Due", f"Rs.{_money(balance)}"])

    tot_w = [usable_w * 0.55, usable_w * 0.45] if is_thermal else [42 * mm, 36 * mm]
    tt = Table(t_rows, colWidths=tot_w, hAlign="RIGHT")
    tt.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font_reg),
        ("FONTSIZE", (0, 0), (-1, -1), max(7.0, base_fs - 0.5)),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, grand_idx), (-1, grand_idx), font_bold),
        ("FONTSIZE", (0, grand_idx), (-1, grand_idx), base_fs + 1),
        ("LINEABOVE", (0, grand_idx), (-1, grand_idx), 0.75, colors.black),
        ("LINEBELOW", (0, grand_idx), (-1, grand_idx), 0.75, colors.black),
    ]))
    story += [tt, Spacer(1, 3 * mm)]

    if cfg.get("show_amount_words", True) and not is_thermal:
        story.append(Paragraph(f"<b>Amount in words:</b> {escape(_latin(amount_in_words(float(sale.grand_total or 0))))}", st_small))
    if cfg.get("upi_id"):
        story.append(Paragraph(f"<b>UPI ID:</b> {escape(_latin(cfg['upi_id']))}", st_small))
    if cfg.get("bank_details") and not is_thermal:
        story.append(Paragraph(f"<b>Bank:</b> {escape(_latin(cfg['bank_details']))}", st_small))
    if cfg.get("terms_text") and not is_thermal:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(f"<b>Terms:</b> {escape(_latin(cfg['terms_text']))}", st_small))

    footer_note = _latin(cfg.get("footer_note") or "Thank you for your purchase!")
    story.append(Spacer(1, 3 * mm))
    if cfg.get("show_signature", True) and not is_thermal:
        sig_tbl = Table(
            [[Paragraph(escape(footer_note), st_normal), Paragraph(f"For {escape(_latin(shop.get('name') or ''))}<br/><br/><b>Authorised Signatory</b>", st_right)]],
            colWidths=[usable_w * 0.6, usable_w * 0.4],
        )
        sig_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(sig_tbl)
    else:
        story.append(Paragraph(escape(footer_note), st_center if is_thermal else st_normal))

    doc.build(story)
    return buf.getvalue()
