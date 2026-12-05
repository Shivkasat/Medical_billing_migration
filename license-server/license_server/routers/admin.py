"""Admin API for the later dashboard (S7). Bearer session token, role checks, per-session rate limit, audit log for every change."""
from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from .. import errors as E
from ..clock import iso
from ..db import unit_of_work
from ..keys import encode_owner_recovery
from ..models import Activation, AdminUser, AuditLog, Customer, Device, Licence, Release, Tenant
from ..schemas import (AdminUserCreate, AdminUserPatch, ChangePassword, CustomerCreate, CustomerPatch, LicenceCreate, LicencePatch, LoginRequest, MfaCode, MfaDisable,
                       ReleaseRegister, RenewRequest, RevokeRequest, TenantCreate)
from ..services import admin as svc
from ..services import audit
from ..services import fleet as fleet_svc
from ..services import releases as rel_svc
from ..services import sync_status as sync_svc
from .deps import ANY, OWNER, SELF, SUPPORT, client_ip, get_ctx, limit

router = APIRouter(prefix="/admin/v1", tags=["admin"])
STORE_ID_RE = r"[A-Za-z0-9][A-Za-z0-9_-]{2,19}"


@router.post("/devices/{device_id}/owner-recovery")
def issue_owner_recovery(device_id: uuid.UUID, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    now = ctx.clock.now()
    ip = client_ip(request, ctx.settings.trust_proxy_hops)
    limit(ctx, "owner_recovery", str(p.user_id), 5, 60)
    with unit_of_work(ctx.sessionmaker) as db:
        device = db.get(Device, device_id)
        if device is None or device.status != "active":
            raise E.Forbidden("Select an active computer.")
        licence = device.licence
        if licence.status != "active" or not licence.starts_at <= now < licence.expires_at:
            raise E.Forbidden("The computer needs an active licence.")
        expires = min(now + timedelta(minutes=10), licence.expires_at)
        recovery_id = str(uuid.uuid4())
        code = encode_owner_recovery(ctx.signer, {"device_id": str(device.id), "tenant_id": licence.tenant.store_id,
                                                 "issued_at": iso(now), "expires_at": iso(expires), "id": recovery_id})
        audit.write(db, now, actor_type="admin", actor_id=str(p.user_id), action="owner_recovery.issued",
                    entity_type="device", entity_id=str(device.id), detail={"recovery_id": recovery_id}, ip=ip)
    return JSONResponse({"code": code, "expires_at": iso(expires)}, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- auth
@router.post("/auth/login")
def login(body: LoginRequest, request: Request):
    ctx = get_ctx(request)
    ip = client_ip(request, ctx.settings.trust_proxy_hops)
    limit(ctx, "adm_login_ip", ip or "-", ctx.settings.rl_admin_login_ip_per_min, 60)
    return svc.login(ctx, body.username, body.password, ip, body.otp)


@router.post("/auth/logout")
def logout(request: Request, p: svc.Principal = Depends(SELF)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        svc.logout(db, p, ctx.clock.now(), client_ip(request, ctx.settings.trust_proxy_hops))
    return {"status": "logged_out"}


@router.get("/auth/me")
def me(request: Request, p: svc.Principal = Depends(SELF)):
    ctx = get_ctx(request)
    return {"id": str(p.user_id), "username": p.username, "role": p.role, "mfa_enabled": p.mfa, "mfa_available": bool(ctx.settings.mfa_key),
            "mfa_required": ctx.settings.admin_require_mfa, "sync_configured": bool(ctx.settings.sync_server_url)}


@router.post("/auth/change-password")
def change_password(body: ChangePassword, request: Request, p: svc.Principal = Depends(SELF)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        svc.change_own_password(db, ctx.clock.now(), p, body.current_password, body.new_password, client_ip(request, ctx.settings.trust_proxy_hops))
    return {"status": "changed"}


@router.post("/auth/mfa/setup")
def mfa_setup(request: Request, p: svc.Principal = Depends(SELF)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.mfa_setup(ctx, db, p, client_ip(request, ctx.settings.trust_proxy_hops))


@router.post("/auth/mfa/enable")
def mfa_enable(body: MfaCode, request: Request, p: svc.Principal = Depends(SELF)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        svc.mfa_enable(ctx, db, p, body.code, client_ip(request, ctx.settings.trust_proxy_hops))
    return {"status": "enabled"}


@router.post("/auth/mfa/disable")
def mfa_disable(body: MfaDisable, request: Request, p: svc.Principal = Depends(SELF)):
    ctx = get_ctx(request)
    if ctx.settings.admin_require_mfa:
        raise E.Forbidden("This server requires two-step sign-in; it cannot be turned off.")
    with unit_of_work(ctx.sessionmaker) as db:
        svc.mfa_disable(ctx, db, p, body.password, body.code, client_ip(request, ctx.settings.trust_proxy_hops))
    return {"status": "disabled"}


# ---------------------------------------------------------------- admin users (owner only)
@router.post("/admin-users", status_code=201)
def create_admin_user(body: AdminUserCreate, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        u = svc.create_admin_user(db, ctx.clock.now(), body.username, body.password, body.role, p, client_ip(request, ctx.settings.trust_proxy_hops))
        return svc.admin_user_out(u)


@router.get("/admin-users")
def list_admin_users(request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return {"items": [svc.admin_user_out(u) for u in db.execute(select(AdminUser).order_by(AdminUser.username)).scalars()]}


@router.patch("/admin-users/{user_id}")
def patch_admin_user(user_id: uuid.UUID, body: AdminUserPatch, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.admin_user_out(svc.patch_admin_user(db, ctx.clock.now(), user_id, body, p, client_ip(request, ctx.settings.trust_proxy_hops)))


@router.post("/admin-users/{user_id}/reset-mfa")
def reset_mfa(user_id: uuid.UUID, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.admin_user_out(svc.mfa_reset(db, ctx.clock.now(), user_id, p, client_ip(request, ctx.settings.trust_proxy_hops)))


# ---------------------------------------------------------------- customers / tenants
@router.post("/customers", status_code=201)
def create_customer(body: CustomerCreate, request: Request, p: svc.Principal = Depends(SUPPORT)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.customer_out(svc.create_customer(db, ctx.clock.now(), body, p, client_ip(request, ctx.settings.trust_proxy_hops)))


@router.get("/customers")
def list_customers(request: Request, q: str | None = None, limit_: int = Query(50, alias="limit", ge=1, le=200), offset: int = Query(0, ge=0), p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        stmt = select(Customer).order_by(Customer.created_at.desc(), Customer.id)
        if q:
            stmt = stmt.where(Customer.name.ilike(f"%{q}%"))
        return {"items": [svc.customer_out(c) for c in db.execute(stmt.limit(limit_).offset(offset)).scalars()]}


@router.get("/customers/{customer_id}")
def get_customer(customer_id: uuid.UUID, request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        c = db.get(Customer, customer_id)
        if c is None:
            raise E.NotFound()
        tenants = db.execute(select(Tenant).where(Tenant.customer_id == c.id).order_by(Tenant.created_at)).scalars().all()
        return svc.customer_out(c) | {"tenants": [svc.tenant_out(t) for t in tenants]}


@router.patch("/customers/{customer_id}")
def patch_customer(customer_id: uuid.UUID, body: CustomerPatch, request: Request, p: svc.Principal = Depends(SUPPORT)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.customer_out(svc.patch_customer(db, ctx.clock.now(), customer_id, body, p, client_ip(request, ctx.settings.trust_proxy_hops)))


@router.post("/tenants", status_code=201)
def create_tenant(body: TenantCreate, request: Request, p: svc.Principal = Depends(SUPPORT)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.tenant_out(svc.create_tenant(db, ctx.clock.now(), body, p, client_ip(request, ctx.settings.trust_proxy_hops)))


@router.get("/tenants")
def list_tenants(request: Request, customer_id: uuid.UUID | None = None, limit_: int = Query(50, alias="limit", ge=1, le=200), offset: int = Query(0, ge=0), p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        stmt = select(Tenant).order_by(Tenant.created_at.desc(), Tenant.id)
        if customer_id:
            stmt = stmt.where(Tenant.customer_id == customer_id)
        return {"items": [svc.tenant_out(t) for t in db.execute(stmt.limit(limit_).offset(offset)).scalars()]}


# ---------------------------------------------------------------- licences
@router.post("/licences", status_code=201)
def create_licence(body: LicenceCreate, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        lic, key = svc.create_licence(db, ctx.clock.now(), body, p, client_ip(request, ctx.settings.trust_proxy_hops))
        tenant = db.get(Tenant, lic.tenant_id)
        return {"licence": svc.licence_out(lic, tenant, 0, ctx.clock.now()), "license_key": key,
                "notice": "This is the only time the full licence key is shown. It is not stored."}


@router.get("/licences")
def list_licences(request: Request, state: str | None = Query(None, pattern="^(active|expired|revoked|not_started)$"), tenant_id: uuid.UUID | None = None,
                  store_id: str | None = None, limit_: int = Query(50, alias="limit", ge=1, le=200), offset: int = Query(0, ge=0), p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    now = ctx.clock.now()
    with unit_of_work(ctx.sessionmaker) as db:
        stmt = select(Licence, Tenant).join(Tenant, Tenant.id == Licence.tenant_id).order_by(Licence.created_at.desc(), Licence.id)
        if tenant_id:
            stmt = stmt.where(Licence.tenant_id == tenant_id)
        if store_id:
            stmt = stmt.where(Tenant.store_id == store_id)
        if state == "revoked":
            stmt = stmt.where(Licence.status == "revoked")
        elif state == "expired":
            stmt = stmt.where(Licence.status == "active", Licence.expires_at <= now)
        elif state == "not_started":
            stmt = stmt.where(Licence.status == "active", Licence.starts_at > now)
        elif state == "active":
            stmt = stmt.where(Licence.status == "active", Licence.starts_at <= now, Licence.expires_at > now)
        rows = db.execute(stmt.limit(limit_).offset(offset)).all()
        counts = dict(db.execute(select(Device.licence_id, func.count()).where(Device.status == "active", Device.licence_id.in_([l.id for l, _ in rows] or [uuid.uuid4()])).group_by(Device.licence_id)).all())
        return {"items": [svc.licence_out(l, t, counts.get(l.id, 0), now) for l, t in rows]}


@router.get("/licences/{licence_id}")
def get_licence(licence_id: uuid.UUID, request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    now = ctx.clock.now()
    with unit_of_work(ctx.sessionmaker) as db:
        lic = db.get(Licence, licence_id)
        if lic is None:
            raise E.NotFound()
        tenant = db.get(Tenant, lic.tenant_id)
        devices = db.execute(select(Device).where(Device.licence_id == lic.id).order_by(Device.first_seen_at)).scalars().all()
        history = db.execute(select(Activation).where(Activation.licence_id == lic.id).order_by(Activation.id.desc()).limit(50)).scalars().all()
        return {
            "licence": svc.licence_out(lic, tenant, sum(1 for d in devices if d.status == "active"), now),
            "tenant": svc.tenant_out(tenant),
            "devices": [svc.device_out(d) for d in devices],
            "activations": [{"at": iso(a.at), "action": a.action, "result": a.result, "error_code": a.error_code, "device_id": str(a.device_id) if a.device_id else None,
                             "app_version": a.app_version, "ip": a.ip} for a in history],
        }


@router.patch("/licences/{licence_id}")
def patch_licence(licence_id: uuid.UUID, body: LicencePatch, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.licence_out(svc.patch_licence(db, ctx.clock.now(), licence_id, body, p, client_ip(request, ctx.settings.trust_proxy_hops)), now=ctx.clock.now())


@router.post("/licences/{licence_id}/renew")
def renew(licence_id: uuid.UUID, body: RenewRequest, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.licence_out(svc.renew_licence(db, ctx.clock.now(), licence_id, body, p, client_ip(request, ctx.settings.trust_proxy_hops)), now=ctx.clock.now())


@router.post("/licences/{licence_id}/revoke")
def revoke(licence_id: uuid.UUID, body: RevokeRequest, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.licence_out(svc.revoke_licence(db, ctx.clock.now(), licence_id, body.reason, p, client_ip(request, ctx.settings.trust_proxy_hops)), now=ctx.clock.now())


@router.post("/licences/{licence_id}/reinstate")
def reinstate(licence_id: uuid.UUID, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.licence_out(svc.reinstate_licence(db, ctx.clock.now(), licence_id, p, client_ip(request, ctx.settings.trust_proxy_hops)), now=ctx.clock.now())


# ---------------------------------------------------------------- devices
@router.post("/devices/{device_id}/deactivate")
def deactivate_device(device_id: uuid.UUID, request: Request, p: svc.Principal = Depends(SUPPORT)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return svc.device_out(svc.admin_deactivate_device(db, ctx.clock.now(), device_id, p, client_ip(request, ctx.settings.trust_proxy_hops)))


# ---------------------------------------------------------------- audit, summary, keys
@router.get("/audit-log")
def audit_log(request: Request, entity_type: str | None = None, entity_id: str | None = None, action: str | None = None,
              before_id: int | None = Query(None, ge=1), limit_: int = Query(50, alias="limit", ge=1, le=200), p: svc.Principal = Depends(SUPPORT)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        stmt = select(AuditLog).order_by(AuditLog.id.desc())
        if entity_type:
            stmt = stmt.where(AuditLog.entity_type == entity_type)
        if entity_id:
            stmt = stmt.where(AuditLog.entity_id == entity_id)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if before_id:
            stmt = stmt.where(AuditLog.id < before_id)
        rows = db.execute(stmt.limit(limit_)).scalars().all()
        return {"items": [{"id": r.id, "at": iso(r.at), "actor_type": r.actor_type, "actor_id": r.actor_id, "action": r.action, "entity_type": r.entity_type,
                           "entity_id": r.entity_id, "detail": r.detail, "ip": r.ip} for r in rows]}


@router.get("/summary")
def summary(request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    now = ctx.clock.now()
    with unit_of_work(ctx.sessionmaker) as db:
        def count(stmt):
            return db.execute(stmt).scalar_one()
        return {
            "customers": count(select(func.count()).select_from(Customer)),
            "tenants": count(select(func.count()).select_from(Tenant)),
            "licences_active": count(select(func.count()).select_from(Licence).where(Licence.status == "active", Licence.starts_at <= now, Licence.expires_at > now)),
            "licences_expired": count(select(func.count()).select_from(Licence).where(Licence.status == "active", Licence.expires_at <= now)),
            "licences_revoked": count(select(func.count()).select_from(Licence).where(Licence.status == "revoked")),
            "devices_active": count(select(func.count()).select_from(Device).where(Device.status == "active")),
        }


# ---------------------------------------------------------------- fleet and releases (S7, read-only except registering a signed manifest)
@router.get("/fleet/overview")
def fleet_overview(request: Request, p: svc.Principal = Depends(ANY)):
    """Numbers for the dashboard's first screen: stale devices, licences ending soon, refused requests, sync pushes waiting (/summary is unchanged)."""
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return fleet_svc.overview(db, ctx.clock.now())


@router.get("/fleet/devices")
def fleet_devices(request: Request, status: str | None = Query(None, pattern="^(active|deactivated)$"), version: str | None = Query(None, max_length=40),
                  stale_days: int | None = Query(None, ge=1, le=3650), store_id: str | None = Query(None, max_length=20), q: str | None = Query(None, max_length=80),
                  limit_: int = Query(50, alias="limit", ge=1, le=200), offset: int = Query(0, ge=0), p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return fleet_svc.devices(db, ctx.clock.now(), status=status, version=version, stale_days=stale_days, store_id=store_id, q=q, limit=limit_, offset=offset)


@router.get("/fleet/versions")
def fleet_versions(request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return fleet_svc.versions(db, ctx.clock.now())


@router.get("/fleet/denied")
def fleet_denied(request: Request, hours: int = Query(24, ge=1, le=720), limit_: int = Query(100, alias="limit", ge=1, le=500), p: svc.Principal = Depends(SUPPORT)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return fleet_svc.denied(db, ctx.clock.now(), hours=hours, limit=limit_)


@router.get("/fleet/sync/{store_id}")
def fleet_sync(store_id: str, request: Request, p: svc.Principal = Depends(OWNER)):
    """Sync health of one shop (from the sync server). Owner only: the sync server's ops API is owner-scoped."""
    ctx = get_ctx(request)
    if not re.fullmatch(STORE_ID_RE, store_id):
        raise E.InvalidRequest("store_id is malformed.")
    return sync_svc.tenant_status(ctx, store_id, p.username, getattr(request.app.state, "sync_transport", None))


@router.get("/releases")
def list_releases(request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return {"items": [rel_svc.release_out(r) for r in rel_svc.list_releases(db)],
                "note": "Registered from signed manifests. Moving a channel (promote) is done on the release PC, not here."}


@router.get("/releases/{release_id}")
def get_release(release_id: uuid.UUID, request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        r = db.get(Release, release_id)
        if r is None:
            raise E.NotFound()
        return rel_svc.release_out(r, with_manifest=True)


@router.post("/releases", status_code=201)
def register_release(body: ReleaseRegister, request: Request, p: svc.Principal = Depends(OWNER)):
    ctx = get_ctx(request)
    with unit_of_work(ctx.sessionmaker) as db:
        return rel_svc.release_out(rel_svc.register(ctx, db, body.manifest, p, client_ip(request, ctx.settings.trust_proxy_hops)))


@router.get("/keys")
def keys(request: Request, p: svc.Principal = Depends(ANY)):
    ctx = get_ctx(request)
    return ctx.registry.export() | {"signing_kid": ctx.signer.kid}
