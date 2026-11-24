"""Public-API business logic: activate, refresh, deactivate. Everything the desktop app can do lives here."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import errors as E
from ..clock import iso
from ..context import Context
from ..crypto_util import ct_equal, hash_licence_key, new_device_secret, sha256_hex
from ..keys import encode_licence_token
from ..models import Activation, Device, Licence, RequestNonce, Tenant
from ..schemas import SyncTokenRequest, ActivateRequest, DeactivateRequest, RefreshRequest
from . import audit
from . import sync_push
from ..sync_token import encode_sync_token

log = logging.getLogger("license_server.licences")


def build_payload(lic: Licence, tenant: Tenant, device: Device, nonce: str, now: datetime) -> dict[str, Any]:
    limits = dict(lic.limits or {})
    limits["device_limit"] = lic.device_limit
    return {
        "schema": 1,
        "licence_id": str(lic.id),
        "tenant_id": tenant.store_id,          # = clients.client_code on the desktop (ADR D8)
        "device_id": str(device.id),
        "plan": lic.plan,
        "term": lic.term,
        "limits": limits,
        "starts_at": iso(lic.starts_at),
        "expires_at": iso(lic.expires_at),
        "issued_at": iso(now),
        "offline_grace_days": lic.offline_grace_days,
        "nonce": nonce,                        # echo of the client's request nonce: binds the response to ONE request
        "response_id": str(uuid.uuid4()),
    }


def _use_nonce(db: Session, nonce: str, now: datetime) -> None:
    try:
        with db.begin_nested():
            db.add(RequestNonce(nonce_hash=sha256_hex(nonce), created_at=now))
    except IntegrityError:
        raise E.NonceReplayed() from None


def _check_usable(lic: Licence, tenant: Tenant, claimed_tenant: str | None, now: datetime) -> None:
    """Order matters for the message the shop owner sees: revoked, wrong store, not started, expired."""
    if lic.status == "revoked":
        raise E.LicenceRevoked(details={"revoked_at": iso(lic.revoked_at) if lic.revoked_at else None})
    if claimed_tenant is not None and claimed_tenant != tenant.store_id:
        raise E.WrongTenant()
    if now < lic.starts_at:
        raise E.LicenceNotStarted(details={"starts_at": iso(lic.starts_at)})
    if now >= lic.expires_at:
        raise E.LicenceExpired(details={"expires_at": iso(lic.expires_at)})


def _active_count(db: Session, licence_id: uuid.UUID) -> int:
    return db.execute(select(func.count()).select_from(Device).where(Device.licence_id == licence_id, Device.status == "active")).scalar_one()


def _log(db: Session, now: datetime, lic: Licence, dev: Device | None, action: str, ip: str | None, version: str | None) -> None:
    db.add(Activation(licence_id=lic.id, device_id=dev.id if dev else None, at=now, action=action, result="ok", ip=ip, app_version=version))


def _record_denial(ctx: Context, holder: dict, action: str, code: str, ip: str | None, version: str | None) -> None:
    try:
        db = ctx.sessionmaker()
        try:
            db.add(Activation(licence_id=holder.get("licence_id"), device_id=holder.get("device_id"), at=ctx.clock.now(),
                              action=action, result="denied", error_code=code, ip=ip, app_version=version))
            db.commit()
        finally:
            db.close()
    except Exception:   # a failed history write must never change the answer the client gets
        log.exception("could not record denied attempt")


def _run(ctx: Context, action: str, ip: str | None, version: str | None, fn: Callable[[Session, dict], Any]) -> Any:
    holder: dict[str, Any] = {}
    db = ctx.sessionmaker()
    try:
        out = fn(db, holder)
        db.commit()
        return out
    except E.ApiError as exc:
        db.rollback()
        if holder.get("licence_id") is not None and exc.code != "nonce_replayed":
            _record_denial(ctx, holder, action, exc.code, ip, version)
        raise
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------------------------------------------------------- activate
def activate(ctx: Context, req: ActivateRequest, ip: str | None) -> dict[str, Any]:
    def work(db: Session, holder: dict) -> dict:
        now = ctx.clock.now()
        _use_nonce(db, req.nonce, now)
        key_hash = hash_licence_key(req.license_key)
        if key_hash is None:
            raise E.LicenceUnknown()
        # FOR UPDATE: two simultaneous activations of one licence queue here, so the device limit cannot be beaten by a race
        lic = db.execute(select(Licence).where(Licence.key_hash == key_hash).with_for_update()).scalar_one_or_none()
        if lic is None:
            raise E.LicenceUnknown()
        holder["licence_id"] = lic.id
        tenant = db.get(Tenant, lic.tenant_id)
        _check_usable(lic, tenant, req.tenant_id, now)

        dev = db.execute(select(Device).where(Device.licence_id == lic.id, Device.fingerprint_hash == req.fingerprint_hash)).scalar_one_or_none()
        needs_slot = dev is None or dev.status != "active"
        if needs_slot and _active_count(db, lic.id) >= lic.device_limit:
            raise E.DeviceLimitReached(details={"device_limit": lic.device_limit})
        secret = new_device_secret()
        if dev is None:
            action = "activate"
            dev = Device(licence_id=lic.id, fingerprint_hash=req.fingerprint_hash, name=req.device_name, secret_hash=sha256_hex(secret),
                         status="active", first_seen_at=now, last_seen_at=now, app_version=req.app_version)
            db.add(dev)
            db.flush()
        else:
            action = "reactivate"
            dev.name, dev.secret_hash, dev.status = req.device_name, sha256_hex(secret), "active"   # a new secret: an old copy of the install stops working
            dev.last_seen_at, dev.app_version = now, req.app_version
            dev.deactivated_at = dev.deactivated_by = None
        holder["device_id"] = dev.id
        _log(db, now, lic, dev, action, ip, req.app_version)
        audit.write(db, now, actor_type="device", actor_id=str(dev.id), action=f"device.{action}", entity_type="licence",
                    entity_id=str(lic.id), detail={"device_name": dev.name, "app_version": req.app_version}, ip=ip)
        token = encode_licence_token(ctx.signer, build_payload(lic, tenant, dev, req.nonce, now))
        return {"token": token, "kid": ctx.signer.kid, "device_id": str(dev.id), "device_secret": secret, "status": action}

    return _run(ctx, "activate", ip, req.app_version, work)


# ---------------------------------------------------------------- refresh (= verify + refresh)
def refresh(ctx: Context, req: RefreshRequest, ip: str | None) -> dict[str, Any]:
    def work(db: Session, holder: dict) -> dict:
        now = ctx.clock.now()
        _use_nonce(db, req.nonce, now)
        dev = db.get(Device, req.device_id)
        if dev is None:
            raise E.DeviceUnknown()
        holder["licence_id"], holder["device_id"] = dev.licence_id, dev.id
        if not ct_equal(sha256_hex(req.device_secret), dev.secret_hash):
            raise E.DeviceAuthFailed()
        lic = db.get(Licence, dev.licence_id)
        tenant = db.get(Tenant, lic.tenant_id)
        if dev.status != "active":
            raise E.DeviceDeactivated()
        _check_usable(lic, tenant, req.tenant_id, now)
        if dev.fingerprint_hash != req.fingerprint_hash:
            raise E.FingerprintMismatch()
        dev.last_seen_at, dev.app_version = now, req.app_version or dev.app_version
        _log(db, now, lic, dev, "refresh", ip, req.app_version)
        token = encode_licence_token(ctx.signer, build_payload(lic, tenant, dev, req.nonce, now))
        return {"token": token, "kid": ctx.signer.kid}

    return _run(ctx, "refresh", ip, req.app_version, work)


# ---------------------------------------------------------------- sync access token (S5c)
def sync_token(ctx: Context, req: SyncTokenRequest, ip: str | None) -> dict[str, Any]:
    """Same checks as refresh (device secret, active device, usable licence, fingerprint, one-time nonce), then a SHORT-lived sync access token for the sync server."""
    def work(db: Session, holder: dict) -> dict:
        now = ctx.clock.now()
        _use_nonce(db, req.nonce, now)
        dev = db.get(Device, req.device_id)
        if dev is None:
            raise E.DeviceUnknown()
        holder["licence_id"], holder["device_id"] = dev.licence_id, dev.id
        if not ct_equal(sha256_hex(req.device_secret), dev.secret_hash):
            raise E.DeviceAuthFailed()
        lic = db.get(Licence, dev.licence_id)
        tenant = db.get(Tenant, lic.tenant_id)
        if dev.status != "active":
            raise E.DeviceDeactivated()
        _check_usable(lic, tenant, req.tenant_id, now)
        if dev.fingerprint_hash != req.fingerprint_hash:
            raise E.FingerprintMismatch()
        dev.last_seen_at = now
        ttl = ctx.settings.sync_token_ttl_seconds
        token = encode_sync_token(ctx.signer, tenant_id=tenant.store_id, licence_device_id=str(dev.id), licence_id=str(lic.id), licence_expires_at=lic.expires_at,
                                  issued_at=now, ttl_seconds=ttl)
        return {"token": token, "kid": ctx.signer.kid, "expires_in": ttl, "tenant_id": tenant.store_id}

    return _run(ctx, "refresh", ip, req.app_version, work)


# ---------------------------------------------------------------- deactivate (device side)
def deactivate(ctx: Context, req: DeactivateRequest, ip: str | None) -> dict[str, Any]:
    def work(db: Session, holder: dict) -> dict:
        now = ctx.clock.now()
        dev = db.get(Device, req.device_id)
        if dev is None:
            raise E.DeviceUnknown()
        holder["licence_id"], holder["device_id"] = dev.licence_id, dev.id
        if not ct_equal(sha256_hex(req.device_secret), dev.secret_hash):
            raise E.DeviceAuthFailed()
        lic = db.get(Licence, dev.licence_id)
        if dev.status == "active":            # idempotent: a retry after a lost answer succeeds again
            dev.status, dev.deactivated_at, dev.deactivated_by = "deactivated", now, "device"
            sync_push.enqueue(db, now, dev, "revoked", "deactivated by the device")
            _log(db, now, lic, dev, "deactivate", ip, None)
            audit.write(db, now, actor_type="device", actor_id=str(dev.id), action="device.deactivate", entity_type="licence",
                        entity_id=str(lic.id), detail={"by": "device"}, ip=ip)
        return {"status": "deactivated", "device_id": str(dev.id)}

    return _run(ctx, "deactivate", ip, None, work)
