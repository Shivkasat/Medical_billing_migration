"""Stand-alone verifier for signed licence tokens (and key-set statements).

COPY THIS FILE INTO THE DESKTOP APP (S3b). It uses only the standard library and `cryptography`,
and imports nothing from the rest of license_server (a test enforces that).

Token  = base64url(header JSON) "." base64url(payload JSON) "." base64url(signature)
Signed = DOMAIN + header_b64 "." payload_b64   (ASCII)          <- exactly the bytes the server signed
Header = {"alg": "EdDSA", "kid": "<key id>", "typ": "medverse-licence/1"}

Domain separation: a licence signature can never be accepted as an update-manifest or key-set signature
(and the other way round) because every purpose signs a different DOMAIN prefix.
"""
from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime, timedelta, timezone
from typing import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN_LICENCE = b"medverse-licence-v1\x00"
DOMAIN_KEYSET = b"medverse-keyset-v1\x00"      # in-band key list statement, signed by an already trusted licence key
# The update-manifest key (D7, step S6a) uses its own domain and its own key pair: b"medverse-update-v1\x00"

TYP_LICENCE = "medverse-licence/1"
TYP_KEYSET = "medverse-keyset/1"

MAX_TOKEN_BYTES = 8192


class TokenError(Exception):
    """`code` is one of: malformed, unsupported_alg, unsupported_typ, unknown_kid, bad_signature,
    nonce_mismatch, wrong_tenant, wrong_device, wrong_licence, issued_in_future."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for c in text):
        raise TokenError("malformed", "not base64url text")
    pad = "=" * (-len(text) % 4)
    try:
        return base64.b64decode(text + pad, altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise TokenError("malformed", "bad base64url") from exc


def _split(token: str) -> tuple[str, str, str]:
    if not isinstance(token, str) or len(token) > MAX_TOKEN_BYTES:
        raise TokenError("malformed", "token missing or too long")
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise TokenError("malformed", "expected three parts")
    return parts[0], parts[1], parts[2]


def _verify(token: str, keys: Mapping[str, bytes], domain: bytes, typ: str) -> dict:
    h_b64, p_b64, s_b64 = _split(token)
    try:
        header = json.loads(b64u_decode(h_b64))
    except (ValueError, UnicodeDecodeError) as exc:
        raise TokenError("malformed", "header is not JSON") from exc
    if not isinstance(header, dict):
        raise TokenError("malformed", "header is not an object")
    if header.get("alg") != "EdDSA":            # pinned: never "none", never HS256, never a key-supplied algorithm
        raise TokenError("unsupported_alg")
    if header.get("typ") != typ:
        raise TokenError("unsupported_typ")
    kid = header.get("kid")
    raw = keys.get(kid) if isinstance(kid, str) else None
    if raw is None:
        raise TokenError("unknown_kid", f"key id {kid!r} is not accepted")
    signature = b64u_decode(s_b64)
    try:
        Ed25519PublicKey.from_public_bytes(raw).verify(signature, domain + f"{h_b64}.{p_b64}".encode("ascii"))
    except (InvalidSignature, ValueError) as exc:
        raise TokenError("bad_signature") from exc
    try:
        payload = json.loads(b64u_decode(p_b64))
    except (ValueError, UnicodeDecodeError) as exc:
        raise TokenError("malformed", "payload is not JSON") from exc
    if not isinstance(payload, dict):
        raise TokenError("malformed", "payload is not an object")
    return payload


def parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def verify_owner_recovery(code: str, keys: Mapping[str, bytes]) -> dict:
    return _verify(code, keys, b"medverse-owner-recovery/1\x00", "medverse-owner-recovery/1")


def verify_licence_token(
    token: str,
    keys: Mapping[str, bytes],
    *,
    expected_nonce: str | None = None,
    expected_tenant: str | None = None,
    expected_device: str | None = None,
    expected_licence: str | None = None,
    now: datetime | None = None,
    max_clock_skew_seconds: int = 600,
) -> dict:
    """Return the payload of a correctly signed licence token. `keys` maps kid -> raw 32-byte public key.

    Replay protection: pass `expected_nonce` = the nonce YOU put in the request. An old response that is
    replayed against a new request carries the old nonce and is refused (`nonce_mismatch`).
    This function checks authenticity and binding only; whether the licence is still usable
    (expiry, offline grace, clock rollback) is decided by the caller with `licence_state`.
    """
    payload = _verify(token, keys, DOMAIN_LICENCE, TYP_LICENCE)
    if expected_nonce is not None and payload.get("nonce") != expected_nonce:
        raise TokenError("nonce_mismatch")
    if expected_tenant is not None and payload.get("tenant_id") != expected_tenant:
        raise TokenError("wrong_tenant")
    if expected_device is not None and payload.get("device_id") != expected_device:
        raise TokenError("wrong_device")
    if expected_licence is not None and payload.get("licence_id") != expected_licence:
        raise TokenError("wrong_licence")
    if now is not None:
        try:
            issued = parse_iso(payload["issued_at"])
        except (KeyError, ValueError, TypeError) as exc:
            raise TokenError("malformed", "issued_at missing or bad") from exc
        if issued - now > timedelta(seconds=max_clock_skew_seconds):
            raise TokenError("issued_in_future")
    return payload


def verify_keyset(token: str, keys: Mapping[str, bytes]) -> dict:
    """Verify a key-set statement signed by an ALREADY TRUSTED key. Returns {"keys": [...], ...}."""
    return _verify(token, keys, DOMAIN_KEYSET, TYP_KEYSET)


def licence_state(payload: Mapping, now: datetime, *, last_refresh_issued_at: datetime | None = None) -> str:
    """Reference rule for S3b: 'valid' | 'not_started' | 'expired' | 'grace_exceeded'.

    valid          : starts_at <= now < expires_at AND now <= issued_at + offline_grace_days
    grace_exceeded : not refreshed online for longer than offline_grace_days (billing becomes read-only, S3b)
    """
    starts = parse_iso(payload["starts_at"])
    expires = parse_iso(payload["expires_at"])
    issued = last_refresh_issued_at or parse_iso(payload["issued_at"])
    if now < starts:
        return "not_started"
    if now >= expires:
        return "expired"
    if now > issued + timedelta(days=int(payload["offline_grace_days"])):
        return "grace_exceeded"
    return "valid"
