"""Joiner-with-data merge (S5d item 2, decisions D16 D and E).

A device that already has business data joins a store whose log already has events. Nothing is published or applied until the OWNER has seen a report and approved it:

  1. HOLD    every event the server has is pulled and stored in the inbox with status `merge_hold` (not applied). The pull cursor moves in the same transaction,
             so a crash resumes. Nothing of the local data is touched.
  2. REPORT  a dry run matches the held master events against the local masters by BUSINESS KEY (branch code, customer mobile, doctor registration, manufacturer code,
             supplier agency name + GST number, product name + barcode, batch product + branch + batch no). The report lists, per table: matches, new (from the
             server), local only, conflicts (same key, different values) and RISKY items (ambiguous match, same name with another barcode, stock that will be summed,
             printed invoice numbers that both sides already used). It is stored in `sync_merge` (state `reported`).
  3. APPROVE only the owner (an API, S5e adds the screen) moves it to `approved`. A cancelled report leaves everything as it was (the held events stay held).
  4. EXECUTE release the held events, apply them (the normal applier: twin masters become aliases, differing values are recorded in sync_conflicts as
             `identity_merged` / field conflicts, nothing is dropped), rebuild the three stock counters from the MERGED ledger, then publish the local history
             (masters, documents, ledger) with deterministic event ids (snapshot.run, capped to the rows that existed before the join). The joiner KEEPS its printed
             invoice numbers. A crash anywhere resumes: every step is idempotent.

The mandatory pre-join backup (onboarding.py) is what `rollback` restores.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.business import Product, Sale
from app.models.sync import InventoryMovement as M, SyncInbox, SyncMerge, SyncOutbox
from app.sync import apply as apply_mod
from app.sync import capture, snapshot
from app.sync import schema as S

HOLD = "merge_hold"
ITEM_CAP = 2000                       # items per list kept in the stored report (the counts are always exact)
ENTITY_TO_TABLE = {v: k for k, v in S.MASTERS.items()}
IGNORE_IN_COMPARE = {"id", "client_id", "created_at", "updated_at", "row_version", "device_id", "stock_qty", "qty_remaining", "qty", "sync_uuid"}


class MergeError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ───────────────────────── 1. hold ─────────────────────────
def hold_page(db: Session, cid: int, body: dict) -> int:
    """Store one pulled page as HELD and move the cursor, in the caller's transaction."""
    new = apply_mod.store_page(db, cid, body["events"])
    ids = [__import__("uuid").UUID(e["event_uuid"]) for e in body["events"]]
    if ids:
        db.execute(update(SyncInbox).where(SyncInbox.event_uuid.in_(ids), SyncInbox.status == "received").values(status=HOLD).execution_options(synchronize_session=False))
    capture.set_state(db, "pull_cursor", body["next_cursor"])
    return new


def held_count(db: Session) -> int:
    return db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status == HOLD)).scalar_one()


# ───────────────────────── 2. dry run ─────────────────────────
def _fields(table: str, row: dict, vals: dict) -> dict:
    return {k: v for k, v in vals.items() if k not in IGNORE_IN_COMPARE}


def _norm(v):
    if isinstance(v, float):
        return round(v, 4)
    try:
        from decimal import Decimal
        if isinstance(v, Decimal):
            return round(float(v), 4)
    except Exception:
        pass
    return v if v not in ("",) else None


def dry_run(db: Session, cid: int) -> dict:
    """Pure read: classify every held master event against the local masters. Writes nothing."""
    ap = apply_mod.Applier(db, cid)
    local_uuids = {t: set(db.execute(select(S.model_for(t).sync_uuid).where(S.model_for(t).client_id == cid)).scalars()) for t in S.MASTERS}
    rep = {"tables": {}, "risky": [], "conflicts": [], "matches": [], "new": [], "stock": {}, "documents": {}, "held_events": held_count(db)}
    tabs = rep["tables"]
    seen_remote: dict[str, set] = {t: set() for t in S.MASTERS}

    def bump(table, key):
        tabs.setdefault(table, {"matches": 0, "same": 0, "new_from_server": 0, "local_only": 0, "conflicts": 0, "risky": 0})[key] += 1

    def add(lst, item):
        if len(rep[lst]) < ITEM_CAP:
            rep[lst].append(item)

    rows = db.execute(select(SyncInbox).where(SyncInbox.status == HOLD).order_by(SyncInbox.id)).scalars()
    for r in rows:
        et = r.event_type
        if not et.endswith(".upserted"):
            continue
        ev = json.loads(r.payload)
        p = ev.get("payload") or {}
        d = p.get("row")
        table = ENTITY_TO_TABLE.get(et.split(".")[0])
        if not d or not table or "sync_uuid" not in d:
            continue
        remote = apply_mod._u(d["sync_uuid"])
        if remote in seen_remote[table]:
            continue                                                     # a later edit of the same row: the first event decides the match
        seen_remote[table].add(remote)
        if remote in local_uuids[table]:
            bump(table, "same")
            continue
        try:
            vals = ap.values(table, d)
        except apply_mod.Missing:
            bump(table, "new_from_server")                                # its parent is new from the server too: it cannot have a local twin
            continue
        twin = ap.business_key_match(table, vals)
        if twin is None:
            bump(table, "new_from_server")
            add("new", {"table": table, "remote_uuid": str(remote), "key": _key_text(table, vals)})
            _name_risk(db, cid, table, vals, rep, bump, add)
            continue
        ap.alias[f"{table}:{remote}"] = str(twin.sync_uuid)             # simulation only (never saved): children of this row resolve to the twin
        diffs = []
        for k, v in _fields(table, d, vals).items():
            lv = getattr(twin, k, None)
            if _norm(lv) != _norm(v) and not (lv in (None, "") and v in (None, "")):
                diffs.append({"field": k, "local": None if lv is None else str(lv)[:120], "server": None if v is None else str(v)[:120]})
        item = {"table": table, "key": _key_text(table, vals), "local_uuid": str(twin.sync_uuid), "server_uuid": str(remote)}
        if diffs:
            bump(table, "conflicts")
            add("conflicts", {**item, "differs": diffs, "after_approval": "both values are kept on record (sync_conflicts) for the owner; the shop row follows the normal sync rules"})
        else:
            bump(table, "matches")
            add("matches", item)
    # local-only masters (will be published at approval)
    for t, mine in local_uuids.items():
        remote_seen = seen_remote[t]
        aliased = {apply_mod._u(v) for k, v in ap.alias.items() if k.startswith(t + ":")}
        only = [u for u in mine if u not in remote_seen and u not in aliased]
        tabs.setdefault(t, {"matches": 0, "same": 0, "new_from_server": 0, "local_only": 0, "conflicts": 0, "risky": 0})["local_only"] = len(only)
    _local_duplicates(db, cid, rep, bump, add)
    _stock_and_documents(db, cid, rep, add)
    rep["summary"] = {k: sum(t[k] for t in tabs.values()) for k in ("matches", "same", "new_from_server", "local_only", "conflicts", "risky")}
    rep["summary"]["held_events"] = rep["held_events"]
    rep["needs_owner"] = bool(rep["summary"]["conflicts"] or rep["summary"]["risky"])
    return rep


def _key_text(table: str, vals: dict) -> str:
    keys = apply_mod.NAME_KEYS.get(table) or apply_mod.UNIQUE_KEYS.get(table) or ()
    return " | ".join(str(vals.get(k) if not k.endswith("_id") else "·") for k in keys)


def _name_risk(db, cid, table, vals, rep, bump, add) -> None:
    """Same name but a different barcode / GST number: NOT merged automatically (two real products may share a name) - the owner decides."""
    if table not in apply_mod.NAME_KEYS:
        return
    namecol, second = apply_mod.NAME_KEYS[table]
    cls = S.model_for(table)
    name = " ".join(str(vals.get(namecol) or "").split()).lower()
    if not name:
        return
    for row in db.execute(select(cls).where(cls.client_id == cid, func.lower(getattr(cls, namecol)) == name)).scalars():
        bump(table, "risky")
        add("risky", {"kind": "same_name_different_" + second, "table": table, "name": vals.get(namecol), "local": getattr(row, second), "server": vals.get(second),
                      "after_approval": "kept as two separate rows (no automatic merge)"})


def _local_duplicates(db, cid, rep, bump, add) -> None:
    for table, keys in apply_mod.UNIQUE_KEYS.items():
        cls = S.model_for(table)
        cols = [getattr(cls, k) for k in keys]
        q = select(*cols, func.count()).where(cls.client_id == cid).group_by(*cols).having(func.count() > 1)
        for row in db.execute(q).all():
            if any(v in (None, "") for v in row[:-1]):
                continue
            bump(table, "risky")
            add("risky", {"kind": "ambiguous_local_key", "table": table, "key": [str(v) for v in row[:-1]], "count": row[-1],
                          "after_approval": "the server's row can only alias ONE of them; the others stay separate"})


def _stock_and_documents(db, cid, rep, add) -> None:
    local = db.execute(select(func.coalesce(func.sum(M.qty_delta), 0)).where(M.client_id == cid)).scalar_one()
    remote_moves = 0
    remote_docs = 0
    remote_nos: set[str] = set()
    for r in db.execute(select(SyncInbox.event_type, SyncInbox.payload).where(SyncInbox.status == HOLD)).all():
        et = r[0]
        if et in ("stock.adjusted", "sale.created", "sale.refunded") or et.startswith("purchase."):
            p = json.loads(r[1]).get("payload") or {}
            if et == "stock.adjusted":
                remote_moves += sum(int(m.get("qty_delta") or 0) for m in p.get("movements") or [])
            if et in ("sale.created", "sale.refunded"):
                remote_docs += 1
                no = (p.get("sale") or {}).get("invoice_no")
                if no:
                    remote_nos.add(str(no))
                remote_moves += sum(int(m.get("qty_delta") or 0) for m in p.get("movements") or [])
    rep["stock"] = {"local_ledger_units": int(local), "server_events_units": int(remote_moves),
                    "after_approval": "the shop stock of a matched product / branch is the SUM of both ledgers (rebuilt from the merged ledger); check it after the join"}
    mine = db.execute(select(func.count()).select_from(Sale).where(Sale.client_id == cid), execution_options={"include_voided": True}).scalar_one()
    rep["documents"] = {"local_sales": mine, "server_sales_held": remote_docs}
    clash = sorted(n for n in db.execute(select(Sale.display_invoice_no).where(Sale.client_id == cid), execution_options={"include_voided": True}).scalars() if n in remote_nos)
    for n in clash[:ITEM_CAP]:
        add("risky", {"kind": "invoice_number_used_on_both_sides", "invoice_no": n,
                      "after_approval": "both printed numbers stay exactly as printed (never renumbered); the internal key of one gets a ~marker; listed in the duplicate detector"})
    if clash:
        rep["documents"]["clashing_numbers"] = len(clash)
        rep["tables"].setdefault("sales", {"matches": 0, "same": 0, "new_from_server": 0, "local_only": 0, "conflicts": 0, "risky": 0})["risky"] += len(clash)


# ───────────────────────── report / approve / cancel ─────────────────────────
def create_report(db: Session, cid: int, backup_ref: str | None = None) -> SyncMerge:
    rep = dry_run(db, cid)
    row = SyncMerge(client_id=cid, state="reported", report=json.dumps(rep, separators=(",", ":"), sort_keys=True), backup_ref=backup_ref)
    db.add(row)
    capture.log_event(db, "info", "merge_reported", json.dumps(rep["summary"]))
    db.flush()
    return row


def current(db: Session) -> SyncMerge | None:
    return db.execute(select(SyncMerge).order_by(SyncMerge.id.desc()).limit(1)).scalar_one_or_none()


def describe(row: SyncMerge | None) -> dict | None:
    if row is None:
        return None
    return {"id": row.id, "state": row.state, "created_at": row.created_at.isoformat() if row.created_at else None, "approved_by": row.approved_by,
            "approved_at": row.approved_at.isoformat() if row.approved_at else None, "published_at": row.published_at.isoformat() if row.published_at else None,
            "backup_ref": row.backup_ref, "note": row.note, "report": json.loads(row.report)}


def approve(db: Session, merge_id: int, by: str) -> SyncMerge:
    row = db.get(SyncMerge, merge_id)
    if row is None:
        raise MergeError("There is no such merge report.")
    if row.state != "reported":
        raise MergeError(f"This merge report is {row.state}; only a report that is waiting can be approved.")
    row.state, row.approved_at, row.approved_by = "approved", _now(), by[:60]
    capture.log_event(db, "info", "merge_approved", f"merge {row.id} by {by}")
    db.flush()
    return row


def cancel(db: Session, merge_id: int, by: str) -> SyncMerge:
    row = db.get(SyncMerge, merge_id)
    if row is None or row.state not in ("reported", "approved"):
        raise MergeError("Only a merge that has not started publishing can be cancelled.")
    row.state, row.note = "cancelled", f"cancelled by {by}"[:300]
    capture.log_event(db, "info", "merge_cancelled", f"merge {row.id} by {by}")
    db.flush()
    return row


# ───────────────────────── 4. execute ─────────────────────────
def remember_local_caps(db: Session, cid: int) -> dict:
    """The highest local id of every table BEFORE anything from the server is applied (what the publish is capped to). Saved once, never overwritten."""
    have = capture.get_state(db, "merge_caps")
    if have:
        return json.loads(have)
    caps = {t: int(db.execute(select(func.coalesce(func.max(S.model_for(t).id), 0)).where(S.model_for(t).client_id == cid)).scalar_one())
            for t in list(snapshot.MASTER_ORDER) + [t for t, _ in snapshot.DOC_ORDER]}
    caps["movements"] = int(db.execute(select(func.coalesce(func.max(M.id), 0)).where(M.client_id == cid)).scalar_one())
    capture.set_state(db, "merge_caps", json.dumps(caps))
    return caps


def recompute_all(db: Session, cid: int) -> int:
    ap = apply_mod.Applier(db, cid)
    ap.touched_products = set(db.execute(select(Product.id).where(Product.client_id == cid)).scalars())
    ap.recompute_counters()
    return len(ap.touched_products)


def execute(db: Session, merge_id: int, hook=lambda point: None) -> dict:
    """Idempotent: may be called again after a crash at any point. Commits at each stage so a resume continues where it stopped."""
    row = db.get(SyncMerge, merge_id)
    if row is None or row.state not in ("approved", "publishing"):
        raise MergeError("The merge must be approved by the owner before it runs.")
    cid = row.client_id
    caps = json.loads(capture.get_state(db, "merge_caps") or "{}")
    if not caps:
        raise MergeError("The local ids were not recorded before the hold (merge_caps); refusing to publish.")
    row.state = "publishing"
    db.commit()
    hook("merge_before_release")
    # release + apply the server's history
    db.execute(update(SyncInbox).where(SyncInbox.status == HOLD).values(status="received").execution_options(synchronize_session=False))
    db.commit()
    hook("merge_released")
    totals = {"applied": 0, "conflict": 0, "failed": 0}
    for _ in range(200):
        c = apply_mod.apply_pending(db, cid, limit=2000)
        db.commit()
        for k in totals:
            totals[k] += c.get(k, 0)
        if not (c.get("applied") or c.get("conflict")):
            break
        left = db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status == "received")).scalar_one()
        if not left:
            break
    hook("merge_applied")
    products = recompute_all(db, cid)
    db.commit()
    hook("merge_stock_rebuilt")
    # publish the local history (deterministic ids: a resume produces the same events)
    capture.set_state(db, "snapshot_done", None)
    db.commit()
    if db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.event_type.in_(("sale.created", "sale.refunded", "stock.adjusted", "purchase.bill_created", "purchase.line_created")))).scalar_one():
        pub = "skipped: the outbox already holds this device's documents (captured events are pushed as they are)"
        capture.set_state(db, "snapshot_done", pub)
    else:
        pub = snapshot.run(db, cid, id_caps=caps)
    hook("merge_published")
    row = db.get(SyncMerge, merge_id)
    row.state, row.published_at = "published", _now()
    capture.log_event(db, "info", "merge_published", json.dumps({"applied": totals, "published": pub, "products_rebuilt": products}))
    db.commit()
    return {"applied": totals, "published": pub, "products_rebuilt": products}
