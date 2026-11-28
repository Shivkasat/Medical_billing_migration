"""Operations API (Bearer = ops token, its own signing domain; a device token never works here and an ops token never works on the device API).
The tenant id in these PATHS is legitimate: the caller is the licence server or the owner, not a shop. Used for decision A (revocation push) and decision D (policy)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Header, Request
from pydantic import ValidationError

from .. import errors as E
from ..models import Tenant
from ..schemas import PairingIn, PolicyIn, StatusIn
from ..services import device_status as status_svc
from ..services import devices as devices_svc
from ..services import pairing as pairing_svc
from ..services import policy as policy_svc
from ..services.auth import authenticate_ops, tenant_exists_or_create
from ..tokens import TENANT_RE
from .deps import ctx_of, db_session, read_json_limited

router = APIRouter(prefix="/v1/ops", tags=["ops"])


async def _model(request: Request, cls):
    body = await read_json_limited(request, 16 * 1024)
    try:
        return cls.model_validate(body if body is not None else {})
    except ValidationError as exc:
        raise E.InvalidRequest(details={"fields": [{"field": ".".join(str(x) for x in e["loc"]), "problem": e["msg"]} for e in exc.errors()]}) from None


def _tenant(tenant_id: str) -> str:
    if not TENANT_RE.match(tenant_id):
        raise E.InvalidRequest("tenant_id is malformed.")
    return tenant_id


@router.post("/tenants/{tenant_id}/status")
async def tenant_status(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    who = authenticate_ops(ctx, authorization)
    body = await _model(request, StatusIn)
    with db_session(ctx) as s:
        return devices_svc.set_tenant_status(s, _tenant(tenant_id), body.status, f"ops:{who.sub}", ctx.clock.now())


@router.post("/tenants/{tenant_id}/licence-devices/{licence_device_id}/status")
async def device_status(tenant_id: str, licence_device_id: uuid.UUID, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    who = authenticate_ops(ctx, authorization)
    body = await _model(request, StatusIn)
    with db_session(ctx) as s:
        return devices_svc.set_device_status(s, _tenant(tenant_id), licence_device_id, body.status, body.reason, f"ops:{who.sub}", ctx.clock.now())


@router.get("/tenants/{tenant_id}/policy")
def get_policy(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    authenticate_ops(ctx, authorization, owner_only=True)
    with db_session(ctx) as s:
        return policy_svc.describe(s, _tenant(tenant_id))


@router.put("/tenants/{tenant_id}/policy")
async def put_policy(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    who = authenticate_ops(ctx, authorization, owner_only=True)         # decision D: owner only
    body = await _model(request, PolicyIn)
    with db_session(ctx) as s:
        now = ctx.clock.now()
        t: Tenant = tenant_exists_or_create(s, _tenant(tenant_id), now)
        policy_svc.set_policy(s, t, body.categories, body.entities, f"ops:{who.sub}", now)
        s.flush()
        return policy_svc.describe(s, t.tenant_id)


@router.get("/tenants/{tenant_id}/devices")
def list_devices(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    authenticate_ops(ctx, authorization, owner_only=True)               # owner only (D16): never reachable with a device token or an employee role
    with db_session(ctx) as s:
        return {"devices": devices_svc.list_devices(s, _tenant(tenant_id))}


@router.post("/tenants/{tenant_id}/devices/{device_id}/rebind")
async def rebind_device(tenant_id: str, device_id: uuid.UUID, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    who = authenticate_ops(ctx, authorization, owner_only=True)
    body = await read_json_limited(request, 4 * 1024)
    try:
        new_lic = uuid.UUID(str((body or {}).get("licence_device_id")))
    except ValueError:
        raise E.InvalidRequest("licence_device_id (the new licence device) is required.") from None
    with db_session(ctx) as s:
        return devices_svc.rebind(s, _tenant(tenant_id), device_id, new_lic, f"ops:{who.sub}", ctx.clock.now())


@router.get("/tenants/{tenant_id}/archive-candidates")
def archive_candidates(tenant_id: str, request: Request, years: int = 5, authorization: str | None = Header(default=None)):
    """Retention HOOK (5 years, archival, never permanent deletion): READ-ONLY. It reports what an archival job (a later step) would move to cold storage."""
    ctx = ctx_of(request)
    authenticate_ops(ctx, authorization, owner_only=True)
    from ..services import archive
    with db_session(ctx) as s:
        return archive.candidates(s, _tenant(tenant_id), ctx.clock.now(), max(1, min(years, 50)))


# ───────────────────────── S5e ─────────────────────────
@router.get("/tenants/{tenant_id}/devices/status")
def devices_status(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Per-device status for the future admin dashboard: health (ok / behind / silent / revoked), lag in events, last seen, pending events, version. Owner role."""
    ctx = ctx_of(request)
    authenticate_ops(ctx, authorization, owner_only=True)
    with db_session(ctx) as s:
        return status_svc.overview(s, _tenant(tenant_id), ctx.clock.now(), ops_view=True)


@router.get("/tenants/{tenant_id}/pairing")
def get_pairing(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    authenticate_ops(ctx, authorization, owner_only=True)
    with db_session(ctx) as s:
        return pairing_svc.describe(s, _tenant(tenant_id))


@router.put("/tenants/{tenant_id}/pairing")
async def put_pairing(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    """Set (or replace) the server-checked pairing code of a store. From then on a NEW device must present it at registration. The code is never returned."""
    ctx = ctx_of(request)
    who = authenticate_ops(ctx, authorization, owner_only=True)
    body = await _model(request, PairingIn)
    with db_session(ctx) as s:
        now = ctx.clock.now()
        tenant_exists_or_create(s, _tenant(tenant_id), now)
        return pairing_svc.set_code(s, tenant_id, body.code, f"ops:{who.sub}", now)


@router.delete("/tenants/{tenant_id}/pairing")
def delete_pairing(tenant_id: str, request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    who = authenticate_ops(ctx, authorization, owner_only=True)
    with db_session(ctx) as s:
        return pairing_svc.clear(s, _tenant(tenant_id), f"ops:{who.sub}", ctx.clock.now())
