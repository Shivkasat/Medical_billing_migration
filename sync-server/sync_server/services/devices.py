from __future__ import annotations

import string
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import errors as E
from ..config import Limits
from ..models import Device, Tenant
from . import audit
from . import pairing as pairing_svc
from . import policy as policy_svc
from .auth import Principal, tenant_exists_or_create


def device_code(ordinal: int) -> str:
    """1 -> A ... 26 -> Z, 27 -> AA ... (D5: the short code used in INV-<DEV>-YYYYMMDD-NNNN). Never reused inside a store."""
    letters, n = "", ordinal
    while n > 0:
        n, r = divmod(n - 1, 26)
        letters = string.ascii_uppercase[r] + letters
    return letters


def register(s: Session, p: Principal, device_id, label: str | None, app_version: str | None, limits: Limits, *, pairing_code: str | None = None) -> dict:
    """Idempotent: the same licence device with the same device_id gets the same code again."""
    tenant_exists_or_create(s, p.tenant_id, p.now)
    tenant = s.execute(select(Tenant).where(Tenant.tenant_id == p.tenant_id).with_for_update().execution_options(populate_existing=True)).scalar_one()      # serialises registrations of one store
    if tenant.status != "active":
        raise E.TenantSuspended()
    dev = s.get(Device, (p.tenant_id, p.licence_device_id))
    if dev is not None:
        if dev.status == "revoked":
            raise E.DeviceRevoked()
        if dev.device_id != device_id:
            raise E.DeviceConflict()
        dev.last_seen_at = p.now
        dev.label = label or dev.label
        dev.app_version = app_version or dev.app_version
    else:
        taken = s.execute(select(Device.licence_device_id).where(Device.tenant_id == p.tenant_id, Device.device_id == device_id)).first()
        if taken:
            raise E.DeviceIdTaken()
        pairing_svc.check(s, p.tenant_id, pairing_code, p.now)       # S5e (R18): only a NEW device, only when the owner set a code for the store
        code = device_code(tenant.next_device_ordinal)
        tenant.next_device_ordinal += 1
        dev = Device(tenant_id=p.tenant_id, licence_device_id=p.licence_device_id, device_id=device_id, device_code=code, status="active", label=label,
                     app_version=app_version, first_seen_at=p.now, last_seen_at=p.now)
        s.add(dev)
        audit.record(s, p.now, p.tenant_id, f"device:{p.licence_device_id}", "device_registered", {"device_code": code})
    s.flush()
    return {"device_id": str(dev.device_id), "device_code": dev.device_code, "tenant_id": p.tenant_id, "last_seq": tenant.last_seq,
            "policy_version": tenant.policy_version, "policy": {g: v["enabled"] for g, v in policy_svc.describe(s, p.tenant_id)["entities"].items()},
            "limits": limits.as_json(), "own_events": int(dev.events_pushed or 0)}


def heartbeat(s: Session, p: Principal, app_version: str | None, pending: int | None, last_cursor: int | None, limits: Limits) -> dict:
    dev = s.get(Device, (p.tenant_id, p.licence_device_id))
    dev.last_seen_at = p.now
    if app_version:
        dev.app_version = app_version
    if pending is not None:
        dev.pending_events = pending
    if last_cursor is not None:
        dev.last_pull_cursor = last_cursor
    t = s.get(Tenant, p.tenant_id)
    return {"status": "ok", "server_time": p.now.strftime("%Y-%m-%dT%H:%M:%SZ"), "device_code": dev.device_code, "last_seq": t.last_seq,
            "policy_version": t.policy_version, "limits": limits.as_json(), "own_events": int(dev.events_pushed or 0)}


def list_devices(s: Session, tenant_id: str) -> list[dict]:
    """Owner view for recovery: which device ids / codes exist and how many events each has in the log."""
    rows = s.execute(select(Device).where(Device.tenant_id == tenant_id).order_by(Device.device_code)).scalars().all()
    return [{"device_id": str(d.device_id) if d.device_id else None, "device_code": d.device_code, "status": d.status, "label": d.label, "licence_device_id": str(d.licence_device_id),
             "events_pushed": int(d.events_pushed or 0), "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None} for d in rows]


def rebind(s: Session, tenant_id: str, device_id, new_licence_device_id, actor: str, now: datetime) -> dict:
    """Recovery (S5d R5), OWNER ONLY: a device whose computer was replaced (new licence device id) takes over its OLD device id and code, so its own events, its
    invoice-number prefix and its history stay its own. The old licence device id stops working for this identity. Never creates a new identity, never deletes events."""
    dev = s.execute(select(Device).where(Device.tenant_id == tenant_id, Device.device_id == device_id).with_for_update()).scalar_one_or_none()
    if dev is None:
        raise E.NotFound("No device with this device id in this store.")
    if dev.status == "revoked":
        raise E.DeviceRevoked("This device is revoked; restore it first, then rebind.")
    if s.get(Device, (tenant_id, new_licence_device_id)) is not None:
        raise E.DeviceConflict("The new licence device is already registered as another device.")
    old = dev.licence_device_id
    dev.licence_device_id = new_licence_device_id
    audit.record(s, now, tenant_id, actor, "device_rebound", {"device_code": dev.device_code, "old_licence_device_id": str(old), "new_licence_device_id": str(new_licence_device_id)})
    s.flush()
    return {"device_id": str(device_id), "device_code": dev.device_code, "licence_device_id": str(new_licence_device_id), "events_pushed": int(dev.events_pushed or 0)}


def set_tenant_status(s: Session, tenant_id: str, status: str, actor: str, now: datetime) -> dict:
    if status not in ("active", "suspended"):
        raise E.InvalidRequest("status must be 'active' or 'suspended'.")
    t = tenant_exists_or_create(s, tenant_id, now)
    t.status, t.updated_at = status, now
    audit.record(s, now, tenant_id, actor, "tenant_status", {"status": status})
    return {"tenant_id": tenant_id, "status": status}


def set_device_status(s: Session, tenant_id: str, licence_device_id, status: str, reason: str | None, actor: str, now: datetime) -> dict:
    """Revocation pushed by the licence server (decision A). A device revoked before it registered gets a row too, so it can never register."""
    if status not in ("active", "revoked"):
        raise E.InvalidRequest("status must be 'active' or 'revoked'.")
    tenant_exists_or_create(s, tenant_id, now)
    dev = s.get(Device, (tenant_id, licence_device_id))
    if dev is None:
        if status == "active":
            return {"tenant_id": tenant_id, "licence_device_id": str(licence_device_id), "status": "active", "registered": False}
        dev = Device(tenant_id=tenant_id, licence_device_id=licence_device_id, device_id=None, device_code=None, status="revoked", first_seen_at=now, last_seen_at=now)
        s.add(dev)
    dev.status = status
    dev.revoked_at, dev.revoked_reason = (now, reason) if status == "revoked" else (None, None)
    audit.record(s, now, tenant_id, actor, "device_status", {"licence_device_id": str(licence_device_id), "status": status})
    return {"tenant_id": tenant_id, "licence_device_id": str(licence_device_id), "status": status, "registered": dev.device_id is not None}
