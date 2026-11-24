"""Test harness for the desktop side of the cloud gateway (S3d).

REAL pieces: the licence server of S3a (its own signing code, FakeClock), the licence client, and the cloud gateway of S3d (its own
token check, quota, vendor adapters) running in-process through FastAPI's TestClient. FAKE: only the three providers' HTTP APIs
(Google / Resend / Meta) and the network between desktop and gateway. No real socket is opened. TEST ONLY: desktop application code never
imports cloud_gateway or license_server (a test checks that).
"""
from __future__ import annotations

import base64
import json
import sys
from dataclasses import replace
from pathlib import Path

GATEWAY_DIR = Path(__file__).resolve().parents[2] / "cloud-gateway"
HAVE_GATEWAY = (GATEWAY_DIR / "cloud_gateway" / "main.py").exists()
if HAVE_GATEWAY and str(GATEWAY_DIR) not in sys.path:
    sys.path.append(str(GATEWAY_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from app.gateway.client import GatewayClient, Reply, TransportError  # noqa: E402
from tests import licence_harness as h  # noqa: E402

if HAVE_GATEWAY:
    from cloud_gateway.config import load_settings as gw_load_settings  # noqa: E402
    from cloud_gateway.keys import KeySet as GwKeySet  # noqa: E402
    from cloud_gateway.main import create_app as create_gateway  # noqa: E402
    from cloud_gateway.vendors.base import HttpResult, NetworkError  # noqa: E402

SECRETS = {"gemini": "AIzaSyDESKTOPTESTGEMINIKEY0123456789ab", "resend": "re_DESKTOPTESTRESENDKEY0123456789",
           "whatsapp": "EAADESKTOPTESTWHATSAPPTOKEN0123456789abcdefghij"}

GEMINI_OK = json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(
    {"supplier_name": "JAJU AGENCIES", "invoice_no": "INV-7", "invoice_date": "2026-11-02",
     "items": [{"item_name": "PARACETAMOL 500", "qty": 10, "rate": 12.5, "amount": 125}]})}]}}],
    "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 300, "thoughtsTokenCount": 0, "totalTokenCount": 1500}}).encode()


class FakeProviders:
    def __init__(self):
        self.calls: list[dict] = []
        self.script = {"generativelanguage.googleapis.com": [HttpResult(200, GEMINI_OK)],
                       "api.resend.com": [HttpResult(200, b'{"id": "re-desktop-1"}')],
                       "graph.facebook.com": [HttpResult(200, b'{"messages": [{"id": "wamid.DESKTOP1"}]}')]}

    def set(self, host, *results):
        self.script[host] = list(results)

    def __call__(self, method, url, headers, body, timeout):
        host = url.split("/")[2]
        self.calls.append({"host": host, "url": url, "body": body, "headers": dict(headers)})
        q = self.script[host]
        item = q.pop(0) if len(q) > 1 else q[0]
        if isinstance(item, Exception):
            raise item
        return item

    def to(self, host):
        return [c for c in self.calls if c["host"] == host]


class HookGatewayTransport:
    """Desktop -> gateway 'network' = in-process TestClient. Hooks let a test cut the network or change what is sent / answered."""

    def __init__(self, client: TestClient):
        self.client = client
        self.calls: list[dict] = []
        self.down = False
        self.before = None          # fn(method, path, body, headers) -> (body, headers)
        self.after = None           # fn(reply) -> Reply

    def request(self, method, path, body, headers, timeout):
        if self.down:
            self.calls.append({"path": path, "down": True})
            raise TransportError("simulated: no network")
        if self.before:
            body, headers = self.before(method, path, body, headers)
        r = self.client.request(method, path, json=body, headers=headers)
        try:
            data = r.json()
        except ValueError:
            data = None
        reply = Reply(r.status_code, data if isinstance(data, dict) else None)
        if self.after:
            reply = self.after(reply)
        self.calls.append({"path": path, "status": reply.status, "headers": dict(headers), "body": body})
        return reply


class Gateway:
    """One in-process cloud gateway serving the desktop `desk` of licence world `world`."""

    def __init__(self, world: "h.World", desk: "h.Desktop", extra_env: dict | None = None, *, keyset=None):
        self.world, self.desk = world, desk
        self.providers = FakeProviders()
        env = {"GATEWAY_ENV": "test", "GATEWAY_DATABASE_URL": "sqlite://", "GATEWAY_GEMINI_API_KEY": SECRETS["gemini"],
               "GATEWAY_RESEND_API_KEY": SECRETS["resend"], "GATEWAY_WHATSAPP_TOKEN": SECRETS["whatsapp"],
               "GATEWAY_WHATSAPP_PHONE_NUMBER_ID": "100200300400500", "GATEWAY_EMAIL_ENABLED": "1",
               "GATEWAY_EMAIL_FROM_ADDRESS": "bills@medverse.example", "GATEWAY_EMAIL_TEST_RECIPIENTS": "cust@example.com",
               "GATEWAY_GEMINI_FALLBACK_MODELS": "gemini-3.6-flash"}
        env.update(extra_env or {})
        self.settings = gw_load_settings(env)
        ks = keyset or GwKeySet("test", dict(world.keyset().keys), world.active_kid)
        self.app = create_gateway(self.settings, http=self.providers, clock=lambda: world.clock.now(), keys=ks, sleep=lambda s: None)
        self.client = TestClient(self.app)
        self.transport = HookGatewayTransport(self.client)
        self.gw_client = GatewayClient(transport_factory=lambda: self.transport, credentials=lambda: desk.manager.gateway_credentials(),
                                       refresh=lambda: desk.manager.refresh())

    def install(self):
        from app.gateway import factory
        factory.install(self.gw_client)
        return self


def png_bytes() -> bytes:
    return b"\x89PNG\r\n\x1a\nfake image for tests"


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()
