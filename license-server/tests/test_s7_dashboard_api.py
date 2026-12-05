"""S7: fleet views, release register, sync status proxy, admin UI mount. Read-only views change nothing; releases are only REGISTERED after their signature verifies."""
import base64
import json
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from license_server import update_verify as V
from license_server.main import create_app
from license_server.services import sync_status as sync_svc

from .conftest import Admin, activate, code, make_settings, refresh

ROOT = Path(__file__).resolve().parents[1]


# ── a release signed the way the release tool does it (the private key exists only in the test) ──
class ReleaseKey:
    def __init__(self, tmp_path):
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.path = tmp_path / "update_keys.json"
        self.path.write_text(json.dumps({"schema": 1, "purpose": "update", "keys": [{"kid": "upd-t", "alg": "Ed25519", "public_key_b64": base64.b64encode(raw).decode(), "status": "active"}]}))

    def manifest(self, version="1.1", channel="stable", minsup="1.0", fake=False, notes="Faster billing.", kid="upd-t", key=None):
        payload = {"typ": V.TYP_UPDATE, "product": "medverse-desktop", "version": version, "channel": channel, "min_supported_version": minsup, "db_schema_revision": "0027",
                   "notes": notes, "released_at": "2026-12-01T00:00:00Z", "installer": {"file": "Medverse_Setup.exe", "path": f"releases/v{version}/Medverse_Setup.exe", "size": 1234, "sha256": "ab" * 32},
                   "fake": fake, "authenticode": "signed", "updater": {"included": True, "version": version}}
        sig = (key or self.key).sign(V.signing_input(payload))
        return json.dumps({"payload": payload, "signature": {"alg": "Ed25519", "kid": kid, "sig": V.b64u_encode(sig)}})


@pytest.fixture()
def rk(tmp_path):
    return ReleaseKey(tmp_path)


@pytest.fixture()
def app2(tmp_path, signer, clock, engine, rk):
    return create_app(make_settings(tmp_path, signer, LICENSE_UPDATE_PUBLIC_KEYS_FILE=rk.path), signer=signer, clock=clock, engine=engine)


@pytest.fixture()
def c2(app2):
    with TestClient(app2) as c:
        yield c


@pytest.fixture()
def owner(c2, app2):
    return Admin(c2, app2)


# ── fleet ────────────────────────────────────────────────────────────────────
def two_shops(owner, c2):
    a = owner.new_licence(store_id="shop-a")
    b = owner.new_licence(store_id="shop-b")
    act_a = activate(c2, a["key"], "a1", version="1.0.0").json()
    activate(c2, a["key"], "a2", version="1.1.0")
    activate(c2, b["key"], "b1", version="0.9.0")
    return a, b, act_a


def test_fleet_devices_lists_every_computer_with_shop_and_customer(owner, c2):
    two_shops(owner, c2)
    items = owner.get("/admin/v1/fleet/devices").json()["items"]
    assert sorted(i["name"] for i in items) == ["a1", "a2", "b1"]
    one = next(i for i in items if i["name"] == "b1")
    assert one["store_id"] == "shop-b" and one["customer_name"] == "Shree Medical" and one["app_version"] == "0.9.0" and one["licence_state"] == "active"
    assert "device_secret" not in json.dumps(items) and "secret_hash" not in json.dumps(items) and "fingerprint" not in json.dumps(items)


def test_fleet_filters(owner, c2):
    two_shops(owner, c2)
    names = lambda r: sorted(i["name"] for i in r.json()["items"])
    assert names(owner.get("/admin/v1/fleet/devices", params={"store_id": "shop-a"})) == ["a1", "a2"]
    assert names(owner.get("/admin/v1/fleet/devices", params={"version": "0.9.0"})) == ["b1"]
    assert names(owner.get("/admin/v1/fleet/devices", params={"q": "b1"})) == ["b1"]
    assert owner.get("/admin/v1/fleet/devices", params={"status": "bad"}).status_code == 422


def test_stale_devices_use_last_seen_and_ignore_deactivated(owner, c2, app2):
    a, b, act = two_shops(owner, c2)
    ctx = app2.state.ctx
    ctx.clock.advance(days=20)
    owner.relogin()
    refresh(c2, act, "a1")                                                   # a1 is seen again, the others are not
    stale = {i["name"] for i in owner.get("/admin/v1/fleet/devices", params={"stale_days": 14}).json()["items"]}
    assert stale == {"a2", "b1"}
    dev = next(i for i in owner.get("/admin/v1/fleet/devices", params={"store_id": "shop-b"}).json()["items"])
    owner.post(f"/admin/v1/devices/{dev['device_id']}/deactivate")
    assert {i["name"] for i in owner.get("/admin/v1/fleet/devices", params={"stale_days": 14}).json()["items"]} == {"a2"}
    assert owner.get("/admin/v1/fleet/overview").json()["devices_stale"] == 1


def test_versions_without_a_registered_release_are_all_current(owner, c2):
    two_shops(owner, c2)
    v = owner.get("/admin/v1/fleet/versions").json()
    assert v["latest_stable"] is None and {i["version"]: i["devices"] for i in v["items"]} == {"1.1.0": 1, "1.0.0": 1, "0.9.0": 1}
    assert v["by_standing"] == {"current": 3}


def test_version_table_counts_active_computers_only(owner, c2):
    two_shops(owner, c2)
    b1 = next(i for i in owner.get("/admin/v1/fleet/devices", params={"store_id": "shop-b"}).json()["items"])
    assert owner.post(f"/admin/v1/devices/{b1['device_id']}/deactivate").status_code == 200
    v = owner.get("/admin/v1/fleet/versions").json()
    assert {i["version"]: i["devices"] for i in v["items"]} == {"1.1.0": 1, "1.0.0": 1}           # the deactivated 0.9.0 computer is gone
    assert owner.get("/admin/v1/fleet/devices", params={"status": "deactivated"}).json()["items"][0]["name"] == "b1"


def test_versions_after_a_release_show_behind_and_unsupported(owner, c2, rk):
    two_shops(owner, c2)
    assert owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.1.0", minsup="1.0.0")}).status_code == 201
    v = owner.get("/admin/v1/fleet/versions").json()
    assert v["latest_stable"] == "1.1.0" and v["min_supported"] == "1.0.0"
    assert {i["version"]: i["standing"] for i in v["items"]} == {"1.1.0": "current", "1.0.0": "behind", "0.9.0": "unsupported"}
    assert v["by_standing"] == {"current": 1, "behind": 1, "unsupported": 1}
    dev = {i["name"]: i["standing"] for i in owner.get("/admin/v1/fleet/devices").json()["items"]}
    assert dev == {"a1": "behind", "a2": "current", "b1": "unsupported"}


def test_newest_stable_is_chosen_by_version_number_not_by_text(owner, c2, rk):
    two_shops(owner, c2)
    for v in ("1.9", "1.10", "1.2"):
        owner.post("/admin/v1/releases", {"manifest": rk.manifest(v, minsup="1.0")})
    assert owner.get("/admin/v1/fleet/versions").json()["latest_stable"] == "1.10"          # as text "1.9" would win
    assert owner.get("/admin/v1/fleet/devices").json()["latest_stable"] == "1.10"


def test_a_beta_release_does_not_make_stable_devices_behind(owner, c2, rk):
    two_shops(owner, c2)
    owner.post("/admin/v1/releases", {"manifest": rk.manifest("2.0.0", channel="beta", minsup="1.0.0")})
    assert owner.get("/admin/v1/fleet/versions").json()["latest_stable"] is None


def test_unknown_version_text_is_unknown_not_an_error(owner, c2):
    a = owner.new_licence()
    activate(c2, a["key"], "x", version="0.0.0-dev")
    activate(c2, a["key"], "y", version=None)
    v = owner.get("/admin/v1/fleet/versions").json()
    assert v["by_standing"] == {"unknown": 2}


def test_denied_requests_and_overview(owner, c2):
    a = owner.new_licence()
    owner.post(f"/admin/v1/licences/{a['id']}/revoke", {"reason": "unpaid"})
    assert activate(c2, a["key"], "late").status_code == 403
    d = owner.get("/admin/v1/fleet/denied").json()["items"]
    assert d and d[0]["error_code"] == "licence_revoked" and d[0]["store_id"] == a["store_id"]
    assert owner.get("/admin/v1/fleet/overview").json()["denied_24h"] >= 1


def test_overview_counts_waiting_and_failing_sync_pushes(owner, c2, app2):
    a = owner.new_licence()
    activate(c2, a["key"], "p1")
    owner.post(f"/admin/v1/licences/{a['id']}/revoke", {"reason": "x"})              # queues a push to the sync server
    o = owner.get("/admin/v1/fleet/overview").json()
    assert o["sync_pushes_pending"] == 1 and o["sync_pushes_failing"] == 0
    from license_server.db import unit_of_work
    from license_server.models import SyncNotification
    with unit_of_work(app2.state.ctx.sessionmaker) as db:
        for n in db.query(SyncNotification).all():
            n.attempts = 3
    assert owner.get("/admin/v1/fleet/overview").json()["sync_pushes_failing"] == 1


def test_summary_is_unchanged(owner, c2):
    assert set(owner.get("/admin/v1/summary").json()) == {"customers", "tenants", "licences_active", "licences_expired", "licences_revoked", "devices_active"}


def test_roles_on_the_new_endpoints(c2, app2, owner, rk):
    v, s = Admin(c2, app2, role="viewer", username="vi"), Admin(c2, app2, role="support", username="su")
    for who in (v, s):
        assert who.get("/admin/v1/fleet/devices").status_code == 200 and who.get("/admin/v1/fleet/versions").status_code == 200
        assert who.get("/admin/v1/releases").status_code == 200 and who.get("/admin/v1/fleet/overview").status_code == 200
        assert who.post("/admin/v1/releases", {"manifest": rk.manifest()}).status_code == 403
        assert who.get("/admin/v1/fleet/sync/shop-a").status_code == 403
    assert v.get("/admin/v1/fleet/denied").status_code == 403 and s.get("/admin/v1/fleet/denied").status_code == 200
    for path in ("/admin/v1/fleet/devices", "/admin/v1/fleet/versions", "/admin/v1/releases", "/admin/v1/fleet/overview", "/admin/v1/fleet/denied", "/admin/v1/fleet/sync/shop-a"):
        assert c2.get(path).status_code == 401


# ── releases ─────────────────────────────────────────────────────────────────
def test_register_a_signed_release_and_list_newest_first(owner, rk):
    r = owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.1")})
    assert r.status_code == 201 and r.json()["version"] == "1.1" and r.json()["signed_by_kid"] == "upd-t" and r.json()["registered_by"] == "boss"
    owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.10")})
    owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.9")})
    assert [i["version"] for i in owner.get("/admin/v1/releases").json()["items"]] == ["1.10", "1.9", "1.1"]
    detail = owner.get(f"/admin/v1/releases/{r.json()['id']}").json()
    assert detail["manifest"]["payload"]["version"] == "1.1" and detail["manifest"]["signature"]["alg"] == "Ed25519"


@pytest.mark.parametrize("why", ["bad_signature", "unknown_kid", "fake", "not_json", "licence_style", "other_key", "tampered_notes", "wrong_typ"])
def test_refused_manifests_are_not_stored(owner, rk, why):
    other = Ed25519PrivateKey.generate()
    text = {"bad_signature": lambda: rk.manifest().replace('"sig": "', '"sig": "AAAA'),
            "unknown_kid": lambda: rk.manifest(kid="upd-nope"),
            "fake": lambda: rk.manifest(fake=True),
            "not_json": lambda: "{not json",
            "licence_style": lambda: json.dumps({"payload": {"typ": "medverse-licence/1"}, "signature": {"alg": "Ed25519", "kid": "upd-t", "sig": "AAAA"}}),
            "other_key": lambda: rk.manifest(key=other),
            "tampered_notes": lambda: rk.manifest().replace("Faster billing.", "Free for ever."),
            "wrong_typ": lambda: rk.manifest().replace("medverse-update/1", "medverse-update/2")}[why]()
    r = owner.post("/admin/v1/releases", {"manifest": text})
    assert r.status_code == 422 and code(r) == "invalid_request"
    assert owner.get("/admin/v1/releases").json()["items"] == []
    assert "Traceback" not in r.text


def test_the_same_version_and_channel_twice_is_a_conflict_and_other_channel_is_fine(owner, rk):
    assert owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.1")}).status_code == 201
    r = owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.1", notes="other text")})
    assert r.status_code == 409 and code(r) == "conflict"
    assert owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.1", channel="beta")}).status_code == 201


def test_registering_is_audited_without_notes_or_manifest(owner, rk):
    owner.post("/admin/v1/releases", {"manifest": rk.manifest("1.1")})
    a = owner.get("/admin/v1/audit-log", params={"action": "release.register"}).json()["items"]
    assert len(a) == 1 and a[0]["detail"]["version"] == "1.1" and "notes" not in json.dumps(a[0]["detail"]) and a[0]["actor_type"] == "admin"


def test_the_server_never_signs_and_has_no_promote_route(app2):
    paths = {getattr(r, "path", "") for r in app2.routes}
    assert not any("promote" in p or "channel" in p for p in paths)
    src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "license_server" / "services" / "releases.py", ROOT / "license_server" / "routers" / "admin.py"))
    assert "sign_payload" not in src and "boto3" not in src and "Ed25519PrivateKey" not in src      # verify only: no private key, no AWS


def test_missing_update_key_file_stops_registering_with_a_clear_error(tmp_path, signer, clock, engine):
    app = create_app(make_settings(tmp_path, signer, LICENSE_UPDATE_PUBLIC_KEYS_FILE=tmp_path / "nope.json"), signer=signer, clock=clock, engine=engine)
    with TestClient(app) as c:
        o = Admin(c, app)
        r = o.post("/admin/v1/releases", {"manifest": "{}"})
        assert r.status_code == 400 and "update public key" in r.json()["error"]["message"]


def test_update_verify_is_the_same_file_as_the_release_tool_and_the_updater():
    mine = (ROOT / "license_server" / "update_verify.py").read_bytes()
    for other in (ROOT.parent / "release" / "medverse_release" / "update_verify.py", ROOT.parent / "updater" / "medverse_updater" / "verify.py"):
        if other.is_file():
            assert mine == other.read_bytes(), f"{other} drifted from the licence server's copy"


def test_shipped_update_key_file_is_public_only_and_matches_the_release_tool():
    doc = json.loads((ROOT / "keys" / "update_public_keys.json").read_text())
    assert doc["purpose"] == "update" and "private" not in json.dumps(doc).lower().replace("the private half", "")
    other = ROOT.parent / "release" / "keys" / "update_public_keys.json"
    if other.is_file():
        assert doc == json.loads(other.read_text())


# ── sync status proxy ────────────────────────────────────────────────────────
class FakeReader:
    def __init__(self, code=200, body=None, boom=False):
        self.calls, self.code, self.body, self.boom = [], code, body if body is not None else {"devices": [{"device_id": "d1", "health": "ok", "lag_events": 0}]}, boom

    def get(self, path, bearer):
        self.calls.append((path, bearer))
        if self.boom:
            raise OSError("URLError")
        return self.code, self.body


def test_sync_status_is_fetched_with_a_short_owner_ops_token(owner, app2, c2, accepted):
    fake = FakeReader()
    app2.state.sync_transport = fake
    r = owner.get("/admin/v1/fleet/sync/shop-a")
    assert r.status_code == 200 and r.json()["devices"][0]["health"] == "ok"
    path, bearer = fake.calls[0]
    assert path == "/v1/ops/tenants/shop-a/devices/status"
    from license_server.verify import b64u_decode
    claims = json.loads(b64u_decode(bearer.split(".")[1]))
    assert claims["role"] == "owner" and claims["scope"] == "ops" and claims["sub"] == "admin:boss"
    from datetime import datetime
    ttl = datetime.fromisoformat(claims["expires_at"].replace("Z", "+00:00")) - datetime.fromisoformat(claims["issued_at"].replace("Z", "+00:00"))
    assert ttl == timedelta(seconds=60)


@pytest.mark.parametrize("fake,status,errcode", [(FakeReader(boom=True), 502, "sync_unreachable"), (FakeReader(code=500), 502, "sync_unreachable"),
                                                 (FakeReader(code=404), 404, "not_found"), (FakeReader(code=403), 502, "sync_unreachable")])
def test_sync_problems_are_clear_errors_not_crashes(owner, app2, fake, status, errcode):
    app2.state.sync_transport = fake
    r = owner.get("/admin/v1/fleet/sync/shop-a")
    assert r.status_code == status and code(r) == errcode and "Traceback" not in r.text


def test_sync_not_configured_and_bad_store_id(owner):
    assert owner.get("/admin/v1/fleet/sync/shop-a").status_code == 503
    assert code(owner.get("/admin/v1/fleet/sync/shop-a")) == "sync_not_configured"
    assert owner.get("/admin/v1/fleet/sync/..%2Fx").status_code in (404, 422)
    assert owner.get("/admin/v1/fleet/sync/a").status_code == 422


def test_sync_reader_only_reads(monkeypatch):
    import inspect
    src = inspect.getsource(sync_svc)
    assert 'method="GET"' in src and 'method="POST"' not in src


# ── the dashboard files ──────────────────────────────────────────────────────
def test_admin_ui_is_served_from_its_folder_only(tmp_path, signer, clock, engine):
    ui = tmp_path / "ui"; (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<html>dash</html>"); (ui / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("outside")
    app = create_app(make_settings(tmp_path, signer, LICENSE_ADMIN_UI_DIR=ui), signer=signer, clock=clock, engine=engine)
    with TestClient(app) as c:
        assert c.get("/admin-ui/").text == "<html>dash</html>" and c.get("/admin-ui").text == "<html>dash</html>"
        assert c.get("/admin-ui/assets/app.js").text == "console.log(1)"
        assert c.get("/admin-ui/some/page").text == "<html>dash</html>"
        assert c.get("/admin-ui/assets/missing.js").status_code == 404
        for evil in ("../secret.txt", "..%2Fsecret.txt", "%2e%2e/secret.txt", "assets/../../secret.txt"):
            r = c.get("/admin-ui/" + evil)
            assert "outside" not in r.text, evil
        assert c.get("/admin-ui/").headers["cache-control"] == "no-store"
        for path in ("/admin-ui/", "/admin-ui/assets/app.js", "/admin-ui/x/y"):
            h = c.get(path).headers
            assert "script-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
            assert "unsafe-inline'" not in h["content-security-policy"].split("script-src")[1].split(";")[0]
            assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and h["referrer-policy"] == "no-referrer"
        assert c.get("/healthz").status_code == 200 and c.get("/admin/v1/summary").status_code == 401        # the API is untouched


def test_admin_ui_folder_without_index_stops_the_start(tmp_path, signer, clock, engine):
    with pytest.raises(RuntimeError, match="index.html"):
        create_app(make_settings(tmp_path, signer, LICENSE_ADMIN_UI_DIR=tmp_path), signer=signer, clock=clock, engine=engine)


def test_no_ui_when_not_configured(client):
    assert client.get("/admin-ui/").status_code == 404
