from __future__ import annotations

from fastapi import Request

from .. import errors as E
from ..context import Context
from ..db import unit_of_work
from ..ratelimit import hit
from ..services import admin as admin_svc


def get_ctx(request: Request) -> Context:
    return request.app.state.ctx


def client_ip(request: Request, trust_hops: int) -> str | None:
    """Behind the AWS load balancer set LICENSE_TRUST_PROXY_HOPS=1 so the last X-Forwarded-For entry (added by the ALB) is used.
    With 0 the header is ignored: a client cannot fake its address to dodge the rate limit."""
    if trust_hops > 0:
        xff = request.headers.get("x-forwarded-for", "")
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if len(parts) >= trust_hops:
            return parts[-trust_hops][:45]
    return request.client.host[:45] if request.client else None


def limit(ctx: Context, name: str, ident: str, per: int, window: int) -> None:
    hit(ctx.engine, name, ident, per, window, ctx.clock.now())


def principal_dep(request: Request, enforce_mfa: bool = True) -> admin_svc.Principal:
    ctx = get_ctx(request)
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer ") or len(header) > 200:
        raise E.AuthRequired()
    token = header[7:].strip()
    with unit_of_work(ctx.sessionmaker) as db:
        p = admin_svc.principal_from_token(db, token, ctx.clock.now())
    if p is None:
        raise E.AuthRequired()
    limit(ctx, "adm_api", str(p.session_id), ctx.settings.rl_admin_api_per_min, 60)
    if enforce_mfa and ctx.settings.admin_require_mfa and not p.mfa:
        raise E.MfaSetupRequired()                  # S7: until the second factor is set up the account can only reach SELF endpoints
    return p


def role_dep(*roles: str):
    allowed = set(roles)

    def dep(request: Request) -> admin_svc.Principal:
        p = principal_dep(request)
        if p.role not in allowed:
            raise E.Forbidden()
        return p
    return dep


def self_dep(request: Request) -> admin_svc.Principal:
    """Who am I / sign out / change password / set up two-step sign-in: allowed before the second factor exists."""
    return principal_dep(request, enforce_mfa=False)


ANY = role_dep("owner", "support", "viewer")
SELF = self_dep
SUPPORT = role_dep("owner", "support")
OWNER = role_dep("owner")
