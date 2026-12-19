"""First-time snapshot (S5c, decision D14 A): a device that already holds data and is the FIRST device of its store on the sync server publishes everything it has,
so the next device starts from the same state:
  1. every master row as `<x>.upserted` (dependency order),
  2. every historical document (sales with items / payments, purchase bills with lines / payments, bill-less purchase lines, returns, transfers, expenses) WITHOUT movements,
  3. the WHOLE inventory ledger as `stock.adjusted` events (<= 1000 movements each, original reasons and source uuids kept).
The receiver recomputes the three counters from that ledger, so stock equals the origin exactly (including the opening balances written by migration 0025).
Event ids are deterministic (uuid5 of device + kind + row), so a snapshot interrupted by a crash and started again produces the SAME events and the server
acknowledges the ones it already has as duplicates. Progress is saved after every chunk (state `snapshot_progress`); `snapshot_done` closes it.
A device that JOINS a store whose log already has events does NOT publish its local data (that is the join flow of S5d); it only pulls.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.sync import InventoryMovement as M, SyncOutbox
from app.sync import capture
from app.sync import schema as S

NS = uuid.UUID("0b8a1d52-6c1e-4a57-b0a3-7f4d1f0c2e99")
CHUNK = 500
MASTER_ORDER = ["branches", "manufacturers", "suppliers", "product_categories", "products", "product_batches", "customers", "customer_contacts", "doctors"]
DOC_ORDER = [("sales", "sale"), ("purchase_bills", "bill"), ("purchases", "line"), ("purchase_returns", "row"), ("stock_transfers", "row"), ("expenses", "row")]


def done(db: Session) -> bool:
    return capture.get_state(db, "snapshot_done") is not None


def has_data(db: Session) -> bool:
    from app.models.business import Product, Sale
    return bool(db.execute(select(func.count()).select_from(Product)).scalar_one() or db.execute(select(func.count()).select_from(Sale)).scalar_one())


def _eid(own, kind: str, key) -> uuid.UUID:
    return uuid.uuid5(NS, f"{own}:{kind}:{key}")


def _add(db: Session, cid: int, own, kind: str, key, event_type: str, entity_type, entity_uuid, payload: dict) -> None:
    eid = _eid(own, kind, key)
    if db.execute(select(SyncOutbox.id).where(SyncOutbox.event_uuid == eid)).first():
        return
    payload["v"] = S.EVENT_SCHEMA_VERSION
    payload.setdefault("snapshot", True)                # a receiver that already has the document treats a snapshot repeat as expected, not as a duplicate (D16)
    db.add(SyncOutbox(client_id=cid, event_uuid=eid, device_id=own, event_type=event_type, entity_type=entity_type, entity_uuid=entity_uuid,
                      payload=json.dumps(payload, separators=(",", ":"), sort_keys=True)))


def doc_event(db: Session, lk, table: str, o) -> tuple[str, dict, str]:
    """(event type, payload, entity type) of one historical document: the same event the snapshot and the S5d sweep publish."""
    if table == "sales":
        ev = "sale.refunded" if str(o.invoice_no or "").startswith("REF-") else "sale.created"
        return ev, {"sale": {**capture.row_dict(lk, o), "paid_at_sale": capture._paid_at_sale(db, o)}, **capture._children(db, lk, o, "sales")}, "sale"
    if table == "purchase_bills":
        return "purchase.bill_created", {"bill": capture.row_dict(lk, o), **capture._children(db, lk, o, "purchase_bills")}, "purchase_bill"
    if table == "purchases":
        return "purchase.line_created", {"line": capture.row_dict(lk, o)}, "purchase"
    return S.SIMPLE_DOCS[table], {"row": capture.row_dict(lk, o)}, (table[:-1] if table != "expenses" else "expense")


def run(db: Session, client_id: int, *, id_caps: dict | None = None) -> dict:
    """Write the snapshot events into the outbox (this function commits after every chunk).
    `id_caps` ({table: highest local id}, "movements" for the ledger) restricts it to the rows that existed BEFORE a join merge: rows that arrived from the
    server afterwards (higher ids) must not be published again under this device's name (S5d)."""
    caps = id_caps or {}
    own = capture.device_info(db).device_id
    lk = capture.Lookup(db)
    db.info["sync_applying"] = True                     # the snapshot writes the outbox itself; the session hooks must not add a second copy
    counts = {"masters": 0, "documents": 0, "movements": 0}
    try:
        for table in MASTER_ORDER:
            cls = S.model_for(table)
            last = 0
            while True:
                rows = db.execute(select(cls).where(cls.client_id == client_id, cls.id > last, cls.id <= caps.get(table, 1 << 62)).order_by(cls.id).limit(CHUNK)).scalars().all()
                if not rows:
                    break
                for o in rows:
                    _add(db, client_id, own, "master", f"{table}:{o.sync_uuid}", f"{S.MASTERS[table]}.upserted", S.MASTERS[table], o.sync_uuid, {"row": capture.row_dict(lk, o)})
                    counts["masters"] += 1
                last = rows[-1].id
                capture.set_state(db, "snapshot_progress", f"{table}:{last}")
                db.commit()
        from app.models.business import PurchaseBill, Sale
        for table, key in DOC_ORDER:
            cls = S.model_for(table)
            last = 0
            while True:
                q = select(cls).where(cls.client_id == client_id, cls.id > last, cls.id <= caps.get(table, 1 << 62))
                if table == "purchases":
                    q = q.where(cls.bill_id.is_(None))              # lines of a bill travel inside the bill
                rows = db.execute(q.order_by(cls.id).limit(CHUNK)).scalars().all()
                if not rows:
                    break
                for o in rows:
                    ev, payload, et = doc_event(db, lk, table, o)
                    _add(db, client_id, own, "doc", f"{table}:{o.sync_uuid}", ev, et, o.sync_uuid, payload)
                    counts["documents"] += 1
                last = rows[-1].id
                capture.set_state(db, "snapshot_progress", f"{table}:{last}")
                db.commit()
        last = 0
        while True:
            rows = db.execute(select(M).where(M.client_id == client_id, M.id > last, M.id <= caps.get("movements", 1 << 62)).order_by(M.id).limit(1000)).scalars().all()
            if not rows:
                break
            moves = [{"movement_uuid": str(m.movement_uuid), "product_uuid": str(lk.uuid_of("products", m.product_id, m.client_id)), "batch_uuid": (str(lk.uuid_of("product_batches", m.batch_id, m.client_id)) if m.batch_id else None),
                      "branch_uuid": (str(lk.uuid_of("branches", m.branch_id, m.client_id)) if m.branch_id else None), "qty_delta": int(m.qty_delta), "reason": m.reason, "source_type": m.source_type,
                      "source_uuid": str(m.source_uuid) if m.source_uuid else None} for m in rows]
            _add(db, client_id, own, "moves", f"{rows[0].id}-{rows[-1].id}", "stock.adjusted", "stock", None, {"movements": moves, "snapshot": True})
            counts["movements"] += len(rows)
            last = rows[-1].id
            capture.set_state(db, "snapshot_progress", f"movements:{last}")
            db.commit()
        top = db.execute(select(func.max(M.id)).where(M.client_id == client_id)).scalar_one() or 0
        capture.set_state(db, f"movements_wm:{client_id}", top)                  # the capture must not export these rows again
        db.execute(update(M).where(M.client_id == client_id, M.device_id.is_(None)).values(device_id=own))
        capture.set_state(db, "snapshot_done", json.dumps(counts))
        capture.log_event(db, "info", "snapshot_done", json.dumps(counts))
        db.commit()
        return counts
    finally:
        db.info.pop("sync_applying", None)
