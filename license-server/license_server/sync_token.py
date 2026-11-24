"""Sync access tokens and operations tokens (S5c). The licence server SIGNS them; the sync server only verifies (public keys).

This file is a COPY of the encoder in sync-server/sync_server/tokens.py (the two projects import nothing from each other): keep the domain prefixes and
`typ` values identical. A sync token signs b"medverse-sync-v1\\0" + header.payload, a licence token b"medverse-licence-v1\\0" + ...: the same key pair can sign
both and neither verifies as the other (tested in both directions against both verifiers).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .keys import Signer
from .verify import b64u_encode

DOMAIN_SYNC = b"medverse-sync-v1\x00"
DOMAIN_OPS = b"medverse-sync-ops-v1\x00"
TYP_SYNC = "medverse-sync/1"
TYP_OPS = "medverse-sync-ops/1"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _encode(signer: Signer, payload: dict, typ: str, domain: bytes) -> str:
    h = b64u_encode(json.dumps({"alg": "EdDSA", "kid": signer.kid, "typ": typ}, separators=(",", ":"), sort_keys=True).encode())
    p = b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    return f"{h}.{p}.{b64u_encode(signer.sign(domain + f'{h}.{p}'.encode('ascii')))}"


def encode_sync_token(signer: Signer, *, tenant_id: str, licence_device_id: str, licence_id: str, licence_expires_at: datetime, issued_at: datetime,
                      ttl_seconds: int = 3600) -> str:
    return _encode(signer, {"scope": "sync", "tenant_id": tenant_id, "device_id": licence_device_id, "licence_id": licence_id,
                            "licence_expires_at": _iso(licence_expires_at), "issued_at": _iso(issued_at),
                            "expires_at": _iso(issued_at + timedelta(seconds=ttl_seconds))}, TYP_SYNC, DOMAIN_SYNC)


def encode_ops_token(signer: Signer, *, sub: str, role: str, issued_at: datetime, ttl_seconds: int = 300) -> str:
    return _encode(signer, {"scope": "ops", "sub": sub, "role": role, "issued_at": _iso(issued_at),
                            "expires_at": _iso(issued_at + timedelta(seconds=ttl_seconds))}, TYP_OPS, DOMAIN_OPS)
