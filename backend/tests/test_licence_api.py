"""Desktop licence endpoints + read-only gate (S3b), TEST_MATRIX L-3 (API side) and "cloud behaviour unchanged".

Backend app built in DESKTOP mode (single) on the test SQLite database; the licence server is the real S3a server (tests/licence_harness.py).
Not covered: Windows, the React pages (not built in S3b), a real HTTPS server.
"""
import dataclasses
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import settings as real_settings
from app.core import deps
from app.database import SessionLocal
from app.licensing import gate, localshop
from app.licensing.manager import LicenceManager
from app.licensing.store import LicenceStore, mac_key_from_secret
from app.main import create_app
from app.models.branch import Branch
from app.models.platform import Client, SubscriptionPlan
from app.models.tenant import Role, TenantUser
from tests import licence_harness as h

pytestmark = pytest.mark.skipif(not h.HAVE_SERVER, reason="license-server/ is not next to backend/")

PW = "correct-horse-battery"
SHOP = {"shop_name": "Shree Medical", "owner_name": "R. Shah", "mobile": "9990001111", "username": "owner1", "password": PW}


class Rig:
    """Desktop-mode backend app + licence manager wired to the real server through the harness."""

    def __init__(self, world, tmp_path, monkeypatch):
        self.world, self.skew = world, timedelta(0)
        monkeypatch.setattr(deps, "settings", dataclasses.replace(real_settings, deploy_mode="single"))
        monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "home"))
        self.fingerprint = h.fp("api-pc")
        self.store = LicenceStore(tmp_path / "license", mac_key_from_secret(h.SECRET_KEY))
        self.manager = LicenceManager(
            store=self.store, keys=world.keyset(), transport_factory=lambda: world.transport, clock=lambda: world.clock.now() + self.skew,
            fingerprint=lambda: self.fingerprint, app_version="1.0.0-test", device_name="API-PC",
            local_tenant=lambda: localshop.local_tenant_id(SessionLocal), on_token=self._mirror)
        self.app = create_app(deploy_mode="single")
        self.app.state.licence_ensure = lambda: self.manager
        gate.set_manager(self.manager)
        self.local = TestClient(self.app, client=("127.0.0.1", 50000))
        self.lan = TestClient(self.app, client=("192.168.1.40", 50000))

    def _mirror(self, payload):
        with SessionLocal() as db:
            localshop.apply_licence(db, payload)

    def activate(self, key, shop=SHOP, c=None):
        return (c or self.local).post("/api/license/activate", json={"license_key": key, "shop": shop} if shop else {"license_key": key})

    def login(self, c=None, user="owner1"):
        c = c or self.local
        r = c.post("/api/auth/login", json={"username": user, "password": PW})
        assert r.status_code == 200, r.text
        return c

    def write(self, c=None):
        return (c or self.local).post("/api/suppliers", json={"agency_name": "Test Agency"})


@pytest.fixture()
def world(tmp_path):
    (tmp_path / "server").mkdir()
    return h.World(tmp_path / "server")


@pytest.fixture()
def rig(world, tmp_path, monkeypatch):
    r = Rig(world, tmp_path, monkeypatch)
    yield r
    gate.set_manager(None)


def _db():
    return SessionLocal()


def test_owner_recovery_requires_admin_login_and_is_local_and_single_use(rig, world):
    world.clock.set(datetime.now(timezone.utc) - timedelta(minutes=1))
    licence = world.new_licence()
    assert rig.activate(licence["key"]).status_code == 200
    old_session = rig.login()
    device_id = rig.manager.status().device_id
    path = f"/admin/v1/devices/{device_id}/owner-recovery"
    assert world.client.post(path).status_code == 401
    issued = world.client.post(path, headers=world._admin_headers())
    assert issued.status_code == 200, issued.text
    body = {"code": issued.json()["code"], "username": "recovered_owner", "password": "new-owner-password"}
    assert rig.lan.post("/api/license/recover-owner", json=body).status_code == 403
    local = TestClient(rig.app, client=("127.0.0.1", 50002))
    recovered = local.post("/api/license/recover-owner", json=body)
    assert recovered.status_code == 200, recovered.text
    assert old_session.get("/api/license/details").status_code == 403
    assert local.post("/api/license/recover-owner", json=body).status_code == 403
    assert local.post("/api/auth/login", json={"username": "owner1", "password": PW}).status_code == 403
    assert local.post("/api/auth/login", json={"username": body["username"], "password": body["password"]}).status_code == 200


# ───────────── first install ─────────────

def test_first_install_creates_the_shop_with_the_tenant_id_from_the_token(rig, world):
    lic = world.new_licence(max_users=3, max_branches=2, expires_at="2027-03-01T00:00:00Z")
    r = rig.activate(lic["key"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] and body["activation"] == "activate" and body["state"] == "valid" and "tenant_id" not in body       # public view
    with _db() as db:
        client = db.query(Client).one()
        assert client.client_code == lic["store_id"] and client.shop_name == "Shree Medical" and client.created_by_type == "desktop"
        assert str(client.subscription_expiry) == "2027-03-01"
        assert client.plan.name == localshop.DESKTOP_PLAN_NAME and (client.plan.max_users, client.plan.max_branches) == (3, 2)
        assert sorted(r_.name for r_ in db.query(Role).filter_by(client_id=client.id)) == ["Cashier", "Manager", "Owner", "Worker"]
        assert db.query(Branch).filter_by(client_id=client.id, code="MAIN", is_default=True).count() == 1
        owner = db.query(TenantUser).filter_by(client_id=client.id, is_owner=True).one()
        assert owner.username == "owner1" and owner.password_hash != PW
    rig.login()
    details = rig.local.get("/api/license/details").json()
    assert details["tenant_id"] == lic["store_id"] and details["state"] == "valid" and "device_secret" not in json.dumps(details)


def test_first_install_only_on_the_computer_itself_and_needs_valid_shop_data(rig, world):
    lic = world.new_licence()
    r = rig.activate(lic["key"], c=rig.lan)
    assert (r.status_code, r.json()["code"]) == (403, "local_only")
    assert rig.activate(lic["key"], shop=None).json()["code"] == "shop_required"
    assert rig.activate(lic["key"], shop=dict(SHOP, password="short")).json()["code"] == "shop_invalid"
    assert rig.activate(lic["key"], shop=dict(SHOP, username="a b")).json()["code"] == "shop_invalid"
    assert world.transport.bodies("/activate") == []          # nothing reached the server, no slot used
    with _db() as db:
        assert db.query(Client).count() == 0
    assert not rig.store.exists()


def test_invalid_key_creates_no_shop(rig):
    r = rig.activate("MVLK-AAAAA-AAAAA-AAAAA-AAAAA")
    assert (r.status_code, r.json()["code"]) == (404, "licence_unknown")
    with _db() as db:
        assert db.query(Client).count() == 0
    assert not rig.store.exists()


def test_failed_shop_creation_gives_the_device_slot_back(rig, world, monkeypatch):
    lic = world.new_licence(device_limit=1)
    real = localshop.provision_first_install

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(localshop, "provision_first_install", boom)
    r = rig.activate(lic["key"])
    assert (r.status_code, r.json()["code"]) == (503, "shop_create_failed")
    assert not rig.store.exists()
    with _db() as db:
        assert db.query(Client).count() == 0
    monkeypatch.setattr(localshop, "provision_first_install", real)
    world.desktop("another-pc").activate(lic["key"])            # limit is 1: a DIFFERENT computer fits only if the slot was released
    assert rig.activate(lic["key"]).json()["code"] == "device_limit_reached"


def test_a_licence_of_another_shop_is_refused_when_a_shop_exists(rig, world):
    first = world.new_licence(store_id="CL-FIRST0001")
    other = world.new_licence(store_id="CL-OTHER0002")
    assert rig.activate(first["key"]).status_code == 200
    rig.login()
    r = rig.local.post("/api/license/activate", json={"license_key": other["key"]})
    assert (r.status_code, r.json()["code"]) == (403, "wrong_tenant")
    with _db() as db:
        assert [c.client_code for c in db.query(Client)] == ["CL-FIRST0001"]
    assert rig.local.get("/api/license/details").json()["tenant_id"] == "CL-FIRST0001"


def test_reactivation_needs_the_owner(rig, world):
    lic = world.new_licence()
    rig.activate(lic["key"])
    anon = rig.local.post("/api/license/activate", json={"license_key": lic["key"]})
    assert (anon.status_code, anon.json()["code"]) == (403, "owner_required")
    lan_anon = rig.lan.post("/api/license/activate", json={"license_key": lic["key"]})
    assert lan_anon.json()["code"] == "owner_required"
    rig.login()
    ok = rig.local.post("/api/license/activate", json={"license_key": lic["key"]})
    assert ok.status_code == 200 and ok.json()["activation"] == "reactivate" and ok.json()["tenant_id"] == lic["store_id"]


# ───────────── read-only gate ─────────────

def test_writes_follow_the_licence_but_reads_and_login_never_stop(rig, world):
    lic = world.new_licence(offline_grace_days=10)
    rig.activate(lic["key"])
    rig.login()
    assert rig.write().status_code in (200, 201)
    world.transport.down = True
    world.advance(days=10)
    assert rig.write().status_code in (200, 201)                              # last day of grace
    world.advance(seconds=1)
    w = rig.write()
    assert w.status_code == 403 and "Read-only mode" in w.json()["error"] and "too long" in w.json()["error"]
    assert rig.local.get("/api/suppliers").status_code == 200               # reads work
    assert rig.login(rig.lan) is not None                                    # a second login works in read-only mode
    st = rig.local.get("/api/license/status").json()
    assert (st["state"], st["writable"], st["action"]) == ("grace_exceeded", False, "connect_internet")
    world.transport.down = False
    r = rig.local.post("/api/license/refresh")                               # the refresh endpoint itself is not blocked
    assert r.status_code == 200 and r.json()["outcome"] == "ok" and r.json()["state"] == "valid"
    assert rig.write().status_code in (200, 201)


def test_revoked_licence_blocks_writes_at_once_after_the_verdict(rig, world):
    lic = world.new_licence()
    rig.activate(lic["key"])
    rig.login()
    world.admin("POST", f"/licences/{lic['id']}/revoke", {"reason": "chargeback"})
    assert rig.write().status_code in (200, 201)                              # not known yet: no verdict, no guess
    world.advance(hours=1)
    assert rig.local.post("/api/license/refresh").json()["outcome"] == "verdict"
    w = rig.write()
    assert w.status_code == 403 and "withdrawn" in w.json()["error"]


def test_clock_set_back_blocks_writes(rig, world):
    lic = world.new_licence()
    rig.activate(lic["key"])
    rig.login()
    world.advance(days=2)
    assert rig.write().status_code in (200, 201)                              # also remembers the date (touch)
    rig.skew = -timedelta(days=1)
    w = rig.write()
    assert w.status_code == 403 and "clock" in w.json()["error"].lower()


def test_no_licence_file_means_read_only_not_free(rig, world):
    lic = world.new_licence()
    rig.activate(lic["key"])
    rig.login()
    rig.store.delete()
    w = rig.write()
    assert w.status_code == 403 and "not activated" in w.json()["error"]
    assert rig.local.get("/api/suppliers").status_code == 200


def test_desktop_without_a_licence_manager_fails_closed(rig, world):
    lic = world.new_licence()
    rig.activate(lic["key"])
    rig.login()
    gate.set_manager(None)
    w = rig.write()
    assert w.status_code == 403 and "not available" in w.json()["error"]


def test_licence_endpoints_exist_but_are_safe_to_call_without_login(rig, world):
    r = rig.local.get("/api/license/status").json()
    assert r["state"] == "unlicensed" and r["has_shop"] is False and r["server_configured"] is True
    assert rig.local.get("/api/license/details").status_code == 403
    assert rig.local.post("/api/license/refresh").status_code == 403
    assert rig.local.post("/api/license/deactivate", json={"confirm": True}).status_code == 403


def test_public_status_shows_no_tenant_device_or_plan(rig, world):
    lic = world.new_licence()
    rig.activate(lic["key"])
    pub = rig.local.get("/api/license/status").json()
    blob = json.dumps(pub)
    assert lic["store_id"] not in blob and "device" not in blob and "plan" not in pub and "limits" not in pub


# ───────────── mirror, deactivate ─────────────

def test_limits_and_expiry_follow_the_licence_through_refresh(rig, world):
    lic = world.new_licence(max_users=2, expires_at="2027-01-01T00:00:00Z")
    rig.activate(lic["key"])
    world.admin("PATCH", f"/licences/{lic['id']}", {"max_users": 7, "max_branches": 4})
    world.admin("POST", f"/licences/{lic['id']}/renew", {"expires_at": "2028-01-01T00:00:00Z"})
    rig.login()
    world.advance(hours=2)
    assert rig.local.post("/api/license/refresh").json()["outcome"] == "ok"
    with _db() as db:
        c = db.query(Client).one()
        assert (c.plan.max_users, c.plan.max_branches, str(c.subscription_expiry)) == (7, 4, "2028-01-01")
        assert db.query(SubscriptionPlan).count() == 1


def test_deactivate_needs_owner_and_confirmation_and_frees_the_slot(rig, world):
    lic = world.new_licence(device_limit=1)
    rig.activate(lic["key"])
    rig.login()
    assert rig.local.post("/api/license/deactivate", json={}).json()["code"] == "confirm_required"
    assert rig.local.post("/api/license/deactivate", json={"confirm": True}).json()["state"] == "unlicensed"
    assert not rig.store.exists() and rig.write().status_code == 403
    other = world.desktop("pc-other")
    other.activate(lic["key"])                                                # slot was free
    rig.fingerprint = h.fp("api-pc")
    again = rig.local.post("/api/license/activate", json={"license_key": lic["key"]})
    assert again.json()["code"] == "device_limit_reached"                     # and now it is taken by the other PC


def test_non_owner_cannot_use_owner_endpoints(rig, world, db):
    lic = world.new_licence()
    rig.activate(lic["key"])
    with _db() as s:
        client = s.query(Client).one()
        role = s.query(Role).filter_by(client_id=client.id, name="Cashier").one()
        from app.core.auth import hash_password
        s.add(TenantUser(client_id=client.id, name="Cash", mobile="1", username="cashier1", password_hash=hash_password(PW), role_id=role.id,
                         is_owner=False, status="active"))
        s.commit()
    rig.login(user="cashier1")
    assert rig.local.post("/api/license/refresh").status_code == 403
    assert rig.local.post("/api/license/deactivate", json={"confirm": True}).status_code == 403
    assert rig.local.post("/api/license/activate", json={"license_key": lic["key"]}).json()["code"] == "owner_required"
    assert rig.local.get("/api/license/details").status_code == 200            # any logged-in user may look


# ───────────── start-up wiring, secrets, cloud unchanged ─────────────

def test_lifespan_builds_the_manager_and_does_not_start_the_refresher_under_test(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "home"))
    gate.set_manager(None)
    app = create_app(deploy_mode="single")
    with TestClient(app):
        m = gate.get_manager()
        assert m is not None and m._thread is None and m.keys.environment == "dev"
        assert m.store.dir == tmp_path / "home" / "license"
    gate.set_manager(None)


def test_no_key_password_or_secret_in_logs_or_error_answers(rig, world, caplog):
    caplog.set_level(logging.DEBUG)
    lic = world.new_licence()
    r1 = rig.activate(lic["key"])
    rig.login()
    secret = rig.store.load()["licence"]["device_secret"]
    token = rig.store.load()["licence"]["token"]
    world.transport.down = True
    r2 = rig.local.post("/api/license/refresh")
    world.transport.down = False
    r3 = rig.local.post("/api/license/activate", json={"license_key": lic["key"][:-1] + "Z"})
    blob = caplog.text + r1.text + r2.text + r3.text
    for s in (lic["key"], lic["key"].replace("-", ""), PW, secret, token, rig.fingerprint):
        assert s not in blob


def test_cloud_app_has_no_licence_route_and_never_asks_the_licence_gate(client, make_tenant, monkeypatch):
    paths = {r.path for r in create_app().routes if hasattr(r, "path")}
    assert not any("/api/license" in p for p in paths)
    assert client.get("/api/license/status").status_code in (404, 405)
    monkeypatch.setattr(gate, "write_block_reason", lambda *_: pytest.fail("the licence gate must not run in cloud mode"))
    c, owner = make_tenant("Cloud Shop", username="cloudowner")
    assert client.post("/api/auth/login", json={"username": "cloudowner", "password": "correct-horse-battery"}).status_code == 200
    assert client.post("/api/suppliers", json={"agency_name": "Cloud Agency"}).status_code in (200, 201)


def test_cloud_read_only_message_is_unchanged(client, make_tenant, db):
    from datetime import date
    c, owner = make_tenant("Expired Shop", username="expowner")
    c.subscription_expiry = date(2020, 1, 1)
    db.commit()
    assert client.post("/api/auth/login", json={"username": "expowner", "password": "correct-horse-battery"}).status_code == 200
    r = client.post("/api/suppliers", json={"agency_name": "X"})
    assert r.status_code == 403 and r.json()["error"] == "Subscription expired or account suspended. Read-only mode."


# ───────────── command line (manual test helper) ─────────────

def _cli(rig, capsys, *argv, password=PW):
    from app.licensing import cli
    args = cli._parser().parse_args(list(argv))
    code = cli.run(args, manager_factory=lambda: rig.manager, session_factory=SessionLocal, read_password=lambda _p: password)
    return code, capsys.readouterr().out


def test_cli_status_fingerprint_activate_refresh_deactivate(rig, world, capsys, monkeypatch):
    lic = world.new_licence(device_limit=1)
    code, out = _cli(rig, capsys, "status")
    assert code == 0 and "state=unlicensed" in out
    monkeypatch.setattr("app.licensing.fingerprint.collect_components", lambda: {"machine_id": "0123456789abcdef", "cpu": "c", "board": "b", "arch": "x"})
    code, out = _cli(rig, capsys, "fingerprint")
    assert code == 0 and len(out.strip()) == 64
    code, out = _cli(rig, capsys, "activate", "--key", lic["key"])
    assert code == 2 and "--shop-name" in out and not rig.store.exists()
    code, out = _cli(rig, capsys, "activate", "--key", lic["key"], "--shop-name", "Shree Medical", "--owner-name", "R Shah", "--mobile", "9990001111", "--username", "owner1")
    assert code == 0 and "state=valid" in out and lic["store_id"] in out and PW not in out and lic["key"] not in out
    with _db() as db:
        assert db.query(Client).one().client_code == lic["store_id"]
    world.advance(hours=1)
    code, out = _cli(rig, capsys, "refresh")
    assert code == 0 and "refresh: ok" in out
    assert _cli(rig, capsys, "deactivate")[0] == 2 and rig.store.exists()
    code, out = _cli(rig, capsys, "deactivate", "--yes")
    assert code == 0 and "state=unlicensed" in out and not rig.store.exists()
    code, out = _cli(rig, capsys, "activate", "--key", "MVLK-AAAAA-AAAAA-AAAAA-AAAAA")
    assert code == 1 and "licence_unknown" in out


def test_cli_refuses_cloud_mode(monkeypatch, capsys):
    from app.licensing import cli
    monkeypatch.setenv("DEPLOY_MODE", "cloud")
    assert cli.main(["status"]) == 2
    assert "DEPLOY_MODE=cloud" in capsys.readouterr().err


def test_first_activation_file_failure_creates_no_shop_and_can_retry(rig, world, monkeypatch):
    from app.licensing.state_guard import DatabaseStateGuard
    rig.store.guard = DatabaseStateGuard(SessionLocal)
    licence = world.new_licence(device_limit=1)
    publish = rig.store._publish
    def disk_full(record):
        raise OSError("simulated disk full")
    monkeypatch.setattr(rig.store, "_publish", disk_full)
    response = rig.activate(licence["key"])
    assert response.status_code == 503
    with _db() as db:
        assert localshop.local_client(db) is None
    monkeypatch.setattr(rig.store, "_publish", publish)
    assert rig.activate(licence["key"]).status_code == 200
    rig.login()


def test_first_activation_provisioning_rollback_removes_partial_shop(rig, world, monkeypatch):
    from app.licensing.state_guard import DatabaseStateGuard
    rig.store.guard = DatabaseStateGuard(SessionLocal)
    licence = world.new_licence(device_limit=1)
    def disk_full(*args):
        raise OSError("simulated failure after shop/roles were flushed")
    with monkeypatch.context() as patch:
        patch.setattr(localshop, "hash_password", disk_full)
        assert rig.activate(licence["key"]).status_code == 503
    with _db() as db:
        assert localshop.local_client(db) is None
    assert not rig.store.exists()
    assert rig.activate(licence["key"]).status_code == 200


def test_background_refresh_cancelled_during_network_does_not_write_state(rig, world, monkeypatch):
    import threading
    licence = world.new_licence()
    assert rig.activate(licence["key"]).status_code == 200
    old = rig.store.path.read_bytes()
    real_post = rig.manager._post
    def stop_after_reply(path, body):
        reply = real_post(path, body)
        rig.manager._stop.set()
        return reply
    monkeypatch.setattr(rig.manager, "_post", stop_after_reply)
    rig.manager._thread = threading.current_thread()
    try:
        assert rig.manager.refresh().outcome == "cancelled"
        assert rig.store.path.read_bytes() == old
    finally:
        rig.manager._thread = None
        rig.manager._stop.clear()
