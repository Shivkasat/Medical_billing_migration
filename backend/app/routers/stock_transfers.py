"""
Stock transfer between two branches of the SAME shop (D38).

    POST /api/stock-transfers   inventory.edit   {from_branch_id, to_branch_id, product_id, quantity, note?}
    GET  /api/stock-transfers   login            transfers (owner: all; others: those touching their branches)

Units leave the source branch FEFO (soonest expiry first, same helper as billing) and arrive in the destination branch
as the SAME batches (batch no, expiry, MRP, cost kept), so expiry tracking survives the move. The shop total
(`products.stock_qty`) does not change; both branch rows change in one transaction. The caller must be allowed on the
SOURCE branch (owner: any); the destination must be an active branch of the same shop. Audit row before commit.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core import branch_stock as bs
from app.core.audit import log_tenant_action
from app.core.batches import consume_batches_fefo, get_or_create_batch
from app.core.body import lenient_json
from app.core.branches import allowed_branch_ids, assert_branch_access
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.branch import Branch, StockTransfer
from app.models.business import Product, ProductBatch
from app.models.platform import Client

router = APIRouter(prefix="/api/stock-transfers", tags=["stock-transfers"])


def _int(v, label: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0 or v >= 2**31:
        raise HTTPException(status_code=400, detail=f"{label} is required.")
    return v


def _row(r: StockTransfer, names: dict[int, str]) -> dict:
    return {
        "id": r.id, "from_branch_id": r.from_branch_id, "from_branch": names.get(r.from_branch_id),
        "to_branch_id": r.to_branch_id, "to_branch": names.get(r.to_branch_id),
        "product_id": r.product_id, "product_name": r.product_name, "quantity": r.quantity,
        "note": r.note, "created_by": r.created_by, "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("")
def list_transfers(ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    q = t.query(StockTransfer)
    if not ctx.user.is_owner:
        mine = allowed_branch_ids(db, ctx.user)
        q = q.filter(or_(StockTransfer.from_branch_id.in_(mine or [0]), StockTransfer.to_branch_id.in_(mine or [0])))
    rows = q.order_by(StockTransfer.id.desc()).limit(200).all()
    names = {b.id: b.name for b in t.query(Branch).all()}
    return {"success": True, "transfers": [_row(r, names) for r in rows]}


@router.post("")
def create_transfer(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("inventory.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = data if isinstance(data, dict) else {}
    src_id = _int(data.get("from_branch_id"), "Source branch")
    dst_id = _int(data.get("to_branch_id"), "Destination branch")
    pid = _int(data.get("product_id"), "Product")
    qty = _int(data.get("quantity"), "Quantity")
    if qty > 1_000_000:
        raise HTTPException(status_code=400, detail="Quantity looks unrealistic.")
    if src_id == dst_id:
        raise HTTPException(status_code=400, detail="Choose two different branches.")
    note = data.get("note")
    note = note.strip()[:500] if isinstance(note, str) and note.strip() else None

    try:
        db.query(Client).filter_by(id=t.client_id).with_for_update().first()   # same lock order as billing (D25)
        src = t.query(Branch).filter_by(id=src_id).first()
        dst = t.query(Branch).filter_by(id=dst_id).first()
        if not src or not dst:
            raise HTTPException(status_code=404, detail="Branch not found.")
        assert_branch_access(db, ctx, src.id)
        if src.status != "active" or dst.status != "active":
            raise HTTPException(status_code=400, detail="Both branches must be active.")
        prod = t.query(Product).filter_by(id=pid).with_for_update().first()
        if not prod:
            raise HTTPException(status_code=404, detail="Product not found.")
        avail = bs.available(db, t.client_id, prod, src.id)
        if avail < qty:
            raise HTTPException(status_code=400, detail=f"Insufficient stock for '{prod.name}' in {src.name}. Available: {avail}")

        consumed = consume_batches_fefo(t, prod, qty, src.id)
        for batch, taken in consumed:
            if batch is None:   # untracked / legacy units: only the branch quantity moves
                continue
            get_or_create_batch(
                t, prod, batch_no=batch.batch_no, expiry_date=batch.expiry_date, mrp=batch.mrp,
                purchase_price=batch.purchase_price, gst_percent=batch.gst_percent, hsn_code=batch.hsn_code,
                supplier_id=batch.supplier_id, qty=taken, received_date=batch.received_date, branch_id=dst.id,
            )
        bs.change(db, t.client_id, prod, src.id, -qty)
        bs.change(db, t.client_id, prod, dst.id, qty)
        row = t.create(StockTransfer, from_branch_id=src.id, to_branch_id=dst.id, product_id=prod.id,
                       product_name=prod.name, quantity=qty, note=note, created_by=ctx.user.name or ctx.user.username)
        db.flush()
        log_tenant_action(db, ctx, request, "stock.transfer", f"Moved {qty} x '{prod.name}' from {src.name} to {dst.name}")
        db.commit()
        return {"success": True, "id": row.id, "message": f"{qty} x {prod.name} moved to {dst.name}."}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
