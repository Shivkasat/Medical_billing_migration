"""Sync tokens: Ed25519, with their OWN domain prefixes. Stand-alone: standard library + `cryptography` only, nothing from the rest of the project.

    Token  = base64url(header JSON) "." base64url(payload JSON) "." base64url(signature)
    Signed = DOMAIN + header_b64 "." payload_b64
    Header = {"alg": "EdDSA", "kid": "...", "typ": "medverse-sync/1"}            device access token  (DOMAIN_SYNC)
             {"alg": "EdDSA", "kid": "...", "typ": "medverse-sync-ops/1"}        operations token     (DOMAIN_OPS)

Domain separation, both directions: a LICENCE token signs b"medverse-licence-v1\\x00" + ..., so even with the same key pair it never verifies here, and
a sync token never verifies in the licence verifier. The `typ` is checked as well, so the failure is named, but the signature domain is what makes it safe.

Device access token claims (all required):
    tenant_id          store id (= clients.client_code), 1..20 characters
    device_id          the LICENCE server's device id (uuid)
    licence_id         uuid
    licence_expires_at "YYYY-MM-DDTHH:MM:SSZ"  the end of the licence; past it the token is refused even if it is still fresh
    issued_at, expires_at   "YYYY-MM-DDTHH:MM:SSZ"; lifetime is capped by the server (default 24 h; the licence server issues ~1 h)
    scope              "sync"
Operations token claims: sub (who), role ("owner" | "licence-service"), issued_at, expires_at, scope "ops".
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Mapping, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN_SYNC = b"medverse-sync-v1\x00"
DOMAIN_OPS = b"medverse-sync-ops-v1\x00"
DOMAIN_LICENCE = b"medverse-licence-v1\x00"      # listed only so a test can prove that it is not accepted here
TYP_SYNC = "medverse-sync/1"
TYP_OPS = "medverse-sync-ops/1"
MAX_TOKEN_BYTES = 4096
TENANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
ROLES = ("owner", "licence-service")


class TokenError(Exception):
    """`code`: malformed, unsupported_alg, unsupported_typ, unknown_kid, bad_signature, bad_claims, expired, not_yet_valid, lifetime_too_long, licence_expired."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class Signer(Protocol):
    kid: str

    def sign(self, message: bytes) -> bytes: ...


def b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text.isascii():
        raise TokenError("malformed", "not base64url text")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise TokenError("malformed", "bad base64url") from exc


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError) as exc:
        raise TokenError("bad_claims", "a time claim is missing or not YYYY-MM-DDTHH:MM:SSZ") from exc


def _encode(signer: Signer, payload: dict, typ: str, domain: bytes) -> str:
    h = b64u_encode(json.dumps({"alg": "EdDSA", "kid": signer.kid, "typ": typ}, separators=(",", ":"), sort_keys=True).encode())
    p = b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    return f"{h}.{p}.{b64u_encode(signer.sign(domain + f'{h}.{p}'.encode('ascii')))}"


def encode_sync_token(signer: Signer, *, tenant_id: str, licence_device_id: str, licence_id: str, licence_expires_at: datetime,
                      issued_at: datetime, ttl_seconds: int = 3600) -> str:
    """Used by the licence server (copy this function) and by tests."""
    return _encode(signer, {"scope": "sync", "tenant_id": tenant_id, "device_id": licence_device_id, "licence_id": licence_id,
                            "licence_expires_at": iso(licence_expires_at), "issued_at": iso(issued_at), "expires_at": iso(issued_at + timedelta(seconds=ttl_seconds))},
                   TYP_SYNC, DOMAIN_SYNC)


def encode_ops_token(signer: Signer, *, sub: str, role: str, issued_at: datetime, ttl_seconds: int = 300) -> str:
    return _encode(signer, {"scope": "ops", "sub": sub, "role": role, "issued_at": iso(issued_at), "expires_at": iso(issued_at + timedelta(seconds=ttl_seconds))},
                   TYP_OPS, DOMAIN_OPS)


def _verify(token: str, keys: Mapping[str, bytes], domain: bytes, typ: str) -> dict:
    if not isinstance(token, str) or len(token) > MAX_TOKEN_BYTES:
        raise TokenError("malformed", "token missing or too long")
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise TokenError("malformed", "expected three parts")
    h_b64, p_b64, s_b64 = parts
    try:
        header = json.loads(b64u_decode(h_b64))
    except (ValueError, UnicodeDecodeError) as exc:
        raise TokenError("malformed", "header is not JSON") from exc
    if not isinstance(header, dict):
        raise TokenError("malformed", "header is not an object")
    if header.get("alg") != "EdDSA":                     # pinned: never "none", never HS256
        raise TokenError("unsupported_alg")
    if header.get("typ") != typ:
        raise TokenError("unsupported_typ")
    kid = header.get("kid")
    raw = keys.get(kid) if isinstance(kid, str) else None
    if raw is None:
        raise TokenError("unknown_kid")
    try:
        Ed25519PublicKey.from_public_bytes(raw).verify(b64u_decode(s_b64), domain + f"{h_b64}.{p_b64}".encode("ascii"))
    except (InvalidSignature, ValueError) as exc:
        raise TokenError("bad_signature") from exc
    try:
        payload = json.loads(b64u_decode(p_b64))
    except (ValueError, UnicodeDecodeError) as exc:
        raise TokenError("malformed", "payload is not JSON") from exc
    if not isinstance(payload, dict):
        raise TokenError("malformed", "payload is not an object")
    return payload


def _check_times(payload: dict, now: datetime, skew: int, max_lifetime: int) -> tuple[datetime, datetime]:
    issued, expires = parse_iso(payload.get("issued_at")), parse_iso(payload.get("expires_at"))
    if expires <= issued:
        raise TokenError("bad_claims", "expires_at must be after issued_at")
    if (expires - issued).total_seconds() > max_lifetime:
        raise TokenError("lifetime_too_long")
    if issued - now > timedelta(seconds=skew):
        raise TokenError("not_yet_valid")
    if now >= expires + timedelta(seconds=0):
        raise TokenError("expired")
    return issued, expires


def verify_sync_token(token: str, keys: Mapping[str, bytes], *, now: datetime, skew: int = 300, max_lifetime: int = 24 * 3600) -> dict:
    """Return the validated claims: tenant_id (str), device_id (uuid.UUID), licence_id (uuid.UUID), licence_expires_at, issued_at, expires_at (datetimes)."""
    p = _verify(token, keys, DOMAIN_SYNC, TYP_SYNC)
    if p.get("scope") != "sync":
        raise TokenError("bad_claims", "scope must be sync")
    tenant = p.get("tenant_id")
    if not isinstance(tenant, str) or not TENANT_RE.match(tenant):
        raise TokenError("bad_claims", "tenant_id is missing or malformed")
    try:
        device, licence = uuid.UUID(str(p["device_id"])), uuid.UUID(str(p["licence_id"]))
    except (KeyError, ValueError):
        raise TokenError("bad_claims", "device_id / licence_id must be uuids") from None
    issued, expires = _check_times(p, now, skew, max_lifetime)
    lic_end = parse_iso(p.get("licence_expires_at"))
    if now >= lic_end:
        raise TokenError("licence_expired")
    return {"tenant_id": tenant, "device_id": device, "licence_id": licence, "licence_expires_at": lic_end, "issued_at": issued, "expires_at": expires}


def verify_ops_token(token: str, keys: Mapping[str, bytes], *, now: datetime, skew: int = 300, max_lifetime: int = 3600) -> dict:
    p = _verify(token, keys, DOMAIN_OPS, TYP_OPS)
    if p.get("scope") != "ops" or p.get("role") not in ROLES or not isinstance(p.get("sub"), str) or not 0 < len(p["sub"]) <= 40:
        raise TokenError("bad_claims", "scope, role or sub is wrong")
    _check_times(p, now, skew, max_lifetime)
    return {"sub": p["sub"], "role": p["role"]}
