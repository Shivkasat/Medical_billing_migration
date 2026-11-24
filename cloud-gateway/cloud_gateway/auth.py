"""Authentication = the signed licence token, checked WITHOUT calling the licence server.

What a stateless check proves: the token was signed by a licence key on our list (kid pinned, algorithm pinned, domain separated),
it was not changed, it belongs to the tenant the caller names, its validity window covers now (gateway clock), and it is fresh enough.
What it can NOT know (documented in API_CONTRACT.md section 3): a revocation, a device deactivation, a copied install (the token is a bearer
credential, the gateway has no device secret), a plan change, a deleted tenant. Safety comes from: (1) the token age limit (default 72 h,
never above the token's own offline_grace_days), (2) the operator denylist (immediate), (3) per-tenant quotas and rate limits,
(4) a licence server refresh daily: a revoked licence cannot get a new token, so its old one dies at the age limit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import errors as E
from .denylist import Denylist
from .keys import KeySet
from .verify import TokenError, parse_iso, verify_licence_token

_TENANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
MAX_FUTURE_SKEW_SECONDS = 600


@dataclass(frozen=True)
class Identity:
    tenant_id: str
    licence_id: str
    device_id: str
    plan: str
    kid: str
    issued_at: datetime
    expires_at: datetime


def _bearer(header: str | None) -> str:
    if not header:
        raise E.TokenMissing()
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise E.TokenMissing()
    return token.strip()


def authenticate(authorization: str | None, tenant_header: str | None, *, keys: KeySet, denylist: Denylist,
                 now: datetime, max_age_hours: int) -> Identity:
    token = _bearer(authorization)
    try:
        payload = verify_licence_token(token, keys.keys, now=now, max_clock_skew_seconds=MAX_FUTURE_SKEW_SECONDS)
    except TokenError as exc:
        raise E.TokenInvalid(details={"reason": exc.code}) from None
    try:
        tenant = payload["tenant_id"]
        licence_id, device_id, plan = payload["licence_id"], payload["device_id"], payload["plan"]
        starts, expires, issued = parse_iso(payload["starts_at"]), parse_iso(payload["expires_at"]), parse_iso(payload["issued_at"])
        grace_days = int(payload["offline_grace_days"])
        if payload.get("schema") != 1 or not isinstance(tenant, str) or not _TENANT_RE.match(tenant):
            raise ValueError("bad shape")
        if not all(isinstance(x, str) for x in (licence_id, device_id, plan)):
            raise ValueError("bad shape")
    except (KeyError, ValueError, TypeError):
        raise E.TokenInvalid(details={"reason": "bad_payload"}) from None
    if not tenant_header or not _TENANT_RE.match(tenant_header):
        raise E.InvalidRequest("Send the store id in the 'X-Medverse-Tenant' header.", details={"fields": ["X-Medverse-Tenant"]})
    if tenant_header != tenant:
        raise E.WrongTenant()
    if denylist.blocked(payload):
        raise E.LicenceRevoked()
    if now < starts:
        raise E.LicenceNotStarted(details={"starts_at": payload["starts_at"]})
    if now >= expires:
        raise E.LicenceExpired(details={"expires_at": payload["expires_at"]})
    limit = timedelta(hours=min(max_age_hours, max(1, grace_days) * 24))
    if now - issued > limit:
        raise E.TokenStale(details={"issued_at": payload["issued_at"], "max_age_hours": int(limit.total_seconds() // 3600)})
    kid = _kid_of(token)
    return Identity(tenant, licence_id, device_id, plan, kid, issued, expires)


def _kid_of(token: str) -> str:
    import json
    from .verify import b64u_decode
    try:
        return str(json.loads(b64u_decode(token.split(".")[0])).get("kid", ""))
    except (ValueError, TypeError):
        return ""
