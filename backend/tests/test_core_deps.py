"""Step 3a/3b — per-portal cookies + the require_* dependencies (core/deps.py)."""
from datetime import date, datetime, timedelta, timezone

from app.core.auth import hash_password
from app.models.platform import SalesExecutive, SuperAdmin
from app.models.tenant import Permission, Role, RolePermission, TenantUser


def _login(probe, client, user):
    r = probe.post("/api/_t/login", json={"user_id": user.id, "client_id": client.id})
    assert r.status_code == 200
    return r


def test_no_cookie_gets_json_403(probe, make_tenant):
    r = probe.get("/api/_t/whoami")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Access Denied"}


def test_client_login_sets_httponly_samesite_cookie_with_right_name(probe, make_tenant):
    c, owner = make_tenant()
    r = _login(probe, c, owner)
    header = r.headers["set-cookie"].lower()
    assert "client_session=" in header
    assert "httponly" in header and "samesite=lax" in header and "path=/" in header
    assert "sa_session" not in header and "sales_session" not in header


def test_logged_in_client_can_read(probe, make_tenant):
    c, owner = make_tenant()
    _login(probe, c, owner)
    r = probe.get("/api/_t/whoami")
    assert r.status_code == 200
    assert r.json()["username"] == "ownerA" and r.json()["client_id"] == c.id


def test_tampered_cookie_is_rejected(probe, make_tenant):
    c, owner = make_tenant()
    _login(probe, c, owner)
    probe.cookies.set("client_session", probe.cookies.get("client_session") + "x")
    assert probe.get("/api/_t/whoami").status_code == 403


def test_client_cookie_does_not_work_on_superadmin_or_sales_paths(probe, make_tenant, db):
    c, owner = make_tenant()
    _login(probe, c, owner)
    assert probe.get("/api/superadmin/_t/whoami").status_code == 403
    assert probe.get("/api/sales-exec/_t/whoami").status_code == 403


def test_client_cookie_copied_under_superadmin_cookie_name_fails_signature(probe, make_tenant, db):
    db.add(SuperAdmin(username="root", password_hash=hash_password("pw-12345678")))
    db.commit()
    c, owner = make_tenant()
    _login(probe, c, owner)
    stolen = probe.cookies.get("client_session")
    probe.cookies.clear()
    probe.cookies.set("sa_session", stolen)
    assert probe.get("/api/superadmin/_t/whoami").status_code == 403


def test_superadmin_and_sales_sessions_work_on_their_own_paths(probe, db):
    admin = SuperAdmin(username="root", password_hash=hash_password("pw-12345678"))
    sales = SalesExecutive(name="Sam", username="sam", password_hash=hash_password("pw-12345678"))
    db.add_all([admin, sales])
    db.commit()
    assert probe.post("/api/superadmin/_t/login", json={"id": admin.id}).status_code == 200
    assert probe.get("/api/superadmin/_t/whoami").json()["username"] == "root"
    assert probe.post("/api/sales-exec/_t/login", json={"id": sales.id}).status_code == 200
    assert probe.get("/api/sales-exec/_t/whoami").json()["username"] == "sam"
    # and each cookie is independent
    assert probe.get("/api/_t/whoami").status_code == 403


def test_deactivated_superadmin_is_locked_out_immediately(probe, db):
    admin = SuperAdmin(username="root", password_hash=hash_password("pw-12345678"))
    db.add(admin)
    db.commit()
    probe.post("/api/superadmin/_t/login", json={"id": admin.id})
    assert probe.get("/api/superadmin/_t/whoami").status_code == 200
    admin.is_active = False
    db.commit()
    assert probe.get("/api/superadmin/_t/whoami").status_code == 403


def test_inactive_employee_session_dies(probe, make_tenant, db):
    c, owner = make_tenant()
    _login(probe, c, owner)
    owner.status = "inactive"
    db.commit()
    assert probe.get("/api/_t/whoami").status_code == 403


def test_session_with_mismatched_client_id_is_rejected(probe, make_tenant, db):
    a, owner_a = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    probe.post("/api/_t/login", json={"user_id": owner_a.id, "client_id": b.id})   # forged pairing
    assert probe.get("/api/_t/whoami").status_code == 403


def test_force_logout_kills_older_sessions(probe, make_tenant, db):
    c, owner = make_tenant()
    _login(probe, c, owner)
    assert probe.get("/api/_t/whoami").status_code == 200
    c.force_logout_after = datetime.now(timezone.utc) + timedelta(seconds=2)
    db.commit()
    assert probe.get("/api/_t/whoami").status_code == 403
    assert probe.get("/api/_t/whoami").status_code == 403   # session was wiped, stays dead


def test_expired_tenant_is_read_only(probe, make_tenant, db):
    c, owner = make_tenant()
    _login(probe, c, owner)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert probe.get("/api/_t/whoami").status_code == 200           # reads still fine
    r = probe.post("/api/_t/write")
    assert r.status_code == 403
    assert r.json()["error"] == "Subscription expired or account suspended. Read-only mode."


def test_suspended_tenant_is_read_only(probe, make_tenant, db):
    c, owner = make_tenant()
    _login(probe, c, owner)
    c.status = "suspended"
    db.commit()
    assert probe.get("/api/_t/whoami").status_code == 200
    assert probe.post("/api/_t/write").status_code == 403


def test_active_tenant_can_write(probe, make_tenant):
    c, owner = make_tenant()
    _login(probe, c, owner)
    assert probe.post("/api/_t/write").status_code == 200


def _employee_with(db, client, perm_codes, username="emp"):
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


def test_permission_required_blocks_employee_without_permission(probe, make_tenant, db):
    c, _ = make_tenant()
    emp = _employee_with(db, c, ["billing.view"])
    _login(probe, c, emp)
    r = probe.get("/api/_t/inventory")
    assert r.status_code == 403
    assert r.json()["error"] == "Missing permission: inventory.view"


def test_permission_required_allows_employee_with_permission(probe, make_tenant, db):
    c, _ = make_tenant()
    emp = _employee_with(db, c, ["inventory.view"])
    _login(probe, c, emp)
    assert probe.get("/api/_t/inventory").status_code == 200


def test_owner_passes_every_permission_check(probe, make_tenant):
    c, owner = make_tenant()
    _login(probe, c, owner)
    assert probe.get("/api/_t/inventory").status_code == 200
