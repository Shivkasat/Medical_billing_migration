"""Client product-batch lookup (Step 4f; Flask `api_get_product_batches`, routes.py L1070)."""
from fastapi import APIRouter, Depends, HTTPException

from typing import Optional

from app.core.batches import _batch
from app.core.branches import Scope, branch_scope
from app.core.deps import ClientContext, get_tenant, require_client
from app.core.tenancy import TenantScope
from app.models.business import Product, ProductBatch

router = APIRouter(prefix="/api/products", tags=["batches"])


@router.get("/{pid:int}/batches")
def get_product_batches(
    pid: int,
    all: str = "",
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D39
):
    product = t.query(Product).filter_by(id=pid).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    query = t.query(ProductBatch).filter_by(product_id=pid)
    query = scope.apply(query, ProductBatch.branch_id)
    if all != "1":
        query = query.filter(ProductBatch.qty_remaining > 0)
    rows = query.order_by(
        ProductBatch.expiry_date.is_(None),
        ProductBatch.expiry_date.asc(),
    ).all()
    return {"success": True, "batches": [_batch(batch) for batch in rows]}