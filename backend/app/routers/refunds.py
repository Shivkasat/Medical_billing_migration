"""
Client refunds — Step 4k (Flask routes.py L1750-L1831, `api_refund_sale`).

  POST /api/sales/{sid}/refund   (billing.delete)

A refund is a NEW negative `REF-` sale; the original sale is never edited (except a note appended). Pro-rated discount / GST,
product `stock_qty` restocked. Refund quantities are tracked for both bill-level and item-level GST; refund items are looked up
only inside this sale; `quantity` is capped at the original line quantity; the REF number is the next number after the day's highest INV- / REF- sequence (**K29 fixed** in Local-First S0; Flask
reused the INV number, so two refunds with no INV sale in between collided and returned a generic 500).
Item-wise GST invoices track previous returns by original line UUID and use the remaining saved tax and quantity.

Changed vs Flask (decided, **D13**): the refunded quantity is also added back to `product_batches.qty_remaining` — to the batch
recorded on the original sale line (`sale_items.batch_no`, i.e. the *first* batch FEFO drew from). Lines without a batch_no
(legacy / untracked stock) or whose batch no longer exists restock only `stock_qty`, like Flask.
Changed vs Flask (**D20**): the audit row is added before the commit (Flask logged after it, so it was lost).
Lock order (D25): clients -> products (ascending id) -> batches. The shop row lock also serialises the REF number read.
"""
import re
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from app.core import branch_stock as bs
from app.core.batches import _in_branch
from app.core.branches import assert_branch_access, ensure_default_branch
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.billing import _now, generate_refund_no, round2, sale_paid
from app.core.return_settlement import RETURN_CREDIT, preserve_payment_rows
from app.core.sale_tax import legacy_line_amounts, prorate, refunded_quantities
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Sale, SaleItem, SalePayment
from app.models.platform import Client

router = APIRouter(prefix="/api", tags=["refunds"])

_GENERIC = "Something went wrong. Please try again."


@router.post("/sales/{sid:int}/refund")
def refund_sale(
    sid: int,
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        db.query(Client).filter_by(id=t.client_id).with_for_update().first()
        sale = t.query(Sale).filter_by(id=sid).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Sale not found.")
        if sale.invoice_no.startswith("REF-"):
            raise HTTPException(status_code=400, detail="A credit note cannot be refunded.")
        assert_branch_access(db, ctx, sale.branch_id)

        orig_items = t.query(SaleItem).filter_by(sale_id=sid).order_by(SaleItem.id).all()
        legacy_amounts = legacy_line_amounts(orig_items, sale.discount or 0, sale.gst_amount or 0) if not sale.gst_by_item else {}
        item_map = {i.id: i for i in orig_items}
        already_refunded = refunded_quantities(t, orig_items)
        # Older bill-level returns have no original-line UUID. Do not guess their
        # remaining quantities from names/prices and accidentally restock twice.
        older_refs = re.findall(r"Refunded\u2192(REF-\d{8}-\d+)", sale.notes or "")
        if older_refs and t.query(SaleItem).join(Sale, SaleItem.sale_id == Sale.id).filter(
            Sale.invoice_no.in_(older_refs), SaleItem.refund_of_item_uuid.is_(None),
        ).first():
            raise HTTPException(status_code=400, detail="This invoice has an older unlinked return. Review its credit notes before another refund.")
        refund_items_req = data.get("items") or [
            {"sale_item_id": i.id, "quantity": i.quantity - already_refunded.get(i.sync_uuid, 0)}
            for i in orig_items if i.quantity > already_refunded.get(i.sync_uuid, 0)
        ]

        refund_lines = []
        refund_subtotal = 0.0
        refund_cost = 0.0
        for ri in refund_items_req:
            orig = item_map.get(int(ri["sale_item_id"]))
            if not orig:
                continue
            prior = already_refunded.get(orig.sync_uuid, 0)
            if sale.gst_by_item:
                raw_qty = ri.get("quantity", orig.quantity - prior)
                try:
                    qty = int(raw_qty)
                    if isinstance(raw_qty, (bool, float)) and (isinstance(raw_qty, bool) or qty != raw_qty):
                        raise ValueError("whole quantity required")
                except (ValueError, TypeError, OverflowError):
                    raise HTTPException(status_code=400, detail="Return quantity must be a whole number.")
                if qty < 0 or qty + prior > orig.quantity:
                    raise HTTPException(status_code=400, detail=f"Only {orig.quantity - prior} units of {orig.product_name} remain refundable.")
            else:
                raw_qty = ri.get("quantity", orig.quantity - prior)
                try:
                    qty = int(raw_qty)
                    if isinstance(raw_qty, bool) or (isinstance(raw_qty, float) and qty != raw_qty):
                        raise ValueError("whole quantity required")
                except (ValueError, TypeError, OverflowError):
                    raise HTTPException(status_code=400, detail="Return quantity must be a whole number.")
                qty = min(qty, max(0, orig.quantity - prior))
            if qty <= 0:
                continue
            line = {"orig": orig, "qty": qty, "line_total": round2(orig.unit_price * qty)}
            if sale.gst_by_item:
                line["line_total"] = prorate(orig.total_price, qty, orig.quantity, prior)
                line["taxable_amount"] = prorate(orig.taxable_amount, qty, orig.quantity, prior)
                line["tax_amount"] = prorate(orig.tax_amount, qty, orig.quantity, prior)
            else:
                saved_taxable, saved_tax = legacy_amounts[orig.id]
                line["line_total"] = prorate(orig.total_price, qty, orig.quantity, prior)
                line["taxable_amount"] = prorate(saved_taxable, qty, orig.quantity, prior)
                line["tax_amount"] = prorate(saved_tax, qty, orig.quantity, prior)
            already_refunded[orig.sync_uuid] = prior + qty
            line_total = line["line_total"]
            refund_subtotal += line_total
            refund_cost += orig.purchase_price * qty
            refund_lines.append(line)

        if not refund_lines:
            raise HTTPException(status_code=400, detail="No valid items to refund.")

        refund_subtotal = round2(refund_subtotal)
        taxable = round2(sum(line["taxable_amount"] for line in refund_lines))
        refund_discount = round2(refund_subtotal - taxable)
        gst_amount = round2(sum(line["tax_amount"] for line in refund_lines))
        grand_total = round2(taxable + gst_amount)
        payout_mode = (data.get("refund_mode") or "Cash").strip()
        if payout_mode not in ("Cash", "UPI", "Card", "Bank"):
            raise HTTPException(status_code=400, detail="Choose Cash, UPI, Card or Bank for the refund.")
        payments = t.query(SalePayment).filter_by(sale_id=sid).all()
        settled = sale_paid(sale, sum(payment.amount for payment in payments))
        credit_adjustment = round2(min(grand_total, max(0, (sale.grand_total or 0) - settled)))
        cash_payout = round2(grand_total - credit_adjustment)
        if credit_adjustment > 0:
            preserve_payment_rows(t, sale, payments)
            t.create(SalePayment, sale_id=sid, amount=credit_adjustment, mode=RETURN_CREDIT,
                     note="Goods returned; adjusted against outstanding invoice", paid_at=_now())
            sale.amount_paid = round2(settled + credit_adjustment)
            sale.status = "paid" if sale.amount_paid >= (sale.grand_total or 0) else "partial"
        refund_profit = round2(refund_subtotal - refund_cost - refund_discount)
        reason = (data.get("reason") or "Customer Return").strip()

        sb = sale.branch_id or ensure_default_branch(db, t.client_id).id   # D38: units go back to the branch that sold them
        locked = {}
        for pid in sorted({li["orig"].product_id for li in refund_lines if li["orig"].product_id}):
            locked[pid] = t.query(Product).filter_by(id=pid).with_for_update().first()

        ref_invoice = generate_refund_no(t)   # K29 fixed: counts today's REF- rows too
        ref_sale = t.create(
            Sale,
            invoice_no=ref_invoice, sale_date=_now(),
            customer_name=sale.customer_name, customer_phone=sale.customer_phone,
            branch_id=sale.branch_id,
            subtotal=-refund_subtotal, discount=-refund_discount,
            discount_type=sale.discount_type, discount_value=-(sale.discount_value or 0),
            gst_percent=sale.gst_percent, gst_amount=-gst_amount,
            gst_by_item=sale.gst_by_item,
            grand_total=-grand_total, payment_mode="Refund", profit=-refund_profit,
            payment_splits=json.dumps([
                {"kind": "return_credit", "mode": RETURN_CREDIT, "amount": credit_adjustment},
                {"kind": "refund_payout", "mode": payout_mode, "amount": cash_payout},
            ]),
        )
        db.flush()

        for li in refund_lines:
            orig = li["orig"]
            t.create(
                SaleItem,
                sale_id=ref_sale.id, product_id=orig.product_id,
                product_name=orig.product_name, imei=orig.imei or "",
                barcode=orig.barcode or "", item_gst_percent=orig.item_gst_percent or 0,
                hsn_code=orig.hsn_code,
                tablets_per_strip=orig.tablets_per_strip,
                taxable_amount=-li["taxable_amount"] if sale.gst_by_item else None,
                tax_amount=-li["tax_amount"] if sale.gst_by_item else None,
                refund_of_item_uuid=orig.sync_uuid,
                quantity=li["qty"], unit_price=orig.unit_price,
                purchase_price=orig.purchase_price, total_price=-li["line_total"],
            )
            prod = locked.get(orig.product_id) if orig.product_id else None
            if prod:
                bs.change(db, t.client_id, prod, sb, li["qty"])
                # D13: give the units back to the batch they were drawn from (Flask never did).
                if orig.batch_no:
                    batch = (
                        t.query(ProductBatch)
                        .filter_by(product_id=prod.id, batch_no=orig.batch_no)
                        .filter(_in_branch(t, sb))
                        .with_for_update()
                        .first()
                    )
                    if batch:
                        batch.qty_remaining = (batch.qty_remaining or 0) + li["qty"]

        if not sale.notes:
            sale.notes = ""
        sale.notes += f"; Refunded→{ref_invoice}: {reason}"

        # D20: audit row in the same transaction (Flask: after commit -> lost).
        log_tenant_action(
            db, ctx, request, "billing.delete",
            f"Refunded sale '{sale.invoice_no}' → {ref_invoice}: {reason} (amount={grand_total})",
        )
        db.commit()
        return {
            "success": True, "refund_sale_id": ref_sale.id,
            "invoice_no": ref_invoice, "refund_amount": grand_total,
            "credit_adjustment": credit_adjustment, "payout_amount": cash_payout, "payout_mode": payout_mode,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
