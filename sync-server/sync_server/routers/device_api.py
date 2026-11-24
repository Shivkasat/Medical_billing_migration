"""Device API (Bearer = device access token). Tenant comes only from the token."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query, Request
from pydantic import ValidationError

from .. import errors as E
from ..schemas import ConflictsIn, HeartbeatIn, RegisterIn
from ..services import conflicts as conflicts_svc
from ..services import devices as devices_svc
from ..services import events as events_svc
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
    body = await _model(request, RegisterIn)
    with db_session(ctx) as s:
        p = authenticate_device(ctx, s, authorization, require_registered=False)
        return devices_svc.register(s, p, body.device_id, body.label, body.app_version, ctx.settings.limits)


@router.post("/devices/heartbeat")
async def heartbeat(request: Request, authorization: str | None = Header(default=None)):
    _need_token(authorization)
    ctx = ctx_of(request)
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
