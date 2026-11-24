"""S5c: the agent exists in mode `sync` only; the real billing API feeds the outbox and the other device converges; the status API; the licence manager's sync_token."""
from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.sync.agent import SyncAgent, TokenCache
from tests.sync_harness import Desk, InProc, ServerRig, TENANT, sync_both
from tests.test_ledger import _buy, _product, _sell, _shop

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def hooks_on(monkeypatch):
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")


def _import_check(mode: str) -> subprocess.CompletedProcess:
    code = ("import os,sys; os.environ.update(SECRET_KEY='x'*40, DATABASE_URL='sqlite://', ALLOW_MEMORY_RATELIMIT='true', DEPLOY_MODE=%r, MEDVERSE_HOME=os.getcwd()+'/_h', "
            "MEDVERSE_SYNC_BACKGROUND='0', MEDVERSE_LICENSE_BACKGROUND='0');"
            "from app.main import create_app; a=create_app(deploy_mode=%r); "
            "paths=set(a.openapi()['paths']); mods=[m for m in sys.modules if m.startswith('app.sync')];"
            "print('STATUS_ROUTE' if '/api/sync/status' in paths else 'NO_ROUTE', len(mods), hasattr(a.state,'sync_ensure'))") % (mode, mode)
    return subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("mode", ["cloud", "single", "lan_server", "lan_client"])
def test_other_modes_never_import_or_register_the_sync_agent(mode):
    r = _import_check(mode)
    if mode == "lan_client":                                  # a LAN client has no backend of its own: the app refuses to build
        assert r.returncode != 0 or "NO_ROUTE 0 False" in r.stdout
        return
    assert r.returncode == 0, r.stderr[-600:]
    assert "NO_ROUTE 0 False" in r.stdout, r.stdout


def test_sync_mode_registers_the_agent_and_the_status_route():
    r = _import_check("sync")
    assert r.returncode == 0, r.stderr[-600:]
    parts = r.stdout.split()
    assert parts[0] == "STATUS_ROUTE" and int(parts[1]) > 0 and parts[2] == "True"


@pytest.fixture
def rig(tmp_path):
    r = ServerRig(tmp_path)
    yield r
    r.close()


class Holder:
    def __init__(self, agent):
        self.agent = agent


def test_the_real_billing_api_feeds_the_outbox_and_another_device_converges(client, db, make_tenant, rig, tmp_path):
    c, main, _ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 50)
    sale = _sell(client, p, 3)
    item = db.query(__import__("app.models.business", fromlist=["Sale"]).Sale).filter_by(id=sale["sale_id"]).one().items[0]
    assert client.post(f"/api/sales/{sale['sale_id']}/refund", json={"items": [{"sale_item_id": item.id, "quantity": 2}], "reason": "x"}).status_code == 200
    lic = uuid.uuid4()
    agent = SyncAgent(SessionLocal, InProc(rig), TokenCache(lambda: (rig.token(lic), 3600, "ok")), label="API")
    b = Desk(rig, "B", tmp_path)
    sync_both(Holder(agent), b)
    view = Desk.__new__(Desk)
    view.sf, view.cid = SessionLocal, c.id
    sa, sb = view.state(), b.state()
    assert sa == sb, {k: (sa[k], sb[k]) for k in sa if sa[k] != sb[k]}
    assert sb["products"]["Paracetamol"][0] == 49 and set(sb["sales"]) >= {sale["invoice_no"]} and sb["integrity"]
    b.close()


def test_the_status_api_needs_a_login_and_shows_state_without_secrets(rig, tmp_path, make_tenant, db, monkeypatch):
    monkeypatch.setenv("MEDVERSE_SYNC_BACKGROUND", "0")
    from app.main import create_app
    app = create_app(deploy_mode="sync")
    with TestClient(app) as c:
        assert c.get("/api/sync/status").status_code in (401, 403)
        make_tenant()
        assert c.post("/api/auth/login", json={"username": "ownerA", "password": "correct-horse-battery"}).status_code == 200
        r = c.get("/api/sync/status")
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "sync" and body["registered"] is False and body["pending_events"] >= 0 and body["blocked"] is None and body["agent_running"] is False
        assert not any(w in r.text.lower() for w in ("token", "secret", "password", "payload"))
