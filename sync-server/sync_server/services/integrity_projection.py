"""Transactional, rebuildable index of the immutable event log.

Catch up once per tenant/log position, not once per pagination page. The tenant
lock is shared with event push so a checkpoint never observes a partial batch.
Only these derived tables are written; events remain the source of truth.
"""
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from ..models import Event, IntegrityCursor, IntegrityEntity, IntegrityMovement, Tenant


def ensure(s, tenant_id, master_types, doc_types):
    tenant = s.execute(select(Tenant).where(Tenant.tenant_id == tenant_id).with_for_update()).scalar_one()
    checkpoint = s.get(IntegrityCursor, tenant_id)
    after = checkpoint.seq if checkpoint else 0
    if after == tenant.last_seq:
        return
    insert = sqlite_insert if s.bind.dialect.name == "sqlite" else pg_insert
    entities, movements = {}, {}

    def flush():
        if entities:
            statement = insert(IntegrityEntity).values(list(entities.values()))
            s.execute(statement.on_conflict_do_update(
                index_elements=["tenant_id", "entity_type", "entity_uuid"], set_={"active": statement.excluded.active}))
            entities.clear()
        if movements:
            s.execute(insert(IntegrityMovement).values(list(movements.values())).on_conflict_do_nothing(
                index_elements=["tenant_id", "movement_uuid"]))
            movements.clear()

    events = s.execute(select(Event).where(Event.tenant_id == tenant_id, Event.seq > after,
                       Event.seq <= tenant.last_seq).order_by(Event.seq).execution_options(yield_per=100)).scalars()
    for event in events:
        if event.entity_uuid is not None and event.entity_type in (*master_types, *doc_types):
            key = (event.entity_type, event.entity_uuid)
            entities[key] = {"tenant_id": tenant_id, "entity_type": event.entity_type, "entity_uuid": event.entity_uuid,
                             "active": event.entity_type in doc_types or not event.event_type.endswith(".deleted")}
        if event.category == "synced-ledger":
            for move in (event.payload or {}).get("movements") or []:
                uid = str(move.get("movement_uuid") or "").lower()
                if uid and uid not in movements:
                    movements[uid] = {"tenant_id": tenant_id, "movement_uuid": uid,
                                      "product_uuid": str(move["product_uuid"]).lower() if move.get("product_uuid") else None,
                                      "qty": int(move.get("qty_delta") or 0)}
                if len(movements) >= 1000:
                    flush()
        if len(entities) >= 500:
            flush()
    flush()
    if checkpoint is None:
        s.add(IntegrityCursor(tenant_id=tenant_id, seq=tenant.last_seq))
    else:
        checkpoint.seq = tenant.last_seq
    s.flush()
