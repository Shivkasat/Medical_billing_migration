"""Outbox writer (S5c). Turns what a transaction changed into domain events, written to `sync_outbox` in the SAME transaction (so a rolled-back request leaves
no event and a committed one can never lose its event), exactly like app.core.ledger does for stock movements.

Why session hooks: sales, refunds, edits, purchases, returns, transfers, payments, expenses and every master are written by many code paths; the session is where all
of them end. Registered after app.core.ledger (imported first), so inside one commit the ledger rows already exist when the events are built.

Never breaks billing: a problem while building an event is logged to sync_log and the event is skipped / parked; the business transaction still commits.
Capture is OFF unless DEPLOY_MODE=sync (or MEDVERSE_SYNC_CAPTURE=1 in tests) and while a remote event is being applied (session.info["sync_applying"]).
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import event, func, inspect as sa_inspect, select, update
from sqlalchemy.orm import Session, attributes, with_loader_criteria

import app.core.ledger  # noqa: F401  (must register its hooks first)
from app.config import settings
from app.database import Base
from app.core.shop import SHOP_SETTING_KEYS
from app.models.business import ShopSetting as _ShopSetting
from app.models.sync import SYNC_TABLES, VOIDABLE_TABLES, DeviceInfo, InventoryMovement as M, SyncLog, SyncOutbox, SyncState, Tombstone
from app.sync import schema as S

log = logging.getLogger("medverse.sync")


SETTING_NS = uuid.UUID("3b1d3c52-7a0e-4a0b-9f5e-5d1f7c0a9e21")          # uuid5 namespace of shop_setting entity ids (one per shop and key)


def enabled() -> bool:
    return settings.deploy_mode == "sync" or os.environ.get("MEDVERSE_SYNC_CAPTURE") == "1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@event.listens_for(Session, "before_flush")
def remember_document_base(session, flush_context, instances):
    if not enabled() or session.info.get("sync_applying"):
        return
    from app.sync.documents import snapshot, digest
    st = session.info.setdefault("_sync", {"new": {}, "dirty": {}, "deleted": {}})
    bases = st.setdefault("doc_base", {})
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if not _mine(obj):
            continue
        table, parent = S.table_of(obj), obj
        if table in ("sale_items", "purchases"):
            parent_table, fk = S.CHILD_TABLES[table]
            parent_id = getattr(obj, fk)
            if parent_id is None and table != 'purchases':
                continue
            if parent_id is not None:
                parent = session.get(S.model_for(parent_table), parent_id)
                table = parent_table
        if table not in (*S.DOCS, 'purchases') or parent is None or parent.sync_uuid is None:
            continue
        key = (table, parent.sync_uuid)
        if key not in bases:
            body = snapshot(session, table, parent.sync_uuid, parent.client_id)
            bases[key] = {"hash": digest(body, table), "body": body} if body else None


# ───────────────────────── small state helpers (also used by the agent) ─────────────────────────
def get_state(db: Session, key: str, default=None):
    row = db.get(SyncState, key)
    return default if row is None or row.value is None else row.value


def set_state(db: Session, key: str, value) -> None:
    row = db.get(SyncState, key)
    if row is None:
        db.add(SyncState(key=key, value=None if value is None else str(value)))
    else:
        row.value, row.updated_at = (None if value is None else str(value)), _now()


def device_info(db: Session) -> DeviceInfo:
    row = db.execute(select(DeviceInfo).order_by(DeviceInfo.id).limit(1)).scalar_one_or_none()
    if row is None:
        row = DeviceInfo(device_id=uuid.uuid4())
        db.add(row)
        db.flush()
    return row


def log_event(db: Session, level: str, event_name: str, detail: str | None = None) -> None:
    db.add(SyncLog(level=level, event=event_name, detail=(detail or "")[:2000] or None))


def policy(db: Session) -> dict[str, bool]:
    raw = get_state(db, "policy")
    if not raw:
        return {}
    try:
        return {k: bool(v) for k, v in json.loads(raw).items()}
    except (ValueError, TypeError, AttributeError):
        return {}


# ───────────────────────── notes after every flush ─────────────────────────
def _mine(o) -> bool:
    """Only rows of THIS application's tables (the hooks sit on the Session class, and tests run other projects' models in the same process)."""
    return isinstance(o, Base) and getattr(o, "__table__", None) is not None and o.__table__.name in SYNC_TABLES


def _key(o):
    return (S.table_of(o), o.sync_uuid)


def _changed_columns(o) -> set[str]:
    st = sa_inspect(o)
    return {a.key for a in st.attrs if a.history.has_changes() and a.key in o.__table__.c}


@event.listens_for(Session, "after_flush")
def note(session: Session, flush_context) -> None:
    if not enabled() or session.info.get("sync_applying"):
        return
    st = session.info.setdefault("_sync", {"new": {}, "dirty": {}, "deleted": {}})
    st.setdefault("base", {})
    st.setdefault("settings", {})
    for o in list(session.new) + list(session.dirty):
        if isinstance(o, _ShopSetting) and o.key in SHOP_SETTING_KEYS and (o in session.new or session.is_modified(o, include_collections=False)):
            st["settings"][o.key] = (o.client_id, o.value)
    for o in session.new:
        if _mine(o):
            st["new"][_key(o)] = o
    for o in session.dirty:
        if not _mine(o) or not session.is_modified(o, include_collections=False):
            continue
        k = _key(o)
        if k in st["new"]:
            continue
        cols = _changed_columns(o)
        old = st["dirty"].get(k)
        st["dirty"][k] = (o, cols | (old[1] if old else set()))
        _remember_base(st, k, o, cols)
    for o in session.deleted:
        if _mine(o):
            k = _key(o)
            st["new"].pop(k, None)
            st["dirty"].pop(k, None)
            st["deleted"][k] = {"table": S.table_of(o), "uuid": o.sync_uuid, "id": o.id, "client_id": o.client_id,
                                "parent": _parent_uuid(session, o), "base_version": getattr(o, "row_version", None)}


def _remember_base(st: dict, k, o, cols: set[str]) -> None:
    """S5d (R3): the row_version this edit STARTED from and the old values of the changed fields (first flush of the transaction wins), so the receiver can merge field by field."""
    b = st["base"].setdefault(k, {"ver": None, "vals": {}})
    if b["ver"] is None and "row_version" in cols:
        h = attributes.get_history(o, "row_version")
        if h.deleted:
            b["ver"] = int(h.deleted[0] or 1)
    for c in cols:
        if c not in b["vals"]:
            h = attributes.get_history(o, c)
            if h.deleted:
                b["vals"][c] = h.deleted[0]


@event.listens_for(Session, "after_soft_rollback")
def _rollback(session, previous_transaction):
    session.info.pop("_sync", None)


def _parent_uuid(session: Session, o):
    p = S.CHILD_TABLES.get(S.table_of(o))
    if not p:
        return None
    parent_table, fk = p
    pid = getattr(o, fk)
    if pid is None:
        return None
    cls = S.model_for(parent_table)
    return session.execute(select(cls.sync_uuid).where(cls.id == pid, cls.client_id == o.client_id)).scalar_one_or_none()


# ───────────────────────── lookups id -> sync_uuid (per commit cache) ─────────────────────────
class Lookup:
    def __init__(self, session: Session):
        self.s, self.cache = session, {}

    def uuid_of(self, table: str, local_id, client_id: int):
        if local_id is None:
            return None
        k = (table, local_id, client_id)
        if k not in self.cache:
            cls = S.model_for(table)
            v = self.s.execute(select(cls.sync_uuid).where(cls.id == local_id, cls.client_id == client_id)).scalar_one_or_none()
            if v is None:                        # the master row is gone: its tombstone remembers the local id (reason = "id:<n>")
                v = self.s.execute(select(Tombstone.entity_uuid).where(Tombstone.client_id == client_id, Tombstone.entity_type == table, Tombstone.reason == f"id:{local_id}")
                                   .order_by(Tombstone.id.desc()).limit(1)).scalar_one_or_none()
            self.cache[k] = v
        return self.cache[k]


def row_dict(lk: Lookup, o, *, skip_fk: str | None = None) -> dict:
    table = S.table_of(o)
    out = {"sync_uuid": str(o.sync_uuid)}
    for c in S.columns_for(table, skip_fk=skip_fk):
        v = getattr(o, c.name)
        tgt = S.fk_target(c)
        out[S.uuid_key(c.name) if tgt else c.name] = (str(lk.uuid_of(tgt, v, o.client_id)) if lk.uuid_of(tgt, v, o.client_id) else None) if tgt else S.to_json_value(v)
    if table == "sales":                       # S5d: `invoice_no` on the wire is the PRINTED number; the receiver derives its own unique key (the `~xxxx` marker never travels)
        from app.models.sync import display_of
        out["display_invoice_no"] = getattr(o, "display_invoice_no", None) or display_of(o.invoice_no)
        out["invoice_no"] = out["display_invoice_no"]
    return out


def _children(session: Session, lk: Lookup, parent_obj, table: str) -> dict:
    out = {}
    pid_by_table = {"sales": parent_obj.id, "purchase_bills": parent_obj.id}
    for child_table, fk, key in S.DOCS[table]:
        cls = S.model_for(child_table)
        rows = session.execute(select(cls).where(getattr(cls, fk) == pid_by_table[table], cls.client_id == parent_obj.client_id).order_by(cls.id).execution_options(include_voided=True)).scalars().all()
        out[key] = [row_dict(lk, r, skip_fk=fk) for r in rows]
    return out


def _paid_at_sale(session: Session, sale) -> bool:
    """A bill paid in full by ONE mode has amount_paid = grand_total and no payment rows (core/billing.sale_paid): that fact is not derivable later, so it travels."""
    from app.models.business import SalePayment
    has_rows = session.execute(select(func.count()).select_from(SalePayment).where(SalePayment.sale_id == sale.id)).scalar_one() > 0
    return (not has_rows) and float(sale.amount_paid or 0) >= float(sale.grand_total or 0) - 0.005 and (sale.grand_total or 0) > 0


# ───────────────────────── building the events ─────────────────────────
def _movements(session: Session, lk: Lookup, own: uuid.UUID, client_id: int) -> list[tuple[int, dict, uuid.UUID | None]]:
    """Ledger rows of this commit that were not exported yet: (id, wire dict, source_uuid)."""
    key = f"movements_wm:{client_id}"
    wm = int(get_state(session, key, 0) or 0)
    rows = session.execute(select(M).where(M.client_id == client_id, M.id > wm, (M.device_id.is_(None)) | (M.device_id == own)).order_by(M.id)).scalars().all()
    top = rows[-1].id if rows else wm
    out = []
    for m in rows:
        out.append((m.id, {"movement_uuid": str(m.movement_uuid), "product_uuid": _s(lk.uuid_of("products", m.product_id, m.client_id)), "batch_uuid": _s(lk.uuid_of("product_batches", m.batch_id, m.client_id)),
                           "branch_uuid": _s(lk.uuid_of("branches", m.branch_id, m.client_id)), "qty_delta": int(m.qty_delta), "reason": m.reason, "source_type": m.source_type,
                           "source_uuid": _s(m.source_uuid), "_unresolved": [n for n, a, b in (("product", m.product_id, lk.uuid_of("products", m.product_id, m.client_id)),
                                                                                              ("batch", m.batch_id, lk.uuid_of("product_batches", m.batch_id, m.client_id)),
                                                                                              ("branch", m.branch_id, lk.uuid_of("branches", m.branch_id, m.client_id))) if a is not None and b is None]},
                    m.source_uuid))
    if rows:
        session.execute(update(M).where(M.id.in_([r.id for r in rows]), M.device_id.is_(None)).values(device_id=own))
    if top > wm:
        set_state(session, key, top)
    return out


def _s(v):
    return str(v) if v is not None else None


def _wire_movement(m: dict) -> dict:
    m = dict(m)
    m.pop("_unresolved", None)
    return {k: v for k, v in m.items() if not (k in ("batch_uuid", "branch_uuid", "source_uuid", "source_type") and v is None) or k in ("batch_uuid", "branch_uuid")}


def build_events(session: Session, st: dict) -> list[dict]:
    """-> list of {"event_type", "entity_type", "entity_uuid", "payload", "client_id"}; policy is applied by the caller."""
    from app.models.business import Purchase, Sale, SalePayment, PurchasePayment, PurchaseBill
    own = device_info(session).device_id
    lk = Lookup(session)
    new, dirty, deleted = st["new"], st["dirty"], st["deleted"]
    events: list[dict] = []
    docs: dict[tuple, dict] = {}                # (parent table, parent uuid) -> {"action", "obj", "payments_added": [...]}

    def doc(table, u, obj, client_id):
        return docs.setdefault((table, u), {"table": table, "uuid": u, "obj": obj, "client_id": client_id, "created": False, "edited": False, "deleted": False, "payments": []})

    def parent_obj(table, key_uuid, fallback_obj=None):
        cls = S.model_for(table)
        return session.execute(select(cls).where(cls.sync_uuid == key_uuid)).scalar_one_or_none()

    # ---- group everything that belongs to a document
    for (table, u), o in new.items():
        if table in S.DOCS:
            d = doc(table, u, o, o.client_id)
            d["created"] = True
        elif table in S.CHILD_TABLES:
            ptab, fk = S.CHILD_TABLES[table]
            cls = S.model_for(ptab)
            if getattr(o, fk) is None:
                continue                                        # a bill-less purchase line: handled on its own below
            parent = session.get(cls, getattr(o, fk))
            if parent is None:
                continue
            d = doc(ptab, parent.sync_uuid, parent, parent.client_id)
            if (ptab, parent.sync_uuid) in new:
                d["created"] = True
            elif table in ("sale_payments", "purchase_payments"):
                d["payments"].append(o)
            else:
                d["edited"] = True
    for (table, u), (o, cols) in dirty.items():
        if table in S.DOCS:
            if cols - {"amount_paid", "status", "profit"}:
                d = doc(table, u, o, o.client_id)
                d["edited"] = True
        elif table in S.CHILD_TABLES:
            ptab, fk = S.CHILD_TABLES[table]
            parent = session.get(S.model_for(ptab), getattr(o, fk)) if getattr(o, fk) is not None else None
            if parent is not None:
                doc(ptab, parent.sync_uuid, parent, parent.client_id)["edited"] = True
    for (table, u), info in deleted.items():
        if table in S.DOCS:
            d = doc(table, u, None, info["client_id"])
            d["deleted"] = True
        elif table in S.CHILD_TABLES and info["parent"] is not None:
            ptab, _ = S.CHILD_TABLES[table]
            po = parent_obj(ptab, info["parent"])
            if po is not None:
                doc(ptab, info["parent"], po, info["client_id"])["edited"] = True

    cid0 = next(iter({i["client_id"] for i in deleted.values()} | {o.client_id for o in new.values()} | {o.client_id for o, _ in dirty.values()}), None) or _single_client(session)
    movements = _movements(session, lk, own, cid0)
    by_source: dict[uuid.UUID, list[dict]] = {}
    for mid, w, src in movements:
        by_source.setdefault(src, []).append(w)

    def take_movements(u):
        return by_source.pop(u, [])

    def finish(ev_type, entity_type, entity_uuid, payload, client_id, moves=None):
        if ev_type in ("sale.corrected", "purchase.corrected") and not payload.get("deleted"):
            from app.sync.documents import digest
            table = "sales" if ev_type == "sale.corrected" else ('purchases' if 'line' in payload else "purchase_bills")
            base = st.get("doc_base", {}).get((table, entity_uuid))
            if base is not None:
                payload.update(v=3, base_document_hash=base["hash"], base_document=base["body"], document_hash=digest(payload, table))
        if moves:
            payload["movements"] = moves
        payload.setdefault("v", S.EVENT_SCHEMA_VERSION)
        events.append({"event_type": ev_type, "entity_type": entity_type, "entity_uuid": entity_uuid, "payload": payload, "client_id": client_id})

    # ---- documents
    for (table, u), d in docs.items():
        cid = d["client_id"]
        if d["deleted"]:
            ev = "sale.corrected" if table == "sales" else "purchase.corrected"
            finish(ev, table[:-1] if table != "sales" else "sale", u, {"deleted": True, "sync_uuid": str(u)}, cid, [_wire_movement(m) for m in take_movements(u)])
            continue
        obj = d["obj"]
        if table == "sales":
            body = {"sale": {**row_dict(lk, obj), "paid_at_sale": _paid_at_sale(session, obj)}, **_children(session, lk, obj, "sales")}
            if d["created"]:
                ev = "sale.refunded" if str(obj.invoice_no or "").startswith("REF-") else "sale.created"
            elif d["edited"]:
                ev = "sale.corrected"
            else:
                for p in d["payments"]:
                    finish("sale.payment_added", "sale_payment", p.sync_uuid, {"sale_uuid": str(u), "payment": row_dict(lk, p, skip_fk="sale_id")}, cid, [_wire_movement(m) for m in take_movements(p.sync_uuid)])
                continue
            finish(ev, "sale", u, body, cid, [_wire_movement(m) for m in take_movements(u)])
        else:
            body = {"bill": row_dict(lk, obj), **_children(session, lk, obj, "purchase_bills")}
            if d["created"]:
                ev = "purchase.bill_created"
            elif d["edited"]:
                ev = "purchase.corrected"
            else:
                for p in d["payments"]:
                    finish("purchase.payment_added", "purchase_payment", p.sync_uuid, {"bill_uuid": str(u), "payment": row_dict(lk, p, skip_fk="bill_id")}, cid)
                continue
            finish(ev, "purchase_bill", u, body, cid, [_wire_movement(m) for m in take_movements(u)])

    # ---- bill-less purchase lines, returns, transfers, expenses
    for (table, u), o in new.items():
        cid = o.client_id
        if table == "purchases" and o.bill_id is None:
            finish("purchase.line_created", "purchase", u, {"line": row_dict(lk, o)}, cid, [_wire_movement(m) for m in take_movements(u)])
        elif table in S.SIMPLE_DOCS:
            finish(S.SIMPLE_DOCS[table], table[:-1] if table != "expenses" else "expense", u, {"row": row_dict(lk, o)}, cid, [_wire_movement(m) for m in take_movements(u)])
    for (table, u), (o, cols) in dirty.items():
        if table == "expenses":
            finish("expense.created", "expense", u, {"row": row_dict(lk, o), "edit": True}, o.client_id)
        elif table == "purchases" and o.bill_id is None:
            finish("purchase.corrected", "purchase", u, {"line": row_dict(lk, o)}, o.client_id, [_wire_movement(m) for m in take_movements(u)])
    for (table, u), info in deleted.items():
        if table == "expenses":
            finish("expense.voided", "expense", u, {"sync_uuid": str(u)}, info["client_id"])

    # ---- masters
    for (table, u), o in new.items():
        if table in S.MASTERS:
            finish(f"{S.MASTERS[table]}.upserted", S.MASTERS[table], u, {"row": row_dict(lk, o)}, o.client_id)
    for (table, u), (o, cols) in dirty.items():
        if table in S.MASTERS and (cols - S.DERIVED_ONLY):
            body = {"row": row_dict(lk, o)}
            b = st.get("base", {}).get((table, u))
            if b and b["ver"] is not None:                              # S5d schema 2: optional fields only; a v1 reader ignores them and applies `row` as before
                changed, base = [], {}
                for c in S.columns_for(table):
                    if c.name in cols and c.name not in S.DERIVED_ONLY:
                        tgt = S.fk_target(c)
                        key = S.uuid_key(c.name) if tgt else c.name
                        changed.append(key)
                        if not tgt and c.name in b["vals"]:
                            base[key] = S.to_json_value(b["vals"][c.name])
                if changed:
                    body.update(v=2, base_version=int(b["ver"]), base=base, changed=sorted(changed))
            finish(f"{S.MASTERS[table]}.upserted", S.MASTERS[table], u, body, o.client_id)
    for (table, u), info in deleted.items():
        if table in S.MASTERS and table not in S.NO_DELETE:
            session.add(Tombstone(client_id=info["client_id"], entity_type=table, entity_uuid=u, device_id=own, reason=f"id:{info['id']}"))
            dbody = {"sync_uuid": str(u)}
            if info.get("base_version") is not None:
                dbody.update(v=2, base_version=int(info["base_version"]))
            finish(f"{S.MASTERS[table]}.deleted", S.MASTERS[table], u, dbody, info["client_id"])

    # ---- shop settings (R15): three allow-listed keys, per-key last writer wins
    for key, (cid, value) in st.get("settings", {}).items():
        changed_at = _now().isoformat().replace("+00:00", "Z")
        set_state(session, f"setting_at:{key}", changed_at)
        finish("shop_setting.changed", "shop_setting", uuid.uuid5(SETTING_NS, f"{cid}:{key}"), {"key": key, "value": value, "changed_at": changed_at}, cid)

    # ---- movements that belong to no document event of this commit (opening balances, adjustments, a sale edit whose rows were attached above)
    left = [m for ms in by_source.values() for m in ms]
    if left:
        cid = _single_client(session)
        finish("stock.adjusted", "stock", None, {}, cid, [_wire_movement(m) for m in left])
    return events


def _single_client(session: Session) -> int:
    from app.models.platform import Client
    return session.execute(select(Client.id).order_by(Client.id).limit(1)).scalar_one()


@event.listens_for(Session, "before_commit")
def emit(session: Session) -> None:
    if not enabled() or session.info.get("sync_applying") or session.info.get("_sync_emitting"):
        return
    session.info["_sync_emitting"] = True
    try:
        session.flush()
        st = session.info.pop("_sync", None) or {"new": {}, "dirty": {}, "deleted": {}}
        if not (st["new"] or st["dirty"] or st["deleted"] or st.get("settings")):
            return                                                  # nothing of the synced tables changed (e.g. the agent marking events as pushed)
        try:
            events = build_events(session, st)
        except Exception as exc:                                    # billing must never fail because of sync
            log.exception("sync capture failed")
            log_event(session, "error", "capture_failed", f"{type(exc).__name__}: {str(exc)[:300]}")
            return
        pol = policy(session)
        own = device_info(session).device_id
        sent = set()
        for ev in events:
            group = _group_of(ev["event_type"])
            if pol and pol.get(group) is False:
                continue
            session.add(SyncOutbox(client_id=ev["client_id"], event_uuid=uuid.uuid4(), device_id=own, event_type=ev["event_type"], entity_type=ev["entity_type"],
                                   entity_uuid=ev["entity_uuid"], payload=json.dumps(ev["payload"], separators=(",", ":"), sort_keys=True)))
        session.flush()
    finally:
        session.info.pop("_sync_emitting", None)


_GROUP = None


def _group_of(event_type: str) -> str:
    global _GROUP
    if _GROUP is None:
        _GROUP = {}
        for pre, g in (("sale.", "sales"), ("purchase.bill", "purchases"), ("purchase.line", "purchases"), ("purchase.payment", "purchases"), ("purchase.corrected", "purchases"),
                       ("purchase_return.", "purchase_returns"), ("stock_transfer.", "stock_transfers"), ("expense.", "expenses"), ("stock.adjusted", "stock_adjustments")):
            _GROUP[pre] = g
        for t, p in S.MASTERS.items():
            _GROUP[p + "."] = t
    for pre, g in _GROUP.items():
        if event_type.startswith(pre):
            return g
    return "?"


# ───────────────────────── voided documents are invisible to every ORM query (reports, lists, dashboards) in mode sync ─────────────────────────
# One central rule instead of a filter in every report. A query that needs them (the applier, the numbering, the duplicate detector, the merge) says
# `.execution_options(include_voided=True)`. Raw SQL text() queries are NOT covered (none of the report code uses them on these tables; see SYNC_RISKS R7).
_CHILD_OF_SALE = (("sale_items", "sale_id"), ("sale_payments", "sale_id"))
_CHILD_OF_BILL = (("purchases", "bill_id"), ("purchase_payments", "bill_id"))


@event.listens_for(Session, "do_orm_execute")
def _hide_voided(state) -> None:
    if not state.is_select or state.is_column_load or state.is_relationship_load or state.execution_options.get("include_voided") or not enabled():
        return
    if session_applying(state):
        return
    opts = []
    for table in VOIDABLE_TABLES:
        cls = S.model_for(table)
        opts.append(with_loader_criteria(cls, lambda c: c.voided_at.is_(None), include_aliases=True))
    for parent, children in (("sales", _CHILD_OF_SALE), ("purchase_bills", _CHILD_OF_BILL)):
        voided = S.model_for(parent).__table__
        gone = select(voided.c.id).where(voided.c.voided_at.isnot(None))              # Core table: the criteria above do not re-apply inside this subquery
        for ctable, fk in children:
            cls = S.model_for(ctable)
            opts.append(with_loader_criteria(cls, getattr(cls, fk).not_in(gone), include_aliases=True))      # an expression, not a lambda: SQLAlchemy caches lambdas by code position and would reuse the first fk
    state.statement = state.statement.options(*opts)


def session_applying(state) -> bool:
    return bool(state.session.info.get("sync_applying"))
