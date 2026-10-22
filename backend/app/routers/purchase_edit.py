"""
Edit a saved purchase bill (History -> Purchases -> Edit).   PUT /api/purchases/bill   (purchase.create)

Body: {ids: [purchase row ids of the bill], supplier_id, date, invoice_no, items: [...same item fields as POST /api/purchases/bulk]}.
In ONE transaction: the old lines are taken out of stock and out of their batches, then the edited bill is booked exactly the way
POST /api/purchases/bulk books a new one (that function is called as is, so batches / product fields / new-product rules are identical).
Refused (409) when the old stock is no longer there - i.e. part of it was already sold or returned: use Purchase Return for that.
Lock order (D25): clients -> products (ascending id) -> batches.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Purchase, PurchaseReturn
from app.models.platform import Client
from app.routers.purchases import add_purchase_bulk

router = APIRouter(prefix="/api/purchases", tags=["purchase-edit"])


@router.put("/bill")
def edit_purchase_bill(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Invalid request.")
        try:
            ids = sorted({int(x) for x in (data.get("ids") or [])})
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid bill.")
        if not ids or len(ids) > 200:
            raise HTTPException(status_code=400, detail="Invalid bill.")

        db.query(Client).filter_by(id=t.client_id).with_for_update().first()
        rows = t.query(Purchase).filter(Purchase.id.in_(ids)).order_by(Purchase.id.asc()).all()
        if len(rows) != len(ids):
            raise HTTPException(status_code=404, detail="Purchase bill not found.")
        batch_ids = {r.batch_id for r in rows if r.batch_id}
        if batch_ids and t.query(PurchaseReturn).filter(PurchaseReturn.batch_id.in_(batch_ids)).first():
            raise HTTPException(status_code=409, detail="A purchase return exists for this bill's stock, so it cannot be edited.")

        locked = {pid: t.query(Product).filter_by(id=pid).with_for_update().first() for pid in sorted({r.product_id for r in rows if r.product_id})}
        dead_batches = []
        for r in rows:
            total = (r.quantity or 0) + (r.free_qty or 0)
            prod = locked.get(r.product_id) if r.product_id else None
            batch = t.query(ProductBatch).filter_by(id=r.batch_id).with_for_update().first() if r.batch_id else None
            if (prod and prod.stock_qty < total) or (batch and (batch.qty_remaining or 0) < total):
                raise HTTPException(status_code=409, detail=(
                    f"'{r.product_name}': some of the {total} units of this bill are already sold, so the bill cannot be edited. "
                    "Use Purchase Return for the sold part."))
            if prod:
                prod.stock_qty -= total
            if batch:
                batch.qty_received = max(0, (batch.qty_received or 0) - total)
                batch.qty_remaining = (batch.qty_remaining or 0) - total
                if batch.qty_received <= 0 and batch.qty_remaining <= 0:
                    dead_batches.append(batch)
        label = ", ".join(sorted({r.supplier_invoice_no for r in rows if r.supplier_invoice_no})) or f"ids {ids[:5]}"
        for r in rows:
            db.delete(r)
        db.flush()
        for b in dead_batches:
            db.delete(b)
        db.flush()

        payload = {k: data.get(k) for k in ("supplier_id", "date", "invoice_no", "items")}
        payload["source"] = "bill_edit"
        log_tenant_action(db, ctx, request, "purchase.edit", f"Edited purchase bill ({label}), {len(rows)} line(s) re-booked")
        res = add_purchase_bulk(data=payload, ctx=ctx, t=t, db=db)   # books the new lines and commits everything together
        return {**res, "message": "Purchase bill updated & stock corrected."}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
