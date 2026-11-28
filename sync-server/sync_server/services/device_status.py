"""Per-device status of a store (S5e): what the admin dashboard and the owner's device list read. Read-only.

health: `revoked` | `silent` (not seen for SILENT_AFTER) | `behind` (seen recently but has not applied everything: lag > 0) | `ok`.
lag_events = tenant.last_seq - the device's last reported pull cursor (from its heartbeat); None until the first heartbeat.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Device, Tenant

SILENT_AFTER = timedelta(minutes=10)           # the agent's heartbeat is every 60 s by default


def _iso(d: datetime | None) -> str | None:
    return d.isoformat().replace("+00:00", "Z") if d else None


def overview(s: Session, tenant_id: str, now: datetime, *, ops_view: bool = False, own_licence_device_id=None) -> dict:
    t = s.get(Tenant, tenant_id)
    last_seq = int(t.last_seq) if t else 0
    rows = s.execute(select(Device).where(Device.tenant_id == tenant_id).order_by(Device.device_code)).scalars().all()
    out = []
    for d in rows:
        seen = d.last_seen_at
        lag = None if d.last_pull_cursor is None else max(0, last_seq - int(d.last_pull_cursor))
        if d.status == "revoked":
            health = "revoked"
        elif seen is None or now - seen > SILENT_AFTER:
            health = "silent"
        elif lag:
            health = "behind"
        else:
            health = "ok"
        item = {"device_code": d.device_code, "label": d.label, "status": d.status, "app_version": d.app_version, "health": health,
                "last_seen_at": _iso(seen), "seconds_since_seen": int((now - seen).total_seconds()) if seen else None, "last_push_at": _iso(d.last_push_at),
                "events_pushed": int(d.events_pushed or 0), "pending_events": d.pending_events, "last_pull_cursor": d.last_pull_cursor, "lag_events": lag,
                "first_seen_at": _iso(d.first_seen_at), "revoked_at": _iso(d.revoked_at), "revoked_reason": d.revoked_reason}
        if ops_view:
            item.update(device_id=str(d.device_id) if d.device_id else None, licence_device_id=str(d.licence_device_id))
        else:
            item["this_device"] = own_licence_device_id is not None and d.licence_device_id == own_licence_device_id
        out.append(item)
    counts = {h: sum(1 for x in out if x["health"] == h) for h in ("ok", "behind", "silent", "revoked")}
    return {"tenant_id": tenant_id, "server_time": _iso(now), "last_seq": last_seq, "tenant_status": t.status if t else None, "devices": out, "summary": counts}
