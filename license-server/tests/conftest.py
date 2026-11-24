"""Test setup.

Database: set LICENSE_TEST_DATABASE_URL=postgresql+psycopg2://... to run on PostgreSQL (schema built with the real Alembic migrations).
Without it the suite runs on in-memory SQLite (schema from the models, NO migrations, NO audit trigger) and tests marked `pg` are skipped.
The first line pytest prints in the header says which one ran.

Keys: every key pair here is generated in memory for the test. No key is read from disk or from the repo.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from license_server import migrate
from license_server.clock import FakeClock
from license_server.config import load_settings
from license_server.db import make_engine
from license_server.keys import EnvSigner, KeyRegistry
from license_server.main import create_app
from license_server.models import Base
from license_server.verify import b64u_encode

PG_URL = os.environ.get("LICENSE_TEST_DATABASE_URL", "")
IS_PG = PG_URL.startswith("postgresql")
START = datetime(2026, 11, 13, 9, 0, 0, tzinfo=timezone.utc)


def pytest_report_header(config):
    return f"license-server tests: database = {'PostgreSQL (real Alembic migrations)' if IS_PG else 'SQLite in-memory (create_all, NOT PostgreSQL)'}"


def pytest_collection_modifyitems(config, items):
    if not IS_PG:
        skip = pytest.mark.skip(reason="needs PostgreSQL: set LICENSE_TEST_DATABASE_URL")
        for item in items:
            if "pg" in item.keywords:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def engine():
    eng = make_engine(PG_URL or "sqlite://")
    if IS_PG:
        with eng.begin() as c:
            c.execute(text("DROP SCHEMA public CASCADE"))
            c.execute(text("CREATE SCHEMA public"))
        migrate.upgrade(PG_URL)
    else:
        Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def clean_db(engine):
    yield
    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as c:
        if IS_PG:
            c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
            c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
            c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
        else:
            for t in reversed(Base.metadata.sorted_tables):
                c.execute(t.delete())


@pytest.fixture()
def keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return Ed25519PrivateKey.generate()


@pytest.fixture()
def signer(keypair):
    return EnvSigner("lic-test-1", keypair)


def write_keyfile(path, entries, environment="test"):
    doc = {"schema": 1, "purpose": "licence", "environment": environment, "keys": entries}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def pub_entry(signer_or_raw, kid=None, status="active"):
    import base64
    raw = signer_or_raw.public_key_raw() if hasattr(signer_or_raw, "public_key_raw") else signer_or_raw
    return {"kid": kid or signer_or_raw.kid, "alg": "Ed25519", "public_key_b64": base64.b64encode(raw).decode(), "status": status}


@pytest.fixture()
def clock():
    return FakeClock(START)


def make_settings(tmp_path, signer, **overrides):
    keyfile = write_keyfile(tmp_path / "pub.json", [pub_entry(signer)])
    env = {
        "LICENSE_ENV": "test", "LICENSE_DATABASE_URL": PG_URL or "sqlite://", "LICENSE_SIGNER": "env", "LICENSE_KEY_ID": signer.kid,
        "LICENSE_PUBLIC_KEYS_FILE": str(keyfile),
        # high limits so ordinary tests never meet the limiter; test_security.py lowers them on purpose
        "LICENSE_RL_ACTIVATE_IP_PER_MIN": "10000", "LICENSE_RL_ACTIVATE_KEY_PER_10MIN": "10000", "LICENSE_RL_REFRESH_IP_PER_MIN": "10000",
        "LICENSE_RL_REFRESH_DEVICE_PER_MIN": "10000", "LICENSE_RL_DEACTIVATE_IP_PER_MIN": "10000", "LICENSE_RL_ADMIN_LOGIN_IP_PER_MIN": "10000",
        "LICENSE_RL_ADMIN_API_PER_MIN": "10000",
    }
    env.update({k: str(v) for k, v in overrides.items()})
    return load_settings(env)


@pytest.fixture()
def settings(tmp_path, signer):
    return make_settings(tmp_path, signer)


@pytest.fixture()
def app(settings, signer, clock, engine):
    return create_app(settings, signer=signer, clock=clock, engine=engine)


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def registry(settings):
    return KeyRegistry.load(settings.public_keys_file)


@pytest.fixture()
def accepted(registry):
    return registry.accepted()


# ---------------------------------------------------------------- helpers used by many tests
ADMIN_PASSWORD = "correct-horse-battery"


class Admin:
    def __init__(self, client, app, role="owner", username="boss"):
        from license_server.db import unit_of_work
        from license_server.services import admin as svc
        ctx = app.state.ctx
        with unit_of_work(ctx.sessionmaker) as db:
            svc.create_admin_user(db, ctx.clock.now(), username, ADMIN_PASSWORD, role, None)
        r = client.post("/admin/v1/auth/login", json={"username": username, "password": ADMIN_PASSWORD})
        assert r.status_code == 200, r.text
        self.client = client
        self.headers = {"Authorization": f"Bearer {r.json()['token']}"}
        self.role, self.username = role, username

    def relogin(self):
        """Admin sessions expire after 8 hours of FAKE time: tests that move the clock by days sign in again."""
        r = self.client.post("/admin/v1/auth/login", json={"username": self.username, "password": ADMIN_PASSWORD})
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['token']}"}

    def get(self, path, **kw):
        return self.client.get(path, headers=self.headers, **kw)

    def post(self, path, json=None, **kw):
        return self.client.post(path, json=json, headers=self.headers, **kw)

    def patch(self, path, json=None, **kw):
        return self.client.patch(path, json=json, headers=self.headers, **kw)

    def new_licence(self, *, plan="standard", term="annual", store_id=None, **extra):
        c = self.post("/admin/v1/customers", {"name": "Shree Medical"}).json()
        t = self.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "Shree Medical Main", **({"store_id": store_id} if store_id else {})}).json()
        r = self.post("/admin/v1/licences", {"tenant_id": t["id"], "plan": plan, "term": term, **extra})
        assert r.status_code == 201, r.text
        body = r.json()
        return {"id": body["licence"]["id"], "key": body["license_key"], "store_id": t["store_id"], "tenant": t, "licence": body["licence"]}


@pytest.fixture()
def admin(client, app):
    return Admin(client, app)


def fp(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def nonce() -> str:
    return secrets.token_urlsafe(18)


def activate(client, key, device="pc-1", *, tenant_id=None, n=None, name=None, version="0.1.0"):
    body = {"license_key": key, "fingerprint_hash": fp(device), "device_name": name or device, "app_version": version, "nonce": n or nonce()}
    if tenant_id:
        body["tenant_id"] = tenant_id
    return client.post("/v1/licences/activate", json=body)


def refresh(client, act: dict, device="pc-1", *, n=None, tenant_id=None, secret=None):
    body = {"device_id": act["device_id"], "device_secret": secret or act["device_secret"], "fingerprint_hash": fp(device), "nonce": n or nonce(), "app_version": "0.1.0"}
    if tenant_id:
        body["tenant_id"] = tenant_id
    return client.post("/v1/licences/refresh", json=body)


def code(response) -> str:
    return response.json()["error"]["code"]
