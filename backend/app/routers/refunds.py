"""
Client refunds — Step 4k (Flask routes.py L1750-L1831, `api_refund_sale`).

  POST /api/sales/{sid}/refund   (billing.delete)

A refund is a NEW negative `REF-` sale; the original sale is never edited (except a note appended). Pro-rated discount / GST,
product `stock_qty` restocked. Kept 1:1 with Flask: no guard against refunding the same sale twice; refund items are looked up
only inside this sale; `quantity` is capped at the original line quantity; the REF number is the next *INV* number with the
prefix swapped, so two refunds on one day with no INV sale in between get the SAME `REF-` number and the 2nd hits
UNIQUE(client_id, invoice_no) -> generic 500 (**K29**, not fixed — needs your OK).

Changed vs Flask (decided, **D13**): the refunded quantity is also added back to `product_batches.qty_remaining` — to the batch
recorded on the original sale line (`sale_items.batch_no`, i.e. the *first* batch FEFO drew from). Lines without a batch_no
(legacy / untracked stock) or whose batch no longer exists restock only `stock_qty`, like Flask.
Changed vs Flask (**D20**): the audit row is added before the commit (Flask logged after it, so it was lost).
Lock order (D25): clients -> products (ascending id) -> batches. The shop row lock also serialises the REF number read.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from app.core import branch_stock as bs
from app.core.batches import _in_branch
from app.core.branches import assert_branch_access, ensure_default_branch
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.billing import _now, generate_invoice_no, round2
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Sale, SaleItem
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
        sale = t.query(Sale).filter_by(id=sid).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Sale not found.")

        orig_items = t.query(SaleItem).filter_by(sale_id=sid).all()
        item_map = {i.id: i for i in orig_items}
        refund_items_req = data.get("items") or [
            {"sale_item_id": i.id, "quantity": i.quantity} for i in orig_items
        ]

        refund_lines = []
        refund_subtotal = 0.0
        refund_cost = 0.0

        for ri in refund_items_req:
            orig = item_map.get(int(ri["sale_item_id"]))
            if not orig:
                continue
            qty = min(int(ri.get("quantity") or orig.quantity), orig.quantity)
            if qty <= 0:
                continue
            line_total = round2(orig.unit_price * qty)
            refund_subtotal += line_total
            refund_cost += orig.purchase_price * qty
            refund_lines.append({"orig": orig, "qty": qty, "line_total": line_total})

        if not refund_lines:
            raise HTTPException(status_code=400, detail="No valid items to refund.")

        refund_subtotal = round2(refund_subtotal)
        orig_ratio = refund_subtotal / (sale.subtotal or 1)
        refund_discount = round2((sale.discount or 0) * orig_ratio)
        taxable = round2(refund_subtotal - refund_discount)
        gst_amount = round2(taxable * (sale.gst_percent or 0) / 100)
        grand_total = round2(taxable + gst_amount)
        refund_profit = round2(refund_subtotal - refund_cost - refund_discount)
        reason = (data.get("reason") or "Customer Return").strip()

        assert_branch_access(db, ctx, sale.branch_id)
        sb = sale.branch_id or ensure_default_branch(db, t.client_id).id   # D38: units go back to the branch that sold them
        # D25 lock order: clients -> products -> batches.
        db.query(Client).filter_by(id=t.client_id).with_for_update().first()
        locked = {}
        for pid in sorted({li["orig"].product_id for li in refund_lines if li["orig"].product_id}):
            locked[pid] = t.query(Product).filter_by(id=pid).with_for_update().first()

        ref_invoice = "REF-" + generate_invoice_no(t).replace("INV-", "")
        ref_sale = t.create(
            Sale,
            invoice_no=ref_invoice, sale_date=_now(),
            customer_name=sale.customer_name, customer_phone=sale.customer_phone,
            branch_id=sale.branch_id,
            subtotal=-refund_subtotal, discount=-refund_discount,
            discount_type=sale.discount_type, discount_value=-(sale.discount_value or 0),
            gst_percent=sale.gst_percent, gst_amount=-gst_amount,
            grand_total=-grand_total, payment_mode="Refund", profit=-refund_profit,
        )
        db.flush()

        for li in refund_lines:
            orig = li["orig"]
            t.create(
                SaleItem,
                sale_id=ref_sale.id, product_id=orig.product_id,
                product_name=orig.product_name, imei=orig.imei or "",
                barcode=orig.barcode or "", item_gst_percent=orig.item_gst_percent or 0,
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
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
