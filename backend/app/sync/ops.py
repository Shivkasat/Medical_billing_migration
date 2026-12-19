"""Owner operations of the Sync page (S5e): conflicts list / acknowledge, failed events / retry, devices of the store, and the integrity check.

Rules this module keeps (D15, D16):
* nothing here deletes or rewrites business data or stock; the integrity check REPORTS, it never fixes money or stock (the existing ledger repair stays an explicit
  owner action in consistency.py);
* acknowledging only records that the owner has seen a notice (`resolved_at`); document corrections remain held and need reconciliation;
* every action writes a line in sync_log.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.business import Product
from app.models.sync import InventoryMovement as M, SyncConflict, SyncInbox, SyncLog, SyncOutbox
from app.sync import capture
from app.sync import schema as S
from app.sync.agent import MAX_ATTEMPTS, SyncAgent

INC = {"include_voided": True}
MASTER_TYPES = {v: k for k, v in S.MASTERS.items()}                     # entity type -> table
DOC_TABLES = {"sale": "sales", "purchase_bill": "purchase_bills", "purchase": "purchases", "purchase_return": "purchase_returns",
              "stock_transfer": "stock_transfers", "expense": "expenses"}
ENTITY_TABLES = {**MASTER_TYPES, **DOC_TABLES}
LIST_CAP = 20            # uuids named per side in the report
PRODUCT_CAP = 50
FETCH_CAP = 200_000      # a page-by-page listing from the cloud stops here (the report says so)


class OpsError(Exception):
    pass


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


# ───────────────────────── conflicts ─────────────────────────
def list_conflicts(db: Session, *, open_only: bool = True, limit: int = 200, offset: int = 0) -> dict:
    q = select(SyncConflict).order_by(SyncConflict.id.desc())
    if open_only:
        q = q.where(SyncConflict.resolved_at.is_(None))
    total = db.execute(select(func.count()).select_from(SyncConflict)).scalar_one()
    open_n = db.execute(select(func.count()).select_from(SyncConflict).where(SyncConflict.resolved_at.is_(None))).scalar_one()
    rows = db.execute(q.limit(max(1, min(limit, 500))).offset(max(0, offset))).scalars().all()
    return {"total": total, "open": open_n, "items": [{"id": c.id, "entity_type": c.entity_type, "entity_uuid": str(c.entity_uuid) if c.entity_uuid else None, "field": c.field,
                                                        "local_value": c.local_value, "remote_value": c.remote_value, "detected_at": _iso(c.detected_at),
                                                        "resolved_at": _iso(c.resolved_at), "resolution": c.resolution} for c in rows]}


def acknowledge_conflict(db: Session, conflict_id: int, who: str) -> dict:
    c = db.get(SyncConflict, conflict_id)
    if c is None:
        raise OpsError("No such conflict.")
    if c.resolved_at is not None:
        return {"id": c.id, "already": True, "resolved_at": _iso(c.resolved_at)}
    c.resolved_at = datetime.now(timezone.utc)
    capture.log_event(db, "info", "conflict_acknowledged", json.dumps({"id": c.id, "by": who, "entity_type": c.entity_type, "field": c.field}))
    return {"id": c.id, "already": False, "resolved_at": _iso(c.resolved_at)}


def review_document(db: Session, conflict_id: int, client_id: int) -> dict:
    from app.sync.documents import snapshot
    record = db.execute(select(SyncConflict).where(SyncConflict.id == conflict_id, SyncConflict.client_id == client_id)).scalar_one_or_none()
    if record is None or record.field != 'document' or record.entity_type not in ('sales', 'purchase_bills', 'purchases'):
        raise OpsError('No such bill correction conflict.')
    event_id = capture.get_state(db, f'doc_review:{client_id}:{record.id}')
    incoming = db.execute(select(SyncInbox).where(SyncInbox.client_id == client_id, SyncInbox.event_uuid == uuid.UUID(event_id))).scalar_one_or_none() if event_id else None
    if incoming is None:
        raise OpsError('The retained correction could not be found. Ask support to inspect this conflict.')
    event = json.loads(incoming.payload)
    table = record.entity_type
    def summary(body):
        header = body.get('sale') or body.get('bill') or body.get('line') or {}
        rows = body.get('items') or body.get('lines') or ([body['line']] if body.get('line') else [])
        return {'invoice': header.get('display_invoice_no') or header.get('invoice_no'),
                'customer': header.get('customer_name'), 'total': header.get('grand_total', header.get('total')),
                'lines': [{'name': row.get('product_name') or 'Item', 'quantity': row.get('quantity'), 'free': row.get('free_qty', 0)} for row in rows]}
    current = snapshot(db, table, record.entity_uuid, client_id)
    return {'id': record.id, 'current': summary(current or {}), 'incoming': summary(event.get('payload') or {}),
            'device': event.get('device_code') or 'Other computer', 'not_applied': True}


# ───────────────────────── failed events ─────────────────────────
def failed_events(db: Session, limit: int = 200) -> dict:
    out = db.execute(select(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts >= MAX_ATTEMPTS).order_by(SyncOutbox.id).limit(limit)).scalars().all()
    inn = db.execute(select(SyncInbox).where(SyncInbox.status.in_(("failed", "wait_upgrade", "merge_hold"))).order_by(SyncInbox.id).limit(limit)).scalars().all()
    n_out = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts >= MAX_ATTEMPTS)).scalar_one()
    n_in = db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status.in_(("failed", "wait_upgrade", "merge_hold")))).scalar_one()
    return {"outgoing_count": n_out, "incoming_count": n_in,
            "outgoing": [{"id": o.id, "event_type": o.event_type, "event_uuid": str(o.event_uuid), "created_at": _iso(o.created_at), "attempts": o.attempts, "reason": o.last_error,
                          "waits_for_server_upgrade": bool(o.last_error and o.last_error.startswith("wait_server_upgrade"))} for o in out],
            "incoming": [{"id": i.id, "event_type": i.event_type, "event_uuid": str(i.event_uuid), "status": i.status, "reason": i.error, "received_at": _iso(i.received_at)} for i in inn]}


def retry_failed(db: Session) -> dict:
    """Give parked events another chance: outgoing events get their attempts back (they are sent on the next cycle), failed incoming events are applied again.
    Events that wait for a server upgrade and events held for the merge approval are left alone (they have their own release)."""
    rel_out = db.execute(update(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts >= MAX_ATTEMPTS,
                                                  (SyncOutbox.last_error.is_(None)) | (~SyncOutbox.last_error.like("wait_server_upgrade%")))
                         .values(attempts=0, last_error=None).execution_options(synchronize_session=False)).rowcount
    rel_in = db.execute(update(SyncInbox).where(SyncInbox.status == "failed").values(status="received", error=None).execution_options(synchronize_session=False)).rowcount
    waiting_up = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.last_error.like("wait_server_upgrade%"))).scalar_one()
    out = {"outgoing_released": int(rel_out or 0), "incoming_released": int(rel_in or 0), "waiting_for_server_upgrade": int(waiting_up)}
    capture.log_event(db, "info", "retry_failed", json.dumps(out))
    return out


# ───────────────────────── devices (from the cloud) ─────────────────────────
def cloud_get(agent: SyncAgent, path: str, params: dict | None = None) -> dict:
    reply = agent._call("GET", path, params=params)
    if reply is None:
        raise OpsError(agent.last_error or "The sync server could not be reached.")
    if reply.status != 200 or reply.body is None:
        raise OpsError(f"The sync server refused: {reply.code or reply.status}")
    return reply.body


def devices(agent: SyncAgent) -> dict:
    return cloud_get(agent, "/v1/devices")


# ───────────────────────── integrity ─────────────────────────
def _digest(items) -> str:
    import hashlib
    h = hashlib.sha256()
    h.update("\n".join(sorted(items)).encode("utf-8"))
    return h.hexdigest()


def _entity_uuids(db: Session, client_id: int, etype: str) -> list[str]:
    table = ENTITY_TABLES[etype]
    cls = S.model_for(table)
    q = select(cls.sync_uuid).where(cls.client_id == client_id, cls.sync_uuid.isnot(None))
    if etype == "purchase":
        q = q.where(cls.bill_id.is_(None))                  # lines of a bill travel inside the bill event
    return sorted(str(u).lower() for u in db.execute(q, execution_options=INC).scalars())


def _aliases(db: Session) -> dict[str, list[str]]:
    """table -> remote uuids that this device holds as the SAME business thing under its own uuid (identity_merged: the default branch MAIN of every device, a customer with the
    same mobile ...). The cloud log knows both uuids; this device has one row. For the comparison the remote uuid counts as present."""
    out: dict[str, list[str]] = {}
    for k in json.loads(capture.get_state(db, "alias", "{}") or "{}"):
        table, _, u = k.partition(":")
        out.setdefault(table, []).append(u.lower())
    return out


def _product_aliases(db: Session) -> dict[str, str]:
    """remote product uuid -> the local product uuid that this device holds as the SAME medicine (identity merge by name + barcode). S5f-B1."""
    out: dict[str, str] = {}
    for k, v in json.loads(capture.get_state(db, "alias", "{}") or "{}").items():
        table, _, u = k.partition(":")
        if table == "products":
            out[u.lower()] = str(v).lower()
    return out


def fold_aliases(cloud_sums: dict[str, int], alias: dict[str, str]) -> dict[str, int]:
    """The cloud ledger is summed per product uuid as the WRITING device knew it. Two devices that created the same medicine each wrote under their own uuid; this device holds one
    row (the twin) and every movement of both. Fold the remote uuid into the local one before comparing (zero sums dropped like the local side does). S5f-B1."""
    out: dict[str, int] = {}
    for pu, q in cloud_sums.items():
        k = alias.get(pu, pu)
        out[k] = out.get(k, 0) + int(q)
    return {k: v for k, v in out.items() if v != 0}


def local_summary(db: Session, client_id: int) -> dict:
    ents = {}
    sets = {}
    alias = _aliases(db)
    for t in ENTITY_TABLES:
        u = sorted(set(_entity_uuids(db, client_id, t)) | set(alias.get(ENTITY_TABLES[t], [])))
        sets[t] = u
        ents[t] = {"count": len(u), "digest": _digest(u)}
    mv = db.execute(select(M.movement_uuid, M.qty_delta).where(M.client_id == client_id)).all()
    sums_rows = db.execute(select(Product.sync_uuid, func.sum(M.qty_delta)).join(Product, Product.id == M.product_id).where(M.client_id == client_id)
                           .group_by(Product.sync_uuid)).all()
    sums = {str(u).lower(): int(q or 0) for u, q in sums_rows if u is not None and int(q or 0) != 0}
    return {"entities": ents, "_sets": sets, "ledger": {"movements": len(mv), "qty_total": int(sum(q for _, q in mv)), "movements_digest": _digest(str(u).lower() for u, _ in mv),
                                                        "products": {"count": len(sums), "digest": _digest(f"{k}:{v}" for k, v in sums.items())}, "_sums": sums}}


def _fetch_all_uuids(agent: SyncAgent, etype: str) -> tuple[list[str], bool]:
    got, after = [], None
    while True:
        page = cloud_get(agent, "/v1/integrity/entities", {"entity_type": etype, "limit": 5000, **({"after": after} if after else {})})
        got += page["uuids"]
        after = page.get("next_after")
        if not after:
            return got, False
        if len(got) >= FETCH_CAP:
            return got, True


def _fetch_all_products(agent: SyncAgent) -> tuple[dict[str, int], bool]:
    got, after = {}, None
    while True:
        page = cloud_get(agent, "/v1/integrity/ledger-products", {"limit": 5000, **({"after": after} if after else {})})
        got.update({p["product_uuid"]: int(p["qty"]) for p in page["products"]})
        after = page.get("next_after")
        if not after:
            return got, False
        if len(got) >= FETCH_CAP:
            return got, True


def integrity_check(agent: SyncAgent) -> dict:
    """Compare this device with the cloud log. REPORT ONLY (nothing is written except the one-line result in sync_state / sync_log)."""
    with agent.lock:
        if agent.blocked():
            raise OpsError(f"Sync is blocked ({agent.blocked()}); resolve that first.")
        if not agent.ensure_registered():
            raise OpsError(agent.last_error or "This device is not registered with the sync server.")
        with agent.sf() as db:
            cid = agent._client_id(db)
            loc = local_summary(db, cid)
            pending = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts < MAX_ATTEMPTS)).scalar_one()
            parked = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts >= MAX_ATTEMPTS)).scalar_one()
            waiting = db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status != "applied", SyncInbox.status != "conflict")).scalar_one()
            cursor = int(capture.get_state(db, "pull_cursor", 0) or 0)
            product_alias = _product_aliases(db)
            counters = {str(u).lower(): (n, int(q or 0)) for u, n, q in db.execute(select(Product.sync_uuid, Product.name, Product.stock_qty).where(Product.client_id == cid)).all() if u is not None}
        srv = cloud_get(agent, "/v1/integrity/summary")
        notes: list[str] = []
        report: dict = {"entities": {}, "ledger": {}, "transport": {"server_last_seq": srv["last_seq"], "pull_cursor": cursor, "behind_events": max(0, int(srv["last_seq"]) - cursor),
                                                                      "pending_events": pending, "parked_events": parked, "inbox_not_applied": waiting}}
        bad = False
        for t in ENTITY_TABLES:
            a, b = loc["entities"][t], srv["entities"].get(t, {"count": 0, "digest": _digest([])})
            row = {"local": a["count"], "cloud": b["count"], "match": a["digest"] == b["digest"]}
            if not row["match"]:
                bad = True
                cloud_u, truncated = _fetch_all_uuids(agent, t)
                ls, cs = set(loc["_sets"][t]), set(cloud_u)
                ol, oc = sorted(ls - cs), sorted(cs - ls)
                row.update(only_local_count=len(ol), only_cloud_count=len(oc), only_local=ol[:LIST_CAP], only_cloud=oc[:LIST_CAP], listing_truncated=truncated)
            report["entities"][t] = row
        lg, sg = loc["ledger"], srv["ledger"]
        report["ledger"] = {"local_movements": lg["movements"], "cloud_movements": sg["movements"], "local_qty_total": lg["qty_total"], "cloud_qty_total": sg["qty_total"],
                            "movements_match": lg["movements_digest"] == sg["movements_digest"], "products_match": lg["products"]["digest"] == sg["products"]["digest"],
                            "differences": [], "difference_count": 0}
        if not report["ledger"]["movements_match"] or not report["ledger"]["products_match"]:
            bad_before_ledger = bad
            bad = True
            cloud_sums, truncated = _fetch_all_products(agent)
            cloud_sums = fold_aliases(cloud_sums, product_alias)               # S5f-B1: a medicine created on two devices is ONE row here
            diffs = []
            for pu in sorted(set(cloud_sums) | set(loc["ledger"]["_sums"])):
                c, l = cloud_sums.get(pu, 0), loc["ledger"]["_sums"].get(pu, 0)
                if c != l:
                    name, counter = counters.get(pu, (None, None))
                    diffs.append({"product_uuid": pu, "name": name, "cloud_ledger": c, "local_ledger": l, "local_counter": counter})
            if not diffs and report["ledger"]["movements_match"] and not truncated:
                report["ledger"]["products_match"] = True                      # equal after folding: only the uuids differed, not one unit
                bad = bad_before_ledger
            report["ledger"].update(difference_count=len(diffs), differences=diffs[:PRODUCT_CAP], listing_truncated=truncated)
        # local counters against the local ledger (R6): products only; the repair stays an explicit owner action
        wrong = [{"product_uuid": pu, "name": n, "local_counter": q, "local_ledger": loc["ledger"]["_sums"].get(pu, 0)} for pu, (n, q) in counters.items() if q != loc["ledger"]["_sums"].get(pu, 0)]
        report["counters"] = {"mismatch_count": len(wrong), "mismatches": wrong[:PRODUCT_CAP]}
        if wrong:
            bad = True
        t = report["transport"]
        if t["pending_events"] or t["parked_events"] or t["behind_events"] or t["inbox_not_applied"]:
            notes.append("This device is not fully in step with the cloud (events waiting to be sent, parked, not yet pulled or not yet applied): differences may be only timing. Sync, then check again.")
        report["state"] = "match" if not bad else ("inconclusive" if notes else "mismatch")
        report["notes"] = notes + ["Nothing was changed. Differences are reported only; money and stock are never fixed automatically."]
        report["checked_at"] = datetime.now(timezone.utc).isoformat()
        with agent.sf() as db:
            capture.set_state(db, "integrity_last", json.dumps({"state": report["state"], "at": report["checked_at"], "entity_mismatches": sum(1 for r in report["entities"].values() if not r["match"]),
                                                               "ledger_differences": report["ledger"]["difference_count"], "counter_mismatches": report["counters"]["mismatch_count"]}))
            capture.log_event(db, "warning" if report["state"] != "match" else "info", "integrity_check", report["state"])
            db.commit()
        return report
