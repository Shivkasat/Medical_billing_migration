"""Device API (Bearer = device access token). Tenant comes only from the token."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Request
from pydantic import ValidationError

from .. import errors as E
from ..schemas import ConflictsIn, HeartbeatIn, RegisterIn
from ..services import conflicts as conflicts_svc
from ..services import device_status as status_svc
from ..services import devices as devices_svc
from ..services import events as events_svc
from ..services import integrity as integrity_svc
from ..services import pairing as pairing_svc
from ..services import policy as policy_svc
from ..services.auth import authenticate_device
from .deps import ctx_of, db_session, read_json_limited

router = APIRouter(prefix="/v1", tags=["device"])


def _need_token(authorization: str | None) -> None:
    """Cheap early refusal: an anonymous caller never makes the server read or parse a body."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise E.AuthRequired()


async def _model(request: Request, cls, max_bytes: int = 64 * 1024):
    body = await read_json_limited(request, max_bytes)
    try:
        return cls.model_validate(body if body is not None else {})
    except ValidationError as exc:
        problems = [{"field": ".".join(str(x) for x in e["loc"]), "problem": e["msg"]} for e in exc.errors()]       # never echo `input`
        raise E.InvalidRequest(details={"fields": problems}) from None


@router.post("/devices/register")
async def register(request: Request, authorization: str | None = Header(default=None)):
    _need_token(authorization)
    ctx = ctx_of(request)
    with db_session(ctx) as auth_session:
        authenticate_device(ctx, auth_session, authorization, require_registered=False)
    body = await _model(request, RegisterIn)
    try:
        with db_session(ctx) as s:
            p = authenticate_device(ctx, s, authorization, require_registered=False)
            return devices_svc.register(s, p, body.device_id, body.label, body.app_version, ctx.settings.limits, pairing_code=body.pairing_code)
    except (E.PairingInvalid, E.PairingRequired) as exc:
        with db_session(ctx) as s:                                    # the refused request rolled back; the failure is counted in its own transaction (S5e R18)
            p = authenticate_device(ctx, s, authorization, require_registered=False)
            pairing_svc.record_failure(s, p.tenant_id, p.licence_device_id, p.now, exc.code)
        raise


@router.post("/devices/heartbeat")
async def heartbeat(request: Request, authorization: str | None = Header(default=None)):
    _need_token(authorization)
    ctx = ctx_of(request)
    with db_session(ctx) as auth_session:
        authenticate_device(ctx, auth_session, authorization)
    body = await _model(request, HeartbeatIn)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        return devices_svc.heartbeat(s, p, body.app_version, body.pending_events, body.last_cursor, ctx.settings.limits)


@router.get("/policy")
def get_policy(request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        return policy_svc.describe(s, p.tenant_id)


@router.post("/events/push")
async def push(request: Request, authorization: str | None = Header(default=None)):
    _need_token(authorization)
    ctx = ctx_of(request)
    lim = ctx.settings.limits
    with db_session(ctx) as auth_session:
        authenticate_device(ctx, auth_session, authorization)
    raw = await read_json_limited(request, lim.max_batch_bytes)
    events = raw.get("events") if isinstance(raw, dict) else None
    if not isinstance(events, list) or not events:
        raise E.InvalidRequest("The body must be {\"events\": [ ... ]} with at least one event.")
    if len(events) > lim.max_batch_events:
        raise E.BatchTooLarge(f"At most {lim.max_batch_events} events per batch.", details={"max_batch_events": lim.max_batch_events})
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        if ctx.limiter is not None:                                   # S5d: per-device and per-store token buckets (after authentication: an anonymous caller costs nothing)
            ok, wait, scope = ctx.limiter.take(p.tenant_id, str(p.licence_device_id), len(events))
            if not ok:
                raise E.RateLimited(details={"retry_after": int(wait), "scope": scope}, headers={"Retry-After": str(int(wait))})
        return events_svc.push(s, p, events, lim)


@router.get("/events/pull")
def pull(request: Request, after: int = Query(default=0, ge=0), limit: int = Query(default=500, ge=1, le=100000), include_own: bool = Query(default=False),
         authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        return events_svc.pull(s, p, after, limit, ctx.settings.limits.max_pull_page, include_own)


@router.post("/conflicts")
async def upload_conflicts(request: Request, authorization: str | None = Header(default=None)):
    _need_token(authorization)
    ctx = ctx_of(request)
    with db_session(ctx) as auth_session:
        authenticate_device(ctx, auth_session, authorization)
    body = await _model(request, ConflictsIn, max_bytes=ctx.settings.limits.max_batch_bytes)
    if len(body.conflicts) > ctx.settings.limits.max_conflicts_per_request:
        raise E.BatchTooLarge(f"At most {ctx.settings.limits.max_conflicts_per_request} conflicts per request.")
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        return conflicts_svc.upload(s, p, body.conflicts, ctx.settings.limits)


@router.get("/conflicts")
def list_conflicts(request: Request, limit: int = Query(default=100, ge=1, le=200), authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        return {"conflicts": conflicts_svc.list_for_tenant(s, p, limit)}


# ───────────────────────── S5e ─────────────────────────
@router.get("/devices")
def devices(request: Request, authorization: str | None = Header(default=None)):
    """The devices of this store (no licence ids). Any registered device of the store may read it: it shows the owner which computers sync and which are behind."""
    ctx = ctx_of(request)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        return status_svc.overview(s, p.tenant_id, p.now, own_licence_device_id=p.licence_device_id)


def _take_for_integrity(ctx, p) -> None:
    if ctx.limiter is not None:                                       # the scan reads the store's events: cost it like a push of 500 events
        ok, wait, scope = ctx.limiter.take(p.tenant_id, str(p.licence_device_id), 500)
        if not ok:
            raise E.RateLimited(details={"retry_after": int(wait), "scope": scope}, headers={"Retry-After": str(int(wait))})


@router.get("/integrity/summary")
def integrity_summary(request: Request, authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        _take_for_integrity(ctx, p)
        from ..models import Tenant
        t = s.get(Tenant, p.tenant_id)
        return integrity_svc.summary(s, p.tenant_id, int(t.last_seq) if t else 0)


@router.get("/integrity/entities")
def integrity_entities(request: Request, entity_type: str = Query(min_length=1, max_length=40), after: str | None = Query(default=None, max_length=64),
                       limit: int = Query(default=2000, ge=1, le=integrity_svc.MAX_PAGE), authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    if entity_type not in integrity_svc.ENTITY_TYPES:
        raise E.InvalidRequest("Unknown entity_type.", details={"entity_types": list(integrity_svc.ENTITY_TYPES)})
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        _take_for_integrity(ctx, p)
        return integrity_svc.uuid_page(s, p.tenant_id, entity_type, after, limit)


@router.get("/integrity/ledger-products")
def integrity_products(request: Request, after: str | None = Query(default=None, max_length=64), limit: int = Query(default=2000, ge=1, le=integrity_svc.MAX_PAGE),
                       authorization: str | None = Header(default=None)):
    ctx = ctx_of(request)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization)
        _take_for_integrity(ctx, p)
        return integrity_svc.product_page(s, p.tenant_id, after, limit)
