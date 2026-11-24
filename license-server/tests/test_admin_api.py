"""Admin API: auth, roles, CRUD, renew arithmetic, revoke, audit log."""
import pytest

from .conftest import ADMIN_PASSWORD, Admin, activate, code


def test_requires_login(client):
    for method, path in [("get", "/admin/v1/licences"), ("get", "/admin/v1/summary"), ("post", "/admin/v1/customers"), ("get", "/admin/v1/audit-log")]:
        r = getattr(client, method)(path)
        assert r.status_code == 401 and code(r) == "auth_required"
    r = client.get("/admin/v1/summary", headers={"Authorization": "Bearer mvadm_not-a-session"})
    assert r.status_code == 401


def test_login_logout_me_and_session_expiry(client, app, clock):
    a = Admin(client, app)
    assert a.get("/admin/v1/auth/me").json()["role"] == "owner"
    assert a.post("/admin/v1/auth/logout").status_code == 200
    assert a.get("/admin/v1/auth/me").status_code == 401                     # token revoked
    b = Admin(client, app, username="second")
    clock.advance(hours=8, seconds=1)
    assert b.get("/admin/v1/auth/me").status_code == 401                     # 8 h session


def test_wrong_password_and_unknown_user_look_the_same(client, admin):
    r1 = client.post("/admin/v1/auth/login", json={"username": "boss", "password": "wrong-password-1"})
    r2 = client.post("/admin/v1/auth/login", json={"username": "nobody", "password": "wrong-password-1"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json() and code(r1) == "login_failed"


def test_lockout_after_five_failures_then_unlocks(client, app, clock):
    Admin(client, app)
    for _ in range(5):
        assert client.post("/admin/v1/auth/login", json={"username": "boss", "password": "nope-nope-nope"}).status_code == 401
    r = client.post("/admin/v1/auth/login", json={"username": "boss", "password": ADMIN_PASSWORD})   # even the right password
    assert r.status_code == 423 and code(r) == "account_locked"
    clock.advance(minutes=16)
    assert client.post("/admin/v1/auth/login", json={"username": "boss", "password": ADMIN_PASSWORD}).status_code == 200


def test_roles(client, app, admin):
    owner = admin
    lic = owner.new_licence()
    support = Admin(client, app, "support", "sup")
    viewer = Admin(client, app, "viewer", "view")
    # viewer: read only
    assert viewer.get("/admin/v1/licences").status_code == 200 and viewer.get("/admin/v1/summary").status_code == 200
    assert viewer.post("/admin/v1/customers", {"name": "x"}).status_code == 403
    assert viewer.get("/admin/v1/audit-log").status_code == 403
    # support: customers, tenants, device deactivation, audit; NOT licence changes
    assert support.post("/admin/v1/customers", {"name": "x"}).status_code == 201
    assert support.get("/admin/v1/audit-log").status_code == 200
    a = activate(client, lic["key"]).json()
    assert support.post(f"/admin/v1/devices/{a['device_id']}/deactivate").status_code == 200
    for path, body in [(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "x"}), (f"/admin/v1/licences/{lic['id']}/renew", {}), ("/admin/v1/licences", {})]:
        assert support.post(path, body).status_code == 403
    assert support.patch(f"/admin/v1/licences/{lic['id']}", {"plan": "pro"}).status_code == 403
    assert support.get("/admin/v1/admin-users").status_code == 403


def test_admin_user_management_rules(client, app, admin):
    r = admin.post("/admin/v1/admin-users", {"username": "weak", "password": "short", "role": "viewer"})
    assert r.status_code == 422 and code(r) == "invalid_request"
    r = admin.post("/admin/v1/admin-users", {"username": "boss", "password": ADMIN_PASSWORD, "role": "viewer"})
    assert r.status_code == 409
    me = admin.get("/admin/v1/auth/me").json()["id"]
    r = admin.patch(f"/admin/v1/admin-users/{me}", {"is_active": False})
    assert r.status_code == 409                                              # last owner stays
    r = admin.patch(f"/admin/v1/admin-users/{me}", {"role": "viewer"})
    assert r.status_code == 409
    ok = admin.post("/admin/v1/admin-users", {"username": "helper", "password": "another-long-password", "role": "support"}).json()
    helper_client = Admin(client, app, "viewer", "temp")
    assert admin.patch(f"/admin/v1/admin-users/{ok['id']}", {"is_active": False}).json()["is_active"] is False
    assert client.post("/admin/v1/auth/login", json={"username": "helper", "password": "another-long-password"}).status_code == 401


def test_change_password_revokes_other_sessions(client, app, admin):
    other = Admin(client, app, "owner", "boss2")
    other.relogin()
    r = other.post("/admin/v1/auth/change-password", {"current_password": ADMIN_PASSWORD, "new_password": "a-brand-new-password"})
    assert r.status_code == 200
    assert client.post("/admin/v1/auth/login", json={"username": "boss2", "password": ADMIN_PASSWORD}).status_code == 401
    assert client.post("/admin/v1/auth/login", json={"username": "boss2", "password": "a-brand-new-password"}).status_code == 200
    assert other.post("/admin/v1/auth/change-password", {"current_password": "wrong-wrong-wrong", "new_password": "yet-another-password"}).status_code == 401


def test_create_customer_tenant_licence_flow(admin):
    c = admin.post("/admin/v1/customers", {"name": "Om Medicos", "email": "om@example.com"}).json()
    t = admin.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "Om Medicos Nanded"}).json()
    assert t["store_id"].startswith("CL-") and len(t["store_id"]) == 11            # same shape as the SaaS client_code
    assert admin.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "dup", "store_id": t["store_id"]}).status_code == 409
    assert admin.post("/admin/v1/tenants", {"customer_id": "00000000-0000-0000-0000-000000000000", "name": "x"}).status_code == 404
    r = admin.post("/admin/v1/licences", {"tenant_id": t["id"], "plan": "pro", "term": "monthly"}).json()
    assert r["license_key"].startswith("MVLK-") and "only time" in r["notice"]
    assert r["licence"]["device_limit"] == 5 and r["licence"]["limits"] == {"max_users": 50, "max_branches": 5} and r["licence"]["store_id"] == t["store_id"]
    assert admin.get(f"/admin/v1/customers/{c['id']}").json()["tenants"][0]["store_id"] == t["store_id"]
    assert admin.patch(f"/admin/v1/customers/{c['id']}", {"phone": "9999999999"}).json()["phone"] == "9999999999"


def test_custom_plan_needs_explicit_limits(admin):
    c = admin.post("/admin/v1/customers", {"name": "c"}).json()
    t = admin.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "t"}).json()
    assert admin.post("/admin/v1/licences", {"tenant_id": t["id"], "plan": "special", "term": "annual"}).status_code == 422
    ok = admin.post("/admin/v1/licences", {"tenant_id": t["id"], "plan": "special", "term": "annual", "device_limit": 7, "max_users": 99})
    assert ok.status_code == 201 and ok.json()["licence"]["device_limit"] == 7


def test_expiry_before_start_refused(admin):
    c = admin.post("/admin/v1/customers", {"name": "c"}).json()
    t = admin.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "t"}).json()
    r = admin.post("/admin/v1/licences", {"tenant_id": t["id"], "plan": "starter", "term": "annual", "starts_at": "2027-01-01T00:00:00Z", "expires_at": "2026-12-01T00:00:00Z"})
    assert r.status_code == 422


@pytest.mark.parametrize("start,term,expected", [
    ("2026-01-31T00:00:00Z", "monthly", "2026-02-28T00:00:00Z"),      # month-end clamp
    ("2028-01-31T00:00:00Z", "monthly", "2028-02-29T00:00:00Z"),      # leap year
    ("2028-02-29T00:00:00Z", "annual", "2029-02-28T00:00:00Z"),
    ("2026-12-15T00:00:00Z", "monthly", "2027-01-15T00:00:00Z"),      # year rollover
])
def test_default_expiry_by_term(admin, start, term, expected):
    lic = admin.new_licence(term=term, starts_at=start)
    assert lic["licence"]["expires_at"] == expected


def test_renew_arithmetic(admin, clock):
    lic = admin.new_licence(term="monthly")                           # now 2026-11-13, expires 2026-12-13
    r = admin.post(f"/admin/v1/licences/{lic['id']}/renew", {}).json()
    assert r["expires_at"] == "2027-01-13T09:00:00Z"                  # early renewal: counted from the old expiry
    r = admin.post(f"/admin/v1/licences/{lic['id']}/renew", {"term": "annual"}).json()
    assert r["expires_at"] == "2028-01-13T09:00:00Z" and r["term"] == "annual"
    clock.advance(days=900); admin.relogin()                          # long after expiry: counted from today
    r = admin.post(f"/admin/v1/licences/{lic['id']}/renew", {}).json()
    assert r["expires_at"] == "2030-05-01T09:00:00Z"                  # 2026-11-13 + 900 days = 2029-05-01, plus the annual term
    explicit = admin.post(f"/admin/v1/licences/{lic['id']}/renew", {"expires_at": "2031-06-30T00:00:00Z"}).json()
    assert explicit["expires_at"] == "2031-06-30T00:00:00Z"
    assert admin.post(f"/admin/v1/licences/{lic['id']}/renew", {"expires_at": "2020-01-01T00:00:00Z"}).status_code == 422


def test_revoke_rules(admin):
    lic = admin.new_licence()
    assert admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": ""}).status_code == 422
    assert admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "refund"}).json()["state"] == "revoked"
    assert admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "again"}).status_code == 409
    assert admin.post(f"/admin/v1/licences/{lic['id']}/renew", {}).status_code == 409
    assert admin.post(f"/admin/v1/licences/{lic['id']}/reinstate").json()["state"] == "active"
    assert admin.post(f"/admin/v1/licences/{lic['id']}/reinstate").status_code == 409


def test_patch_licence_and_device_limit_guard(client, admin):
    lic = admin.new_licence(plan="standard")
    for d in ("pc-1", "pc-2"):
        activate(client, lic["key"], d)
    r = admin.patch(f"/admin/v1/licences/{lic['id']}", {"device_limit": 1})
    assert r.status_code == 409 and "deactivate" in r.json()["error"]["message"]
    assert admin.patch(f"/admin/v1/licences/{lic['id']}", {"device_limit": 4, "max_users": 20, "plan": "pro"}).json()["limits"]["max_users"] == 20
    assert activate(client, lic["key"], "pc-3").status_code == 200


def test_list_filters_and_summary(client, admin, clock):
    a = admin.new_licence(term="monthly")
    b = admin.new_licence()
    c = admin.new_licence()
    activate(client, b["key"])
    admin.post(f"/admin/v1/licences/{c['id']}/revoke", {"reason": "x"})
    future = admin.new_licence(starts_at="2027-01-01T00:00:00Z", expires_at="2028-01-01T00:00:00Z")
    ids = lambda s: {i["id"] for i in admin.get(f"/admin/v1/licences?state={s}").json()["items"]}
    assert ids("active") == {a["id"], b["id"]} and ids("revoked") == {c["id"]} and ids("not_started") == {future["id"]} and ids("expired") == set()
    clock.advance(days=40); admin.relogin()
    assert ids("expired") == {a["id"]}
    assert admin.get(f"/admin/v1/licences?store_id={b['store_id']}").json()["items"][0]["active_devices"] == 1
    s = admin.get("/admin/v1/summary").json()
    assert s == {"customers": 4, "tenants": 4, "licences_active": 1, "licences_expired": 1, "licences_revoked": 1, "devices_active": 1}
    assert admin.get("/admin/v1/licences?state=bogus").status_code == 422


def test_audit_log_records_changes_and_is_secret_free(client, admin):
    lic = admin.new_licence()
    a = activate(client, lic["key"]).json()
    admin.post(f"/admin/v1/licences/{lic['id']}/renew", {})
    admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "test"})
    items = admin.get("/admin/v1/audit-log").json()["items"]
    actions = [i["action"] for i in items]
    for expected in ("admin.login", "customer.create", "tenant.create", "licence.create", "device.activate", "licence.renew", "licence.revoke"):
        assert expected in actions
    assert items[0]["id"] > items[-1]["id"]                                         # newest first
    only = admin.get(f"/admin/v1/audit-log?entity_type=licence&entity_id={lic['id']}&action=licence.revoke").json()["items"]
    assert len(only) == 1 and only[0]["detail"] == {"reason": "test"} and only[0]["actor_type"] == "admin"
    blob = str(items)
    assert lic["key"] not in blob and a["device_secret"] not in blob and ADMIN_PASSWORD not in blob


def test_audit_helper_refuses_secret_looking_fields(app):
    from license_server.services import audit
    from license_server.db import unit_of_work
    with unit_of_work(app.state.ctx.sessionmaker) as db:
        with pytest.raises(ValueError):
            audit.write(db, app.state.ctx.clock.now(), actor_type="system", actor_id=None, action="x", detail={"license_key": "abc"})


def test_not_found_and_bad_ids(admin):
    assert admin.get("/admin/v1/licences/00000000-0000-0000-0000-000000000000").status_code == 404
    assert admin.get("/admin/v1/licences/not-a-uuid").status_code == 422
    assert admin.get("/admin/v1/customers/00000000-0000-0000-0000-000000000000").status_code == 404
    assert admin.post("/admin/v1/devices/00000000-0000-0000-0000-000000000000/deactivate").status_code == 404
