"""S7: read-only fleet views for the dashboard: which computers run which version, who has not been seen, what was refused. Changes nothing.
A device's version is what it told the licence server at its last activation / refresh (it is not a measurement)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import iso
from ..models import Activation, Customer, Device, Licence, Release, SyncNotification, Tenant
from ..update_verify import UpdateError, parse_version

STALE_DAYS_DEFAULT = 14


def _pv(text: str | None):
    try:
        return parse_version(text) if text else None
    except UpdateError:
        return None


def licence_state(l: Licence, now: datetime) -> str:
    if l.status == "revoked":
        return "revoked"
    if l.expires_at <= now:
        return "expired"
    if l.starts_at > now:
        return "not_started"
    return "active"


def version_standing(version: str | None, latest: str | None, min_supported: str | None) -> str:
    """unknown | unsupported (older than the minimum the last release asks for) | behind (older than the newest stable) | current."""
    v = _pv(version)
    if v is None:
        return "unknown"
    if min_supported and _pv(min_supported) and v < _pv(min_supported):
        return "unsupported"
    if latest and _pv(latest) and v < _pv(latest):
        return "behind"
    return "current"


def latest_stable(db: Session) -> Release | None:
    rows = db.execute(select(Release).where(Release.channel == "stable")).scalars().all()
    return max(rows, key=lambda r: _pv(r.version) or (0,), default=None)


def devices(db: Session, now: datetime, *, status: str | None, version: str | None, stale_days: int | None, store_id: str | None, q: str | None,
            limit: int, offset: int) -> dict[str, Any]:
    stmt = (select(Device, Licence, Tenant, Customer).join(Licence, Licence.id == Device.licence_id).join(Tenant, Tenant.id == Licence.tenant_id)
            .join(Customer, Customer.id == Tenant.customer_id).order_by(Device.last_seen_at.desc(), Device.id))
    if status:
        stmt = stmt.where(Device.status == status)
    if version == "unknown":
        stmt = stmt.where(Device.app_version.is_(None))
    elif version:
        stmt = stmt.where(Device.app_version == version)
    if stale_days:
        stmt = stmt.where(Device.status == "active", Device.last_seen_at < now - timedelta(days=stale_days))
    if store_id:
        stmt = stmt.where(Tenant.store_id == store_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Device.name.ilike(like) | Customer.name.ilike(like) | Tenant.name.ilike(like))
    rows = db.execute(stmt.limit(limit).offset(offset)).all()
    rel = latest_stable(db)
    latest, minsup = (rel.version, rel.min_supported_version) if rel else (None, None)
    return {"items": [{
        "device_id": str(d.id), "name": d.name, "status": d.status, "app_version": d.app_version, "standing": version_standing(d.app_version, latest, minsup),
        "first_seen_at": iso(d.first_seen_at), "last_seen_at": iso(d.last_seen_at), "days_since_seen": max(0, (now - d.last_seen_at).days),
        "licence_id": str(l.id), "licence_state": licence_state(l, now), "store_id": t.store_id, "tenant_name": t.name, "customer_name": c.name,
        "customer_id": str(c.id)} for d, l, t, c in rows], "latest_stable": latest, "min_supported": minsup}


def versions(db: Session, now: datetime) -> dict[str, Any]:
    rows = db.execute(select(Device.app_version, func.count()).join(Licence, Licence.id == Device.licence_id)
                      .where(Device.status == "active", Licence.status == "active", Licence.expires_at > now).group_by(Device.app_version)).all()
    rel = latest_stable(db)
    latest, minsup = (rel.version, rel.min_supported_version) if rel else (None, None)
    items = sorted(({"version": v, "devices": n, "standing": version_standing(v, latest, minsup)} for v, n in rows),
                   key=lambda x: _pv(x["version"]) or (-1,), reverse=True)
    totals: dict[str, int] = {}
    for i in items:
        totals[i["standing"]] = totals.get(i["standing"], 0) + i["devices"]
    return {"items": items, "latest_stable": latest, "min_supported": minsup, "by_standing": totals,
            "note": "Versions are what each computer last told the licence server. Without a registered stable release every version shows as current."}


def denied(db: Session, now: datetime, *, hours: int, limit: int) -> dict[str, Any]:
    rows = db.execute(select(Activation, Licence, Tenant).outerjoin(Licence, Licence.id == Activation.licence_id).outerjoin(Tenant, Tenant.id == Licence.tenant_id)
                      .where(Activation.result == "denied", Activation.at >= now - timedelta(hours=hours)).order_by(Activation.id.desc()).limit(limit)).all()
    return {"items": [{"at": iso(a.at), "action": a.action, "error_code": a.error_code, "app_version": a.app_version, "ip": a.ip,
                       "licence_id": str(a.licence_id) if a.licence_id else None, "store_id": t.store_id if t else None, "tenant_name": t.name if t else None} for a, l, t in rows]}


def overview(db: Session, now: datetime) -> dict[str, Any]:
    """Extra numbers for the dashboard's first screen (added to the existing /summary)."""
    def n(stmt):
        return db.execute(stmt).scalar_one()
    return {
        "devices_stale": n(select(func.count()).select_from(Device).where(Device.status == "active", Device.last_seen_at < now - timedelta(days=STALE_DAYS_DEFAULT))),
        "stale_days": STALE_DAYS_DEFAULT,
        "licences_expiring_30d": n(select(func.count()).select_from(Licence).where(Licence.status == "active", Licence.expires_at > now, Licence.expires_at <= now + timedelta(days=30))),
        "denied_24h": n(select(func.count()).select_from(Activation).where(Activation.result == "denied", Activation.at >= now - timedelta(hours=24))),
        "sync_pushes_pending": n(select(func.count()).select_from(SyncNotification).where(SyncNotification.status == "pending")),
        "sync_pushes_failing": n(select(func.count()).select_from(SyncNotification).where(SyncNotification.status == "pending", SyncNotification.attempts >= 3)),
    }
