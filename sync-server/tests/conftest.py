from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from sync_server import migrate
from sync_server.clock import FrozenClock
from sync_server.config import Limits, Settings
from sync_server.db import make_engine
from sync_server.keys import LocalSigner
from sync_server.main import create_app
from sync_server.tokens import encode_ops_token, encode_sync_token

from . import pg_harness

NOW = datetime(2026, 11, 21, 10, 0, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------ keys (test keys only; generated per run, never written to the repo)
@pytest.fixture(scope="session")
def key_files(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    dev, ops, other = LocalSigner("lic-test-1"), LocalSigner("ops-test-1"), LocalSigner("stranger-1")
    (d / "device.json").write_text(json.dumps(dev.public_key_file_doc("licence")))
    (d / "ops.json").write_text(json.dumps(ops.public_key_file_doc("sync-ops")))
    return {"dir": d, "device": dev, "ops": ops, "stranger": other, "device_file": d / "device.json", "ops_file": d / "ops.json"}


# ------------------------------------------------------------------ real PostgreSQL (session scoped; skipped when it cannot run)
@pytest.fixture(scope="session")
def pg_cluster(tmp_path_factory):
    ok, why = pg_harness.can_run()
    if not ok:
        pytest.skip(why)
    pg = pg_harness.ScratchPg(tmp_path_factory.mktemp("pg"), deadline_s=1500).start()
    pg.admin('CREATE DATABASE sync_template')
    migrate.upgrade(pg.url("sync_template"))
    yield pg
    pg.stop()


@pytest.fixture(params=["sqlite", "pg"])
def backend(request):
    """Tests that take `backend` run on SQLite AND on real PostgreSQL (the pg run is skipped when PostgreSQL cannot run here)."""
    if request.param == "pg":
        request.getfixturevalue("pg_cluster")
    return request.param


class Env:
    """An app on a fresh database + a frozen clock + helpers. `env.device(tenant)` returns a registered device with auth headers."""

    def __init__(self, engine, key_files, clock, limits, url, pg=None, db_name=None):
        self.engine, self.keys, self.clock, self.url, self.pg, self.db_name = engine, key_files, clock, url, pg, db_name
        settings = Settings(env="test", database_url=url, device_keys_file=key_files["device_file"], ops_keys_file=key_files["ops_file"], limits=limits,
                            lock_timeout_ms=3000)
        self.settings = settings
        self.app = create_app(settings, clock=clock, engine=engine)
        self.client = TestClient(self.app, raise_server_exceptions=False)

    # tokens ---------------------------------------------------------------
    def sync_token(self, tenant: str, licence_device_id, *, ttl=3600, licence_days=365, signer=None, issued_at=None, licence_id=None):
        return encode_sync_token(signer or self.keys["device"], tenant_id=tenant, licence_device_id=str(licence_device_id), licence_id=str(licence_id or uuid.uuid4()),
                                 licence_expires_at=self.clock.now() + timedelta(days=licence_days), issued_at=issued_at or self.clock.now(), ttl_seconds=ttl)

    def ops(self, role="owner", sub="owner-1", ttl=300):
        return {"Authorization": "Bearer " + encode_ops_token(self.keys["ops"], sub=sub, role=role, issued_at=self.clock.now(), ttl_seconds=ttl)}

    def device(self, tenant="CL-AAAA0001", *, register=True, label="PC", licence_device_id=None, device_id=None):
        d = Dev(self, tenant, licence_device_id or uuid.uuid4(), device_id or uuid.uuid4(), label)
        if register:
            r = d.register()
            assert r.status_code == 200, r.text
            d.code = r.json()["device_code"]
        return d

    def close(self):
        self.client.close()
        self.engine.dispose()
        if self.pg and self.db_name:
            try:
                self.pg.admin(f'DROP DATABASE IF EXISTS "{self.db_name}" WITH (FORCE)')
            except Exception:
                pass


class Dev:
    def __init__(self, env: Env, tenant: str, licence_device_id, device_id, label):
        self.env, self.tenant, self.licence_device_id, self.device_id, self.label, self.code = env, tenant, licence_device_id, device_id, label, None
        self.licence_id = uuid.uuid4()

    @property
    def headers(self):
        return {"Authorization": "Bearer " + self.env.sync_token(self.tenant, self.licence_device_id, licence_id=self.licence_id)}

    def register(self, **body):
        return self.env.client.post("/v1/devices/register", json={"device_id": str(self.device_id), "label": self.label, **body}, headers=self.headers)

    def event(self, etype="sale.created", payload=None, **over):
        e = {"event_uuid": str(uuid.uuid4()), "device_id": str(self.device_id), "event_type": etype, "entity_type": etype.split(".")[0],
             "entity_uuid": str(uuid.uuid4()), "schema_version": 1, "occurred_at": "2026-11-21T09:59:00Z", "payload": payload if payload is not None else {"invoice_no": "INV-A-1", "total": "10.00"}}
        e.update(over)
        return e

    def push(self, events, **kw):
        return self.env.client.post("/v1/events/push", json={"events": events}, headers=kw.pop("headers", None) or self.headers, **kw)

    def pull(self, after=0, limit=500, **params):
        return self.env.client.get("/v1/events/pull", params={"after": after, "limit": limit, **params}, headers=self.headers)

    def pull_all(self, after=0, **params):
        out, cur = [], after
        while True:
            body = self.pull(cur, **params).json()
            out += body["events"]
            cur = body["next_cursor"]
            if not body["has_more"]:
                return out, cur


def _make_env(backend, key_files, request, limits=None):
    limits = limits or Limits()
    clock = FrozenClock(NOW)
    if backend == "sqlite":
        url = "sqlite://"
        engine = make_engine(url)
        from sync_server.models import Base
        Base.metadata.create_all(engine)
        return Env(engine, key_files, clock, limits, url)
    pg = request.getfixturevalue("pg_cluster")
    name = "t_" + uuid.uuid4().hex[:12]
    pg.admin(f'CREATE DATABASE "{name}" TEMPLATE sync_template')
    url = pg.url(name)
    engine = make_engine(url, lock_timeout_ms=3000, statement_timeout_ms=120_000)
    return Env(engine, key_files, clock, limits, url, pg=pg, db_name=name)


@pytest.fixture
def env(backend, key_files, request):
    e = _make_env(backend, key_files, request)
    yield e
    e.close()


@pytest.fixture
def env_sqlite(key_files, request):
    e = _make_env("sqlite", key_files, request)
    yield e
    e.close()


@pytest.fixture
def env_pg(key_files, request):
    e = _make_env("pg", key_files, request)
    yield e
    e.close()


@pytest.fixture
def make_env(key_files, request):
    """Factory for an env with custom limits (sqlite)."""
    made = []

    def make(limits=None, backend="sqlite"):
        e = _make_env(backend, key_files, request, limits)
        made.append(e)
        return e
    yield make
    for e in made:
        e.close()
