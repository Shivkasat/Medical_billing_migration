"""
Step 4b — settings router (app/routers/settings.py), core/shop.py, core/body.py.

Flask had no settings tests, so these are new parity tests written from the Flask code
(app/client/routes.py api_get_settings 363 / api_save_settings 372) plus the permission / tenant /
read-only guarantees every client endpoint must keep. Tests marked [D20] cover the one decided difference.

Uses the real app (`client` fixture), not the probe: /api/settings is a real route now.
"""
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.core import shop
from app.core.auth import hash_password
from app.core.tenancy import TenantScope
from app.main import app
from app.models.business import ShopSetting
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"

DEFAULTS = {"name": "Mobile Shop Manager", "address": "Your Shop Address, City", "phone": "+91-XXXXXXXXXX"}


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return r


def _employee(db, client, perm_codes, username="emp"):
    role = Role(client_id=client.id, name=f"Role-{username}")
    db.add(role)
    db.flush()
    for code in perm_codes:
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    emp = TenantUser(client_id=client.id, name="Emp", username=username,
                     password_hash=hash_password("pw-12345678"), role_id=role.id)
    db.add(emp)
    db.commit()
    return emp


def _rows(db, client_id):
    return {r.key: r.value for r in db.query(ShopSetting).filter_by(client_id=client_id).all()}


# ── GET ──────────────────────────────────────────────────────────────────────

def test_get_requires_login(client):
    r = client.get("/api/settings")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Access Denied"}


def test_get_returns_defaults_for_a_new_shop(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/settings")
    assert r.status_code == 200
    assert r.json() == {"success": True, "settings": DEFAULTS}


def test_get_needs_no_permission_even_for_an_employee_with_none(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, [])
    _login(client, "emp", "pw-12345678")
    assert client.get("/api/settings").status_code == 200   # Flask GET has no @permission_required


# ── POST: saving ─────────────────────────────────────────────────────────────

def test_post_saves_and_get_returns_it(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    body = {"shopName": "Sharma Medical", "shopAddress": "12 MG Road, Pune", "shopPhone": "+91-9876543210"}
    r = client.post("/api/settings", json=body)
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Settings saved."}
    assert client.get("/api/settings").json()["settings"] == {
        "name": "Sharma Medical", "address": "12 MG Road, Pune", "phone": "+91-9876543210"}
    assert _rows(db, c.id) == body


def test_partial_save_only_touches_the_keys_sent(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    client.post("/api/settings", json={"shopName": "A", "shopPhone": "1"})
    client.post("/api/settings", json={"shopName": "B"})
    assert client.get("/api/settings").json()["settings"] == {"name": "B", "address": DEFAULTS["address"], "phone": "1"}
    assert set(_rows(db, c.id)) == {"shopName", "shopPhone"}   # shopAddress never written


def test_saving_twice_updates_in_place_no_duplicate_rows(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    client.post("/api/settings", json={"shopName": "One"})
    client.post("/api/settings", json={"shopName": "Two"})
    rows = db.query(ShopSetting).filter_by(client_id=c.id, key="shopName").all()
    assert len(rows) == 1 and rows[0].value == "Two"


def test_unknown_keys_are_ignored(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/settings", json={"shopName": "X", "theme": "dark", "client_id": 999})
    assert r.status_code == 200
    assert _rows(db, c.id) == {"shopName": "X"}


def test_values_are_stored_as_str_like_flask(client, db, make_tenant):
    """Flask set_setting() did `str(value)`: numbers become text, JSON null becomes the text 'None'."""
    c, _ = make_tenant()
    _login(client)
    client.post("/api/settings", json={"shopName": 123, "shopPhone": None})
    assert _rows(db, c.id) == {"shopName": "123", "shopPhone": "None"}
    assert client.get("/api/settings").json()["settings"]["phone"] == "None"


def test_empty_string_is_saved_not_replaced_by_default(client, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/settings", json={"shopAddress": ""})
    assert client.get("/api/settings").json()["settings"]["address"] == ""   # row exists -> its value wins


def test_malformed_or_empty_body_is_a_silent_noop_success(client, db, make_tenant):
    """Flask: get_json(force=True, silent=True) or {} — bad JSON never errors."""
    c, _ = make_tenant()
    _login(client)
    for kwargs in (
        {"content": b""},
        {"content": b"{not json", "headers": {"Content-Type": "application/json"}},
        {"content": b"null"}, {"content": b"[]"}, {"content": b'"shopName"'}, {"content": b"7"},
    ):
        r = client.post("/api/settings", **kwargs)
        assert r.status_code == 200 and r.json() == {"success": True, "message": "Settings saved."}, kwargs
    assert _rows(db, c.id) == {}


def test_json_is_read_even_without_json_content_type(client, db, make_tenant):
    """Flask: force=True ignores Content-Type."""
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/settings", content=b'{"shopName": "Plain"}', headers={"Content-Type": "text/plain"})
    assert r.status_code == 200
    assert _rows(db, c.id) == {"shopName": "Plain"}


# ── POST: who may save ───────────────────────────────────────────────────────

def test_post_requires_login(client, make_tenant):
    make_tenant()
    assert client.post("/api/settings", json={"shopName": "X"}).status_code == 403


def test_employee_without_settings_edit_cannot_save(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["settings.view", "billing.view"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/settings", json={"shopName": "Hack"})
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: settings.edit"}
    assert _rows(db, c.id) == {}
    assert db.query(AuditLog).filter_by(action="settings.edit").count() == 0


def test_employee_with_settings_edit_can_save(client, db, make_tenant):
    c, _ = make_tenant()
    emp = _employee(db, c, ["settings.edit"])
    _login(client, "emp", "pw-12345678")
    assert client.post("/api/settings", json={"shopName": "Emp Shop"}).status_code == 200
    row = db.query(AuditLog).filter_by(action="settings.edit").one()
    assert row.user_id == emp.id


def test_expired_tenant_can_read_but_not_save(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/settings").status_code == 200
    r = client.post("/api/settings", json={"shopName": "Late"})
    assert r.status_code == 403
    assert r.json()["error"] == "Subscription expired or account suspended. Read-only mode."
    assert _rows(db, c.id) == {}


def test_suspended_tenant_cannot_save(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    c.status = "suspended"
    db.commit()
    assert client.post("/api/settings", json={"shopName": "X"}).status_code == 403


# ── tenant isolation ─────────────────────────────────────────────────────────

def test_one_shop_never_sees_or_changes_another_shops_settings(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        ca.post("/api/settings", json={"shopName": "Only A", "shopPhone": "111"})
        assert cb.get("/api/settings").json()["settings"] == DEFAULTS            # B still on defaults
        cb.post("/api/settings", json={"shopName": "Only B"})
        assert ca.get("/api/settings").json()["settings"]["name"] == "Only A"    # A untouched
    assert _rows(db, a.id) == {"shopName": "Only A", "shopPhone": "111"}
    assert _rows(db, b.id) == {"shopName": "Only B"}


def test_client_id_in_the_body_cannot_redirect_the_write_to_another_shop(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _login(client, "ownerA")
    client.post("/api/settings", json={"shopName": "Mine", "client_id": b.id})
    assert _rows(db, b.id) == {}
    assert _rows(db, a.id) == {"shopName": "Mine"}


# ── audit log [D20] ──────────────────────────────────────────────────────────

def test_save_writes_an_audit_row_that_is_really_committed_D20(client, db, make_tenant):
    """Flask lost this row (logged after commit, never committed). Here it must persist with the settings."""
    c, owner = make_tenant()
    _login(client)
    client.post("/api/settings", json={"shopName": "X", "shopPhone": "1"})
    row = db.query(AuditLog).filter_by(action="settings.edit").one()
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert row.details == "Updated shop settings: shopName, shopPhone"


def test_audit_details_list_known_keys_in_the_order_the_client_sent_them(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/settings", json={"shopPhone": "1", "bogus": 1, "shopName": "N"})
    assert db.query(AuditLog).filter_by(action="settings.edit").one().details == \
        "Updated shop settings: shopPhone, shopName"


def test_empty_save_still_logs_an_audit_row_like_flask(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/settings", json={})
    assert db.query(AuditLog).filter_by(action="settings.edit").one().details == "Updated shop settings: "


def test_audit_row_in_support_mode_names_the_real_actor(client, db, make_tenant):
    c, owner = make_tenant()
    db.add(SupportHandoff(token="tok-s", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-s", follow_redirects=False).status_code == 302
    assert client.post("/api/settings", json={"shopName": "By support"}).status_code == 200
    row = db.query(AuditLog).filter_by(action="settings.edit").one()
    assert row.user_label == f"{owner.name} (via Support Mode — Super Admin 'root')"


# ── core/shop.py helpers ─────────────────────────────────────────────────────

def test_shop_helpers_defaults_set_and_get(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    ta, tb = TenantScope(db, a.id), TenantScope(db, b.id)
    assert shop.get_setting(ta, "nope") is None
    assert shop.get_setting(ta, "nope", "dflt") == "dflt"
    assert shop.get_shop_info(ta) == DEFAULTS
    shop.set_setting(ta, "shopName", "A Pharmacy")
    shop.set_setting(ta, "shopName", "A Pharmacy 2")
    db.commit()
    assert shop.get_shop_info(ta)["name"] == "A Pharmacy 2"
    assert shop.get_shop_info(tb) == DEFAULTS
