"""
Edit a saved bill (History -> Sales -> Edit).   PUT /api/sales/{sid}   (billing.edit)

Same body as POST /api/sales: customer / doctor / discount / gst / payment_mode / payment_splits / is_due / items[{product_id, quantity}].
The invoice number and date stay; stock is corrected by the DIFFERENCE only (nothing is reversed and re-booked for lines that did not change):
  * quantity up   -> extra units drawn FEFO from batches (same helper as billing), stock_qty down; the line grows
  * quantity down -> units go back to the stock and to the batch recorded on that line (same rule as refunds, D13)
  * product removed -> its whole quantity goes back; product added -> new line, FEFO draw
Prices of products that were already on the bill stay as billed; a newly added product uses today's selling price.
Lines without a product (e.g. a delivery charge) are kept untouched. Totals / profit / payment status are recomputed with the billing formulas.
Refused: refund bills (REF-), bills that already have a refund. Lock order (D25): clients -> sale -> products (ascending id) -> batches.
Amount paid: Due -> only real collections (ledger payments) count; Paid -> full amount, or the sum of the split payments given.
NOTE: an invoice already emailed / WhatsApped to the customer still shows the old figures - send it again after editing.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.batches import _in_branch, consume_batches_fefo
from app.core.branches import assert_branch_access, ensure_default_branch
from app.core import branch_stock as bs
from app.core.billing import round2
from app.core.sale_tax import calculate_lines
from app.core.body import lenient_json
from app.core.financial_input import finite_totals, sale_inputs
from app.core.edit_tokens import require_match, token
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Sale, SaleItem, SalePayment
from app.models.platform import Client

router = APIRouter(prefix="/api", tags=["sale-edit"])
_GENERIC = "Something went wrong. Please try again."


@router.put("/sales/{sid:int}")
def edit_sale(
    sid: int,
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        items_in = data.get("items") or []
        if not items_in:
            raise HTTPException(status_code=400, detail="Add at least one product.")
        try:
            discount_value = float(data.get("discount_value") or data.get("discount") or 0)
            gst_percent = float(data.get("gst_percent") or 0)
            new_qty: dict[int, int] = {}
            for it in items_in:
                pid, q = int(it.get("product_id")), int(it.get("quantity"))
                if q <= 0:
                    raise HTTPException(status_code=400, detail="Quantity must be > 0.")
                new_qty[pid] = new_qty.get(pid, 0) + q
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Items, discount and GST must be numbers.")
        discount_type = (data.get("discount_type") or "amount").strip()
        customer_name = (data.get("customer_name") or "").strip()
        customer_phone = (data.get("customer_phone") or "").strip()
        doctor_name = (data.get("doctor_name") or "").strip() or None
        doctor_reg_no = (data.get("doctor_reg_no") or "").strip().upper() or None
        if doctor_name and len(doctor_name) > 120:
            raise HTTPException(status_code=400, detail="Doctor name is too long (max 120 characters).")
        if doctor_reg_no and len(doctor_reg_no) > 40:
            raise HTTPException(status_code=400, detail="Doctor registration number is too long (max 40 characters).")
        payment_mode = (data.get("payment_mode") or "Cash").strip()
        payment_splits = data.get("payment_splits") or []
        sale_inputs(discount_value, gst_percent, discount_type, payment_splits)
        is_due = bool(data.get("is_due"))

        db.query(Client).filter_by(id=t.client_id).with_for_update().first()
        sale = t.query(Sale).filter_by(id=sid).with_for_update().first()
        if not sale:
            raise HTTPException(status_code=404, detail="Invoice not found.")
        if (sale.invoice_no or "").startswith("REF-") or (sale.grand_total or 0) <= 0:
            raise HTTPException(status_code=409, detail="Refund bills cannot be edited.")
        if "Refunded" in (sale.notes or ""):
            raise HTTPException(status_code=409, detail="This bill already has a refund, so it cannot be edited.")
        assert_branch_access(db, ctx, sale.branch_id)
        existing_payments = t.query(SalePayment).filter_by(sale_id=sid).order_by(SalePayment.id).all()
        require_match(data.get("edit_token"), token(sale, [*sale.items, *existing_payments]))
        sb = sale.branch_id or ensure_default_branch(db, t.client_id).id   # D38: stock moves in the branch that made the bill
        old_grand = sale.grand_total or 0

        old_lines = t.query(SaleItem).filter_by(sale_id=sid).order_by(SaleItem.id.asc()).all()
        by_pid: dict[int, list[SaleItem]] = {}
        for ln in old_lines:
            if ln.product_id:
                by_pid.setdefault(ln.product_id, []).append(ln)

        locked: dict[int, Product | None] = {}
        for pid in sorted(set(by_pid) | set(new_qty)):
            locked[pid] = t.query(Product).filter_by(id=pid).with_for_update().first()
        for pid in new_qty:
            if locked[pid] is None:
                raise HTTPException(status_code=404, detail=f"Product id={pid} not found.")

        for pid, prod in locked.items():
            if prod is None:
                continue
            lines = by_pid.get(pid, [])
            delta = new_qty.get(pid, 0) - sum(l.quantity for l in lines)
            if delta == 0:
                continue
            if delta > 0:
                avail = bs.available(db, t.client_id, prod, sb)
                if avail < delta:
                    raise HTTPException(status_code=400, detail=f"Insufficient stock for '{prod.name}'. Available: {avail}")
                consumed = consume_batches_fefo(t, prod, delta, sb)
                bs.change(db, t.client_id, prod, sb, -delta)
                if lines:
                    lines[0].quantity += delta
                else:
                    first = next((b for b, _ in consumed if b is not None), None)
                    t.create(SaleItem, sale_id=sid, product_id=pid, product_name=prod.name, imei=prod.imei or "", barcode=prod.barcode or "",
                             item_gst_percent=prod.gst_percent or 0, hsn_code=prod.hsn_code, tablets_per_strip=prod.tablets_per_strip,
                             quantity=delta, unit_price=prod.selling_price,
                             purchase_price=prod.purchase_price, total_price=round2(prod.selling_price * delta),
                             batch_no=first.batch_no if first else None, expiry_date=first.expiry_date if first else None)
            else:
                give_back = -delta
                for ln in reversed(lines):
                    if give_back <= 0:
                        break
                    take = min(ln.quantity, give_back)
                    if ln.batch_no:   # D13: back to the batch this line was drawn from
                        b = t.query(ProductBatch).filter_by(product_id=pid, batch_no=ln.batch_no).filter(_in_branch(t, sb)).with_for_update().first()
                        if b:
                            b.qty_remaining = (b.qty_remaining or 0) + take
                    ln.quantity -= take
                    bs.change(db, t.client_id, prod, sb, take)
                    give_back -= take
                    if ln.quantity == 0:
                        db.delete(ln)
        db.flush()

        lines = t.query(SaleItem).filter_by(sale_id=sid).order_by(SaleItem.id).all()
        if not lines:
            raise HTTPException(status_code=400, detail="Add at least one product.")
        cost = 0.0
        for ln in lines:
            ln.total_price = round2((ln.unit_price or 0) * ln.quantity)
            cost += (ln.purchase_price or 0) * ln.quantity
        subtotal = round2(sum(ln.total_price for ln in lines))
        discount = round2(min(subtotal * discount_value / 100, subtotal)) if discount_type == "percent" else round2(min(discount_value, subtotal))
        taxable = round2(max(subtotal - discount, 0))
        if sale.gst_by_item:
            discount = max(0, discount)
            taxable = round2(max(subtotal - discount, 0))
            gst_percent = 0
            breakdown = calculate_lines([(line.total_price, line.item_gst_percent or 0) for line in lines], discount)
            for line, (line_taxable, line_tax) in zip(lines, breakdown):
                line.taxable_amount, line.tax_amount = line_taxable, line_tax
            gst_amount = round2(sum(tax for _, tax in breakdown))
        else:
            gst_amount = round2(taxable * gst_percent / 100)
        grand_total = round2(taxable + gst_amount)

        finite_totals(subtotal, discount, gst_amount, grand_total, subtotal - cost - discount)
        pays = t.query(SalePayment).filter_by(sale_id=sid).all()
        for p in pays:
            if (p.note or "") == "Split payment":
                db.delete(p)
        collected = round2(sum(p.amount for p in pays if (p.note or "") != "Split payment"))   # ledger collections
        if is_due:
            amount_paid = min(collected, grand_total)
            status = "paid" if grand_total > 0 and amount_paid >= grand_total - 0.005 else "due"
        else:
            status = "paid"
            amount_paid = round2(sum(float(s.get("amount") or 0) for s in payment_splits)) if payment_splits else grand_total
            if amount_paid < grand_total - 0.005:
                raise HTTPException(400, "Split payments do not cover the bill. Use Due for an unpaid bill.")
            for sp in payment_splits:
                amt = round2(float(sp.get("amount") or 0))
                if amt > 0:
                    t.create(SalePayment, sale_id=sid, amount=amt, mode=(sp.get("mode") or "Cash").strip(), note="Split payment", paid_at=datetime.now(timezone.utc))

        sale.customer_name, sale.customer_phone = customer_name, customer_phone
        sale.doctor_name, sale.doctor_reg_no = doctor_name, doctor_reg_no
        sale.subtotal, sale.discount, sale.discount_type, sale.discount_value = subtotal, discount, discount_type, discount_value
        sale.gst_percent, sale.gst_amount, sale.grand_total = gst_percent, gst_amount, grand_total
        sale.payment_mode, sale.payment_splits = payment_mode, json.dumps(payment_splits)
        sale.profit = round2(subtotal - cost - discount)
        sale.status, sale.amount_paid = status, amount_paid
        sale.notes = (sale.notes or "") + f"; Edited {datetime.now(timezone.utc).strftime('%d-%b-%Y')} by {ctx.user.name}"

        log_tenant_action(db, ctx, request, "billing.edit", f"Edited sale '{sale.invoice_no}': total {old_grand} -> {grand_total}")
        db.commit()
        return {"success": True, "sale_id": sale.id, "invoice_no": sale.invoice_no, "grand_total": grand_total}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
