"""
Website orders: server-side cart pricing, transactional placement, idempotency, reservation, status machine, tracking.

PLACEMENT (one transaction, mirrors the lock order used by billing: clients row -> products):
  1. validate input; 2. lock the shop's `clients` row (same lock POST /api/sales takes, so website orders and counter bills
  of one shop queue up); 3. re-check the idempotency key; 4. lock the product rows; 5. recompute availability (stock - expired
  - reserved by other active orders), prices and offers FROM THE DATABASE (the browser only sends product ids + quantities);
  6. insert order + items + 'created' event; commit.
No stock is deducted here - the order RESERVES stock. The deduction happens when the owner converts the order to a bill
(core/storefront_billing.py). Online payment does not exist anywhere in this flow.

DUPLICATES: the browser creates one random idempotency key per checkout attempt. A retry / double click with the same key
returns the SAME order (and the same tracking token) instead of creating another one.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings as app_settings
from app.core import branch_stock as bs
from app.core import storefront_catalog as cat
from app.core.branches import ensure_default_branch
from app.core.storefront_catalog import D
from app.core.storefront_settings import with_defaults
from app.core.tenancy import TenantScope
from app.core.whatsapp_invoice import normalize_phone
from app.models.branch import Branch
from app.models.business import Product
from app.models.platform import Client
from app.models.storefront import (
    ACTIVE_ORDER_STATUSES, StorefrontOrder, StorefrontOrderEvent, StorefrontOrderItem, StorefrontProduct,
)

MAX_LINES = 30
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

# from -> allowed next statuses. 'completed' is NOT reachable from here: only "convert to bill" completes an order.
TRANSITIONS = {
    "placed":    {"confirmed", "rejected", "cancelled"},
    "confirmed": {"ready", "cancelled"},
    "ready":     {"cancelled"},
}
OWNER_STATUS_TARGETS = {"confirmed", "rejected", "ready", "cancelled"}
PUBLIC_LABELS = {
    "placed": "Order received", "confirmed": "Confirmed by the store", "ready": "Ready for pickup / out for delivery",
    "completed": "Completed", "rejected": "Rejected by the store", "cancelled": "Cancelled",
}


# ── input ───────────────────────────────────────────────────────────────────

class CartLine(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=cat.MAX_QTY_PER_LINE)


class CartIn(BaseModel):
    items: list[CartLine] = Field(min_length=1, max_length=MAX_LINES)
    fulfilment_type: str = "pickup"
    branch_id: int | None = Field(default=None, gt=0)   # D38: the branch the customer picked on the website (validated server-side)


class OrderIn(CartIn):
    idempotency_key: str
    customer_name: str = Field(min_length=2, max_length=120)
    customer_phone: str = Field(min_length=8, max_length=20)
    delivery_address: str = Field(default="", max_length=500)
    delivery_pincode: str = Field(default="", max_length=10)
    notes: str = Field(default="", max_length=500)
    rx_acknowledged: bool = False

    @field_validator("idempotency_key")
    @classmethod
    def _key(cls, v: str) -> str:
        if not _KEY_RE.match(v or ""):
            raise ValueError("Invalid request id. Please refresh the page and try again.")
        return v


def merge_lines(lines: list[CartLine]) -> list[tuple[int, int]]:
    merged: dict[int, int] = {}
    for ln in lines:
        merged[ln.product_id] = merged.get(ln.product_id, 0) + ln.quantity
    if any(q > cat.MAX_QTY_PER_LINE for q in merged.values()):
        raise HTTPException(status_code=400, detail=f"Maximum {cat.MAX_QTY_PER_LINE} units of one product per order.")
    return sorted(merged.items())


# ── pricing ─────────────────────────────────────────────────────────────────

def price_cart(t: TenantScope, s: dict, lines: list[tuple[int, int]], fulfilment: str, *, lock: bool = False, branch_id: int | None = None) -> dict:
    """Prices a cart from the database. Returns {lines, totals, issues, has_rx}. `issues` lists everything that blocks the order."""
    s = with_defaults(s)
    issues: list[dict] = []
    if fulfilment not in ("delivery", "pickup"):
        issues.append({"product_id": None, "message": "Choose home delivery or store pickup."})
    elif not s[f"{fulfilment}_enabled"]:
        issues.append({"product_id": None, "message": "This store does not offer " + ("home delivery." if fulfilment == "delivery" else "store pickup.")})

    ids = [pid for pid, _ in lines]
    q = t.query(Product).filter(Product.id.in_(ids)).order_by(Product.id.asc())
    products = {p.id: p for p in (q.with_for_update().all() if lock else q.all())}
    listing = {r.product_id: r for r in t.query(StorefrontProduct).filter(StorefrontProduct.product_id.in_(ids)).all()}
    sell = cat.sellable_map(t, ids, branch_id)
    offers = cat.active_offers(t) if s["offers_enabled"] else []

    out_lines, has_rx = [], False
    subtotal = discount_total = tax = Decimal("0")
    for pid, qty in lines:
        p, lst = products.get(pid), listing.get(pid)
        if not p or not lst or not lst.is_listed or D(p.selling_price) <= 0:
            issues.append({"product_id": pid, "message": "This product is no longer available online."})
            continue
        if lst.requires_prescription:
            has_rx = True
            if not s["allow_rx_orders"]:
                issues.append({"product_id": pid, "message": f"'{p.name}' needs a prescription and cannot be ordered online. Please contact the store."})
                continue
        avail = sell.get(pid, 0)
        if avail < qty:
            issues.append({"product_id": pid, "message": (f"Only {avail} of '{p.name}' available." if avail else f"'{p.name}' is out of stock."), "available": avail})
            continue
        unit = D(p.selling_price)
        offer, disc = cat.best_offer(offers, p, unit, qty)
        line_sub = (unit * qty).quantize(Decimal("0.01"))
        line_total = line_sub - disc
        gst = Decimal(str(p.gst_percent or 0)).quantize(Decimal("0.01"))
        tax += (line_total * gst / (100 + gst)).quantize(Decimal("0.01")) if gst > 0 else Decimal("0")
        subtotal += line_sub
        discount_total += disc
        out_lines.append({
            "product": p, "product_id": pid, "name": p.name, "pack_size": p.pack_size or "", "quantity": qty,
            "unit_price": unit, "gst_percent": gst, "line_subtotal": line_sub, "discount_amount": disc,
            "line_total": line_total, "offer_title": offer.title if offer and disc > 0 else None,
            "requires_prescription": bool(lst.requires_prescription),
        })

    net = subtotal - discount_total
    min_order = Decimal(s["min_order_amount"] or "0")
    if out_lines and net < min_order:
        issues.append({"product_id": None, "message": f"Minimum order amount is ₹{min_order}."})
    fee = Decimal("0")
    if fulfilment == "delivery" and out_lines:
        fee = Decimal(s["delivery_fee"] or "0")
        free_above = s["free_delivery_above"]
        if free_above not in (None, "") and net >= Decimal(free_above):
            fee = Decimal("0")
    return {
        "lines": out_lines, "has_rx": has_rx, "issues": issues,
        "totals": {"subtotal": subtotal, "discount_total": discount_total, "delivery_fee": fee,
                   "grand_total": net + fee, "tax_included": tax},
    }


def cart_public(priced: dict) -> dict:
    tt = priced["totals"]
    return {
        "ok": not priced["issues"] and bool(priced["lines"]),
        "issues": priced["issues"], "requires_prescription": priced["has_rx"],
        "lines": [{"product_id": l["product_id"], "name": l["name"], "pack_size": l["pack_size"], "quantity": l["quantity"],
                   "unit_price": str(l["unit_price"]), "line_subtotal": str(l["line_subtotal"]),
                   "discount_amount": str(l["discount_amount"]), "line_total": str(l["line_total"]),
                   "offer_title": l["offer_title"]} for l in priced["lines"]],
        "totals": {k: str(v) for k, v in tt.items()},
    }


# ── tokens / numbers ────────────────────────────────────────────────────────

def track_token(order: StorefrontOrder) -> str:
    """Unguessable tracking secret = HMAC(server secret, order identity). Deterministic, so an idempotent retry returns the
    same link, and nothing secret has to be stored. Possessing order number + token is the only way to view an order publicly."""
    msg = f"track:{order.client_id}:{order.id}:{order.idempotency_key}".encode()
    return hmac.new(app_settings.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:40]


def token_ok(order: StorefrontOrder, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(track_token(order), str(token))


def _next_order_number(t: TenantScope) -> str:
    prefix = f"WEB-{date.today().strftime('%Y%m%d')}-"
    last = t.query(StorefrontOrder).filter(StorefrontOrder.order_number.like(prefix + "%")).order_by(StorefrontOrder.id.desc()).first()
    seq = (int(last.order_number.split("-")[-1]) + 1) if last else 1
    return f"{prefix}{seq:04d}"


def add_event(db: Session, client_id: int, order_id: int, event_type: str, *, actor_type: str, actor_label: str | None = None,
              from_status: str | None = None, to_status: str | None = None, note: str | None = None) -> None:
    db.add(StorefrontOrderEvent(client_id=client_id, order_id=order_id, event_type=event_type, from_status=from_status,
                                to_status=to_status, actor_type=actor_type, actor_label=actor_label, note=(note or None) and note[:300]))


# ── place ───────────────────────────────────────────────────────────────────

def _existing(t: TenantScope, key: str) -> StorefrontOrder | None:
    return t.query(StorefrontOrder).filter_by(idempotency_key=key).first()


def place_order(db: Session, client: Client, published: dict, body: OrderIn, branch_id: int | None = None) -> tuple[StorefrontOrder, bool]:
    """Returns (order, created). created=False means this was a retry of an order that already exists."""
    t = TenantScope(db, client.id)
    s = with_defaults(published)

    phone = normalize_phone(body.customer_phone)
    if not phone:
        raise HTTPException(status_code=400, detail="Enter a valid mobile number.")
    address = body.delivery_address.strip()
    if body.fulfilment_type == "delivery" and len(address) < 10:
        raise HTTPException(status_code=400, detail="Enter your full delivery address.")
    lines = merge_lines(body.items)

    dup = _existing(t, body.idempotency_key)
    if dup:
        return dup, False

    try:
        db.query(Client).filter_by(id=client.id).with_for_update().first()   # serialise with billing + other web orders (no-op on SQLite)
        dup = _existing(t, body.idempotency_key)
        if dup:
            db.rollback()
            return dup, False

        priced = price_cart(t, s, lines, body.fulfilment_type, lock=True, branch_id=branch_id)
        if priced["issues"]:
            raise HTTPException(status_code=409, detail=priced["issues"][0]["message"])
        if priced["has_rx"] and not body.rx_acknowledged:
            raise HTTPException(status_code=400, detail="Please confirm that you will show a valid prescription for the prescription medicines.")

        tt = priced["totals"]
        order = StorefrontOrder(
            client_id=client.id, order_number=_next_order_number(t), idempotency_key=body.idempotency_key,
            status="placed", fulfilment_type=body.fulfilment_type, source="website", branch_id=branch_id,
            customer_name=body.customer_name.strip(), customer_phone=phone,
            delivery_address=address if body.fulfilment_type == "delivery" else None,
            delivery_pincode=(body.delivery_pincode.strip() or None) if body.fulfilment_type == "delivery" else None,
            notes=body.notes.strip() or None,
            subtotal=tt["subtotal"], discount_total=tt["discount_total"], delivery_fee=tt["delivery_fee"],
            grand_total=tt["grand_total"], tax_included=tt["tax_included"],
            has_rx_items=priced["has_rx"], rx_acknowledged=bool(body.rx_acknowledged and priced["has_rx"]),
        )
        db.add(order)
        db.flush()
        for l in priced["lines"]:
            db.add(StorefrontOrderItem(
                client_id=client.id, order_id=order.id, product_id=l["product_id"], product_name=l["name"],
                pack_size=l["pack_size"] or None, quantity=l["quantity"], unit_price=l["unit_price"], gst_percent=l["gst_percent"],
                line_subtotal=l["line_subtotal"], discount_amount=l["discount_amount"], line_total=l["line_total"],
                offer_title=l["offer_title"], requires_prescription=l["requires_prescription"]))
        add_event(db, client.id, order.id, "created", actor_type="customer", to_status="placed", note=f"{body.fulfilment_type} order placed")
        db.commit()
        return order, True
    except IntegrityError:
        db.rollback()
        dup = _existing(t, body.idempotency_key)   # lost a race on the unique key: return the winner
        if dup:
            return dup, False
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


# ── status machine (owner + customer cancel) ────────────────────────────────

def change_status(db: Session, client_id: int, order_id: int, to: str, *, actor_type: str, actor_label: str | None,
                  note: str | None = None, only_from: tuple | None = None) -> StorefrontOrder:
    """Validated transition under the shop lock. Releasing a reservation = leaving the active statuses."""
    db.query(Client).filter_by(id=client_id).with_for_update().first()
    order = db.query(StorefrontOrder).filter_by(id=order_id, client_id=client_id).with_for_update().first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if only_from and order.status not in only_from:
        raise HTTPException(status_code=409, detail=f"This order is already {order.status}.")
    if order.status == to:
        return order   # idempotent repeat of the same click
    if to not in TRANSITIONS.get(order.status, set()):
        raise HTTPException(status_code=409, detail=f"An order that is {order.status} cannot become {to}.")
    if to == "confirmed" and order.fulfilment_type not in ("delivery", "pickup"):
        raise HTTPException(status_code=409, detail="Order has no fulfilment type.")
    prev = order.status
    order.status = to
    if to == "rejected":
        order.rejection_reason = (note or "").strip()[:300] or None
    add_event(db, client_id, order.id, "status", actor_type=actor_type, actor_label=actor_label, from_status=prev, to_status=to, note=note)
    db.commit()
    return order


# ── serialisers ─────────────────────────────────────────────────────────────

def _iso(dt: datetime | None) -> str | None:
    if dt and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat() if dt else None


def _mask_phone(p: str) -> str:
    return ("*" * max(len(p) - 2, 0)) + p[-2:]


def order_items(db: Session, order: StorefrontOrder) -> list[StorefrontOrderItem]:
    return db.query(StorefrontOrderItem).filter_by(order_id=order.id, client_id=order.client_id).order_by(StorefrontOrderItem.id).all()


def order_events(db: Session, order: StorefrontOrder) -> list[StorefrontOrderEvent]:
    return db.query(StorefrontOrderEvent).filter_by(order_id=order.id, client_id=order.client_id).order_by(StorefrontOrderEvent.id).all()


def _branch_public(db: Session, order: StorefrontOrder) -> dict | None:
    """Pickup / dispatch branch shown to the customer (name, address, phone only)."""
    if not order.branch_id:
        return None
    b = db.query(Branch).filter_by(id=order.branch_id, client_id=order.client_id).first()
    return {"name": b.name, "address": b.address, "phone": b.phone} if b else None


def order_for_customer(db: Session, order: StorefrontOrder) -> dict:
    """Public tracking view. No full phone, no address, no staff names, no internal notes."""
    return {
        "order_number": order.order_number, "status": order.status, "status_label": PUBLIC_LABELS.get(order.status, order.status),
        "fulfilment_type": order.fulfilment_type, "created_at": _iso(order.created_at),
        "branch": _branch_public(db, order),
        "customer_name": order.customer_name, "phone_masked": _mask_phone(order.customer_phone),
        "rejection_reason": order.rejection_reason if order.status == "rejected" else None,
        "can_cancel": order.status == "placed", "requires_prescription": order.has_rx_items,
        "items": [{"name": i.product_name, "pack_size": i.pack_size or "", "quantity": i.quantity, "unit_price": str(i.unit_price),
                   "line_total": str(i.line_total), "offer_title": i.offer_title} for i in order_items(db, order)],
        "totals": {"subtotal": str(order.subtotal), "discount_total": str(order.discount_total),
                   "delivery_fee": str(order.delivery_fee), "grand_total": str(order.grand_total)},
        "timeline": [{"status": e.to_status, "label": PUBLIC_LABELS.get(e.to_status or "", e.event_type), "at": _iso(e.created_at)}
                     for e in order_events(db, order) if e.event_type in ("created", "status")],
    }


def order_summary(o: StorefrontOrder) -> dict:
    return {
        "id": o.id, "order_number": o.order_number, "status": o.status, "fulfilment_type": o.fulfilment_type, "source": o.source,
        "customer_name": o.customer_name, "customer_phone": o.customer_phone, "grand_total": str(o.grand_total),
        "has_rx_items": o.has_rx_items, "sale_id": o.sale_id, "created_at": _iso(o.created_at), "branch_id": o.branch_id,
    }


def order_detail(db: Session, t: TenantScope, o: StorefrontOrder) -> dict:
    items = order_items(db, o)
    ob = o.branch_id or ensure_default_branch(db, t.client_id).id   # D38: stock of the branch the order was placed for
    sell = cat.sellable_map(t, [i.product_id for i in items if i.product_id], ob)
    reserved_for_this = {i.product_id: i.quantity for i in items if i.product_id}
    stock = bs.qty_map(db, t.client_id, list(reserved_for_this) or [0], ob)
    active = o.status in ACTIVE_ORDER_STATUSES
    return {
        **order_summary(o),
        "delivery_address": o.delivery_address, "delivery_pincode": o.delivery_pincode, "notes": o.notes,
        "rx_acknowledged": o.rx_acknowledged, "rejection_reason": o.rejection_reason,
        "totals": {"subtotal": str(o.subtotal), "discount_total": str(o.discount_total), "delivery_fee": str(o.delivery_fee),
                   "grand_total": str(o.grand_total), "tax_included": str(o.tax_included)},
        "items": [{
            "product_id": i.product_id, "name": i.product_name, "pack_size": i.pack_size or "", "quantity": i.quantity,
            "unit_price": str(i.unit_price), "discount_amount": str(i.discount_amount), "line_total": str(i.line_total),
            "offer_title": i.offer_title, "requires_prescription": i.requires_prescription,
            "stock_qty": int(stock.get(i.product_id) or 0) if i.product_id else None,
            "can_fulfil_from_stock": (i.product_id is not None and int(stock.get(i.product_id) or 0) >= i.quantity),
            # free to sell = sellable incl. this order's own reservation added back
            "free_to_sell_excl_this_order": (sell.get(i.product_id, 0) + (i.quantity if active else 0)) if i.product_id else None,
        } for i in items],
        "events": [{"event_type": e.event_type, "from_status": e.from_status, "to_status": e.to_status, "actor_type": e.actor_type,
                    "actor_label": e.actor_label, "note": e.note, "at": _iso(e.created_at)} for e in order_events(db, o)],
        "allowed_next": sorted(TRANSITIONS.get(o.status, set())),
        "can_convert": o.status in ("confirmed", "ready"),
    }
