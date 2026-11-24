from __future__ import annotations

import base64
import logging
import socket
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from cloud_gateway.config import load_settings
from cloud_gateway.keys import parse_key_file
from cloud_gateway.main import create_app

from .factory import Clock, FakeHttp, Signer, key_file, licence_payload

SECRETS = {
    "gemini": "AIzaSyTESTGEMINIKEY0123456789abcdefgh",
    "resend": "re_TESTRESENDKEY0123456789abcdef",
    "whatsapp": "EAATESTWHATSAPPTOKEN0123456789abcdefghijkl",
}
PNID = "100200300400500"
TENANT = "CL-TEST0001"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Proves 'no network': any real (non-loopback) socket connect fails the test.
    Loopback is allowed because on Windows asyncio's socketpair() is emulated with a 127.0.0.1 connect."""
    real_connect = socket.socket.connect

    def guarded(self, address, *a, **k):
        host = address[0] if isinstance(address, tuple) else address
        if host in ("127.0.0.1", "::1", "localhost"):
            return real_connect(self, address, *a, **k)
        raise AssertionError(f"a test tried to open a real network connection: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", guarded)


class World:
    def __init__(self, extra_env: dict | None = None):
        self.clock = Clock()
        self.http = FakeHttp()
        self.signer = Signer("lic-test-1")
        self.other = Signer("lic-test-2")                        # a key that is NOT on the gateway's list
        env = {"GATEWAY_ENV": "test", "GATEWAY_DATABASE_URL": "sqlite://",
               "GATEWAY_GEMINI_API_KEY": SECRETS["gemini"], "GATEWAY_RESEND_API_KEY": SECRETS["resend"],
               "GATEWAY_WHATSAPP_TOKEN": SECRETS["whatsapp"], "GATEWAY_WHATSAPP_PHONE_NUMBER_ID": PNID,
               "GATEWAY_EMAIL_ENABLED": "1", "GATEWAY_EMAIL_FROM_ADDRESS": "bills@medverse.example", "GATEWAY_EMAIL_FROM_NAME": "Medverse",
               "GATEWAY_EMAIL_TEST_RECIPIENTS": "customer@example.com,other@example.com", "GATEWAY_GEMINI_FALLBACK_MODELS": "gemini-3.6-flash"}
        env.update(extra_env or {})
        self.settings = load_settings(env)
        self.keyset = parse_key_file(key_file(self.signer.entry("active")))
        self.app = create_app(self.settings, http=self.http, clock=self.clock, keys=self.keyset, sleep=lambda s: None)
        self.client = TestClient(self.app)

    def payload(self, **kw) -> dict:
        return licence_payload(self.clock.t, **kw)

    def token(self, **kw) -> str:
        return self.signer.sign(self.payload(**kw))

    def headers(self, token: str | None = None, tenant: str | None = TENANT) -> dict:
        h = {}
        h["Authorization"] = "Bearer " + (token if token is not None else self.token())
        if tenant is not None:
            h["X-Medverse-Tenant"] = tenant
        return h

    def post(self, path: str, body: dict, **hkw):
        return self.client.post(path, json=body, headers=self.headers(**hkw))


IMAGE_B64 = base64.b64encode(b"\xff\xd8\xff\xe0 fake jpeg bytes for tests").decode()


@pytest.fixture
def world():
    return World()


@pytest.fixture
def scan_body():
    return {"image_base64": IMAGE_B64, "mime_type": "image/jpeg"}


@pytest.fixture
def mail_body():
    return {"to": "customer@example.com", "subject": "Your bill INV-1", "html": "<p>Hello</p>", "text": "Hello",
            "attachments": [{"filename": "INV-1.pdf", "content_base64": base64.b64encode(b"%PDF-1.4 test").decode()}], "idempotency_key": "inv:1:abc"}


@pytest.fixture
def wa_body():
    return {"to": "919876543210", "kind": "template", "template": "invoice", "params": ["Shiv Pharmacy", "INV-1", "Rs 540.00"]}
