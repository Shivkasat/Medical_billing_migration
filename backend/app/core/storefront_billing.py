"""
Convert a CONFIRMED website order into a normal bill (Sale) - the "owner processes the order using the existing inventory
and billing workflow" step. This is the ONLY place a website order deducts stock, and it does so exactly like
POST /api/sales (routers/sales.py): same lock order (clients -> products -> batches), same stock check on
products.stock_qty, same FEFO draw-down (core/batches.consume_batches_fefo), same invoice numbering, same Sale / SaleItem columns.
routers/sales.py itself is untouched.

Differences, all deliberate:
  * Prices / discount come from the ORDER SNAPSHOT (what the customer was quoted), not today's price list.
  * Bill-level GST is 0: website prices are tax-inclusive (the default billing screen also starts at GST 0); each item keeps
    its own item_gst_percent. The home-delivery fee is added as one extra line without a product.
  * Payment: only the existing Sale fields. The owner passes payment_mode and is_due (cash on delivery / pickup, or Due).
    Nothing is collected online.
IDEMPOTENT: converting an order that is already completed returns its existing bill; stock is never deducted twice.
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import branch_stock as bs
from app.core.batches import consume_batches_fefo
from app.core.billing import _now, generate_invoice_no, round2
from app.core.storefront_orders import add_event
from app.core.tenancy import TenantScope
from app.core.branches import ensure_default_branch
from app.models.business import Product, Sale, SaleItem
from app.models.platform import Client
from app.models.storefront import StorefrontOrder, StorefrontOrderItem

PAYMENT_MODES = ("Cash", "UPI", "Card", "Due")


def convert_to_bill(db: Session, client_id: int, order_id: int, *, payment_mode: str, is_due: bool, doctor_name: str | None,
                    doctor_reg_no: str | None, prescription_checked: bool, actor_label: str) -> tuple[Sale, bool]:
    """Returns (sale, created). created=False = the order was already billed (retry)."""
    t = TenantScope(db, client_id)
    mode = (payment_mode or "Cash").strip()
    if mode not in PAYMENT_MODES:
        raise HTTPException(status_code=400, detail="Choose a valid payment mode for the bill.")
    is_due = bool(is_due) or mode == "Due"
    try:
        db.query(Client).filter_by(id=client_id).with_for_update().first()   # D25 lock (same as sales.py)
        order = t.query(StorefrontOrder).filter_by(id=order_id).with_for_update().first()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found.")
        if order.status == "completed" and order.sale_id:
            sale = t.query(Sale).filter_by(id=order.sale_id).first()
            if sale:
                db.rollback()
                return sale, False
        if order.status not in ("confirmed", "ready"):
            raise HTTPException(status_code=409, detail="Confirm the order before creating its bill.")
        if order.has_rx_items and not prescription_checked:
            raise HTTPException(status_code=400, detail="This order has prescription medicines. Tick 'prescription checked' to continue.")

        branch_id = order.branch_id or ensure_default_branch(db, client_id).id   # D38: the bill + stock are of the order's branch
        items = (t.query(StorefrontOrderItem).filter_by(order_id=order.id).order_by(StorefrontOrderItem.id).all())
        lines, total_cost = [], 0.0
        for it in items:
            prod = t.query(Product).filter_by(id=it.product_id).with_for_update().first() if it.product_id else None
            if not prod:
                raise HTTPException(status_code=409, detail=f"'{it.product_name}' no longer exists in inventory.")
            avail = bs.available(db, client_id, prod, branch_id)   # same rule as billing, branch-wise
            if avail < it.quantity:
                raise HTTPException(status_code=409, detail=f"Insufficient stock for '{prod.name}'. Available: {avail}")
            total_cost += (prod.purchase_price or 0) * it.quantity
            lines.append((it, prod))

        subtotal = round2(sum(float(it.line_subtotal) for it in items) + float(order.delivery_fee))
        discount = round2(float(order.discount_total))
        grand_total = round2(subtotal - discount)
        profit = round2(subtotal - total_cost - discount)

        sale = t.create(
            Sale, invoice_no=generate_invoice_no(t), sale_date=_now(),
            customer_name=order.customer_name, customer_phone=order.customer_phone,
            branch_id=branch_id,   # D38: the branch the customer chose on the website
            doctor_name=(doctor_name or "").strip()[:120] or None, doctor_reg_no=(doctor_reg_no or "").strip().upper()[:40] or None,
            subtotal=subtotal, discount=discount, discount_type="amount", discount_value=discount,
            gst_percent=0, gst_amount=0, grand_total=grand_total, payment_mode=mode, payment_splits="[]",
            profit=profit, status="due" if is_due else "paid", amount_paid=0.0 if is_due else grand_total,
            notes=f"Website order {order.order_number} ({order.fulfilment_type})",
        )
        db.flush()
        for it, prod in lines:
            consumed = consume_batches_fefo(t, prod, it.quantity, branch_id)
            first = next((b for b, _ in consumed if b is not None), None)
            t.create(SaleItem, sale_id=sale.id, product_id=prod.id, product_name=it.product_name, imei=prod.imei or "",
                     barcode=prod.barcode or "", item_gst_percent=float(it.gst_percent), quantity=it.quantity,
                     unit_price=float(it.unit_price), purchase_price=prod.purchase_price, total_price=round2(float(it.line_subtotal)),
                     batch_no=first.batch_no if first else None, expiry_date=first.expiry_date if first else None)
            bs.change(db, client_id, prod, branch_id, -it.quantity)
        if float(order.delivery_fee) > 0:
            t.create(SaleItem, sale_id=sale.id, product_id=None, product_name="Home delivery charge", imei="", barcode="",
                     item_gst_percent=0, quantity=1, unit_price=float(order.delivery_fee), purchase_price=0,
                     total_price=round2(float(order.delivery_fee)))

        prev = order.status
        order.status = "completed"
        order.sale_id = sale.id
        add_event(db, client_id, order.id, "billed", actor_type="staff", actor_label=actor_label, from_status=prev,
                  to_status="completed", note=f"Bill {sale.invoice_no}")
        db.commit()
        return sale, True
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
