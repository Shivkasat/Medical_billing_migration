"""
Send a bill (invoice) to the customer on WhatsApp through the shop's own connected number.

WHAT META ALLOWS (the reason this module checks before it sends):
  * A free-form text may only be sent inside the 24 h customer-service window that the CUSTOMER opens by messaging the
    shop's number. A walk-in customer who never messaged cannot be reached with free-form text; that needs an approved
    message template (created / approved inside Meta Business Manager, not by this code).
  * So: customer messaged in the last 24 h -> send here. Otherwise -> report "window_closed" and the screen keeps
    working through the manual "WhatsApp" button (wa.me link, staff presses Send in their own WhatsApp).
  * Every message sent here is a billed message (utility rate since 2026-10-01; 1,000 per number per month are free).
    It counts against the same `daily_reply_limit` as the enquiry bot.

Nothing here touches stock or money; it only reads the sale.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core import whatsapp as wa
from app.core.billing import display_quantity
from app.core.sale_tax import invoice_tax_rows
from app.core.shop import get_shop_info
from app.core.tenancy import TenantScope
from app.models.business import Sale, SalePayment
from app.models.platform import Client
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage

logger = logging.getLogger("billing.whatsapp")

WINDOW_HOURS = 24
DUPLICATE_GUARD_SECONDS = 120   # a double click must not send (and pay for) the bill twice
MAX_TEXT_CHARS = 3500


def normalize_phone(raw: str | None) -> str | None:
    """'98765 43210' -> '919876543210'. None when it cannot be a WhatsApp number (E.164 is at most 15 digits)."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    cc = wa.settings.whatsapp_default_country_code
    if len(digits) == 11 and digits.startswith("0"):   # 098765 43210 (domestic trunk zero)
        digits = digits[1:]
    if len(digits) == 10:
        digits = cc + digits
    if not 8 <= len(digits) <= 15:
        return None
    return digits


def _money(v) -> str:
    return "₹" + f"{float(v or 0):,.2f}"


def build_invoice_text(t: TenantScope, sale: Sale, paid_total: float) -> str:
    shop = get_shop_info(t)
    when = sale.sale_date.astimezone().strftime("%d %b %Y, %I:%M %p") if sale.sale_date else ""
    disc_label = f"Discount({float(sale.discount_value or 0):g}%)" if sale.discount_type == "percent" else "Discount"
    lines = [f"*{shop['name']}*", str(shop["address"] or ""), "",
             f"Invoice: {sale.invoice_no}", f"Date: {when}", f"Customer: {sale.customer_name or 'Walk-in'}", ""]
    for it in sale.items:
        lines.append(f"{it.product_name} x{display_quantity(it)} = {_money(it.total_price)}")
    lines += ["", f"Subtotal: {_money(sale.subtotal)}", f"{disc_label}: -{_money(sale.discount)}"]
    lines += [f"GST({rate:g}%): +{_money(tax)}" for rate, tax in invoice_tax_rows(sale, sale.items)]
    lines += [f"*Grand Total: {_money(sale.grand_total)}*", f"Payment: {sale.payment_mode}"]
    balance = round(float(sale.grand_total or 0) - float(paid_total or 0), 2)
    if balance > 0:
        lines.append(f"*Balance due: {_money(balance)}*")
    lines += ["", "Thank you!"]
    return "\n".join(lines)[:MAX_TEXT_CHARS]


def _result(sent: bool, reason: str, message: str) -> dict:
    return {"success": True, "sent": sent, "reason": reason, "message": message}


def send_invoice(db: Session, t: TenantScope, sale: Sale) -> dict:
    """Never raises for 'normal' refusals; returns {success, sent, reason, message}. The caller commits."""
    if wa.settings.is_desktop:
        return _send_invoice_desktop(db, t, sale)
    conn = t.query(WhatsAppConnection).first()
    token = wa.decrypt_token(conn.access_token_enc) if conn else None
    if conn is None or (not token and not wa.settings.whatsapp_dry_run):
        return _result(False, "not_connected", "WhatsApp is not connected for this shop. Connect it in Config > WhatsApp first.")

    client = db.get(Client, t.client_id)
    if client is None or client.status == "suspended" or client.is_expired:
        return _result(False, "inactive", "This shop's subscription is not active, so messages cannot be sent.")

    phone = normalize_phone(sale.customer_phone)
    if not phone:
        return _result(False, "no_phone", "This bill has no valid customer phone number.")

    now = datetime.now(timezone.utc)
    window_open = (
        t.query(WhatsAppMessage)
        .filter(WhatsAppMessage.direction == "in", WhatsAppMessage.customer_wa_id == phone,
                WhatsAppMessage.created_at >= now - timedelta(hours=WINDOW_HOURS))
        .first()
    ) is not None
    if not window_open:
        return _result(False, "window_closed",
                       "This customer has not messaged the shop's WhatsApp number in the last 24 hours, so WhatsApp "
                       "does not allow an automatic message. Use the WhatsApp button to send it from your own chat.")

    marker = f"[Invoice {sale.invoice_no}]"
    recent = (
        t.query(WhatsAppMessage)
        .filter(WhatsAppMessage.direction == "out", WhatsAppMessage.customer_wa_id == phone,
                WhatsAppMessage.outcome == "invoice", WhatsAppMessage.body.like(marker + "%"),
                WhatsAppMessage.created_at >= now - timedelta(seconds=DUPLICATE_GUARD_SECONDS))
        .first()
    )
    if recent is not None:
        return _result(False, "already_sent", "This bill was just sent to the customer.")

    sent_24h = (t.query(WhatsAppMessage)
                .filter(WhatsAppMessage.direction == "out", WhatsAppMessage.created_at >= now - timedelta(hours=24)).count())
    if sent_24h >= (conn.daily_reply_limit or 0):
        return _result(False, "rate_limited", f"Daily WhatsApp message limit ({conn.daily_reply_limit}) reached. Raise it in Config > WhatsApp or send manually.")

    paid_total = sum(float(p.amount or 0) for p in t.query(SalePayment).filter_by(sale_id=sale.id).all())
    text = build_invoice_text(t, sale, paid_total)
    try:
        out_id = wa.send_text(token or "", conn.phone_number_id, phone, text)
    except wa.WhatsAppError as e:
        logger.warning("invoice send failed (client %s, %s): %s", t.client_id, sale.invoice_no, e)
        return _result(False, "send_failed", str(e))
    t.create(WhatsAppMessage, wa_message_id=f"out:{out_id}", direction="out", customer_wa_id=phone,
             body=f"{marker} {_money(sale.grand_total)}", outcome="invoice")
    logger.info("shop %s | invoice %s sent to %s", t.client_id, sale.invoice_no, phone)
    return _result(True, "sent", "Bill sent on WhatsApp.")


def _send_invoice_desktop(db: Session, t: TenantScope, sale: Sale) -> dict:
    """Desktop: a template message through the Medverse cloud (no token, no 24 h window, no inbound webhook needed). Same result shape."""
    client = db.get(Client, t.client_id)
    if client is None or client.status == "suspended" or client.is_expired:
        return _result(False, "inactive", "This shop's licence is not active, so messages cannot be sent.")
    phone = normalize_phone(sale.customer_phone)
    if not phone:
        return _result(False, "no_phone", "This bill has no valid customer phone number.")
    now = datetime.now(timezone.utc)
    marker = f"[Invoice {sale.invoice_no}]"
    if (t.query(WhatsAppMessage).filter(WhatsAppMessage.direction == "out", WhatsAppMessage.customer_wa_id == phone,
                                        WhatsAppMessage.outcome == "invoice", WhatsAppMessage.body.like(marker + "%"),
                                        WhatsAppMessage.created_at >= now - timedelta(seconds=DUPLICATE_GUARD_SECONDS)).first()) is not None:
        return _result(False, "already_sent", "This bill was just sent to the customer.")
    shop = client.shop_name or ""
    try:
        out_id = wa.send_via_gateway(phone, template="invoice", params=[shop or "Your pharmacy", sale.invoice_no, _money(sale.grand_total)])
    except wa.WhatsAppError as e:
        logger.warning("invoice send failed (client %s, %s)", t.client_id, sale.invoice_no)
        return _result(False, "send_failed", str(e))
    t.create(WhatsAppMessage, wa_message_id=f"out:{out_id}", direction="out", customer_wa_id=phone, body=f"{marker} {_money(sale.grand_total)}", outcome="invoice")
    return _result(True, "sent", "Bill sent on WhatsApp.")
