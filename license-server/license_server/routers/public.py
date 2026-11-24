"""Public API used by the desktop app (S3b). Contract: docs/API_CONTRACT.md."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..clock import iso
from ..crypto_util import hash_licence_key
from ..keys import encode_keyset_token
from ..schemas import ActivateRequest, DeactivateRequest, RefreshRequest, SyncTokenRequest
from ..services import licences
from .deps import client_ip, get_ctx, limit

router = APIRouter(prefix="/v1", tags=["public"])


@router.post("/licences/activate")
def activate(body: ActivateRequest, request: Request):
    ctx = get_ctx(request)
    ip = client_ip(request, ctx.settings.trust_proxy_hops)
    limit(ctx, "act_ip", ip or "-", ctx.settings.rl_activate_ip_per_min, 60)
    key_hash = hash_licence_key(body.license_key)
    if key_hash:
        limit(ctx, "act_key", key_hash, ctx.settings.rl_activate_key_per_10min, 600)
    return licences.activate(ctx, body, ip)


@router.post("/licences/refresh")
def refresh(body: RefreshRequest, request: Request):
    """verify + refresh in one call: authenticates the device, re-checks the licence, answers a NEW signed token."""
    ctx = get_ctx(request)
    ip = client_ip(request, ctx.settings.trust_proxy_hops)
    limit(ctx, "ref_ip", ip or "-", ctx.settings.rl_refresh_ip_per_min, 60)
    limit(ctx, "ref_dev", str(body.device_id), ctx.settings.rl_refresh_device_per_min, 60)
    return licences.refresh(ctx, body, ip)


@router.post("/sync/token")
def sync_token(body: SyncTokenRequest, request: Request):
    """S5c: a short-lived access token for the sync server. Same proof as a refresh; its own rate-limit bucket."""
    ctx = get_ctx(request)
    ip = client_ip(request, ctx.settings.trust_proxy_hops)
    limit(ctx, "sync_ip", ip or "-", ctx.settings.rl_refresh_ip_per_min, 60)
    limit(ctx, "sync_dev", str(body.device_id), ctx.settings.rl_refresh_device_per_min, 60)
    return licences.sync_token(ctx, body, ip)


@router.post("/devices/deactivate")
def deactivate(body: DeactivateRequest, request: Request):
    ctx = get_ctx(request)
    ip = client_ip(request, ctx.settings.trust_proxy_hops)
    limit(ctx, "deact_ip", ip or "-", ctx.settings.rl_deactivate_ip_per_min, 60)
    return licences.deactivate(ctx, body, ip)


@router.get("/keys")
def keys(request: Request):
    """Accepted PUBLIC keys + the same list as a statement signed by the active key (rotation, see docs/KEYS_AND_ROTATION.md)."""
    ctx = get_ctx(request)
    doc = ctx.registry.export()
    doc["statement"] = encode_keyset_token(ctx.signer, ctx.registry, iso(ctx.clock.now()))
    return doc
