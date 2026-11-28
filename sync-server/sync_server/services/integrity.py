"""Integrity data of a store, computed from the event log (S5e). READ-ONLY: this module reports, it never changes events or business data.

What a device compares against (`GET /v1/integrity/summary`):
* entities: per entity type, the number and a digest (sha256 over the sorted uuids, one per line) of the entities that EXIST according to the log.
  Masters (product, customer ...) exist unless their LAST event is `<master>.deleted`. Documents (sale, purchase_bill, purchase, purchase_return, stock_transfer,
  expense) never disappear from the log: a void or a correction keeps the row (the desktop voids, it never physically deletes, D15 C).
* ledger: the stock movements carried by the events, de-duplicated by `movement_uuid` (a movement is applied once whatever the number of events that carry it):
  count, total quantity, digest of the uuids, and per product the sum of `qty_delta` (digest over the non-zero sums). This is the CLOUD ledger a device's
  local counters are checked against; there is no separate cloud counter.
Cost: the summary reads the store's events (it is an owner / maintenance action, not a per-sync call; the route is rate-limited like push).
"""
from __future__ import annotations

import hashlib
from collections import defaultdict

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from ..models import Event

MASTER_TYPES = ("branch", "manufacturer", "supplier", "product_category", "product", "product_batch", "customer", "customer_contact", "doctor")
DOC_TYPES = ("sale", "purchase_bill", "purchase", "purchase_return", "stock_transfer", "expense")
ENTITY_TYPES = MASTER_TYPES + DOC_TYPES
MAX_PAGE = 5000


def digest(items) -> str:
    h = hashlib.sha256()
    h.update("\n".join(sorted(items)).encode("utf-8"))
    return h.hexdigest()


def entity_uuids(s: Session, tenant_id: str, entity_type: str) -> list[str]:
    """Sorted uuids (lower case) of the entities of this type that exist according to the log."""
    if entity_type not in ENTITY_TYPES:
        return []
    base = and_(Event.tenant_id == tenant_id, Event.entity_type == entity_type, Event.entity_uuid.isnot(None))
    if entity_type in DOC_TYPES:
        rows = s.execute(select(Event.entity_uuid).where(base).distinct()).scalars().all()
    else:
        last = select(Event.entity_uuid.label("u"), func.max(Event.seq).label("m")).where(base).group_by(Event.entity_uuid).subquery()
        rows = s.execute(select(Event.entity_uuid).join(last, and_(Event.entity_uuid == last.c.u, Event.seq == last.c.m))
                         .where(Event.tenant_id == tenant_id, Event.event_type.notlike("%.deleted"))).scalars().all()
    return sorted(str(u).lower() for u in rows)


def movements(s: Session, tenant_id: str) -> dict[str, tuple[str | None, int]]:
    """movement_uuid -> (product_uuid, qty_delta), de-duplicated, from every event that carries `payload.movements`."""
    out: dict[str, tuple[str | None, int]] = {}
    q = select(Event.payload).where(Event.tenant_id == tenant_id, Event.category == "synced-ledger").order_by(Event.seq).execution_options(yield_per=1000)
    for (payload,) in s.execute(q):
        for m in (payload or {}).get("movements") or []:
            mu = str(m.get("movement_uuid") or "").lower()
            if mu and mu not in out:
                out[mu] = (str(m["product_uuid"]).lower() if m.get("product_uuid") else None, int(m.get("qty_delta") or 0))
    return out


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
    allu = entity_uuids(s, tenant_id, entity_type)
    if after:
        allu = [u for u in allu if u > after.lower()]
    page = allu[:limit]
    return {"entity_type": entity_type, "uuids": page, "next_after": page[-1] if len(allu) > limit else None}


def product_page(s: Session, tenant_id: str, after: str | None, limit: int) -> dict:
    limit = max(1, min(int(limit), MAX_PAGE))
    sums = product_sums(movements(s, tenant_id))
    keys = sorted(k for k in sums if not after or k > after.lower())
    page = keys[:limit]
    return {"products": [{"product_uuid": k, "qty": sums[k]} for k in page], "next_after": page[-1] if len(keys) > limit else None}
