"""
Batch helpers shared by several routers (port of app/client/routes.py in billing_app_full).

Step 4e ports `get_or_create_batch` (Flask L88; used by the single purchase L805 and the bulk purchase L1014).
Step 4i adds `consume_batches_fefo` (Flask L133; used by `POST /api/sales`).

Flask used `scoped()` / `create_for_tenant()` / `db.session`; here the tenant + session travel together in the
`TenantScope` (same pattern as core/shop.py).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import case, or_

from app.core.branches import ensure_default_branch
from app.core.tenancy import TenantScope
from app.models.business import ProductBatch


def _batch(batch: ProductBatch) -> dict:
    """Flask `_batch` (routes.py L167): the public product-batch JSON shape."""
    return {
        "id": batch.id, "product_id": batch.product_id, "supplier_id": batch.supplier_id,
        "batch_no": batch.batch_no,
        "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
        "mrp": batch.mrp, "purchase_price": batch.purchase_price, "gst_percent": batch.gst_percent,
        "hsn_code": batch.hsn_code, "qty_received": batch.qty_received, "qty_remaining": batch.qty_remaining,
        "received_date": batch.received_date.isoformat() if batch.received_date else None,
    }


def _in_branch(t: TenantScope, branch_id):
    """Filter: batches held by `branch_id`; NULL-branch (legacy) batches count as the default branch's."""
    if branch_id is None:
        return None
    cond = ProductBatch.branch_id == branch_id
    if ensure_default_branch(t.db, t.client_id).id == branch_id:
        cond = or_(cond, ProductBatch.branch_id.is_(None))
    return cond


def _now():
    """Flask `_now()` (routes.py L55): timezone-aware UTC. Tests monkeypatch this to pin the placeholder batch number."""
    return datetime.now(timezone.utc)


def get_or_create_batch(t: TenantScope, prod, *, batch_no=None, expiry_date=None, mrp=None,
                        purchase_price=None, gst_percent=None, hsn_code=None,
                        supplier_id=None, qty=0, received_date=None, branch_id=None):
    """
    Finds the existing batch for this product+batch_no (per-tenant), or creates a new one. Always adds `qty` to
    both qty_received and qty_remaining. batch_no is never left blank — a purchase without one gets the placeholder
    `NB-<product id>-<YYYYMMDD of today, UTC>`, so every unit of stock is traceable to *some* batch (Flask docstring).

    Copied statement by statement from Flask `get_or_create_batch`:
      * new batch: purchase_price / gst_percent fall back to 0 when falsy; received_date falls back to `date.today()`
        (server-local date, while the placeholder number uses the UTC date — same mix as Flask).
      * existing batch (top-up): expiry only fills a *blank* expiry; `mrp` and `gst_percent` overwrite whenever they
        are not None (so a gst_percent of 0 overwrites); `purchase_price`, `hsn_code`, `supplier_id` overwrite only when truthy.
    """
    resolved_batch_no = (batch_no or "").strip()
    if not resolved_batch_no:
        resolved_batch_no = f"NB-{prod.id}-{_now().strftime('%Y%m%d')}"

    where = _in_branch(t, branch_id)
    q = t.query(ProductBatch).filter_by(product_id=prod.id, batch_no=resolved_batch_no)
    batch = (q.filter(where) if where is not None else q).first()
    if not batch:
        batch = t.create(
            ProductBatch,
            product_id=prod.id, supplier_id=supplier_id,
            batch_no=resolved_batch_no, expiry_date=expiry_date,
            mrp=mrp, purchase_price=purchase_price or 0,
            gst_percent=gst_percent or 0, hsn_code=hsn_code,
            qty_received=0, qty_remaining=0,
            received_date=received_date or date.today(),
            branch_id=branch_id,
        )
        t.db.flush()
    else:
        # Keep the batch's reference info fresh on repeat top-ups.
        if expiry_date and not batch.expiry_date:
            batch.expiry_date = expiry_date
        if mrp is not None:
            batch.mrp = mrp
        if purchase_price:
            batch.purchase_price = purchase_price
        if gst_percent is not None:
            batch.gst_percent = gst_percent
        if hsn_code:
            batch.hsn_code = hsn_code
        if supplier_id:
            batch.supplier_id = supplier_id

    batch.qty_received = (batch.qty_received or 0) + qty
    batch.qty_remaining = (batch.qty_remaining or 0) + qty
    return batch


def consume_batches_fefo(t: TenantScope, prod, qty_needed, branch_id=None):
    """
    Deducts qty_needed from this product's batches, earliest expiry first (NULL expiry last, then lowest id), and
    returns the list of (batch, qty_taken) pairs consumed. Batches are row-locked (`FOR UPDATE`; a no-op on SQLite).
    If batch-tracked stock runs short (legacy stock predating batches) the remainder comes back as `(None, rest)` —
    billing must never fail over this (Flask docstring, routes.py L133).
    """
    where = _in_branch(t, branch_id)   # D38: FEFO only inside the selling branch (None = whole shop, old behaviour)
    batches = (
        t.query(ProductBatch)
        .filter(ProductBatch.product_id == prod.id, ProductBatch.qty_remaining > 0, *([where] if where is not None else []))
        .order_by(
            case((ProductBatch.expiry_date.is_(None), 1), else_=0),
            ProductBatch.expiry_date.asc(),
            ProductBatch.id.asc(),
        )
        .with_for_update()
        .all()
    )
    consumed = []
    remaining = qty_needed
    for batch in batches:
        if remaining <= 0:
            break
        take = min(batch.qty_remaining, remaining)
        batch.qty_remaining -= take
        remaining -= take
        consumed.append((batch, take))
    if remaining > 0:
        consumed.append((None, remaining))
    return consumed
