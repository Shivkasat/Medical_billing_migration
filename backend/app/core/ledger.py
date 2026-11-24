"""Inventory ledger (S5a, ADR D4): an append-only list of signed stock movements that reproduces the three stock counters.

            ledger sum per product            == products.stock_qty
            ledger sum per (product, branch)  == branch_stock.qty
            ledger sum per batch              == product_batches.qty_remaining

HOW IT IS WRITTEN. The counters stay the primary data in S5a (nothing existing changes). Instead of touching every stock-changing code path (sales, refunds,
sale edits, purchases, purchase edits, returns, transfers, product edits, backup import ...) the movement is captured where ALL of them end: the SQLAlchemy
session. Right after each flush, in the SAME transaction, the change of every counter becomes ledger rows, so no path can be forgotten and a rollback
removes the movement together with the business rows. A path that bypasses the ORM (raw SQL, bulk update) leaves the ledger behind: the integrity check
below reports exactly that, which is its purpose.

The rows are written once per COMMIT (before_commit), in the same transaction, from the final counters.

ENABLED only in desktop modes (single, lan_server, sync) or with MEDVERSE_LEDGER=1. The cloud product keeps its tables empty and its behaviour unchanged until S5b.

`reconcile_opening()` writes 'opening' rows for the difference between counters and ledger (first run = the opening balance; later = backup import, counters edited
outside the ORM, the day the cloud enables the ledger). It is idempotent. Migration 0025 calls it.
"""
from __future__ import annotations

import os
import uuid
from collections import defaultdict
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy import event, func, insert, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session, attributes

from app.config import settings

CHUNK = 5000


def enabled() -> bool:
    return settings.is_desktop or os.environ.get("MEDVERSE_LEDGER") == "1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ───────────────────────── capture (after every flush) ─────────────────────────

def _reason(session: Session):
    """(reason, source_type, source_uuid) from the documents that are part of this flush."""
    from app.models.business import Product, Purchase, PurchaseBill, PurchaseReturn, Sale, SaleItem
    from app.models.branch import StockTransfer

    new, dirty, deleted = list(session.new), list(session.dirty), list(session.deleted)
    for o in new:
        if isinstance(o, Sale):
            return ("refund", "refund", o.sync_uuid) if str(o.invoice_no or "").startswith("REF-") else ("sale", "sale", o.sync_uuid)
    for cls, reason, st in ((PurchaseReturn, "purchase_return", "purchase_return"), (StockTransfer, "transfer", "stock_transfer")):
        for o in new:
            if isinstance(o, cls):
                return (reason, st, o.sync_uuid)
    for o in new:
        if isinstance(o, (Purchase, PurchaseBill)):
            return ("purchase", "purchase", o.sync_uuid)
    if any(isinstance(o, (Sale, SaleItem)) for o in dirty + deleted + new):
        sale = next((o for o in dirty + deleted if isinstance(o, Sale)), None)
        return ("adjustment", "sale_edit", getattr(sale, "sync_uuid", None))
    if any(isinstance(o, Purchase) for o in dirty + deleted):
        p = next(o for o in dirty + deleted if isinstance(o, Purchase))
        return ("adjustment", "purchase_edit", p.sync_uuid)
    for o in new:
        if isinstance(o, Product):
            return ("opening", "product", o.sync_uuid)
    return ("adjustment", "stock_edit", None)


_RANK = {"sale": 5, "refund": 5, "purchase": 5, "purchase_return": 5, "transfer": 5, "sale_edit": 3, "purchase_edit": 3, "opening": 2}


def note_flush(session: Session) -> None:
    """After EVERY flush only remember what was touched (no SQL): the movements are written once per commit, from the final counters, so a request that
    creates a batch, then fills it, then mirrors the branch row leaves clean rows instead of a +50 / -50 trail."""
    from app.models.branch import BranchStock
    from app.models.business import Product, ProductBatch

    st = session.info.setdefault("_ledger", {"products": defaultdict(set), "reason": None})
    for o in list(session.new) + list(session.dirty) + list(session.deleted):
        if isinstance(o, Product):
            if o.id is not None:
                st["products"][o.client_id].add(o.id)
        elif isinstance(o, (BranchStock, ProductBatch)) and o.product_id is not None:
            st["products"][o.client_id].add(o.product_id)
    r = _reason(session)
    cur = st["reason"]
    if cur is None or _RANK.get(r[1] if r[1] in _RANK else r[0], 1) > _RANK.get(cur[1] if cur[1] in _RANK else cur[0], 1):
        st["reason"] = r


def write_movements(session: Session) -> None:
    """Before the commit: flush, then turn what was touched into ledger rows (`counter now - ledger sum`, not attribute history, so lazily created branch rows
    that merely mirror existing stock, direct edits of stock_qty and other legacy quirks give exactly the right rows and never a double count)."""
    session.flush()                                            # pending changes go out first (this also feeds note_flush)
    st = session.info.pop("_ledger", None)
    if not st or not st["products"]:
        return
    conn = session.connection()
    for client_id, pids in st["products"].items():
        reconcile_opening(conn, client_id, sorted(pids), reason=st["reason"] or ("adjustment", "stock_edit", None))


COUNTER_COLUMNS = frozenset({"stock_qty", "latest_batch_no", "latest_expiry_date", "qty_remaining"})        # derived caches (app/sync/schema.py DERIVED_ONLY)


def bump_versions(session: Session) -> None:
    """row_version / updated_at of a changed master row (per-field merge in S5c needs them). Runs before the flush so they go out in the same UPDATE."""
    from app.models import sync as s

    masters = tuple(m.class_ for m in s.Base.registry.mappers if m.local_table.name in s.SYNC_MASTER_TABLES)
    for o in list(session.dirty):
        if isinstance(o, masters) and session.is_modified(o, include_collections=False):
            h_rv, h_ua = attributes.get_history(o, "row_version"), attributes.get_history(o, "updated_at") if hasattr(o, "updated_at") else None
            if h_rv.has_changes() or (h_ua is not None and h_ua.has_changes()):
                continue                                       # the code itself set them
            if not any(a.history.has_changes() and a.key in o.__table__.c and a.key not in COUNTER_COLUMNS for a in sa_inspect(o).attrs):
                continue                                       # S5d: a change of ONLY the derived stock counters is not an edit (no event, no new version): row_version counts edits, so a delete / update built on it is comparable
            o.row_version = int(o.row_version or 1) + 1
            if hasattr(o, "updated_at"):
                o.updated_at = _now()


@event.listens_for(Session, "before_flush")
def _before_flush(session, flush_context, instances):
    if enabled() and not session.info.get("sync_applying"):         # S5c: a remote row keeps the row_version / updated_at it arrived with
        bump_versions(session)


@event.listens_for(Session, "after_flush")
def _after_flush(session, flush_context):
    if enabled() and not session.info.get("sync_applying"):         # S5c: while remote events are applied the sync code recomputes the counters FROM the ledger itself
        note_flush(session)


@event.listens_for(Session, "before_commit")
def _before_commit(session):
    if enabled() and not session.info.get("sync_applying") and (session.info.get("_ledger") or session.new or session.dirty or session.deleted):
        write_movements(session)                                # changes not flushed yet are flushed inside, which also records them


@event.listens_for(Session, "after_soft_rollback")
def _after_rollback(session, previous_transaction):
    session.info.pop("_ledger", None)                           # a rolled-back request leaves no movement


# ───────────────────────── integrity check ─────────────────────────

def integrity(db: Session, client_id: int) -> dict:
    """Counters against the ledger. {"ok", "checked", "products": [...], "batches": [...], "branches": [...]} (lists hold the mismatches)."""
    from app.models.branch import BranchStock
    from app.models.business import Product, ProductBatch
    from app.models.sync import InventoryMovement as M

    def sums(*cols):
        return {tuple(r[:-1]) if len(r) > 2 else r[0]: int(r[-1]) for r in db.query(*cols, func.coalesce(func.sum(M.qty_delta), 0)).filter(M.client_id == client_id).group_by(*cols).all()}

    by_product = sums(M.product_id)
    by_batch = {k: v for k, v in sums(M.batch_id).items() if k is not None}
    by_branch = sums(M.product_id, M.branch_id)
    bad_products = [{"product_id": pid, "name": name, "counter": int(q or 0), "ledger": by_product.get(pid, 0)}
                    for pid, name, q in db.query(Product.id, Product.name, Product.stock_qty).filter(Product.client_id == client_id).all() if int(q or 0) != by_product.get(pid, 0)]
    bad_batches = [{"batch_id": bid, "product_id": pid, "counter": int(q or 0), "ledger": by_batch.get(bid, 0)}
                   for bid, pid, q in db.query(ProductBatch.id, ProductBatch.product_id, ProductBatch.qty_remaining).filter(ProductBatch.client_id == client_id).all()
                   if int(q or 0) != by_batch.get(bid, 0)]
    bad_branches = [{"product_id": pid, "branch_id": br, "counter": int(q or 0), "ledger": by_branch.get((pid, br), 0)}
                    for pid, br, q in db.query(BranchStock.product_id, BranchStock.branch_id, BranchStock.qty).filter(BranchStock.client_id == client_id).all()
                    if int(q or 0) != by_branch.get((pid, br), 0)]
    return {"ok": not (bad_products or bad_batches or bad_branches), "checked": {"products": len(by_product), "batches": len(by_batch), "branches": len(by_branch)},
            "products": bad_products, "batches": bad_batches, "branches": bad_branches}


# ───────────────────────── opening balance / reconcile (Core, usable from a migration) ─────────────────────────

_m = sa.table("inventory_movements", sa.column("movement_uuid", sa.Uuid()), sa.column("client_id"), sa.column("product_id"), sa.column("batch_id"), sa.column("branch_id"),
              sa.column("qty_delta"), sa.column("reason"), sa.column("source_type"), sa.column("source_uuid", sa.Uuid()), sa.column("created_at", sa.DateTime(timezone=True)), sa.column("note"))
_products = sa.table("products", sa.column("id"), sa.column("client_id"), sa.column("stock_qty"))
_batches = sa.table("product_batches", sa.column("id"), sa.column("client_id"), sa.column("product_id"), sa.column("branch_id"), sa.column("qty_remaining"))
_bstock = sa.table("branch_stock", sa.column("client_id"), sa.column("product_id"), sa.column("branch_id"), sa.column("qty"))
_branches = sa.table("branches", sa.column("id"), sa.column("client_id"), sa.column("is_default"))


def reconcile_opening(conn: sa.engine.Connection, client_id: int | None = None, product_ids: list[int] | None = None,
                      reason: tuple = ("opening", "reconcile", None)) -> dict:
    """Insert movements for every difference between the counters and the ledger (all products, or only `product_ids`). Returns counts. Idempotent: a second
    run inserts nothing. `reason` = (reason, source_type, source_uuid); the default is the opening balance."""
    def where(t):
        w = [t.c.client_id == client_id] if client_id is not None else []
        if product_ids is not None and t is not _branches:
            w.append((t.c.id if t is _products else t.c.product_id).in_(list(product_ids) or [0]))
        return w
    r_reason, r_type, r_uuid = reason
    default = {}
    for cid, bid, is_def in conn.execute(select(_branches.c.client_id, _branches.c.id, _branches.c.is_default).where(*where(_branches)).order_by(_branches.c.id)).all():
        if cid not in default or is_def:
            default[cid] = bid
    now = _now()
    out = {"batch_rows": 0, "untracked_rows": 0, "residual_rows": 0}
    pending: list[dict] = []

    def flush():
        nonlocal pending
        if pending:
            conn.execute(insert(_m), pending)
            pending = []

    def add(cid, pid, branch, batch, qty, kind):
        pending.append({"movement_uuid": uuid.uuid4(), "client_id": cid, "product_id": pid, "batch_id": batch, "branch_id": branch, "qty_delta": qty, "reason": r_reason,
                        "source_type": r_type, "source_uuid": r_uuid, "created_at": now, "note": None})
        out[kind] += 1
        if len(pending) >= CHUNK:
            flush()

    # 1) batches: counter vs ledger sum per batch
    led_b = dict(conn.execute(select(_m.c.batch_id, func.sum(_m.c.qty_delta)).where(_m.c.batch_id.isnot(None), *where(_m)).group_by(_m.c.batch_id)).all())
    bsum: dict[tuple, int] = defaultdict(int)                           # (client, product, branch) -> sum of batch counters
    for bid, cid, pid, br, q in conn.execute(select(_batches.c.id, _batches.c.client_id, _batches.c.product_id, _batches.c.branch_id, _batches.c.qty_remaining).where(*where(_batches))).yield_per(20000):
        q, branch = int(q or 0), br or default.get(cid)
        bsum[(cid, pid, branch)] += q
        diff = q - int(led_b.get(bid) or 0)
        if diff:
            add(cid, pid, branch, bid, diff, "batch_rows")
    # 2) stock not tracked by a batch: branch counter - batch counters vs ledger rows without a batch
    led_u = {(c, p, b): int(v) for c, p, b, v in conn.execute(select(_m.c.client_id, _m.c.product_id, _m.c.branch_id, func.sum(_m.c.qty_delta))
                                                               .where(_m.c.batch_id.is_(None), *where(_m)).group_by(_m.c.client_id, _m.c.product_id, _m.c.branch_id)).all()}
    branch_counter: dict[tuple, int] = {}
    has_rows: set = set()
    for cid, pid, br, q in conn.execute(select(_bstock.c.client_id, _bstock.c.product_id, _bstock.c.branch_id, _bstock.c.qty).where(*where(_bstock))).yield_per(20000):
        branch_counter[(cid, pid, br)] = int(q or 0)
        has_rows.add((cid, pid))
    stock = {(cid, pid): int(q or 0) for cid, pid, q in conn.execute(select(_products.c.client_id, _products.c.id, _products.c.stock_qty).where(*where(_products))).yield_per(20000)}
    for (cid, pid), total in stock.items():
        if (cid, pid) not in has_rows:                                  # no branch rows: the whole stock is the default branch's (core/branch_stock.py rule)
            branch_counter[(cid, pid, default.get(cid))] = total
    seen = set()
    for (cid, pid, br), counter in branch_counter.items():
        seen.add((cid, pid, br))
        untracked = counter - bsum.get((cid, pid, br), 0)
        diff = untracked - led_u.get((cid, pid, br), 0)
        if diff:
            add(cid, pid, br, None, diff, "untracked_rows")
    for key, v in led_u.items():                                        # ledger rows at a place the counters no longer know
        if key not in seen and v and (key[0], key[1]) in stock:
            add(key[0], key[1], key[2], None, -v, "untracked_rows")
    flush()
    # 3) the shop total itself: stock_qty vs the ledger sum per product (counters that disagree with each other are kept visible, not hidden)
    led_p = {(c, p): int(v) for c, p, v in conn.execute(select(_m.c.client_id, _m.c.product_id, func.sum(_m.c.qty_delta)).where(*where(_m)).group_by(_m.c.client_id, _m.c.product_id)).all()}
    for (cid, pid), total in stock.items():
        diff = total - led_p.get((cid, pid), 0)
        if diff:
            add(cid, pid, default.get(cid), None, diff, "residual_rows")
    flush()
    return out
