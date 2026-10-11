"""
Step 7b — GET /api/auth/me (D24, app/routers/auth.py:me).

Flask had no such endpoint: index() (routes.py L351) rendered permission_codes / is_owner / current_user_name /
current_role_name into the HTML. The SPA needs the same four values as JSON.
"""
from datetime import date, timedelta

from app.core.auth import hash_password
from app.models.tenant import Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"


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


def test_me_requires_login(client):
    r = client.get("/api/auth/me")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Access Denied"}


def test_me_owner_gets_wildcard_and_names(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert r.json() == {
        "success": True,
        "user": {"name": "Shop A Owner", "role_name": "Owner", "is_owner": True, "permission_codes": ["*"]},
    }


def test_me_employee_gets_sorted_role_permissions_only(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["supplier.view", "inventory.view"])
    _login(client, "emp", "pw-12345678")
    body = client.get("/api/auth/me").json()
    assert body["user"] == {
        "name": "Emp", "role_name": "Role-emp", "is_owner": False,
        "permission_codes": ["inventory.view", "supplier.view"],
    }


def test_me_is_readable_for_an_expired_shop_and_dead_after_logout(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=3)   # GET is not a write -> read-only mode must not block it
    db.commit()
    assert client.get("/api/auth/me").status_code == 200
    assert client.get("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 403
