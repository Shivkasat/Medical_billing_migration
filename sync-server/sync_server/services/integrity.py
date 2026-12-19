"""Integrity data of a store, computed from the event log (S5e). Updates a rebuildable integrity index; never changes events or business records.

What a device compares against (`GET /v1/integrity/summary`):
* entities: per entity type, the number and a digest (sha256 over the sorted uuids, one per line) of the entities that EXIST according to the log.
  Masters (product, customer ...) exist unless their LAST event is `<master>.deleted`. Documents (sale, purchase_bill, purchase, purchase_return, stock_transfer,
  expense) never disappear from the log: a void or a correction keeps the row (the desktop voids, it never physically deletes, D15 C).
* ledger: the stock movements carried by the events, de-duplicated by `movement_uuid` (a movement is applied once whatever the number of events that carry it):
  count, total quantity, digest of the uuids, and per product the sum of `qty_delta` (digest over the non-zero sums). This is the CLOUD ledger a device's
  local counters are checked against; there is no separate cloud counter.
Cost: first use backfills a rebuildable index; subsequent requests catch up only new events. Pages use indexed SQL limits.
Summary digests still read the indexed entity/movement set; these maintenance endpoints remain rate-limited.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from ..models import Event, IntegrityEntity, IntegrityMovement
from .integrity_projection import ensure as ensure_projection
from .. import errors as E
import uuid

MASTER_TYPES = ("branch", "manufacturer", "supplier", "product_category", "product", "product_batch", "customer", "customer_contact", "doctor")
DOC_TYPES = ("sale", "purchase_bill", "purchase", "purchase_return", "stock_transfer", "expense")
ENTITY_TYPES = MASTER_TYPES + DOC_TYPES
MAX_PAGE = 5000


def digest(items) -> str:
    h = hashlib.sha256()
    h.update("\n".join(sorted(items)).encode("utf-8"))
    return h.hexdigest()


def _ensure(s, tenant_id):
    ensure_projection(s, tenant_id, MASTER_TYPES, DOC_TYPES)


def entity_uuids(s: Session, tenant_id: str, entity_type: str) -> list[str]:
    if entity_type not in ENTITY_TYPES:
        return []
    _ensure(s, tenant_id)
    rows = s.execute(select(IntegrityEntity.entity_uuid).where(
        IntegrityEntity.tenant_id == tenant_id, IntegrityEntity.entity_type == entity_type,
        IntegrityEntity.active.is_(True))).scalars()
    return sorted(str(value).lower() for value in rows)


def movements(s: Session, tenant_id: str) -> dict[str, tuple[str | None, int]]:
    _ensure(s, tenant_id)
    rows = s.execute(select(IntegrityMovement.movement_uuid, IntegrityMovement.product_uuid, IntegrityMovement.qty)
                     .where(IntegrityMovement.tenant_id == tenant_id))
    return {uid: (product, qty) for uid, product, qty in rows}


def product_sums(mv: dict[str, tuple[str | None, int]]) -> dict[str, int]:
    sums: dict[str, int] = defaultdict(int)
    for pu, q in mv.values():
        if pu:
            sums[pu] += q
    return {k: v for k, v in sums.items() if v != 0}


def summary(s: Session, tenant_id: str, last_seq: int) -> dict:
    ents = {}
    for t in ENTITY_TYPES:
        u = entity_uuids(s, tenant_id, t)
        ents[t] = {"count": len(u), "digest": digest(u)}
    mv = movements(s, tenant_id)
    sums = product_sums(mv)
    by_dev = dict(s.execute(select(Event.device_code, func.count()).where(Event.tenant_id == tenant_id).group_by(Event.device_code)).all())
    return {"tenant_id": tenant_id, "last_seq": last_seq, "events": int(sum(by_dev.values())), "events_by_device": {k: int(v) for k, v in sorted(by_dev.items())},
            "entities": ents,
            "ledger": {"movements": len(mv), "qty_total": int(sum(q for _, q in mv.values())), "movements_digest": digest(mv.keys()),
                       "products": {"count": len(sums), "digest": digest(f"{k}:{v}" for k, v in sums.items())}}}


def uuid_page(s: Session, tenant_id: str, entity_type: str, after: str | None, limit: int) -> dict:
    limit = max(1, min(int(limit), MAX_PAGE))
    _ensure(s, tenant_id)
    q = select(IntegrityEntity.entity_uuid).where(IntegrityEntity.tenant_id == tenant_id,
        IntegrityEntity.entity_type == entity_type, IntegrityEntity.active.is_(True))
    if after:
        try:
            q = q.where(IntegrityEntity.entity_uuid > uuid.UUID(after))
        except ValueError:
            raise E.InvalidRequest("Invalid entity cursor.") from None
    values = [str(value).lower() for value in s.execute(q.order_by(IntegrityEntity.entity_uuid).limit(limit + 1)).scalars()]
    page = values[:limit]
    return {"entity_type": entity_type, "uuids": page, "next_after": page[-1] if len(values) > limit else None}


def product_page(s: Session, tenant_id: str, after: str | None, limit: int) -> dict:
    limit = max(1, min(int(limit), MAX_PAGE))
    _ensure(s, tenant_id)
    qty = func.sum(IntegrityMovement.qty)
    q = select(IntegrityMovement.product_uuid, qty).where(IntegrityMovement.tenant_id == tenant_id,
        IntegrityMovement.product_uuid.isnot(None))
    if after:
        q = q.where(IntegrityMovement.product_uuid > after.lower())
    rows = s.execute(q.group_by(IntegrityMovement.product_uuid).having(qty != 0)
                     .order_by(IntegrityMovement.product_uuid).limit(limit + 1)).all()
    page = rows[:limit]
    return {"products": [{"product_uuid": key, "qty": int(total)} for key, total in page],
            "next_after": page[-1][0] if len(rows) > limit else None}
