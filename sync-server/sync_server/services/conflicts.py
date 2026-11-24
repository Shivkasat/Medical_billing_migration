from __future__ import annotations

from datetime import timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Limits
from ..models import Conflict
from .auth import Principal


def _utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def upload(s: Session, p: Principal, items, limits: Limits) -> dict:
    """Idempotent by conflict_uuid inside the caller's tenant. A later upload that adds resolved_at / resolution updates the record; anything else is a duplicate."""
    ids = [i.conflict_uuid for i in items]
    have = {c.conflict_uuid: c for c in s.execute(select(Conflict).where(Conflict.tenant_id == p.tenant_id, Conflict.conflict_uuid.in_(ids))).scalars()}
    results, seen = [], set()
    for i in items:
        cur = have.get(i.conflict_uuid)
        if i.conflict_uuid in seen:
            results.append({"conflict_uuid": str(i.conflict_uuid), "status": "duplicate"})
            continue
        seen.add(i.conflict_uuid)
        if cur is None:
            s.add(Conflict(tenant_id=p.tenant_id, conflict_uuid=i.conflict_uuid, device_id=p.device_id, event_uuid=i.event_uuid, entity_type=i.entity_type,
                           entity_uuid=i.entity_uuid, field=i.field, local_value=(i.local_value or "")[:limits.max_conflict_value_chars] if i.local_value is not None else None,
                           remote_value=(i.remote_value or "")[:limits.max_conflict_value_chars] if i.remote_value is not None else None,
                           detected_at=_utc(i.detected_at), resolved_at=_utc(i.resolved_at) if i.resolved_at else None, resolution=i.resolution, received_at=p.now))
            results.append({"conflict_uuid": str(i.conflict_uuid), "status": "accepted"})
        elif cur.device_id != p.device_id:
            results.append({"conflict_uuid": str(i.conflict_uuid), "status": "rejected", "code": "device_mismatch", "message": "Reported by another device."})
        elif i.resolved_at and cur.resolved_at is None:
            cur.resolved_at, cur.resolution = _utc(i.resolved_at), i.resolution
            results.append({"conflict_uuid": str(i.conflict_uuid), "status": "updated"})
        else:
            results.append({"conflict_uuid": str(i.conflict_uuid), "status": "duplicate"})
    return {"results": results}


def list_for_tenant(s: Session, p: Principal, limit: int) -> list[dict]:
    rows = s.execute(select(Conflict).where(Conflict.tenant_id == p.tenant_id).order_by(Conflict.received_at.desc(), Conflict.conflict_uuid).limit(limit)).scalars().all()
    f = lambda d: d.isoformat().replace("+00:00", "Z") if d else None          # noqa: E731
    return [{"conflict_uuid": str(c.conflict_uuid), "device_id": str(c.device_id), "event_uuid": str(c.event_uuid) if c.event_uuid else None, "entity_type": c.entity_type,
             "entity_uuid": str(c.entity_uuid) if c.entity_uuid else None, "field": c.field, "local_value": c.local_value, "remote_value": c.remote_value,
             "detected_at": f(c.detected_at), "resolved_at": f(c.resolved_at), "resolution": c.resolution, "received_at": f(c.received_at)} for c in rows]
