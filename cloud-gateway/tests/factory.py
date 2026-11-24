"""Test helpers: REAL Ed25519 signing in the exact licence token format (hand-written here, independent of license-server code),
a controllable clock, and a scripted fake for the three providers' HTTP APIs."""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from cloud_gateway.vendors.base import HttpResult, NetworkError

START = datetime(2026, 11, 14, 9, 0, 0, tzinfo=timezone.utc)
DOMAIN_LICENCE = b"medverse-licence-v1\x00"
DOMAIN_KEYSET = b"medverse-keyset-v1\x00"


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Signer:
    def __init__(self, kid: str):
        self.kid, self.key = kid, Ed25519PrivateKey.generate()

    def public_raw(self) -> bytes:
        return self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    def entry(self, status: str = "active") -> dict:
        return {"kid": self.kid, "alg": "Ed25519", "public_key_b64": base64.b64encode(self.public_raw()).decode(), "status": status}

    def sign(self, payload: dict, *, header: dict | None = None, domain: bytes = DOMAIN_LICENCE) -> str:
        h = {"alg": "EdDSA", "kid": self.kid, "typ": "medverse-licence/1"}
        h.update(header or {})
        h_b64, p_b64 = b64u(json.dumps(h).encode()), b64u(json.dumps(payload).encode())
        sig = self.key.sign(domain + f"{h_b64}.{p_b64}".encode("ascii"))
        return f"{h_b64}.{p_b64}.{b64u(sig)}"


def key_file(*entries: dict, environment: str = "test") -> dict:
    return {"schema": 1, "purpose": "licence", "environment": environment, "token_alg": "EdDSA", "token_typ": "medverse-licence/1", "keys": list(entries)}


def licence_payload(now: datetime, *, tenant: str = "CL-TEST0001", licence_id: str = "11111111-1111-4111-8111-111111111111",
                    device_id: str = "22222222-2222-4222-8222-222222222222", issued_ago: timedelta = timedelta(hours=1),
                    starts_ago: timedelta = timedelta(days=30), expires_in: timedelta = timedelta(days=300), grace_days: int = 10, plan: str = "standard") -> dict:
    return {"schema": 1, "licence_id": licence_id, "tenant_id": tenant, "device_id": device_id, "plan": plan, "term": "annual",
            "limits": {"device_limit": 1, "max_users": 5, "max_branches": 1}, "starts_at": iso(now - starts_ago), "expires_at": iso(now + expires_in),
            "issued_at": iso(now - issued_ago), "offline_grace_days": grace_days, "nonce": "n" * 22, "response_id": "33333333-3333-4333-8333-333333333333"}


class Clock:
    def __init__(self, start: datetime = START):
        self.t = start

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


def _json(obj) -> bytes:
    return json.dumps(obj).encode()


GEMINI_OK = _json({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(
    {"supplier_name": "JAJU AGENCIES", "invoice_no": "INV-7", "invoice_date": "2026-11-02",
     "items": [{"item_name": "PARACETAMOL 500", "qty": 10, "rate": 12.5}]})}]}}],
    "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 300, "thoughtsTokenCount": 0, "totalTokenCount": 1500}})
RESEND_OK = _json({"id": "re-msg-0001"})
WHATSAPP_OK = _json({"messages": [{"id": "wamid.TESTMESSAGE0001"}]})


def meta_error(code: int) -> bytes:
    return _json({"error": {"message": "vendor internal text that must never reach the shop", "code": code}})


class FakeHttp:
    """Scripted providers. `script[host]` is a list of results (HttpResult | Exception) used in order; the last one repeats."""

    def __init__(self):
        self.calls: list[dict] = []
        self.script: dict[str, list] = {"generativelanguage.googleapis.com": [HttpResult(200, GEMINI_OK)],
                                        "api.resend.com": [HttpResult(200, RESEND_OK)],
                                        "graph.facebook.com": [HttpResult(200, WHATSAPP_OK)]}

    def set(self, host: str, *results) -> None:
        self.script[host] = list(results)

    def __call__(self, method, url, headers, body, timeout) -> HttpResult:
        host = url.split("/")[2]
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body, "host": host})
        queue = self.script[host]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    def calls_to(self, host: str) -> list[dict]:
        return [c for c in self.calls if c["host"] == host]


NETWORK_DOWN = NetworkError("down")
