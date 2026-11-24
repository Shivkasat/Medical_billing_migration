"""Client purchase returns router — Step 4h (Flask routes.py L1139-L1224)."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core import branch_stock as bs
from app.core.stock_lock import lock_shop_for_stock
from app.core.branches import Scope, assert_branch_access, branch_scope, ensure_default_branch
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, PurchaseReturn

router = APIRouter(prefix="/api/purchase-returns", tags=["purchase-returns"])


def _preturn(item: PurchaseReturn) -> dict:
    return {
        "id": item.id, "batch_id": item.batch_id, "product_id": item.product_id,
        "product_name": item.product_name, "batch_no": item.batch_no,
        "expiry_date": item.expiry_date.isoformat() if item.expiry_date else None,
        "supplier_id": item.supplier_id, "quantity": item.quantity,
        "unit_cost": item.unit_cost, "total_value": item.total_value,
        "reason": item.reason, "credit_note_no": item.credit_note_no, "status": item.status,
        "return_date": item.return_date.isoformat() if item.return_date else None,
        "notes": item.notes,
    }


@router.get("")
def list_purchase_returns(
    ctx: ClientContext = Depends(require_permission("purchase.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    try:
        query = t.query(PurchaseReturn)
        query = scope.apply(query, PurchaseReturn.branch_id)
        rows = query.order_by(PurchaseReturn.id.desc()).all()
        return {"success": True, "returns": [_preturn(item) for item in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")


@router.post("")
def add_purchase_return(
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.return")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        batch_id = data.get("batch_id")
        quantity = int(data.get("quantity") or 0)
        if not batch_id:
            raise HTTPException(status_code=400, detail="Select a batch to return.")
        if quantity <= 0:
            raise HTTPException(status_code=400, detail="Quantity must be > 0.")

        lock_shop_for_stock(db, t.client_id)   # S4c: desktop modes only; before the batch / product locks, like billing
        batch = t.query(ProductBatch).filter_by(id=int(batch_id)).with_for_update().first()
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found.")
        assert_branch_access(db, ctx, batch.branch_id)
        rb = batch.branch_id or ensure_default_branch(db, t.client_id).id   # D38: the batch's branch loses the units
        if quantity > batch.qty_remaining:
            raise HTTPException(
                status_code=400,
                detail=f"Only {batch.qty_remaining} unit(s) left in batch '{batch.batch_no}'.",
            )

        product = t.query(Product).filter_by(id=batch.product_id).with_for_update().first()
        if not product:
            raise HTTPException(status_code=404, detail="Product not found.")

        reason = (data.get("reason") or "Near Expiry").strip()
        if reason not in PurchaseReturn.REASONS:
            reason = "Other"
        unit_cost = batch.purchase_price or 0
        total_value = round(float(unit_cost or 0) * quantity, 2)
        item = t.create(
            PurchaseReturn,
            batch_id=batch.id, product_id=product.id, product_name=product.name,
            batch_no=batch.batch_no, expiry_date=batch.expiry_date, supplier_id=batch.supplier_id,
            quantity=quantity, unit_cost=unit_cost, total_value=total_value, reason=reason,
            credit_note_no=(data.get("credit_note_no") or "").strip() or None,
            status="pending", return_date=date.today(), notes=(data.get("notes") or "").strip(),
            branch_id=rb,
        )
        batch.qty_remaining -= quantity
        bs.change(db, t.client_id, product, rb, -quantity)
        log_tenant_action(
            db, ctx, request, "purchase.return",
            f"Returned {quantity} x '{product.name}' (batch {batch.batch_no}) to supplier — {reason}",
        )
        db.commit()
        return {"success": True, "id": item.id, "message": "Return logged & stock updated."}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")


@router.put("/{rid:int}")
def update_purchase_return(
    rid: int,
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.return")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        item = t.query(PurchaseReturn).filter_by(id=rid).first()
        if not item:
            raise HTTPException(status_code=404, detail="Return not found.")
        if "credit_note_no" in data:
            item.credit_note_no = (data.get("credit_note_no") or "").strip() or None
        if data.get("mark_credited"):
            item.status = "credited"

        log_tenant_action(
            db, ctx, request, "purchase.return",
            f"Updated return #{item.id} for '{item.product_name}' (status={item.status})",
        )
        db.commit()
        return {"success": True, "message": "Return updated."}
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")