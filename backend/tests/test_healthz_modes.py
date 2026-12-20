"""
S2c - /healthz: cloud answers exactly what it always did; desktop modes also report the app version, the mode and the
database status (revision), and never a secret.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import runtime
from app.database import engine
from app.main import create_app
from app.version import DEV_VERSION, RELEASE_VERSION, app_version

NO_DIST = Path(__file__).resolve().parent / "_no_frontend_dist_here"


@pytest.fixture(autouse=True)
def _no_leftover_version_table():
    """alembic_version is not part of Base.metadata, so the autouse schema reset of conftest does not drop it."""
    with engine.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))
    yield
    with engine.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))


def _client(mode):
    return TestClient(create_app(frontend_dist=NO_DIST, deploy_mode=mode))


def test_cloud_healthz_is_byte_for_byte_the_old_answer():
    r = _client(runtime.CLOUD).get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("mode", "expected"),
    [(runtime.CLOUD, RELEASE_VERSION), (runtime.SINGLE, app_version())],
)
def test_app_version_endpoint_reports_release(mode, expected):
    response = _client(mode).get("/api/app-version")
    assert response.status_code == 200
    assert response.json() == {"version": expected, "mode": mode, "capabilities": {"sync": mode == runtime.SYNC, "lan": mode == runtime.LAN_SERVER}}


@pytest.mark.parametrize("mode", [runtime.SINGLE, runtime.LAN_SERVER, runtime.SYNC])
def test_desktop_healthz_reports_version_mode_and_database(mode):
    with engine.begin() as c:
        c.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        c.execute(text("INSERT INTO alembic_version VALUES ('0023')"))
    r = _client(mode).get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": app_version(), "mode": mode,
                        "database": {"status": "ok", "revision": "0023"}}


def test_desktop_healthz_without_a_version_table_still_answers_ok_with_no_revision():
    r = _client(runtime.SINGLE).get("/healthz")
    assert r.status_code == 200 and r.json()["database"] == {"status": "ok", "revision": None}


def test_desktop_healthz_503_when_the_database_is_unreachable_and_leaks_nothing(monkeypatch):
    app = create_app(frontend_dist=NO_DIST, deploy_mode=runtime.SINGLE)
    from sqlalchemy.orm import Session

    real = Session.execute

    def broken(self, statement, *a, **kw):
        if "SELECT 1" in str(statement):
            raise RuntimeError("could not connect: password authentication failed for user medverse, host 127.0.0.1 secret-pw")
        return real(self, statement, *a, **kw)

    monkeypatch.setattr(Session, "execute", broken)
    r = TestClient(app).get("/healthz")
    assert r.status_code == 503
    body = r.json()
    assert body == {"status": "error", "detail": "database unreachable", "version": app_version(), "mode": "single",
                    "database": {"status": "unreachable"}}
    assert "secret-pw" not in r.text and "password" not in r.text.lower()


def test_cloud_503_is_unchanged_when_the_database_is_unreachable(monkeypatch):
    from sqlalchemy.orm import Session

    real = Session.execute
    monkeypatch.setattr(Session, "execute", lambda self, s, *a, **kw: (_ for _ in ()).throw(RuntimeError("x"))
                        if "SELECT 1" in str(s) else real(self, s, *a, **kw))
    r = _client(runtime.CLOUD).get("/healthz")
    assert r.status_code == 503 and r.json() == {"status": "error", "detail": "database unreachable"}


def test_version_comes_from_the_build_info_file_when_there_is_one(monkeypatch):
    import sys
    import types

    assert app_version() == DEV_VERSION
    fake = types.ModuleType("app._build_info")
    fake.VERSION = " 1.2.3 "
    monkeypatch.setitem(sys.modules, "app._build_info", fake)
    assert app_version() == "1.2.3"
    fake.VERSION = "  "
    assert app_version() == DEV_VERSION


def test_version_is_not_changeable_through_the_environment(monkeypatch):
    monkeypatch.setenv("MEDVERSE_VERSION", "9.9.9")
    monkeypatch.setenv("APP_VERSION", "9.9.9")
    assert app_version() == DEV_VERSION
