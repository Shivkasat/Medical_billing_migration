"""
Branch-wise stock (D38, migration 0015).

  * `products.stock_qty`  = SHOP-WIDE total (unchanged meaning; dashboard / reports / old readers keep working).
  * `branch_stock.qty`    = units of the product held by ONE branch. Invariant: sum over branches == products.stock_qty.
  * `product_batches.branch_id` = which branch physically holds that batch (FEFO runs inside one branch only).

Every code path that used to do `prod.stock_qty += / -= n` now calls `change()` here, which moves the branch row AND the
shop total together. Reads (`available`, `qty_map`) never write.

Compatibility rules (so shops that never add a second branch behave exactly as before):
  * Shop with ONE branch: that branch's quantity IS `products.stock_qty` (read directly, and re-synced on every change),
    so a direct edit of stock_qty or an old code path can never make the branch number drift.
  * A product that has no branch_stock rows yet (created before 0015 / by an old path) is treated as held by the DEFAULT
    branch; its rows are created the first time its stock changes.
  * A batch with branch_id NULL belongs to the default branch.
"""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.branches import Scope, ensure_default_branch
from app.models.branch import Branch, BranchStock
from app.models.business import Product


def _single_branch(db: Session, client_id: int) -> bool:
    return db.query(Branch.id).filter_by(client_id=client_id).count() <= 1


def qty_map(db: Session, client_id: int, product_ids, branch_id: int | None) -> dict[int, int]:
    """Units each product has in `branch_id` (None = default branch). Read only."""
    ids = list(product_ids)
    if not ids:
        return {}
    default_id = ensure_default_branch(db, client_id).id
    bid = branch_id or default_id
    total = dict(db.query(Product.id, Product.stock_qty).filter(Product.client_id == client_id, Product.id.in_(ids)).all())
    if _single_branch(db, client_id):
        return {pid: int(total.get(pid) or 0) for pid in ids}
    rows = db.query(BranchStock.product_id, BranchStock.branch_id, BranchStock.qty).filter(
        BranchStock.client_id == client_id, BranchStock.product_id.in_(ids)).all()
    has_rows = {r[0] for r in rows}
    mine = {r[0]: int(r[2] or 0) for r in rows if r[1] == bid}
    out = {}
    for pid in ids:
        if pid not in has_rows:
            out[pid] = int(total.get(pid) or 0) if bid == default_id else 0
        else:
            out[pid] = mine.get(pid, 0)
    return out


def available(db: Session, client_id: int, prod: Product, branch_id: int | None) -> int:
    return qty_map(db, client_id, [prod.id], branch_id).get(prod.id, 0)


def _ensure_rows(db: Session, client_id: int, prod: Product) -> None:
    default_id = ensure_default_branch(db, client_id).id
    rows = db.query(BranchStock).filter_by(client_id=client_id, product_id=prod.id).all()
    if not rows:
        db.add(BranchStock(client_id=client_id, product_id=prod.id, branch_id=default_id, qty=int(prod.stock_qty or 0)))
        db.flush()
    elif _single_branch(db, client_id) and len(rows) == 1 and rows[0].qty != (prod.stock_qty or 0):
        rows[0].qty = int(prod.stock_qty or 0)   # single-branch shop: the shop total is the truth
        db.flush()


def change(db: Session, client_id: int, prod: Product, branch_id: int | None, delta: int) -> None:
    """Add `delta` (may be negative) to this branch AND to the shop total. Callers check availability first."""
    if not delta:
        return
    bid = branch_id or ensure_default_branch(db, client_id).id
    _ensure_rows(db, client_id, prod)
    row = (db.query(BranchStock).filter_by(client_id=client_id, product_id=prod.id, branch_id=bid)
           .with_for_update().first())
    if row is None:
        row = BranchStock(client_id=client_id, product_id=prod.id, branch_id=bid, qty=0)
        db.add(row)
    row.qty = int(row.qty or 0) + int(delta)
    prod.stock_qty = int(prod.stock_qty or 0) + int(delta)


def drop_product_rows(db: Session, client_id: int, product_ids=None) -> None:
    q = db.query(BranchStock).filter(BranchStock.client_id == client_id)
    if product_ids is not None:
        q = q.filter(BranchStock.product_id.in_(list(product_ids) or [0]))
    q.delete(synchronize_session=False)


def mismatches(db: Session, client_id: int) -> list[dict]:
    """Products whose branch rows do not add up to the shop total (should always be empty)."""
    sums = dict(db.query(BranchStock.product_id, func.coalesce(func.sum(BranchStock.qty), 0))
                .filter(BranchStock.client_id == client_id).group_by(BranchStock.product_id).all())
    out = []
    for pid, name, total in db.query(Product.id, Product.name, Product.stock_qty).filter(Product.client_id == client_id).all():
        if pid in sums and int(sums[pid]) != int(total or 0):
            out.append({"product_id": pid, "name": name, "shop_total": int(total or 0), "branches_total": int(sums[pid])})
    return out


def scope_qty(db: Session, client_id: int, scope: Scope, product_ids=None) -> dict[int, int]:
    """Units per product over the branches of `scope` (None = every branch = the shop total). Read only."""
    q = db.query(Product.id, Product.stock_qty).filter(Product.client_id == client_id)
    if product_ids is not None:
        q = q.filter(Product.id.in_(list(product_ids) or [0]))
    rows = q.all()
    if scope.ids is None:
        return {pid: int(total or 0) for pid, total in rows}
    ids = [pid for pid, _ in rows]
    out = {pid: 0 for pid in ids}
    for bid in scope.ids:
        for pid, n in qty_map(db, client_id, ids, bid).items():
            out[pid] += n
    return out
