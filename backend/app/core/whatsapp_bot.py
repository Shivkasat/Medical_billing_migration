"""
The enquiry bot: customer text -> this shop's stock -> reply text. No billing, no orders.

INVENTORY RULES (checked against this codebase, not assumed):
  * `products.stock_qty` is the number billing itself trusts (routers/sales.py rejects a sale above it), so it is the base.
  * Billing never looks at expiry, and `consume_batches_fefo` happily drains EXPIRED batches. The bot must not promise
    those units, so  sellable = max(0, stock_qty - sum(qty_remaining of this product's batches with expiry < today)).
    Products with no batch rows (made in Inventory / restored from backup) simply have nothing to subtract.
  * Price = `products.selling_price` - the unit price a bill would actually use. Batch MRP is only a reference.
  * Duplicate medicine names exist (no DB constraint; old rows stay) - they are merged: quantities add up.
  * EVERY query goes through TenantScope(db, client_id); the client_id comes from the connection row found by
    phone_number_id, never from the message text.
"""
from __future__ import annotations

import difflib
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import whatsapp as wa
from app.core.shop import DEFAULT_SHOP_PHONE, LOW_STOCK_THRESHOLD, get_setting
from app.core.tenancy import TenantScope
from app.models.business import Product, ProductBatch
from app.models.platform import Client
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage

logger = logging.getLogger("billing.whatsapp")

MAX_ITEMS = 5               # medicines answered per message
MAX_LINES_PER_ITEM = 5      # variants listed per medicine
MAX_REPLY_CHARS = 3500      # WhatsApp text limit is 4096
PER_CUSTOMER_PER_HOUR = 20  # loop / abuse guard
STALE_AFTER_SECONDS = 3600  # a webhook this old (Meta retry after downtime) is not answered
FUZZY_CUTOFF = 0.78
CATALOG_SCAN_LIMIT = 20000

# Filler words (English + Hinglish). Digits / strengths ("650", "500mg") are NEVER filler.
_STOP = set("""
do you have is are there any available availability avail stock in price rate cost of the a an me my i we need want
please plz pls kindly sir madam bhai bhaiya kya hai hain ka ki ke ko mil milega milegi milta jayega jayegi chahiye
chahie chaiye aur and or with for tell check medicine medicines medical dawa dawai tablet tablets tab tabs capsule
capsules cap caps syrup how much what whats about can get u ur also wala wali ok okay thanks thank tha hi hello hey
hii helo namaste
""".split())
_HELP_WORDS = {"help", "menu", "start", "info"}
_SPLIT = re.compile(r"[\n,;&+/]|\band\b|\baur\b", re.IGNORECASE)
_MEDIA_TYPES = {"image", "audio", "voice", "video", "document"}


# ── text -> search items ────────────────────────────────────────────────────

def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def _compact(text: str) -> str:
    return re.sub(r"[\s_]+", "", normalize(text))


def parse_items(text: str) -> list[list[str]]:
    """'Dolo 650 and azithral 500, crocin' -> [['dolo','650'], ['azithral','500'], ['crocin']] (max MAX_ITEMS)."""
    items: list[list[str]] = []
    for piece in _SPLIT.split(text or ""):
        tokens = [t for t in normalize(piece).split() if t not in _STOP and (len(t) > 1 or t.isdigit())]
        if tokens and tokens not in items:
            items.append(tokens)
    return items[:MAX_ITEMS]


def _like(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ── stock lookup ────────────────────────────────────────────────────────────

@dataclass
class Found:
    name: str
    pack_size: str | None
    price: float | None
    qty: int           # sellable now
    low_threshold: int


def _expired_qty(t: TenantScope, product_ids: list[int]) -> dict[int, int]:
    if not product_ids:
        return {}
    rows = (
        t.query(ProductBatch)
        .with_entities(ProductBatch.product_id, func.sum(ProductBatch.qty_remaining))
        .filter(ProductBatch.product_id.in_(product_ids), ProductBatch.qty_remaining > 0,
                ProductBatch.expiry_date.isnot(None), ProductBatch.expiry_date < date.today())
        .group_by(ProductBatch.product_id).all()
    )
    return {pid: int(total or 0) for pid, total in rows}


def _candidates(t: TenantScope, tokens: list[str]) -> list[Product]:
    q = t.query(Product)
    for tok in tokens:   # every word must appear in the name or the brand
        q = q.filter(or_(Product.name.ilike(_like(tok), escape="\\"), Product.brand.ilike(_like(tok), escape="\\")))
    rows = q.limit(60).all()
    if rows:
        return rows
    compact = "".join(tokens)   # "dolo650" vs "Dolo 650" / "Dolo-650"
    if len(compact) >= 3:
        flat = func.replace(func.replace(func.lower(Product.name), " ", ""), "-", "")
        rows = t.query(Product).filter(flat.like(_like(compact), escape="\\")).limit(60).all()
    return rows


def _suggest(t: TenantScope, tokens: list[str]) -> list[str]:
    compact = "".join(tokens)
    if len(compact) < 3:
        return []
    names = [n for (n,) in t.query(Product).with_entities(Product.name).limit(CATALOG_SCAN_LIMIT).all() if n]
    by_compact = {_compact(n): n for n in names}
    close = difflib.get_close_matches(compact, list(by_compact), n=3, cutoff=FUZZY_CUTOFF)
    return [by_compact[c] for c in close]


def search(t: TenantScope, tokens: list[str]) -> tuple[list[Found], list[str]]:
    products = _candidates(t, tokens)
    if not products:
        return [], _suggest(t, tokens)
    expired = _expired_qty(t, [p.id for p in products])
    merged: dict[str, Found] = {}
    for p in sorted(products, key=lambda x: x.id, reverse=True):   # newest row first = its price wins when in stock
        qty = max(0, int(p.stock_qty or 0) - expired.get(p.id, 0))
        key = normalize(p.name)
        price = p.selling_price if p.selling_price and p.selling_price > 0 else None
        if key not in merged:
            merged[key] = Found(p.name.strip(), p.pack_size, price, qty, p.low_stock_threshold or LOW_STOCK_THRESHOLD)
        else:
            f = merged[key]
            if f.qty == 0 and qty > 0:
                f.price = price or f.price
            f.qty += qty
    query_norm = " ".join(tokens)

    def rank(f: Found):
        n = normalize(f.name)
        return (0 if n == query_norm else 1 if n.startswith(query_norm) else 2, 0 if f.qty > 0 else 1, len(n), n)

    return sorted(merged.values(), key=rank), []


# ── reply text ──────────────────────────────────────────────────────────────

def _money(v: float) -> str:
    return f"₹{int(v)}" if float(v).is_integer() else f"₹{v:.2f}"


def _line(f: Found, conn: WhatsAppConnection) -> str:
    if f.qty <= 0:
        mark, status = "❌", "Out of stock"
    elif f.qty < f.low_threshold:
        mark, status = "⚠️", "Low stock"
    else:
        mark, status = "✅", "In stock"
    if conn.show_quantity and f.qty > 0:
        status += f" ({f.qty} available)"
    name = f"{f.name} ({f.pack_size})" if f.pack_size else f.name
    parts = [name]
    if conn.show_price and f.price and f.qty > 0:
        parts.append(_money(f.price))
    return f"{mark} {' — '.join(parts)} · {status}" if f.qty > 0 else f"{mark} {name} · {status}"


def help_text(client: Client) -> str:
    return (f"Hello! Welcome to {client.shop_name}.\n"
            "Send a medicine name to check availability and price, e.g.\n"
            "*Dolo 650*\n"
            "You can ask for up to 5 medicines in one message, one per line.")


def compose_reply(t: TenantScope, conn: WhatsAppConnection, client: Client, items: list[list[str]]) -> tuple[str, bool]:
    """Returns (text, any_found)."""
    blocks, any_found = [], False
    for tokens in items:
        label = " ".join(tokens)
        found, suggestions = search(t, tokens)
        if found:
            any_found = True
            lines = [_line(f, conn) for f in found[:MAX_LINES_PER_ITEM]]
            if len(found) > MAX_LINES_PER_ITEM:
                lines.append(f"…and {len(found) - MAX_LINES_PER_ITEM} more. Send the full name to narrow it down.")
            blocks.append(f"🔎 *{label}*\n" + "\n".join(lines))
        else:
            hint = (" Did you mean: " + ", ".join(suggestions) + "?") if suggestions else ""
            blocks.append(f"🔎 *{label}*\nNot found in our stock list.{hint}")
    footer = "Stock and price can change; please confirm before you come."
    phone = get_setting(t, "shopPhone", None)
    if phone and phone != DEFAULT_SHOP_PHONE:
        footer = f"Stock and price can change; call {phone} to confirm."
    text = "\n\n".join(blocks) + "\n\n" + footer
    return (text[:MAX_REPLY_CHARS], any_found)


# ── one incoming message ────────────────────────────────────────────────────

def _log(t: TenantScope, direction: str, wa_id: str, customer: str, body: str | None, outcome: str, error: str | None = None):
    t.create(WhatsAppMessage, wa_message_id=wa_id, direction=direction, customer_wa_id=customer,
             body=(body or "")[:1000], outcome=outcome, error=(error or "")[:300] or None)


def _inactive_reason(client: Client) -> str | None:
    if client.status == "suspended":
        return "suspended"
    if client.is_expired:
        return "subscription expired"
    return None


def handle_message(db: Session, conn: WhatsAppConnection, message: dict) -> str:
    """Process one entry of `value.messages`. Returns the outcome string (used by tests / logs)."""
    t = TenantScope(db, conn.client_id)
    wamid = str(message.get("id") or "")
    sender = str(message.get("from") or "")
    if not wamid or not sender:
        return "ignored"
    mtype = message.get("type")
    body = (message.get("text") or {}).get("body") if mtype == "text" else None

    # 1) dedupe lock - committed BEFORE anything is sent, so a Meta retry (or a second worker) cannot reply twice.
    inbound = t.create(WhatsAppMessage, wa_message_id=wamid, direction="in", customer_wa_id=sender,
                       body=(body or f"[{mtype}]")[:1000], outcome="received")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        logger.info("shop %s | duplicate delivery of %s ignored", conn.client_id, wamid)
        return "duplicate"

    def finish(outcome: str, error: str | None = None) -> str:
        inbound.outcome, inbound.error = outcome, (error or "")[:300] or None
        db.commit()
        logger.info("shop %s | from %s | %r -> %s%s", conn.client_id, sender, (body or f"[{mtype}]")[:60], outcome, f" ({error})" if error else "")
        return outcome

    # 2) is the bot allowed to answer for this shop right now?
    client = db.get(Client, conn.client_id)
    if wa.settings.is_desktop:        # the enquiry bot needs a public webhook and a stored Meta token: neither exists on a desktop (S3d ADR D12)
        return finish("inactive", "bot is not available on a desktop installation")
    token = wa.decrypt_token(conn.access_token_enc)
    if not conn.is_enabled or client is None:
        return finish("inactive", "bot switched off")
    reason = _inactive_reason(client)
    if reason:
        return finish("inactive", reason)
    if not token and not wa.settings.whatsapp_dry_run:
        return finish("error", "no usable access token saved")

    try:
        ts = datetime.fromtimestamp(int(message.get("timestamp")), tz=timezone.utc)
        if (datetime.now(timezone.utc) - ts).total_seconds() > STALE_AFTER_SECONDS:
            return finish("stale", "message older than 1 hour; not answered")
    except (TypeError, ValueError, OSError):
        pass

    # 3) decide the reply
    if mtype == "text":
        items = parse_items(body or "")
        if not items or normalize(body or "") in _HELP_WORDS:
            reply, outcome = help_text(client), "help"
        else:
            reply, found = compose_reply(t, conn, client, items)
            outcome = "answered" if found else "no_match"
    elif mtype in _MEDIA_TYPES:
        reply, outcome = "Sorry, I can only read text messages. Please type the medicine name.", "unsupported"
    else:
        return finish("ignored")   # reactions, stickers, system messages: no reply, no cost

    # 4) cost guards: every reply is a billed message
    now = datetime.now(timezone.utc)
    sent_24h = t.query(WhatsAppMessage).filter(WhatsAppMessage.direction == "out", WhatsAppMessage.created_at >= now - timedelta(hours=24)).count()
    if sent_24h >= (conn.daily_reply_limit or 0):
        return finish("rate_limited", f"daily reply limit {conn.daily_reply_limit} reached")
    sent_hour = (t.query(WhatsAppMessage)
                 .filter(WhatsAppMessage.direction == "out", WhatsAppMessage.customer_wa_id == sender,
                         WhatsAppMessage.created_at >= now - timedelta(hours=1)).count())
    if sent_hour >= PER_CUSTOMER_PER_HOUR:
        return finish("rate_limited", "per-customer hourly limit reached")

    # 5) send + log
    try:
        out_id = wa.send_text(token or "", conn.phone_number_id, sender, reply, reply_to=wamid)
    except wa.WhatsAppError as e:
        logger.warning("WhatsApp send failed (client %s): %s", conn.client_id, e)
        return finish("error", str(e))
    _log(t, "out", f"out:{out_id}", sender, reply, "sent")
    return finish(outcome)


def process_webhook_payload(payload: dict, session_factory) -> None:
    """Whole POST body -> messages routed to shops by phone_number_id. Never raises (it runs after the 200 was returned)."""
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return
    for entry in payload.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            messages = value.get("messages")
            if change.get("field") != "messages" or not messages:   # statuses (sent/delivered/read) etc: nothing to do
                continue
            phone_number_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            if not phone_number_id:
                continue
            with session_factory() as db:
                conn = db.query(WhatsAppConnection).filter_by(phone_number_id=phone_number_id).first()
                if conn is None:
                    logger.warning("webhook for phone_number_id %s ignored: no shop has connected this number (Config > WhatsApp > Save)", phone_number_id)
                    continue
                logger.info("webhook received for shop %s (%s message(s))", conn.client_id, len(messages))
                conn.last_webhook_at = datetime.now(timezone.utc)
                db.commit()
                for m in messages:
                    try:
                        handle_message(db, conn, m)
                    except Exception:
                        db.rollback()
                        logger.exception("WhatsApp message handling failed (client %s)", conn.client_id)
