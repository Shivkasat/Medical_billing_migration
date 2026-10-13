"""
Step 5a — employees JSON (app/routers/employees.py; Flask app/client/employees.py sec 6).

Flask had HTML forms + flash messages, so the JSON contract is new (D26); the rules / order of checks / message texts are
Flask's. Tests marked [D26] cover a deliberate difference, [1:1] pin a Flask quirk kept on purpose (K31), [K32] the Postgres
FK problem on delete (SQLite does not enforce FKs, so those tests switch `PRAGMA foreign_keys=ON` for their own duration).
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.auth import hash_password, verify_password
from app.database import SessionLocal
from app.main import app
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
EMP_PW = "pw-12345678"
SHAPE = {"id", "name", "username", "mobile", "role_id", "role_name", "is_owner", "status", "notes", "created_at", "last_login_at"}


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
    """A logged-in-able employee whose role holds exactly `perm_codes`."""
    role = _role(db, client.id, f"Role-{username}", perm_codes)
    emp = TenantUser(client_id=client.id, name="Emp", username=username,
                     password_hash=hash_password(EMP_PW), role_id=role.id)
    db.add(emp)
    db.commit()
    return emp


def _worker(db, client_id, role_id, name="Worker One", username="w1", **kw):
    e = TenantUser(client_id=client_id, name=name, username=username, password_hash=hash_password("pw-worker-1"),
                   role_id=role_id, status=kw.pop("status", "active"), **kw)
    db.add(e)
    db.commit()
    return e


def _fresh(db, model, pk):
    db.expire_all()   # the API wrote through another session
    return db.get(model, pk)


def _body(**kw):
    base = {"name": "New Person", "username": "newbie", "password": "pw-newbie-1", "mobile": "9876543210", "notes": "hi"}
    base.update(kw)
    return base


@pytest.fixture()
def shop(client, db, make_tenant):
    """Shop A + owner logged in on `client`, plus a plain role to hand out."""
    c, owner = make_tenant()
    role = _role(db, c.id, "Cashier2", ["billing.view"])
    _login(client)
    return c, owner, role


# ── login / permission / read-only ───────────────────────────────────────────

def test_every_route_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    role = _role(db, c.id, "R")
    e = _worker(db, c.id, role.id)
    denied = {"success": False, "error": "Access Denied"}
    for r in (
        client.get("/api/employees"),
        client.get(f"/api/employees/{e.id}"),
        client.post("/api/employees", json=_body(role_id=role.id)),
        client.put(f"/api/employees/{e.id}", json={"name": "x", "role_id": role.id}),
        client.post(f"/api/employees/{e.id}/toggle-status"),
        client.delete(f"/api/employees/{e.id}"),
    ):
        assert r.status_code == 403 and r.json() == denied
    assert _fresh(db, TenantUser, e.id).status == "active"


@pytest.mark.parametrize("method,path,needs", [
    ("get", "/api/employees", "user_management.view"),
    ("get", "/api/employees/{eid}", "user_management.view"),
    ("post", "/api/employees", "user_management.create"),
    ("put", "/api/employees/{eid}", "user_management.edit"),
    ("post", "/api/employees/{eid}/toggle-status", "user_management.edit"),
    ("delete", "/api/employees/{eid}", "user_management.delete"),
])
def test_each_route_needs_its_permission(client, db, make_tenant, method, path, needs):
    c, _ = make_tenant()
    role = _role(db, c.id, "R")
    target = _worker(db, c.id, role.id)
    all_codes = [p.code for p in db.query(Permission).all()]
    _staff(db, c, [x for x in all_codes if x != needs])   # everything EXCEPT the one needed
    _login(client, "emp", EMP_PW)
    r = getattr(client, method)(path.format(eid=target.id), **({"json": _body(role_id=role.id)} if method in ("post", "put") and "toggle" not in path else {}))
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": f"Missing permission: {needs}"}


def test_a_staff_member_with_only_view_can_list_but_nothing_else(client, db, make_tenant):
    c, _ = make_tenant()
    role = _role(db, c.id, "R")
    target = _worker(db, c.id, role.id)
    _staff(db, c, ["user_management.view"])
    _login(client, "emp", EMP_PW)
    assert client.get("/api/employees").status_code == 200
    assert client.get(f"/api/employees/{target.id}").status_code == 200
    assert client.post("/api/employees", json=_body(role_id=role.id)).status_code == 403
    assert client.delete(f"/api/employees/{target.id}").status_code == 403


def test_expired_shop_can_read_but_not_write(client, db, shop):
    c, owner, role = shop
    e = _worker(db, c.id, role.id)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/employees").status_code == 200
    assert client.get(f"/api/employees/{e.id}").status_code == 200
    ro = "Subscription expired or account suspended. Read-only mode."
    for r in (
        client.post("/api/employees", json=_body(role_id=role.id)),
        client.put(f"/api/employees/{e.id}", json={"name": "Z", "role_id": role.id}),
        client.post(f"/api/employees/{e.id}/toggle-status"),
        client.delete(f"/api/employees/{e.id}"),
    ):
        assert r.status_code == 403 and r.json()["error"] == ro
    assert db.query(TenantUser).filter_by(client_id=c.id).count() == 2   # owner + worker, untouched


# ── GET list / one ───────────────────────────────────────────────────────────

def test_list_shape_order_and_seat_usage(client, db, shop):
    c, owner, role = shop
    _worker(db, c.id, role.id, "Zed", "zed", mobile="111", notes="n")
    _worker(db, c.id, role.id, "Amy", "amy", status="inactive")
    r = client.get("/api/employees")
    assert r.status_code == 200
    j = r.json()
    assert j["success"] is True
    assert [e["name"] for e in j["employees"]] == [owner.name, "Amy", "Zed"]   # owner first, then by name
    assert all(set(e) == SHAPE for e in j["employees"])
    assert "password_hash" not in r.text and "password" not in j["employees"][0]
    assert j["limit"] == {"used": 3, "max": 10}   # all users count, inactive too (test plan: max_users=10)
    top = j["employees"][0]
    assert top["is_owner"] is True and top["role_name"] == "Owner" and top["status"] == "active"
    zed = j["employees"][2]
    assert zed["role_name"] == "Cashier2" and zed["mobile"] == "111" and zed["notes"] == "n" and zed["role_id"] == role.id
    assert zed["created_at"] is not None and zed["last_login_at"] is None
    assert j["employees"][0]["last_login_at"] is not None   # the owner just logged in


def test_get_one_and_unknown_id(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    r = client.get(f"/api/employees/{e.id}")
    assert r.status_code == 200 and set(r.json()["employee"]) == SHAPE and r.json()["employee"]["username"] == "w1"
    r = client.get("/api/employees/99999")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Employee not found."}
    assert client.get("/api/employees/abc").status_code == 404   # {id:int}


def test_two_shops_never_see_or_change_each_others_employees(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    rb = _role(db, b.id, "B-role")
    eb = _worker(db, b.id, rb.id, "Only B", "onlyb")
    ra = _role(db, a.id, "A-role")
    with TestClient(app) as ca:
        _login(ca, "ownerA")
        assert [e["name"] for e in ca.get("/api/employees").json()["employees"]] == [a.owner_name]
        assert ca.get(f"/api/employees/{eb.id}").status_code == 404
        assert ca.put(f"/api/employees/{eb.id}", json={"name": "X", "role_id": ra.id}).status_code == 404
        assert ca.post(f"/api/employees/{eb.id}/toggle-status").status_code == 404
        assert ca.delete(f"/api/employees/{eb.id}").status_code == 404
        # …and a role of shop B cannot be handed to shop A's new employee
        r = ca.post("/api/employees", json=_body(role_id=rb.id))
        assert r.status_code == 400 and r.json()["error"] == "Select a valid role."
    db.expire_all()
    assert db.get(TenantUser, eb.id).name == "Only B" and db.get(TenantUser, eb.id).status == "active"


# ── POST create ──────────────────────────────────────────────────────────────

def test_create_succeeds_and_the_new_employee_can_log_in(client, db, shop):
    c, owner, role = shop
    r = client.post("/api/employees", json=_body(role_id=role.id))
    assert r.status_code == 200
    j = r.json()
    assert j["success"] is True and j["message"] == "Employee 'New Person' created."
    e = _fresh(db, TenantUser, j["id"])
    assert (e.client_id, e.name, e.username, e.mobile, e.notes) == (c.id, "New Person", "newbie", "9876543210", "hi")
    assert e.role_id == role.id and e.is_owner is False and e.status == "active"
    assert e.password_hash != "pw-newbie-1" and verify_password("pw-newbie-1", e.password_hash)
    with TestClient(app) as ce:
        _login(ce, "newbie", "pw-newbie-1")
        assert ce.get("/api/auth/me").json()["user"]["permission_codes"] == ["billing.view"]


def test_create_writes_the_audit_row_before_commit(client, db, shop):
    c, owner, role = shop
    eid = client.post("/api/employees", json=_body(role_id=role.id)).json()["id"]
    row = db.query(AuditLog).filter_by(action="employee.create").one()
    assert row.client_id == c.id and row.user_id == owner.id
    assert row.details == "Created employee 'New Person' (newbie), role=Cashier2"
    assert eid  # persisted, so the row survived (Flask lost most audit rows; employees.py was already correct)


def test_create_trims_name_username_mobile_notes_and_accepts_a_digit_string_role_id(client, db, shop):
    _, _, role = shop
    r = client.post("/api/employees", json={"name": "  Pat  ", "username": "  pat  ", "password": "pw-pat-12345",
                                            "mobile": " 99 ", "notes": " n ", "role_id": str(role.id)})
    assert r.status_code == 200
    e = _fresh(db, TenantUser, r.json()["id"])
    assert (e.name, e.username, e.mobile, e.notes) == ("Pat", "pat", "99", "n")


def test_create_without_mobile_and_notes_stores_empty_strings(client, db, shop):
    _, _, role = shop
    r = client.post("/api/employees", json={"name": "P", "username": "p1", "password": "pw-p-123456", "role_id": role.id})
    e = _fresh(db, TenantUser, r.json()["id"])
    assert e.mobile == "" and e.notes == ""


def test_create_does_not_strip_the_password_1to1(client, db, shop):
    _, _, role = shop
    r = client.post("/api/employees", json=_body(role_id=role.id, username="sp", password="  spaced pw  "))
    e = _fresh(db, TenantUser, r.json()["id"])
    assert verify_password("  spaced pw  ", e.password_hash) and not verify_password("spaced pw", e.password_hash)


@pytest.mark.parametrize("field,msg", [
    ("name", "Name is required."), ("username", "Username is required."), ("password", "Password is required."),
])
@pytest.mark.parametrize("blank", ["missing", "", "   ", None])
def test_create_requires_name_username_password_D26(client, db, shop, field, msg, blank):
    _, _, role = shop
    body = _body(role_id=role.id)
    if blank == "missing":
        del body[field]
    else:
        body[field] = blank
    r = client.post("/api/employees", json=body)
    assert r.status_code == 400 and r.json() == {"success": False, "error": msg}
    assert db.query(TenantUser).count() == 1   # only the owner


@pytest.mark.parametrize("role_id", [None, "", "abc", 0, 99999, True, [1], "1.5", -1])
def test_create_needs_a_valid_role(client, db, shop, role_id):
    r = client.post("/api/employees", json=_body(role_id=role_id))
    assert r.status_code == 400 and r.json() == {"success": False, "error": "Select a valid role."}
    assert db.query(TenantUser).count() == 1


def test_create_without_role_id_key(client, db, shop):
    r = client.post("/api/employees", json=_body())
    assert r.status_code == 400 and r.json()["error"] == "Select a valid role."


def test_duplicate_username_is_a_409_and_case_sensitive_1to1(client, db, shop):
    c, _, role = shop
    _worker(db, c.id, role.id, "Existing", "emp1")
    r = client.post("/api/employees", json=_body(role_id=role.id, username="emp1"))
    assert r.status_code == 409 and r.json() == {"success": False, "error": "That username is already taken in your shop."}
    assert client.post("/api/employees", json=_body(role_id=role.id, username=" emp1 ")).status_code == 409   # stripped first
    assert client.post("/api/employees", json=_body(role_id=role.id, username="EMP1")).status_code == 200   # [1:1] case-sensitive
    assert db.query(AuditLog).filter_by(action="employee.create").count() == 1


def test_the_owners_username_is_taken_too(client, shop):
    _, _, role = shop
    r = client.post("/api/employees", json=_body(role_id=role.id, username="ownerA"))
    assert r.status_code == 409


def test_same_username_in_another_shop_is_fine(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    rb = _role(db, b.id, "B-role")
    ra = _role(db, a.id, "A-role")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        assert ca.post("/api/employees", json=_body(role_id=ra.id, username="shared")).status_code == 200
        assert cb.post("/api/employees", json=_body(role_id=rb.id, username="shared")).status_code == 200


def test_username_race_is_a_409_not_a_500_D26(client, db, shop, monkeypatch):
    """A second request inserts the same username between our 'taken?' check and our commit."""
    c, _, role = shop
    import app.routers.employees as emp_router
    real_hash = emp_router.hash_password

    def sneaky_hash(pw):
        with SessionLocal() as other:
            other.add(TenantUser(client_id=c.id, name="Racer", username="newbie", password_hash="x", role_id=role.id))
            other.commit()
        return real_hash(pw)

    monkeypatch.setattr(emp_router, "hash_password", sneaky_hash)
    r = client.post("/api/employees", json=_body(role_id=role.id))
    assert r.status_code == 409 and r.json()["error"] == "That username is already taken in your shop."
    assert db.query(TenantUser).filter_by(username="newbie").count() == 1
    assert db.query(AuditLog).filter_by(action="employee.create").count() == 0   # rolled back with the failed insert


def test_plan_limit_blocks_create_with_the_flask_message(client, db, shop):
    c, _, role = shop
    c.plan.max_users = 2
    db.commit()
    assert client.post("/api/employees", json=_body(role_id=role.id)).status_code == 200   # owner + 1 = 2
    r = client.post("/api/employees", json=_body(role_id=role.id, username="second"))
    assert r.status_code == 403
    assert r.json() == {"success": False,
                        "error": "Your 'Test Plan' plan allows up to 2 users. Upgrade your plan to add more."}
    assert db.query(TenantUser).filter_by(client_id=c.id).count() == 2


def test_plan_limit_counts_the_owner_and_inactive_users(client, db, shop):
    c, _, role = shop
    c.plan.max_users = 2
    _worker(db, c.id, role.id, "Gone", "gone", status="inactive")
    db.commit()
    r = client.post("/api/employees", json=_body(role_id=role.id))
    assert r.status_code == 403 and "allows up to 2 users" in r.json()["error"]


def test_plan_limit_is_checked_before_any_field(client, db, shop):
    c, _, _ = shop
    c.plan.max_users = 1
    db.commit()
    r = client.post("/api/employees", json={})   # would be 'Name is required.' without the limit
    assert r.status_code == 403 and "allows up to 1 users" in r.json()["error"]


def test_plan_limit_is_per_shop(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    for i in range(3):
        _worker(db, b.id, _role(db, b.id, f"r{i}").id, f"B{i}", f"b{i}")
    a.plan.max_users = 2   # same plan row as B's: fine, the COUNT is what is per shop
    db.commit()
    ra = _role(db, a.id, "A-role")
    with TestClient(app) as ca:
        _login(ca, "ownerA")
        # Shop B already has 4 users (> the limit of 2) but Shop A has only its owner.
        assert ca.post("/api/employees", json=_body(role_id=ra.id)).status_code == 200


@pytest.mark.parametrize("field,value,msg", [
    ("name", "x" * 121, "Name is too long (max 120 characters)."),
    ("username", "x" * 81, "Username is too long (max 80 characters)."),
    ("mobile", "9" * 21, "Mobile is too long (max 20 characters)."),
])
def test_over_long_text_is_a_400_not_a_postgres_error_D26(client, shop, field, value, msg):
    _, _, role = shop
    r = client.post("/api/employees", json=_body(role_id=role.id, **{field: value}))
    assert r.status_code == 400 and r.json()["error"] == msg


def test_the_exact_maximum_lengths_are_accepted(client, shop):
    _, _, role = shop
    r = client.post("/api/employees", json=_body(role_id=role.id, name="n" * 120, username="u" * 80, mobile="9" * 20))
    assert r.status_code == 200


@pytest.mark.parametrize("field", ["name", "username", "mobile", "notes", "password"])
def test_non_string_text_is_a_400_D26(client, shop, field):
    _, _, role = shop
    r = client.post("/api/employees", json=_body(role_id=role.id, **{field: 12345}))
    assert r.status_code == 400 and r.json()["error"].endswith("must be text.")


@pytest.mark.parametrize("raw", [b"", b"not json", b"[]", b"null", b'"str"'])
def test_garbage_body_is_a_400_not_a_500(client, shop, raw):
    r = client.post("/api/employees", content=raw, headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"] == "Name is required."


def test_any_role_can_be_assigned_including_the_system_owner_role_1to1_K31(client, db, shop):
    """Flask offers every role of the shop in the dropdown, Owner included. Pinned so a later change is deliberate."""
    c, _, _ = shop
    owner_role = db.query(Role).filter_by(client_id=c.id, is_system=True).one()
    r = client.post("/api/employees", json=_body(role_id=owner_role.id))
    assert r.status_code == 200
    e = _fresh(db, TenantUser, r.json()["id"])
    assert e.role_id == owner_role.id and e.is_owner is False
    assert e.has_permission("user_management.delete")   # the Owner role holds every permission row


# ── PUT edit ─────────────────────────────────────────────────────────────────

def _edit(**kw):
    base = {"name": "Renamed", "mobile": "555", "notes": "edited", "status": "active"}
    base.update(kw)
    return base


def test_edit_updates_the_fields_and_writes_audit(client, db, shop):
    c, owner, role = shop
    other = _role(db, c.id, "Other")
    e = _worker(db, c.id, role.id, mobile="1", notes="old")
    r = client.put(f"/api/employees/{e.id}", json=_edit(role_id=other.id, status="inactive"))
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Employee updated."}
    e = _fresh(db, TenantUser, e.id)
    assert (e.name, e.mobile, e.notes, e.role_id, e.status, e.username) == ("Renamed", "555", "edited", other.id, "inactive", "w1")
    row = db.query(AuditLog).filter_by(action="employee.edit").one()
    assert row.user_id == owner.id and row.details == "Edited employee 'Renamed' (w1)"


def test_edit_never_changes_the_username(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    client.put(f"/api/employees/{e.id}", json=_edit(role_id=role.id, username="hacked"))
    assert _fresh(db, TenantUser, e.id).username == "w1"


def test_edit_with_a_new_password_changes_it_and_strips_it_1to1(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    client.put(f"/api/employees/{e.id}", json=_edit(role_id=role.id, password="  fresh-pass-1  "))
    h = _fresh(db, TenantUser, e.id).password_hash
    assert verify_password("fresh-pass-1", h) and not verify_password("  fresh-pass-1  ", h) and not verify_password("pw-worker-1", h)
    with TestClient(app) as ce:
        _login(ce, "w1", "fresh-pass-1")


@pytest.mark.parametrize("pw", [None, "", "   "])
def test_edit_with_a_blank_or_missing_password_keeps_the_old_one(client, db, shop, pw):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    before = e.password_hash
    body = _edit(role_id=role.id)
    if pw is not None:
        body["password"] = pw
    assert client.put(f"/api/employees/{e.id}", json=body).status_code == 200
    assert _fresh(db, TenantUser, e.id).password_hash == before


def test_edit_without_status_keeps_the_current_status_D26(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id, status="inactive")
    body = _edit(role_id=role.id)
    del body["status"]
    assert client.put(f"/api/employees/{e.id}", json=body).status_code == 200
    assert _fresh(db, TenantUser, e.id).status == "inactive"   # Flask's form.get("status", "active") would re-activate


@pytest.mark.parametrize("status", ["", "ACTIVE", "disabled", 1, True, ["active"]])
def test_edit_rejects_an_unknown_status_D26(client, db, shop, status):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    r = client.put(f"/api/employees/{e.id}", json=_edit(role_id=role.id, status=status))
    assert r.status_code == 400 and r.json()["error"] == "Invalid status."
    assert _fresh(db, TenantUser, e.id).name == "Worker One"


def test_edit_omitted_mobile_and_notes_become_empty_like_flask(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id, mobile="123", notes="keep?")
    assert client.put(f"/api/employees/{e.id}", json={"name": "Only Name", "role_id": role.id}).status_code == 200
    e = _fresh(db, TenantUser, e.id)
    assert e.mobile == "" and e.notes == "" and e.name == "Only Name"


def test_edit_needs_a_name_and_a_valid_role(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    r = client.put(f"/api/employees/{e.id}", json=_edit(role_id=role.id, name="  "))
    assert r.status_code == 400 and r.json()["error"] == "Name is required."
    for bad in (None, 0, 99999, "x"):
        r = client.put(f"/api/employees/{e.id}", json=_edit(role_id=bad))
        assert r.status_code == 400 and r.json()["error"] == "Select a valid role."
    assert _fresh(db, TenantUser, e.id).name == "Worker One"


def test_edit_the_owner_is_refused_before_anything_else(client, db, shop):
    _, owner, role = shop
    r = client.put(f"/api/employees/{owner.id}", json={})   # even an empty body: the guard comes first
    assert r.status_code == 403 and r.json() == {"success": False, "error": "The Owner account cannot be edited here."}
    assert _fresh(db, TenantUser, owner.id).name == owner.name
    assert db.query(AuditLog).filter_by(action="employee.edit").count() == 0


def test_edit_unknown_id_is_404_before_validation(client, shop):
    r = client.put("/api/employees/99999", json={})
    assert r.status_code == 404 and r.json()["error"] == "Employee not found."


def test_edit_over_long_text_is_a_400(client, db, shop):
    c, _, role = shop
    e = _worker(db, c.id, role.id)
    r = client.put(f"/api/employees/{e.id}", json=_edit(role_id=role.id, name="n" * 121))
    assert r.status_code == 400 and "Name is too long" in r.json()["error"]


def test_a_staff_member_can_move_themselves_to_any_role_1to1_K31(db, make_tenant):
    """Flask has no 'not yourself' rule: user_management.edit lets an employee re-role their own account (K31)."""
    c, _ = make_tenant()
    me = _staff(db, c, ["user_management.edit"])
    owner_role = db.query(Role).filter_by(client_id=c.id, is_system=True).one()
    with TestClient(app) as cm:
        _login(cm, "emp", EMP_PW)
        r = cm.put(f"/api/employees/{me.id}", json={"name": "Emp", "role_id": owner_role.id})
        assert r.status_code == 200
        assert cm.get("/api/employees").status_code == 200   # now holds user_management.view too


# ── POST toggle-status ───────────────────────────────────────────────────────

def test_toggle_flips_both_ways_and_logs(client, db, shop):
    c, owner, role = shop
    e = _worker(db, c.id, role.id)
    r = client.post(f"/api/employees/{e.id}/toggle-status")
    assert r.status_code == 200 and r.json() == {"success": True, "status": "inactive", "message": "Worker One is now inactive."}
    assert _fresh(db, TenantUser, e.id).status == "inactive"
    r = client.post(f"/api/employees/{e.id}/toggle-status")
    assert r.json() == {"success": True, "status": "active", "message": "Worker One is now active."}
    rows = db.query(AuditLog).filter_by(action="employee.status_change").order_by(AuditLog.id).all()
    assert [x.details for x in rows] == ["Worker One -> inactive", "Worker One -> active"]
    assert all(x.user_id == owner.id for x in rows)


def test_toggle_owner_unknown_and_other_values(client, db, shop):
    c, owner, role = shop
    r = client.post(f"/api/employees/{owner.id}/toggle-status")
    assert r.status_code == 403 and r.json()["error"] == "The Owner account's status cannot be changed."
    assert client.post("/api/employees/99999/toggle-status").status_code == 404
    odd = _worker(db, c.id, role.id, "Odd", "odd", status="weird")   # anything not 'active' flips to 'active' (Flask)
    assert client.post(f"/api/employees/{odd.id}/toggle-status").json()["status"] == "active"
    assert _fresh(db, TenantUser, owner.id).status == "active"


def test_a_deactivated_employee_is_locked_out_on_their_next_request(client, db, shop):
    c, _, role = shop
    boss_role = _role(db, c.id, "Staff2", ["billing.view"])
    e = _worker(db, c.id, boss_role.id)
    with TestClient(app) as ce:
        _login(ce, "w1", "pw-worker-1")
        assert ce.get("/api/auth/me").status_code == 200
        client.post(f"/api/employees/{e.id}/toggle-status")
        assert ce.get("/api/auth/me").status_code == 403
        with TestClient(app) as ce2:   # and cannot log in again
            assert ce2.post("/api/auth/login", json={"username": "w1", "password": "pw-worker-1"}).status_code == 403


# ── DELETE ───────────────────────────────────────────────────────────────────

def test_delete_removes_the_employee_and_logs(client, db, shop):
    c, owner, role = shop
    e = _worker(db, c.id, role.id)
    r = client.delete(f"/api/employees/{e.id}")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Employee 'Worker One' deleted."}
    assert _fresh(db, TenantUser, e.id) is None
    assert db.get(Role, role.id) is not None   # the role stays
    row = db.query(AuditLog).filter_by(action="employee.delete").one()
    assert row.user_id == owner.id and row.details == "Deleted employee 'Worker One' (w1)"


def test_delete_owner_unknown_and_twice(client, db, shop):
    c, owner, role = shop
    r = client.delete(f"/api/employees/{owner.id}")
    assert r.status_code == 403 and r.json() == {"success": False, "error": "The Owner account cannot be deleted."}
    assert _fresh(db, TenantUser, owner.id) is not None
    e = _worker(db, c.id, role.id)
    assert client.delete(f"/api/employees/{e.id}").status_code == 200
    assert client.delete(f"/api/employees/{e.id}").status_code == 404


@pytest.fixture()
def fk_on(db):
    """SQLite ignores FOREIGN KEYs unless asked; Postgres always enforces them. Switch it on for one test."""
    db.rollback()
    db.execute(text("PRAGMA foreign_keys=ON"))
    yield
    db.rollback()
    db.execute(text("PRAGMA foreign_keys=OFF"))


def test_plain_delete_of_an_employee_with_audit_rows_violates_the_fk_K32(db, make_tenant, fk_on):
    """Evidence for K32 (what Flask's `db.session.delete(employee)` does on a DB that enforces FKs)."""
    from sqlalchemy.exc import IntegrityError
    c, _ = make_tenant()
    e = _worker(db, c.id, _role(db, c.id, "R").id)
    db.add(AuditLog(client_id=c.id, user_id=e.id, user_label=e.name, action="inventory.edit"))
    db.commit()
    db.delete(e)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_delete_works_for_an_employee_with_audit_rows_and_keeps_the_trail_D26_K32(client, db, shop, fk_on):
    c, owner, role = shop
    e = _worker(db, c.id, role.id)
    mine = AuditLog(client_id=c.id, user_id=e.id, user_label="Worker One", action="inventory.edit", details="d")
    db.add(mine)
    db.commit()
    mine_id, eid = mine.id, e.id
    r = client.delete(f"/api/employees/{eid}")
    assert r.status_code == 200
    db.expire_all()
    assert db.get(TenantUser, eid) is None
    kept = db.get(AuditLog, mine_id)
    assert kept is not None and kept.user_id is None and kept.user_label == "Worker One" and kept.action == "inventory.edit"
    assert db.query(AuditLog).filter_by(action="employee.delete").one().user_id == owner.id


def test_delete_also_removes_the_employees_support_handoff_tokens_K32(client, db, shop, fk_on):
    c, owner, role = shop
    e = _worker(db, c.id, role.id)
    db.add(SupportHandoff(token="t-emp", tenant_user_id=e.id, client_id=c.id, acting_super_admin_id=1, acting_super_admin_username="root"))
    db.add(SupportHandoff(token="t-own", tenant_user_id=owner.id, client_id=c.id, acting_super_admin_id=1, acting_super_admin_username="root"))
    db.commit()
    assert client.delete(f"/api/employees/{e.id}").status_code == 200
    db.expire_all()
    assert [h.token for h in db.query(SupportHandoff).all()] == ["t-own"]


def test_an_employee_can_delete_themselves_and_their_audit_row_survives_1to1_K31(db, make_tenant, fk_on):
    c, _ = make_tenant()
    me = _staff(db, c, ["user_management.delete"])
    with TestClient(app) as cm:
        _login(cm, "emp", EMP_PW)
        assert cm.delete(f"/api/employees/{me.id}").status_code == 200
        assert cm.get("/api/auth/me").status_code == 403   # their session is dead
    db.expire_all()
    row = db.query(AuditLog).filter_by(action="employee.delete").one()
    assert row.user_id is None and row.user_label == "Emp"   # the row was written by the deleted user


def test_audit_rows_in_support_mode_name_the_real_actor(client, db, make_tenant):
    c, owner = make_tenant()
    role = _role(db, c.id, "R")
    db.add(SupportHandoff(token="tok-emp", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-emp", follow_redirects=False).status_code == 302
    assert client.post("/api/employees", json=_body(role_id=role.id)).status_code == 200
    row = db.query(AuditLog).filter_by(action="employee.create").one()
    assert row.user_label == f"{owner.name} (via Support Mode — Super Admin 'root')"
