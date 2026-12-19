"""Consistency checks and repairs (S5d, R6 R7 R8): duplicate detector, sweep for rows written outside the ORM, ledger-vs-counters check, parked movements.
Everything here REPORTS or ADDS (emits missing events, fills missing numbers); nothing deletes or rewrites business data."""
from __future__ import annotations

import json
import uuid
from collections import defaultdict

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.business import Product, ProductBatch, Sale
from app.models.branch import BranchStock
from app.models.sync import InventoryMovement as M, SyncInbox, SyncOutbox, display_of
from app.sync import capture, snapshot
from app.sync import schema as S

INC = {"include_voided": True}


def find_duplicates(db: Session) -> dict:
    """The same invoice twice / the same movement twice. A report only: a duplicate is never deleted automatically (no silent data loss, D15)."""
    by_no: dict[str, list[Sale]] = defaultdict(list)
    for s in db.execute(select(Sale), execution_options=INC).scalars():
        by_no[s.display_invoice_no or s.invoice_no].append(s)
    invoices = []
    for no, rows in sorted(by_no.items()):
        if len(rows) < 2:
            continue
        sig = {(r.customer_name, r.customer_phone, r.sale_date, round(float(r.grand_total or 0), 2), round(float(r.subtotal or 0), 2), r.branch_id, r.payment_mode) for r in rows}
        invoices.append({"display_invoice_no": no, "kind": "probable_duplicate_document" if len(sig) == 1 else "legacy_number_clash", "count": len(rows),
                         "sale_uuids": [str(r.sync_uuid) for r in rows], "invoice_keys": [r.invoice_no for r in rows]})
    dup = db.execute(select(M.source_uuid, M.product_id, M.batch_id, M.branch_id, M.qty_delta, M.reason, func.count()).where(M.source_uuid.isnot(None))
                     .group_by(M.source_uuid, M.product_id, M.batch_id, M.branch_id, M.qty_delta, M.reason).having(func.count() > 1)).all()
    movements = [{"source_uuid": str(r[0]), "product_id": r[1], "batch_id": r[2], "branch_id": r[3], "qty_delta": r[4], "reason": r[5], "count": r[6]} for r in dup]
    return {"invoices": invoices, "movements": movements}


# ───────────────────────── S5d-9 / R7: rows written outside the ORM ─────────────────────────
def _covered(db: Session) -> set:
    """sync uuids that already have an event (outbox) or that arrived from the server (applied master upserts, aliases)."""
    cov = set(db.execute(select(SyncOutbox.entity_uuid).where(SyncOutbox.entity_uuid.isnot(None))).scalars())
    for (p,) in db.execute(select(SyncInbox.payload).where(SyncInbox.event_type.like("%.upserted"))).all():
        try:
            d = (json.loads(p).get("payload") or {}).get("row") or {}
            if d.get("sync_uuid"):
                cov.add(uuid.UUID(d["sync_uuid"]))
        except (ValueError, TypeError):
            continue
    for v in json.loads(capture.get_state(db, "alias", "{}") or "{}").values():
        cov.add(uuid.UUID(v))
    return cov


def sweep(db: Session, client_id: int) -> dict:
    """Find rows that exist locally but never produced an event (raw SQL, an import script, a repair) and publish them with DETERMINISTIC event ids (a second sweep
    finds nothing new and a crash in the middle repeats the same ids). Adds events and fills a missing display number; never edits or deletes business data.
    Documents of other devices are skipped by their device_id; masters that came from the server are skipped by the inbox / alias record."""
    own = capture.device_info(db).device_id
    lk = capture.Lookup(db)
    cov = _covered(db)
    found = {"masters": 0, "documents": 0, "movements": 0, "display_numbers_filled": 0}
    db.info["sync_applying"] = True                                    # the sweep writes the outbox itself; the session hooks must not add copies
    try:
        for table in snapshot.MASTER_ORDER:
            cls = S.model_for(table)
            for o in db.execute(select(cls).where(cls.client_id == client_id).order_by(cls.id)).scalars():
                if o.sync_uuid in cov:
                    continue
                snapshot._add(db, client_id, own, "sweep-master", f"{table}:{o.sync_uuid}", f"{S.MASTERS[table]}.upserted", S.MASTERS[table], o.sync_uuid, {"row": capture.row_dict(lk, o)})
                found["masters"] += 1
        for table, _k in snapshot.DOC_ORDER:
            cls = S.model_for(table)
            q = select(cls).where(cls.client_id == client_id, (cls.device_id.is_(None)) | (cls.device_id == own)).order_by(cls.id)
            if table == "purchases":
                q = q.where(cls.bill_id.is_(None))
            for o in db.execute(q, execution_options=INC).scalars():
                if o.sync_uuid in cov:
                    continue
                if table == "sales" and not o.display_invoice_no:
                    db.execute(update(Sale).where(Sale.id == o.id).values(display_invoice_no=display_of(o.invoice_no)).execution_options(synchronize_session=False))
                    db.refresh(o)
                    found["display_numbers_filled"] += 1
                ev, payload, et = snapshot.doc_event(db, lk, table, o)
                snapshot._add(db, client_id, own, "sweep-doc", f"{table}:{o.sync_uuid}", ev, et, o.sync_uuid, payload)
                found["documents"] += 1
        wm = int(capture.get_state(db, f"movements_wm:{client_id}", 0) or 0)
        rows = db.execute(select(M).where(M.client_id == client_id, M.id > wm, (M.device_id.is_(None)) | (M.device_id == own)).order_by(M.id)).scalars().all()
        for i in range(0, len(rows), 1000):
            chunk = rows[i:i + 1000]
            moves = [{"movement_uuid": str(m.movement_uuid), "product_uuid": str(lk.uuid_of("products", m.product_id, m.client_id)), "batch_uuid": (str(lk.uuid_of("product_batches", m.batch_id, m.client_id)) if m.batch_id else None),
                      "branch_uuid": (str(lk.uuid_of("branches", m.branch_id, m.client_id)) if m.branch_id else None), "qty_delta": int(m.qty_delta), "reason": m.reason, "source_type": m.source_type,
                      "source_uuid": str(m.source_uuid) if m.source_uuid else None} for m in chunk]
            snapshot._add(db, client_id, own, "sweep-moves", f"{chunk[0].id}-{chunk[-1].id}", "stock.adjusted", "stock", None, {"movements": moves, "snapshot": True})
            found["movements"] += len(chunk)
        if rows:
            db.execute(update(M).where(M.id.in_([r.id for r in rows]), M.device_id.is_(None)).values(device_id=own))
            capture.set_state(db, f"movements_wm:{client_id}", max(r.id for r in rows))
        capture.set_state(db, "sweep_last", json.dumps(found))
        capture.log_event(db, "warning" if any(found.values()) else "info", "sweep", json.dumps(found))
        db.flush()
        return found
    finally:
        db.info.pop("sync_applying", None)


# ───────────────────────── R6: ledger vs counters (daily) ─────────────────────────
def ledger_check(db: Session, client_id: int, *, fix: bool = False) -> dict:
    """The three stock counters must equal the sums of the ledger. REPORT (and a log line per finding); `fix=True` (owner action) rewrites the counters FROM the ledger
    (the ledger is the truth, D4) - never the other way round."""
    by_p = dict(db.execute(select(M.product_id, func.sum(M.qty_delta)).where(M.client_id == client_id).group_by(M.product_id)).all())
    by_b = dict(db.execute(select(M.batch_id, func.sum(M.qty_delta)).where(M.client_id == client_id, M.batch_id.isnot(None)).group_by(M.batch_id)).all())
    by_s = {(p, b): q for p, b, q in db.execute(select(M.product_id, M.branch_id, func.sum(M.qty_delta)).where(M.client_id == client_id, M.branch_id.isnot(None)).group_by(M.product_id, M.branch_id)).all()}
    bad = []
    for p in db.execute(select(Product).where(Product.client_id == client_id)).scalars():
        if int(p.stock_qty or 0) != int(by_p.get(p.id) or 0):
            bad.append({"counter": "products.stock_qty", "id": p.id, "name": p.name, "counter_value": int(p.stock_qty or 0), "ledger": int(by_p.get(p.id) or 0)})
    for b in db.execute(select(ProductBatch).where(ProductBatch.client_id == client_id)).scalars():
        if int(b.qty_remaining or 0) != int(by_b.get(b.id) or 0):
            bad.append({"counter": "product_batches.qty_remaining", "id": b.id, "batch_no": b.batch_no, "counter_value": int(b.qty_remaining or 0), "ledger": int(by_b.get(b.id) or 0)})
    have = {(r.product_id, r.branch_id): int(r.qty or 0) for r in db.execute(select(BranchStock).where(BranchStock.client_id == client_id)).scalars()}
    for k in set(have) | set(by_s):
        if have.get(k, 0) != int(by_s.get(k) or 0):
            bad.append({"counter": "branch_stock.qty", "product_id": k[0], "branch_id": k[1], "counter_value": have.get(k, 0), "ledger": int(by_s.get(k) or 0)})
    res = {"mismatches": len(bad), "items": bad[:200], "fixed": False}
    for item in bad[:50]:
        capture.log_event(db, "error", "ledger_mismatch", json.dumps(item))
    if bad and fix:
        from app.sync import merge
        merge.recompute_all(db, client_id)
        res["fixed"] = True
        capture.log_event(db, "warning", "ledger_counters_rebuilt", f"{len(bad)} counters rewritten from the ledger")
    capture.set_state(db, "ledger_check_last", json.dumps({"mismatches": len(bad), "fixed": res["fixed"]}))
    db.flush()
    return res


# ───────────────────────── R8: parked movements / failed events ─────────────────────────
def repair_parked(db: Session, client_id: int) -> dict:
    """Events that failed (or wait for a row that never came) get one more try. Anything still stuck stays listed with its reason (status), never dropped."""
    from app.sync import apply as apply_mod
    n = db.execute(update(SyncInbox).where(SyncInbox.status == "failed").values(status="received", error=None).execution_options(synchronize_session=False)).rowcount
    counts = apply_mod.apply_pending(db, client_id)
    left = db.execute(select(SyncInbox.event_type, SyncInbox.event_uuid, SyncInbox.status, SyncInbox.error).where(SyncInbox.status.in_(("received", "failed"))).limit(100)).all()
    capture.log_event(db, "info", "repair_parked", json.dumps({"retried": n, **counts}))
    return {"retried": n, "counts": counts, "still_stuck": [{"event_type": r[0], "event_uuid": str(r[1]), "status": r[2], "reason": r[3]} for r in left]}
