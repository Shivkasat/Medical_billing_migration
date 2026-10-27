"""
Step 5b — roles + permission grid JSON (app/routers/roles.py; Flask app/client/employees.py sec 7 + 8).

Flask had HTML forms + flash messages, so the JSON contract is new (D26); rules / order of checks / message texts are
Flask's. [D26] = deliberate difference, [1:1] = Flask quirk kept on purpose.
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
EMP_PW = "pw-12345678"
SHAPE = {"id", "name", "is_system", "user_count", "created_at"}


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return r


def _role(db, client_id, name, perm_codes=()):
    role = Role(client_id=client_id, name=name)
    db.add(role)
    db.flush()
    for code in perm_codes:
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.commit()
    return role


def _staff(db, client, perm_codes, username="emp"):
    role = _role(db, client.id, f"Role-{username}", perm_codes)
    emp = TenantUser(client_id=client.id, name="Emp", username=username,
                     password_hash=hash_password(EMP_PW), role_id=role.id)
    db.add(emp)
    db.commit()
    return emp


def _codes(db, role_id):
    db.expire_all()
    return sorted(rp.permission.code for rp in db.get(Role, role_id).permissions)


@pytest.fixture()
def shop(client, db, make_tenant):
    c, owner = make_tenant()
    _login(client)
    return c, owner


# ── login / permission / read-only ───────────────────────────────────────────

def test_every_route_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    r_ = _role(db, c.id, "R")
    denied = {"success": False, "error": "Access Denied"}
    for r in (
        client.get("/api/roles"),
        client.post("/api/roles", json={"name": "X"}),
        client.put(f"/api/roles/{r_.id}", json={"name": "X"}),
        client.delete(f"/api/roles/{r_.id}"),
        client.get(f"/api/roles/{r_.id}/permissions"),
        client.put(f"/api/roles/{r_.id}/permissions", json={"permission_codes": []}),
    ):
        assert r.status_code == 403 and r.json() == denied
    assert db.get(Role, r_.id).name == "R"


@pytest.mark.parametrize("method,path,needs", [
    ("get", "/api/roles", "user_management.view"),
    ("post", "/api/roles", "user_management.create"),
    ("put", "/api/roles/{rid}", "user_management.edit"),
    ("delete", "/api/roles/{rid}", "user_management.delete"),
    ("get", "/api/roles/{rid}/permissions", "user_management.edit"),
    ("put", "/api/roles/{rid}/permissions", "user_management.edit"),
])
def test_each_route_needs_its_permission(client, db, make_tenant, method, path, needs):
    c, _ = make_tenant()
    target = _role(db, c.id, "Target")
    _staff(db, c, [p.code for p in db.query(Permission).all() if p.code != needs])
    _login(client, "emp", EMP_PW)
    kw = {"json": {"name": "Z", "permission_codes": []}} if method in ("post", "put") else {}
    r = getattr(client, method)(path.format(rid=target.id), **kw)
    assert r.status_code == 403 and r.json() == {"success": False, "error": f"Missing permission: {needs}"}
    assert db.get(Role, target.id).name == "Target"


def test_expired_shop_can_read_but_not_write(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "R", ["billing.view"])
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/roles").status_code == 200
    assert client.get(f"/api/roles/{r_.id}/permissions").status_code == 200   # a GET, so allowed
    ro = "Subscription expired or account suspended. Read-only mode."
    for r in (
        client.post("/api/roles", json={"name": "N"}),
        client.put(f"/api/roles/{r_.id}", json={"name": "N"}),
        client.delete(f"/api/roles/{r_.id}"),
        client.put(f"/api/roles/{r_.id}/permissions", json={"permission_codes": []}),
    ):
        assert r.status_code == 403 and r.json()["error"] == ro
    assert _codes(db, r_.id) == ["billing.view"]


# ── GET list ─────────────────────────────────────────────────────────────────

def test_list_shape_order_and_user_counts(client, db, shop):
    c, owner = shop
    zeta = _role(db, c.id, "Zeta")
    _role(db, c.id, "Alpha")
    db.add_all([TenantUser(client_id=c.id, name=f"U{i}", username=f"u{i}", password_hash="x", role_id=zeta.id) for i in range(3)])
    db.commit()
    r = client.get("/api/roles")
    assert r.status_code == 200 and r.json()["success"] is True
    roles = r.json()["roles"]
    assert all(set(x) == SHAPE for x in roles)
    # provisioning made Owner / Manager / Cashier / Worker; ours add Alpha / Zeta. System first, then by name (case-sensitive sort).
    assert [x["name"] for x in roles] == ["Owner", "Alpha", "Cashier", "Manager", "Worker", "Zeta"]
    by = {x["name"]: x for x in roles}
    assert by["Owner"]["is_system"] is True and by["Owner"]["user_count"] == 1
    assert by["Zeta"]["user_count"] == 3 and by["Alpha"]["user_count"] == 0 and by["Alpha"]["is_system"] is False
    assert by["Alpha"]["created_at"] is not None


def test_list_only_has_this_shops_roles_and_counts(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _role(db, b.id, "Only-B")
    db.add(TenantUser(client_id=b.id, name="B2", username="b2", password_hash="x", role_id=db.query(Role).filter_by(client_id=b.id, name="Worker").one().id))
    db.commit()
    with TestClient(app) as ca:
        _login(ca, "ownerA")
        names = [x["name"] for x in ca.get("/api/roles").json()["roles"]]
        assert "Only-B" not in names and names == ["Owner", "Cashier", "Manager", "Worker"]
        assert {x["name"]: x["user_count"] for x in ca.get("/api/roles").json()["roles"]}["Worker"] == 0   # B's worker is not counted


# ── POST create ──────────────────────────────────────────────────────────────

def test_create_makes_an_empty_non_system_role_and_logs(client, db, shop):
    c, owner = shop
    r = client.post("/api/roles", json={"name": "  Senior Cashier  "})
    assert r.status_code == 200
    j = r.json()
    assert j["success"] is True and j["message"] == "Role 'Senior Cashier' created. Now set its permissions."
    role = db.get(Role, j["id"])
    assert role.name == "Senior Cashier" and role.client_id == c.id and role.is_system is False
    assert _codes(db, role.id) == []   # a new role starts with NO permissions (provisioning's 4 default roles have all)
    row = db.query(AuditLog).filter_by(action="role.create").one()
    assert row.user_id == owner.id and row.details == "Created role 'Senior Cashier'"


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": None}])
def test_create_needs_a_name(client, db, shop, body):
    r = client.post("/api/roles", json=body)
    assert r.status_code == 400 and r.json() == {"success": False, "error": "Role name is required."}
    assert db.query(AuditLog).filter_by(action="role.create").count() == 0


def test_create_name_must_be_text_and_at_most_80_chars_D26(client, shop):
    r = client.post("/api/roles", json={"name": 5})
    assert r.status_code == 400 and r.json()["error"] == "Name must be text."
    r = client.post("/api/roles", json={"name": "r" * 81})
    assert r.status_code == 400 and r.json()["error"] == "Role name is too long (max 80 characters)."
    assert client.post("/api/roles", json={"name": "r" * 80}).status_code == 200


def test_duplicate_name_is_a_409_and_case_sensitive_1to1(client, shop):
    assert client.post("/api/roles", json={"name": "Auditor"}).status_code == 200
    r = client.post("/api/roles", json={"name": " Auditor "})
    assert r.status_code == 409 and r.json() == {"success": False, "error": "A role named 'Auditor' already exists."}
    assert client.post("/api/roles", json={"name": "auditor"}).status_code == 200   # [1:1] differs only by case
    r = client.post("/api/roles", json={"name": "Owner"})   # the seeded system role counts as taken
    assert r.status_code == 409


def test_same_role_name_in_two_shops_is_fine(db, make_tenant):
    make_tenant("Shop A", "ownerA")
    make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        assert ca.post("/api/roles", json={"name": "Auditor"}).status_code == 200
        assert cb.post("/api/roles", json={"name": "Auditor"}).status_code == 200


def test_create_race_on_the_unique_name_is_a_409_D26(client, db, shop, monkeypatch):
    """A competing request commits the same name between our 'exists?' check and our insert."""
    c, _ = shop
    from app.core.tenancy import TenantScope
    from app.database import SessionLocal
    real_create = TenantScope.create

    def sneaky_create(self, model, **fields):
        if model is Role:
            with SessionLocal() as other:
                other.add(Role(client_id=c.id, name="Racing", is_system=False))
                other.commit()
        return real_create(self, model, **fields)

    monkeypatch.setattr(TenantScope, "create", sneaky_create)
    r = client.post("/api/roles", json={"name": "Racing"})
    assert r.status_code == 409 and r.json()["error"] == "A role named 'Racing' already exists."
    assert db.query(Role).filter_by(client_id=c.id, name="Racing").count() == 1   # the competitor's row only
    assert db.query(AuditLog).filter_by(action="role.create").count() == 0


# ── PUT rename ───────────────────────────────────────────────────────────────

def test_rename_updates_the_name_and_logs(client, db, shop):
    c, owner = shop
    r_ = _role(db, c.id, "Old Name")
    r = client.put(f"/api/roles/{r_.id}", json={"name": "  New Name "})
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Role renamed."}
    db.expire_all()
    assert db.get(Role, r_.id).name == "New Name"
    row = db.query(AuditLog).filter_by(action="role.rename").one()
    assert row.user_id == owner.id and row.details == "'Old Name' -> 'New Name'"


def test_rename_to_its_own_name_is_allowed_and_to_another_roles_name_is_not(client, db, shop):
    c, _ = shop
    a = _role(db, c.id, "Alpha")
    _role(db, c.id, "Beta")
    assert client.put(f"/api/roles/{a.id}", json={"name": "Alpha"}).status_code == 200
    r = client.put(f"/api/roles/{a.id}", json={"name": "Beta"})
    assert r.status_code == 409 and r.json()["error"] == "A role named 'Beta' already exists."
    db.expire_all()
    assert db.get(Role, a.id).name == "Alpha"


def test_rename_the_system_role_is_refused_before_the_name_is_looked_at(client, db, shop):
    c, _ = shop
    owner_role = db.query(Role).filter_by(client_id=c.id, is_system=True).one()
    r = client.put(f"/api/roles/{owner_role.id}", json={})
    assert r.status_code == 403 and r.json() == {"success": False, "error": "The Owner role cannot be renamed."}
    assert db.get(Role, owner_role.id).name == "Owner"


def test_rename_blank_name_unknown_id_and_non_numeric_id(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "R")
    r = client.put(f"/api/roles/{r_.id}", json={"name": "  "})
    assert r.status_code == 400 and r.json()["error"] == "Role name is required."
    r = client.put("/api/roles/99999", json={"name": "X"})
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Role not found."}
    assert client.put("/api/roles/abc", json={"name": "X"}).status_code == 404


def test_cannot_touch_another_shops_role(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    rb = _role(db, b.id, "B-only", ["billing.view"])
    with TestClient(app) as ca:
        _login(ca, "ownerA")
        for r in (
            ca.put(f"/api/roles/{rb.id}", json={"name": "X"}),
            ca.delete(f"/api/roles/{rb.id}"),
            ca.get(f"/api/roles/{rb.id}/permissions"),
            ca.put(f"/api/roles/{rb.id}/permissions", json={"permission_codes": []}),
        ):
            assert r.status_code == 404 and r.json()["error"] == "Role not found."
    db.expire_all()
    assert db.get(Role, rb.id).name == "B-only" and _codes(db, rb.id) == ["billing.view"]


# ── DELETE ───────────────────────────────────────────────────────────────────

def test_delete_removes_the_role_and_its_permission_rows_and_logs(client, db, shop):
    c, owner = shop
    r_ = _role(db, c.id, "Temp", ["billing.view", "inventory.view"])
    rid = r_.id
    r = client.delete(f"/api/roles/{rid}")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Role 'Temp' deleted."}
    db.expire_all()
    assert db.get(Role, rid) is None
    assert db.query(RolePermission).filter_by(role_id=rid).count() == 0
    row = db.query(AuditLog).filter_by(action="role.delete").one()
    assert row.user_id == owner.id and row.details == "Deleted role 'Temp'"
    assert db.query(Permission).count() > 2   # the global catalog is untouched


def test_delete_is_refused_while_employees_hold_the_role(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Busy")
    db.add_all([TenantUser(client_id=c.id, name=f"U{i}", username=f"u{i}", password_hash="x", role_id=r_.id) for i in range(2)])
    db.commit()
    r = client.delete(f"/api/roles/{r_.id}")
    assert r.status_code == 409
    assert r.json() == {"success": False,
                        "error": "Cannot delete 'Busy' — 2 employee(s) still hold it. Reassign them to another role first."}
    assert db.get(Role, r_.id) is not None
    assert db.query(AuditLog).filter_by(action="role.delete").count() == 0


def test_delete_the_system_role_unknown_and_twice(client, db, shop):
    c, _ = shop
    owner_role = db.query(Role).filter_by(client_id=c.id, is_system=True).one()
    r = client.delete(f"/api/roles/{owner_role.id}")
    assert r.status_code == 403 and r.json() == {"success": False, "error": "The Owner role cannot be deleted."}
    assert db.get(Role, owner_role.id) is not None
    assert client.delete("/api/roles/99999").status_code == 404
    r_ = _role(db, c.id, "Once")
    assert client.delete(f"/api/roles/{r_.id}").status_code == 200
    assert client.delete(f"/api/roles/{r_.id}").status_code == 404


# ── permission grid: GET ─────────────────────────────────────────────────────

def test_grid_get_shape_order_and_checked(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Cash", ["billing.view", "billing.create", "settings.view"])
    r = client.get(f"/api/roles/{r_.id}/permissions")
    assert r.status_code == 200
    j = r.json()
    assert j["success"] is True and j["role"] == {"id": r_.id, "name": "Cash"}
    mods = j["modules"]
    assert [m["module"] for m in mods] == sorted(m["module"] for m in mods)   # ordered by module
    assert len({m["module"] for m in mods}) == len(mods)   # each module once
    for m in mods:
        labels = [p["label"] for p in m["permissions"]]
        assert labels == sorted(labels) and set(m["permissions"][0]) == {"code", "label", "checked"}
    flat = {p["code"]: p for m in mods for p in m["permissions"]}
    assert len(flat) == db.query(Permission).count()   # the whole global catalog
    assert {code for code, p in flat.items() if p["checked"]} == {"billing.view", "billing.create", "settings.view"}
    billing = next(m for m in mods if m["module"] == "Billing")
    assert [p["label"] for p in billing["permissions"]] == ["Create", "Delete", "Edit", "Print", "View", "Whatsapp Invoice"]
    um = next(m for m in mods if m["module"] == "User Management")   # '_' became ' ' in the module name
    assert {p["code"] for p in um["permissions"]} == {"user_management.view", "user_management.create", "user_management.edit", "user_management.delete"}


def test_grid_get_for_the_system_role_is_refused(client, db, shop):
    c, _ = shop
    owner_role = db.query(Role).filter_by(client_id=c.id, is_system=True).one()
    r = client.get(f"/api/roles/{owner_role.id}/permissions")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "The Owner role always has every permission and cannot be edited."}


def test_grid_get_unknown_role(client, shop):
    assert client.get("/api/roles/99999/permissions").status_code == 404


# ── permission grid: PUT ─────────────────────────────────────────────────────

def test_save_is_a_true_replace_and_logs(client, db, shop):
    c, owner = shop
    r_ = _role(db, c.id, "Cash", ["billing.view", "inventory.view", "settings.view"])
    r = client.put(f"/api/roles/{r_.id}/permissions", json={"permission_codes": ["billing.view", "billing.create", "supplier.view"]})
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Permissions updated for 'Cash'."}
    assert _codes(db, r_.id) == ["billing.create", "billing.view", "supplier.view"]   # inventory + settings removed, 2 added
    row = db.query(AuditLog).filter_by(action="role.permissions_updated").one()
    assert row.user_id == owner.id and row.details == "Updated permissions for role 'Cash'"


def test_save_an_empty_list_clears_everything(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Cash", ["billing.view", "inventory.view"])
    assert client.put(f"/api/roles/{r_.id}/permissions", json={"permission_codes": []}).status_code == 200
    assert _codes(db, r_.id) == []


def test_save_the_same_set_twice_changes_nothing(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Cash", ["billing.view"])
    body = {"permission_codes": ["billing.view", "billing.view", "inventory.view"]}   # duplicates in the list are fine
    assert client.put(f"/api/roles/{r_.id}/permissions", json=body).status_code == 200
    assert client.put(f"/api/roles/{r_.id}/permissions", json=body).status_code == 200
    assert _codes(db, r_.id) == ["billing.view", "inventory.view"]
    assert db.query(RolePermission).filter_by(role_id=r_.id).count() == 2


def test_save_ignores_unknown_codes_1to1(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Cash")
    r = client.put(f"/api/roles/{r_.id}/permissions", json={"permission_codes": ["billing.view", "nope.nothing", ""]})
    assert r.status_code == 200
    assert _codes(db, r_.id) == ["billing.view"]


@pytest.mark.parametrize("body", [
    {}, {"permission_codes": None}, {"permission_codes": "billing.view"}, {"permission_codes": {"billing.view": True}},
    {"permission_codes": [1, 2]}, {"permission_codes": ["billing.view", None]}, {"permission_codes": [["billing.view"]]},
    {"codes": []},
])
def test_save_without_a_proper_list_is_a_400_and_wipes_nothing_D26(client, db, shop, body):
    c, _ = shop
    r_ = _role(db, c.id, "Cash", ["billing.view"])
    r = client.put(f"/api/roles/{r_.id}/permissions", json=body)
    assert r.status_code == 400 and r.json() == {"success": False, "error": "permission_codes must be a list of permission codes."}
    assert _codes(db, r_.id) == ["billing.view"]
    assert db.query(AuditLog).filter_by(action="role.permissions_updated").count() == 0


def test_save_garbage_bodies_are_a_400(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Cash", ["billing.view"])
    for raw in (b"", b"nope", b"[]", b"null"):
        r = client.put(f"/api/roles/{r_.id}/permissions", content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 400
    assert _codes(db, r_.id) == ["billing.view"]


def test_save_for_the_system_role_is_refused_and_changes_nothing(client, db, shop):
    c, _ = shop
    owner_role = db.query(Role).filter_by(client_id=c.id, is_system=True).one()
    before = _codes(db, owner_role.id)
    r = client.put(f"/api/roles/{owner_role.id}/permissions", json={"permission_codes": []})
    assert r.status_code == 403 and r.json()["error"] == "The Owner role always has every permission and cannot be edited."
    assert _codes(db, owner_role.id) == before and len(before) == db.query(Permission).count()


def test_save_only_touches_that_role(client, db, shop):
    c, _ = shop
    a = _role(db, c.id, "A", ["billing.view"])
    b = _role(db, c.id, "B", ["billing.view"])
    client.put(f"/api/roles/{a.id}/permissions", json={"permission_codes": []})
    assert _codes(db, a.id) == [] and _codes(db, b.id) == ["billing.view"]


# ── the grid really changes what an employee may do ──────────────────────────

def test_granting_and_revoking_a_permission_takes_effect_on_the_next_request(client, db, shop):
    c, _ = shop
    role = _role(db, c.id, "Viewer", ["billing.view"])
    db.add(TenantUser(client_id=c.id, name="Vi", username="vi", password_hash=hash_password(EMP_PW), role_id=role.id))
    db.commit()
    with TestClient(app) as cv:
        _login(cv, "vi", EMP_PW)
        assert cv.get("/api/employees").status_code == 403
        client.put(f"/api/roles/{role.id}/permissions", json={"permission_codes": ["billing.view", "user_management.view"]})
        assert cv.get("/api/employees").status_code == 200
        client.put(f"/api/roles/{role.id}/permissions", json={"permission_codes": ["billing.view"]})
        assert cv.get("/api/employees").status_code == 403


def test_audit_rows_in_support_mode_name_the_real_actor(client, db, make_tenant):
    from app.models.platform import SupportHandoff
    c, owner = make_tenant()
    db.add(SupportHandoff(token="tok-role", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-role", follow_redirects=False).status_code == 302
    assert client.post("/api/roles", json={"name": "Via Support"}).status_code == 200
    row = db.query(AuditLog).filter_by(action="role.create").one()
    assert row.user_label == f"{owner.name} (via Support Mode — Super Admin 'root')"


# ── catalog audit: retired / stale permission rows ───────────────────────────

def test_grid_never_shows_a_stale_retired_row(client, db, shop):
    c, _ = shop
    db.add(Permission(code="barcode.use", module="Barcode", label="Use"))
    db.commit()
    r_ = _role(db, c.id, "Cash", ["billing.view"])
    mods = client.get(f"/api/roles/{r_.id}/permissions").json()["modules"]
    flat = {p["code"] for m in mods for p in m["permissions"]}
    assert "barcode.use" not in flat and "Barcode" not in {m["module"] for m in mods}


def test_save_cannot_grant_a_retired_code(client, db, shop):
    c, _ = shop
    db.add(Permission(code="barcode.use", module="Barcode", label="Use"))
    db.commit()
    r_ = _role(db, c.id, "Cash")
    body = {"permission_codes": ["billing.view", "barcode.use"]}
    assert client.put(f"/api/roles/{r_.id}/permissions", json=body).status_code == 200
    assert _codes(db, r_.id) == ["billing.view"]


def test_saving_a_whole_module_stores_exactly_its_child_codes(client, db, shop):
    c, _ = shop
    r_ = _role(db, c.id, "Stock")
    inv = ["inventory.view", "inventory.add", "inventory.edit", "inventory.delete"]
    assert client.put(f"/api/roles/{r_.id}/permissions", json={"permission_codes": inv}).status_code == 200
    assert _codes(db, r_.id) == sorted(inv)   # no wildcard / module row, and no other module touched
    mods = client.get(f"/api/roles/{r_.id}/permissions").json()["modules"]
    checked = {p["code"] for m in mods for p in m["permissions"] if p["checked"]}
    assert checked == set(inv)   # reopening reconstructs the same selection


# ── Website / WhatsApp have their own permission modules ─────────────────────

def test_settings_permission_no_longer_opens_website_or_whatsapp(client, db, shop):
    c, _ = shop
    _staff(db, c, ["settings.view", "settings.edit", "billing.view", "billing.create"])
    client.get("/api/auth/logout")
    _login(client, "emp", EMP_PW)
    r = client.get("/api/storefront/admin/config")
    assert r.status_code == 403 and r.json()["error"] == "Missing permission: website.view"
    r = client.get("/api/storefront/admin/orders")
    assert r.status_code == 403 and r.json()["error"] == "Missing permission: website.orders_view"
    r = client.post("/api/storefront/admin/orders/1/status", json={"status": "confirmed"})
    assert r.status_code == 403 and r.json()["error"] == "Missing permission: website.orders_manage"
    r = client.get("/api/whatsapp/settings")
    assert r.status_code == 403 and r.json()["error"] == "Missing permission: whatsapp.view"


def test_whatsapp_view_does_not_allow_edit(client, db, shop):
    c, _ = shop
    _staff(db, c, ["whatsapp.view"])
    client.get("/api/auth/logout")
    _login(client, "emp", EMP_PW)
    assert client.get("/api/whatsapp/settings").status_code == 200
    r = client.delete("/api/whatsapp/settings")
    assert r.status_code == 403 and r.json()["error"] == "Missing permission: whatsapp.edit"
