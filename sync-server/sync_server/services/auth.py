"""Who is calling. The tenant id is taken ONLY from the verified token; no other place of a request is ever consulted for it."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import errors as E
from ..context import Context
from ..models import Device, Tenant
from ..tokens import TokenError, verify_ops_token, verify_sync_token


@dataclass(frozen=True)
class Principal:
    tenant_id: str                      # from the token, nowhere else
    licence_device_id: uuid.UUID
    device: Device | None               # None until registered
    now: datetime

    @property
    def device_id(self) -> uuid.UUID:
        assert self.device is not None and self.device.device_id is not None
        return self.device.device_id


@dataclass(frozen=True)
class OpsPrincipal:
    sub: str
    role: str


def _bearer(header: str | None) -> str:
    if not header:
        raise E.AuthRequired()
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise E.AuthRequired()
    return token.strip()


def authenticate_device(ctx: Context, s: Session, authorization: str | None, *, require_registered: bool = True) -> Principal:
    token = _bearer(authorization)
    now = ctx.clock.now()
    try:
        claims = verify_sync_token(token, ctx.device_keys.accepted(), now=now, skew=ctx.settings.clock_skew_seconds,
                                   max_lifetime=ctx.settings.token_max_lifetime_seconds)
    except TokenError as exc:
        if exc.code == "expired":
            raise E.TokenExpired() from None
        if exc.code == "licence_expired":
            raise E.LicenceExpired() from None
        raise E.TokenInvalid(details={"reason": exc.code}) from None
    tenant_id = claims["tenant_id"]
    tenant = s.get(Tenant, tenant_id)
    if tenant is not None and tenant.status != "active":
        raise E.TenantSuspended()
    device = s.get(Device, (tenant_id, claims["device_id"])) if tenant is not None else None
    if device is not None and device.status == "revoked":
        raise E.DeviceRevoked()
    if require_registered and (device is None or device.device_id is None):
        raise E.DeviceNotRegistered()
    return Principal(tenant_id=tenant_id, licence_device_id=claims["device_id"], device=device, now=now)


def authenticate_ops(ctx: Context, authorization: str | None, *, owner_only: bool = False) -> OpsPrincipal:
    if ctx.ops_keys is None:
        raise E.OpsDisabled()
    token = _bearer(authorization)
    try:
        claims = verify_ops_token(token, ctx.ops_keys.accepted(), now=ctx.clock.now(), skew=ctx.settings.clock_skew_seconds)
    except TokenError as exc:
        if exc.code == "expired":
            raise E.TokenExpired() from None
        raise E.TokenInvalid(details={"reason": exc.code}) from None
    if owner_only and claims["role"] != "owner":
        raise E.Forbidden("Only the owner role may do this.")
    return OpsPrincipal(sub=claims["sub"], role=claims["role"])


def tenant_exists_or_create(s: Session, tenant_id: str, now: datetime) -> Tenant:
    """Create the tenant row on first contact (a valid token proves the licence server vouches for this store). Safe when two devices arrive together."""
    from sqlalchemy.exc import IntegrityError
    t = s.get(Tenant, tenant_id)
    if t is None:
        try:
            with s.begin_nested():
                s.add(Tenant(tenant_id=tenant_id, status="active", last_seq=0, next_device_ordinal=1, policy_version=1, created_at=now, updated_at=now))
        except IntegrityError:
            pass
        t = s.execute(select(Tenant).where(Tenant.tenant_id == tenant_id)).scalar_one()
    return t
