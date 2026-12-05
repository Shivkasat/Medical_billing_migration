from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HEX64 = r"^[0-9a-f]{64}$"
NONCE = r"^[A-Za-z0-9_\-+/=.]{16,128}$"
STORE_ID = r"^[A-Za-z0-9][A-Za-z0-9_-]{2,19}$"      # fits clients.client_code String(20)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------- public API
class ActivateRequest(Strict):
    license_key: str = Field(min_length=1, max_length=64)
    tenant_id: str | None = Field(default=None, pattern=STORE_ID, description="local clients.client_code; omit on the very first activation")
    fingerprint_hash: str = Field(pattern=HEX64)
    device_name: str = Field(min_length=1, max_length=120)
    app_version: str | None = Field(default=None, max_length=40)
    nonce: str = Field(pattern=NONCE, description="random value chosen by the client; echoed inside the signed token")


class RefreshRequest(Strict):
    device_id: uuid.UUID
    device_secret: str = Field(min_length=20, max_length=128)
    fingerprint_hash: str = Field(pattern=HEX64)
    tenant_id: str | None = Field(default=None, pattern=STORE_ID)
    app_version: str | None = Field(default=None, max_length=40)
    nonce: str = Field(pattern=NONCE)


class SyncTokenRequest(RefreshRequest):
    """Same proof as a refresh (device id + secret + fingerprint + one-time nonce)."""


class DeactivateRequest(Strict):
    device_id: uuid.UUID
    device_secret: str = Field(min_length=20, max_length=128)


# ---------------------------------------------------------------- admin API
class LoginRequest(Strict):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)
    otp: str | None = Field(default=None, max_length=12)          # S7: 6-digit TOTP code, required when the user has two-step sign-in on


class MfaCode(Strict):
    code: str = Field(min_length=6, max_length=12)


class MfaDisable(Strict):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=12)


class ReleaseRegister(Strict):
    manifest: str = Field(min_length=2, max_length=70_000, description="the signed manifest.json exactly as the release tool wrote it")


class AdminUserCreate(Strict):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9._@-]+$")
    password: str = Field(min_length=1, max_length=200)
    role: Literal["owner", "support", "viewer"]


class AdminUserPatch(Strict):
    role: Literal["owner", "support", "viewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, max_length=200)


class ChangePassword(Strict):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class CustomerCreate(Strict):
    name: str = Field(min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class CustomerPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=2000)


class TenantCreate(Strict):
    customer_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    store_id: str | None = Field(default=None, pattern=STORE_ID, description="omit to generate CL-XXXXXXXX")


class LicenceCreate(Strict):
    tenant_id: uuid.UUID
    plan: str = Field(min_length=1, max_length=30)
    term: Literal["monthly", "annual"]
    device_limit: int | None = Field(default=None, ge=1, le=100)
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    offline_grace_days: int | None = Field(default=None, ge=7, le=15)
    max_users: int | None = Field(default=None, ge=1, le=10000)
    max_branches: int | None = Field(default=None, ge=1, le=1000)


class LicencePatch(Strict):
    plan: str | None = Field(default=None, min_length=1, max_length=30)
    device_limit: int | None = Field(default=None, ge=1, le=100)
    offline_grace_days: int | None = Field(default=None, ge=7, le=15)
    max_users: int | None = Field(default=None, ge=1, le=10000)
    max_branches: int | None = Field(default=None, ge=1, le=1000)


class RenewRequest(Strict):
    term: Literal["monthly", "annual"] | None = Field(default=None, description="defaults to the licence's own term")
    expires_at: datetime | None = Field(default=None, description="explicit new expiry (overrides the term rule)")


class RevokeRequest(Strict):
    reason: str = Field(min_length=1, max_length=500)
