"""
Everything that turns data into an e-mail: invoice mail, payment-reminder mail (English / Hindi, owner-editable), the invoice PDF
and the signed unsubscribe token. Pure functions - no database, no network (the callers pass plain values).

Safety: owner-editable templates are TEXT. They are HTML-escaped first and only then {placeholders} are filled with
HTML-escaped values and newlines become <br>, so a template or a customer name can never inject markup / script.
Subjects are stripped of CR/LF (header injection). No medical information (items, doctor) is ever put in a reminder.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from html import escape

from itsdangerous import BadSignature, URLSafeSerializer

from app.config import settings

PLACEHOLDERS = ("customer_name", "store_name", "store_contact_details", "outstanding_amount",
                "pending_invoice_count", "oldest_invoice_date", "days_overdue")
LIMITS = {"subject": 200, "greeting": 200, "body": 3000, "signature": 500}

DEFAULTS = {
    "en": {
        "subject": "Payment Reminder – Outstanding Balance of ₹{outstanding_amount}",
        "greeting": "Hello {customer_name},",
        "body": ("We hope you are doing well!\n\n"
                 "This is a friendly reminder that your account with {store_name} currently has an outstanding balance of ₹{outstanding_amount}.\n\n"
                 "Please review your pending payments and contact us if you have already completed the payment or have any questions.\n\n"
                 "Thank you for choosing {store_name}."),
        "signature": "Regards,\n{store_name}\n{store_contact_details}",
    },
    "hi": {
        "subject": "भुगतान अनुस्मारक – ₹{outstanding_amount} बकाया",
        "greeting": "नमस्ते {customer_name},",
        "body": ("आशा है आप स्वस्थ होंगे!\n\n"
                 "यह एक विनम्र अनुस्मारक है कि {store_name} में आपके खाते पर ₹{outstanding_amount} की राशि बकाया है।\n\n"
                 "कृपया अपने लंबित भुगतान देख लें। यदि आप भुगतान कर चुके हैं या कोई प्रश्न है, तो कृपया हमसे संपर्क करें।\n\n"
                 "{store_name} को चुनने के लिए धन्यवाद।"),
        "signature": "सादर,\n{store_name}\n{store_contact_details}",
    },
}
LABELS = {
    "en": {"summary": "Payment summary", "amount": "Outstanding amount", "count": "Pending invoices", "oldest": "Oldest pending invoice",
           "inv": "Invoice", "date": "Date", "total": "Total", "paid": "Paid", "due": "Balance", "unsub": "Do not want these reminders? Unsubscribe",
           "invoice": "Invoice", "customer": "Customer", "item": "Item", "qty": "Qty", "amt": "Amount", "subtotal": "Subtotal",
           "discount": "Discount", "gst": "GST", "grand": "Grand total", "balance_due": "Balance due", "thanks": "Thank you for your purchase!",
           "attached": "Your invoice PDF is attached."},
    "hi": {"summary": "भुगतान सारांश", "amount": "बकाया राशि", "count": "लंबित बिल", "oldest": "सबसे पुराना लंबित बिल",
           "inv": "बिल", "date": "तारीख", "total": "कुल", "paid": "चुकाया", "due": "बाकी", "unsub": "ये अनुस्मारक नहीं चाहिए? सदस्यता रद्द करें",
           "invoice": "Invoice", "customer": "Customer", "item": "Item", "qty": "Qty", "amt": "Amount", "subtotal": "Subtotal",
           "discount": "Discount", "gst": "GST", "grand": "Grand total", "balance_due": "Balance due", "thanks": "Thank you for your purchase!",
           "attached": "Your invoice PDF is attached."},
}


def money(v) -> str:
    return f"{float(v or 0):,.2f}"


def fmt_date(d) -> str:
    if isinstance(d, datetime):
        d = d.date()
    return d.strftime("%d %b %Y") if isinstance(d, date) else ""


def contact_line(shop: dict) -> str:
    parts = [str(shop.get("address") or "").strip(), str(shop.get("phone") or "").strip()]
    return ", ".join(p for p in parts if p)


def clean_template_field(key: str, value) -> str:
    """Validate an owner-edited template field. Returns the trimmed text ('' = use the default). Raises ValueError."""
    v = ("" if value is None else str(value)).replace("\r\n", "\n").strip()
    if key in ("subject", "greeting") and "\n" in v:
        raise ValueError(f"{key.title()} must be a single line.")
    if len(v) > LIMITS[key]:
        raise ValueError(f"{key.title()} is too long (max {LIMITS[key]} characters).")
    return v


def effective_templates(lang: str, saved: dict | None = None, overrides: dict | None = None) -> dict:
    lang = lang if lang in DEFAULTS else "en"
    out = dict(DEFAULTS[lang])
    for src in (saved or {}, overrides or {}):
        for k in out:
            if src.get(k):
                out[k] = src[k]
    return out


_PH = re.compile(r"\{(\w+)\}")


def fill(template: str, values: dict, html: bool) -> str:
    """Escape the template, then fill KNOWN placeholders with escaped values. Unknown {words} stay as typed (escaped)."""
    text = template if not html else escape(template, quote=True)
    def sub(m):
        k = m.group(1)
        if k not in values:
            return m.group(0)
        return escape(str(values[k]), quote=True) if html else str(values[k])
    text = _PH.sub(sub, text)
    return text.replace("\n", "<br>") if html else text


def _oneline(s: str) -> str:
    return re.sub(r"[\r\n]+", " ", s).strip()


def reminder_values(shop: dict, name: str, total: float, count: int, oldest: date, max_overdue: int | None) -> dict:
    return {
        "customer_name": name, "store_name": shop.get("name") or "", "store_contact_details": contact_line(shop),
        "outstanding_amount": money(total), "pending_invoice_count": str(count), "oldest_invoice_date": fmt_date(oldest),
        "days_overdue": str(max(max_overdue or 0, 0)),
    }


def _shell(shop: dict, inner: str, footer_extra: str = "") -> str:
    logo = str(shop.get("logo_url") or "")
    logo_html = (f'<img src="{escape(logo, quote=True)}" alt="" height="48" style="display:block;margin:0 auto 8px;max-height:48px;border:0">'
                 if logo.startswith("https://") else "")
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        '<body style="margin:0;padding:0;background:#f3f5f8;font-family:Arial,Helvetica,sans-serif;color:#1f2933">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f5f8"><tr><td align="center" style="padding:16px 8px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:#ffffff;border-radius:8px;overflow:hidden">'
        f'<tr><td align="center" style="background:#0b5cab;color:#ffffff;padding:18px 16px">{logo_html}'
        f'<div style="font-size:20px;font-weight:bold">{escape(str(shop.get("name") or ""))}</div>'
        f'<div style="font-size:12px;opacity:.9;margin-top:4px">{escape(contact_line(shop))}</div></td></tr>'
        f'<tr><td style="padding:20px 18px;font-size:15px;line-height:1.55">{inner}</td></tr>'
        f'<tr><td style="padding:12px 18px;background:#f8fafc;color:#6b7785;font-size:11px;text-align:center">{footer_extra}'
        f'{escape(str(shop.get("name") or ""))}</td></tr></table></td></tr></table></body></html>'
    )


def _tr(cells, head=False, right_from=1) -> str:
    tag = "th" if head else "td"
    style = "padding:6px 8px;border-bottom:1px solid #e5e9ef;font-size:13px;" + ("background:#f1f4f8;text-align:left;" if head else "")
    out = []
    for i, c in enumerate(cells):
        extra = "text-align:right;" if i >= right_from else ""
        out.append(f'<{tag} style="{style}{extra}">{escape(str(c))}</{tag}>')
    return "<tr>" + "".join(out) + "</tr>"


def render_reminder(shop: dict, customer, tpl: dict, lang: str, unsubscribe_url: str | None = None) -> tuple[str, str, str]:
    """customer = core.outstanding.CustomerOutstanding. Returns (subject, html, text)."""
    L = LABELS.get(lang, LABELS["en"])
    vals = reminder_values(shop, customer.name, customer.total, len(customer.invoices), customer.oldest_date, customer.max_days_overdue)
    subject = _oneline(fill(tpl["subject"], vals, html=False))[:200]
    summary = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:14px 0;background:#f8fafc;border:1px solid #e5e9ef;border-radius:6px">'
        f'<tr><td colspan="2" style="padding:8px 10px;font-weight:bold">{escape(L["summary"])}</td></tr>'
        f'<tr><td style="padding:4px 10px">{escape(L["amount"])}</td><td align="right" style="padding:4px 10px;font-weight:bold">₹{escape(money(customer.total))}</td></tr>'
        f'<tr><td style="padding:4px 10px">{escape(L["count"])}</td><td align="right" style="padding:4px 10px">{len(customer.invoices)}</td></tr>'
        f'<tr><td style="padding:4px 10px">{escape(L["oldest"])}</td><td align="right" style="padding:4px 10px">{escape(fmt_date(customer.oldest_date))}</td></tr></table>')
    rows = [_tr([L["inv"], L["date"], L["total"], L["paid"], L["due"]], head=True, right_from=2)]
    for i in customer.invoices[:15]:
        rows.append(_tr([i.invoice_no, fmt_date(i.invoice_date), money(i.total), money(i.paid), money(i.balance)], right_from=2))
    more = f'<div style="font-size:12px;color:#6b7785">+ {len(customer.invoices) - 15} more</div>' if len(customer.invoices) > 15 else ""
    table = f'<div style="overflow-x:auto"><table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">{"".join(rows)}</table></div>{more}'
    inner = (f'<p style="margin:0 0 10px">{fill(tpl["greeting"], vals, True)}</p>'
             f'<p style="margin:0 0 10px">{fill(tpl["body"], vals, True)}</p>{summary}{table}'
             f'<p style="margin:16px 0 0">{fill(tpl["signature"], vals, True)}</p>')
    foot = f'<a href="{escape(unsubscribe_url, quote=True)}" style="color:#6b7785">{escape(L["unsub"])}</a><br>' if unsubscribe_url else ""
    html = _shell(shop, inner, foot)
    lines = [fill(tpl["greeting"], vals, False), "", fill(tpl["body"], vals, False), "", f'{L["summary"]}:',
             f'- {L["amount"]}: ₹{money(customer.total)}', f'- {L["count"]}: {len(customer.invoices)}', f'- {L["oldest"]}: {fmt_date(customer.oldest_date)}', ""]
    lines += [f"{i.invoice_no}  {fmt_date(i.invoice_date)}  ₹{money(i.balance)}" for i in customer.invoices[:15]]
    lines += ["", fill(tpl["signature"], vals, False)]
    if unsubscribe_url:
        lines += ["", f'{L["unsub"]}: {unsubscribe_url}']
    return subject, html, "\n".join(lines)


def render_invoice_email(shop: dict, sale, items, paid_total: float, has_pdf: bool = True) -> tuple[str, str, str]:
    """sale / items = ORM rows (read only). Returns (subject, html, text)."""
    L = LABELS["en"]
    balance = round(float(sale.grand_total or 0) - float(paid_total or 0), 2)
    subject = _oneline(f"Invoice {sale.invoice_no} from {shop.get('name') or ''}")[:200]
    rows = [_tr([L["item"], L["qty"], L["amt"]], head=True)]
    for it in items:
        rows.append(_tr([it.product_name, it.quantity, money(it.total_price)]))
    def line(label, val, bold=False):
        w = "font-weight:bold;" if bold else ""
        return f'<tr><td style="padding:3px 8px;{w}">{escape(label)}</td><td align="right" style="padding:3px 8px;{w}">{escape(val)}</td></tr>'
    totals = (line(L["subtotal"], "₹" + money(sale.subtotal)) + line(L["discount"], "-₹" + money(sale.discount)) +
              line(f'{L["gst"]} ({float(sale.gst_percent or 0):g}%)', "₹" + money(sale.gst_amount)) +
              line(L["grand"], "₹" + money(sale.grand_total), True) + line(L["paid"], "₹" + money(paid_total)) +
              (line(L["balance_due"], "₹" + money(balance), True) if balance > 0.005 else ""))
    meta = (f'<p style="margin:0 0 10px"><b>{escape(L["invoice"])}:</b> {escape(str(sale.invoice_no))}<br>'
            f'<b>{escape(L["date"])}:</b> {escape(fmt_date(sale.sale_date))}<br>'
            f'<b>{escape(L["customer"])}:</b> {escape(str(sale.customer_name or "Walk-in"))}</p>')
    inner = (meta + f'<div style="overflow-x:auto"><table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">{"".join(rows)}</table></div>'
             f'<table width="100%" cellpadding="0" cellspacing="0" style="margin-top:8px">{totals}</table>'
             f'<p style="margin:16px 0 0">{escape(L["thanks"])}{" " + escape(L["attached"]) if has_pdf else ""}</p>')
    html = _shell(shop, inner)
    text = [f'{shop.get("name") or ""}', contact_line(shop), "", f'{L["invoice"]}: {sale.invoice_no}', f'{L["date"]}: {fmt_date(sale.sale_date)}',
            f'{L["customer"]}: {sale.customer_name or "Walk-in"}', ""]
    text += [f"{it.product_name} x{it.quantity} = Rs.{money(it.total_price)}" for it in items]
    text += ["", f'{L["grand"]}: Rs.{money(sale.grand_total)}', f'{L["paid"]}: Rs.{money(paid_total)}']
    if balance > 0.005:
        text.append(f'{L["balance_due"]}: Rs.{money(balance)}')
    text += ["", L["thanks"]]
    return subject, html, "\n".join(text)


def _latin(s) -> str:
    return str(s if s is not None else "").encode("latin-1", "replace").decode("latin-1")   # built-in PDF fonts have no Devanagari / ₹


def build_invoice_pdf(shop: dict, sale, items, paid_total: float) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
                            title=_latin(f"Invoice {sale.invoice_no}"))
    story = [Paragraph(f"<b>{escape(_latin(shop.get('name')))}</b>", ss["Title"]),
             Paragraph(escape(_latin(contact_line(shop))), ss["Normal"]), Spacer(1, 8),
             Paragraph(f"<b>Invoice:</b> {escape(_latin(sale.invoice_no))} &nbsp;&nbsp; <b>Date:</b> {escape(fmt_date(sale.sale_date))}", ss["Normal"]),
             Paragraph(f"<b>Customer:</b> {escape(_latin(sale.customer_name or 'Walk-in'))}", ss["Normal"]), Spacer(1, 8)]
    data = [["Item", "Qty", "Rate", "Amount"]]
    for it in items:
        data.append([Paragraph(escape(_latin(it.product_name)), ss["Normal"]), str(it.quantity), money(it.unit_price), money(it.total_price)])
    t = Table(data, colWidths=[95 * mm, 20 * mm, 30 * mm, 35 * mm], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef6")), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                           ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [t, Spacer(1, 8)]
    balance = round(float(sale.grand_total or 0) - float(paid_total or 0), 2)
    rows = [["Subtotal", "Rs." + money(sale.subtotal)], ["Discount", "-Rs." + money(sale.discount)],
            [f"GST ({float(sale.gst_percent or 0):g}%)", "Rs." + money(sale.gst_amount)], ["Grand total", "Rs." + money(sale.grand_total)],
            ["Paid", "Rs." + money(paid_total)]]
    if balance > 0.005:
        rows.append(["Balance due", "Rs." + money(balance)])
    tt = Table(rows, colWidths=[40 * mm, 35 * mm], hAlign="RIGHT")
    tt.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold")]))
    story += [tt, Spacer(1, 12), Paragraph("Thank you for your purchase!", ss["Normal"])]
    doc.build(story)
    return buf.getvalue()


# ── unsubscribe token (signed, no DB row needed) ────────────────────────────────────────────────
def _ser() -> URLSafeSerializer:
    return URLSafeSerializer(settings.secret_key, salt="email-unsubscribe")


def make_unsub_token(client_id: int, phone: str) -> str:
    return _ser().dumps({"c": client_id, "p": phone})


def read_unsub_token(token: str) -> tuple[int, str] | None:
    try:
        d = _ser().loads(token)
        return int(d["c"]), str(d["p"])
    except (BadSignature, KeyError, TypeError, ValueError):
        return None
