"""
Step 4r — audit logs JSON (app/routers/audit_logs.py; Flask `audit_logs`, app/client/routes.py L332).

Flask had an HTML page for the owner only; the JSON contract is new (D26). Rules kept: owner only (a flag, not a permission
code), newest id first, last 200 rows, tenant scoped.
"""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
SHAPE = {"id", "created_at", "user_label", "action", "details", "ip_address"}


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


def _log(db, client_id, action="x.y", **kw):
    row = AuditLog(client_id=client_id, action=action, **kw)
    db.add(row)
    db.commit()
    return row.id


def test_requires_login(client, make_tenant):
    make_tenant()
    r = client.get("/api/audit-logs")
    assert r.status_code == 403 and r.json() == {"success": False, "error": "Access Denied"}


def test_a_fresh_shop_shows_only_the_login_that_just_happened(client, make_tenant):
    make_tenant()
    _login(client)   # login writes a `user.login` row (routers/auth.py)
    r = client.get("/api/audit-logs")
    assert r.status_code == 200 and r.json()["success"] is True
    assert [(x["action"], x["user_label"]) for x in r.json()["logs"]] == [("user.login", "Shop A Owner")]


def test_the_list_is_empty_when_the_shop_has_no_rows(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    db.query(AuditLog).delete()
    db.commit()
    assert client.get("/api/audit-logs").json() == {"success": True, "logs": []}


def test_owner_gets_the_row_shape_with_nulls(client, db, make_tenant):
    c, _ = make_tenant()
    _log(db, c.id, "supplier.edit", user_label="Shop A Owner", details="Updated supplier 'X'", ip_address="10.0.0.1")
    _log(db, c.id, "bare.action")
    _login(client)
    logs = [r for r in client.get("/api/audit-logs").json()["logs"] if r["action"] != "user.login"]
    assert [set(r) for r in logs] == [SHAPE, SHAPE]
    bare, full = logs   # newest first
    assert bare["action"] == "bare.action" and bare["user_label"] is None and bare["details"] is None and bare["ip_address"] is None
    assert full["user_label"] == "Shop A Owner" and full["details"] == "Updated supplier 'X'" and full["ip_address"] == "10.0.0.1"
    assert full["created_at"] is not None   # default=_now


def test_newest_first_and_capped_at_200(client, db, make_tenant):
    c, _ = make_tenant()
    db.add_all([AuditLog(client_id=c.id, action=f"a.{i}") for i in range(205)])
    db.commit()
    _login(client)   # +1 row (`user.login`), the newest
    logs = client.get("/api/audit-logs").json()["logs"]
    assert len(logs) == 200
    ids = [r["id"] for r in logs]
    assert ids == sorted(ids, reverse=True)
    assert logs[0]["action"] == "user.login" and logs[1]["action"] == "a.204" and logs[-1]["action"] == "a.6"   # 206 rows -> oldest 6 cut


def test_only_this_shops_rows(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _log(db, a.id, "only.a")
    _log(db, b.id, "only.b")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        assert [r["action"] for r in ca.get("/api/audit-logs").json()["logs"]] == ["user.login", "only.a"]
        assert [r["action"] for r in cb.get("/api/audit-logs").json()["logs"]] == ["user.login", "only.b"]


def test_owner_only_even_with_every_permission(client, db, make_tenant):
    c, _ = make_tenant()
    _log(db, c.id, "secret.thing")
    all_codes = [p.code for p in db.query(Permission).all()]
    _employee(db, c, all_codes)
    _login(client, "emp", "pw-12345678")
    r = client.get("/api/audit-logs")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Only the shop owner can view audit logs."}


def test_readable_for_an_expired_shop(client, db, make_tenant):
    c, _ = make_tenant()
    _log(db, c.id, "old.entry")
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    r = client.get("/api/audit-logs")
    assert r.status_code == 200 and [x["action"] for x in r.json()["logs"]] == ["user.login", "old.entry"]


def test_a_deactivated_owner_session_is_refused(client, db, make_tenant):
    c, owner = make_tenant()
    _login(client)
    owner.status = "inactive"
    db.commit()
    assert client.get("/api/audit-logs").status_code == 403
