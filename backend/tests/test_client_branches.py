"""
Branches phase 1 (D37): /api/branches (owner), /api/superadmin/clients/{id}/branches*, sales.branch_id stamping,
migration-independent behaviour. Written in the assistant sandbox WITHOUT being run (no fastapi / pytest installed there).
"""
from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.branch import Branch, UserBranch
from app.models.business import Product, Sale
from app.models.platform import Client, PlatformAuditLog, SuperAdmin
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
SA = "/api/superadmin"


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def _employee(db, client, perm_codes, username="emp"):
    role = Role(client_id=client.id, name=f"Role-{username}")
    db.add(role)
    db.flush()
    for code in perm_codes:
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    emp = TenantUser(client_id=client.id, name=f"Emp {username}", username=username,
                     password_hash=hash_password("pw-12345678"), role_id=role.id)
    db.add(emp)
    db.commit()
    return emp


def _owner_client(client, make_tenant):
    c, owner = make_tenant()
    _login(client)
    return c, owner


def _set_limit(db, c, n):
    row = db.get(Client, c.id)
    row.max_branches = n
    db.commit()


def _product(db, c, stock=10):
    p = Product(client_id=c.id, name="Paracetamol", selling_price=10, purchase_price=5, stock_qty=stock)
    db.add(p)
    db.commit()
    return p


def _move(owner_client, src, dst, pid, qty):
    r = owner_client.post("/api/stock-transfers", json={"from_branch_id": src, "to_branch_id": dst, "product_id": pid, "quantity": qty})
    assert r.status_code == 200, r.text


# ── default branch + list ────────────────────────────────────────────────────

def test_new_client_gets_one_default_main_store(db, make_tenant):
    c, _ = make_tenant()
    rows = db.query(Branch).filter_by(client_id=c.id).all()
    assert len(rows) == 1 and rows[0].is_default and rows[0].status == "active" and rows[0].code == "MAIN"


def test_requires_login(client):
    assert client.get("/api/branches").status_code == 403


def test_owner_list_has_limit_info(client, make_tenant):
    _owner_client(client, make_tenant)
    j = client.get("/api/branches").json()
    assert j["success"] is True and len(j["branches"]) == 1
    assert j["limit"] == {"used": 1, "max": 1}
    assert j["branches"][0]["is_default"] is True and j["default_branch_id"] == j["branches"][0]["id"]


def test_legacy_client_without_branch_row_gets_default_lazily(client, db, make_tenant):
    c, _ = make_tenant()
    db.query(Branch).filter_by(client_id=c.id).delete()
    db.commit()
    _login(client)
    j = client.get("/api/branches").json()
    assert len(j["branches"]) == 1 and j["branches"][0]["is_default"]
    assert db.query(Branch).filter_by(client_id=c.id).count() == 1


# ── create / limit / validation ──────────────────────────────────────────────

def test_create_beyond_plan_limit_is_403(client, db, make_tenant):
    c, _ = _owner_client(client, make_tenant)
    r = client.post("/api/branches", json={"name": "Market Road", "code": "mkt"})
    assert r.status_code == 403 and "limit" in r.json()["error"]
    assert db.query(Branch).filter_by(client_id=c.id).count() == 1


def test_create_within_limit_uppercases_code_and_audits(client, db, make_tenant):
    c, _ = _owner_client(client, make_tenant)
    _set_limit(db, c, 3)
    r = client.post("/api/branches", json={"name": "Market Road", "code": "mkt", "address": "A", "phone": "99"})
    assert r.status_code == 200 and r.json()["branch"]["code"] == "MKT"
    assert r.json()["branch"]["is_default"] is False
    assert db.query(AuditLog).filter_by(client_id=c.id, action="branch.create").count() == 1
    assert client.get("/api/branches").json()["limit"] == {"used": 2, "max": 3}


def test_duplicate_name_or_code_409_and_bad_input_400(client, db, make_tenant):
    c, _ = _owner_client(client, make_tenant)
    _set_limit(db, c, 5)
    assert client.post("/api/branches", json={"name": "Market Road", "code": "MKT"}).status_code == 200
    assert client.post("/api/branches", json={"name": "market road", "code": "OTHER"}).status_code == 409
    assert client.post("/api/branches", json={"name": "Other", "code": "mkt"}).status_code == 409
    assert client.post("/api/branches", json={"name": "", "code": "X"}).status_code == 400
    assert client.post("/api/branches", json={"name": "X", "code": "bad code!"}).status_code == 400
    assert client.post("/api/branches", json={"name": "X" * 121, "code": "X"}).status_code == 400
    assert client.post("/api/branches", json={"name": 5, "code": "X"}).status_code == 400


def test_non_owner_cannot_create_or_edit_even_with_all_permissions(client, db, make_tenant):
    c, _ = make_tenant()
    _set_limit(db, c, 5)
    _employee(db, c, [p.code for p in db.query(Permission).all()], "mgr")
    _login(client, "mgr", "pw-12345678")
    assert client.post("/api/branches", json={"name": "N", "code": "N"}).status_code == 403
    bid = db.query(Branch).filter_by(client_id=c.id).one().id
    assert client.put(f"/api/branches/{bid}", json={"name": "Hack"}).status_code == 403
    assert client.post(f"/api/branches/{bid}/deactivate").status_code == 403
    assert client.put(f"/api/branches/{bid}/users", json={"user_ids": []}).status_code == 403


# ── edit / activate / deactivate / default ───────────────────────────────────

def test_edit_keeps_code(client, db, make_tenant):
    c, _ = _owner_client(client, make_tenant)
    bid = db.query(Branch).filter_by(client_id=c.id).one().id
    r = client.put(f"/api/branches/{bid}", json={"name": "Head Store", "address": "Road 1", "code": "HACK"})
    assert r.status_code == 200
    b = db.query(Branch).filter_by(id=bid).one()
    db.refresh(b)
    assert b.name == "Head Store" and b.code == "MAIN" and b.address == "Road 1"


def test_default_branch_cannot_be_deactivated_other_can_and_limit_applies_on_activate(client, db, make_tenant):
    c, _ = _owner_client(client, make_tenant)
    _set_limit(db, c, 2)
    main = db.query(Branch).filter_by(client_id=c.id).one()
    other = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    assert client.post(f"/api/branches/{main.id}/deactivate").status_code == 400
    assert client.post(f"/api/branches/{other}/deactivate").status_code == 200
    # a third branch can now be created (only ACTIVE branches count) ...
    third = client.post("/api/branches", json={"name": "Station Road", "code": "STN"}).json()["id"]
    # ... so re-activating the second one would exceed the limit of 2
    r = client.post(f"/api/branches/{other}/activate")
    assert r.status_code == 403 and "limit" in r.json()["error"]
    assert client.post(f"/api/branches/{third}/deactivate").status_code == 200
    assert client.post(f"/api/branches/{other}/activate").status_code == 200


def test_make_default_moves_the_flag_and_needs_active_branch(client, db, make_tenant):
    c, _ = _owner_client(client, make_tenant)
    _set_limit(db, c, 3)
    new = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    assert client.post(f"/api/branches/{new}/make-default").status_code == 200
    db.expire_all()
    flags = {b.code: b.is_default for b in db.query(Branch).filter_by(client_id=c.id).all()}
    assert flags == {"MAIN": False, "CIV": True}
    assert client.post(f"/api/branches/{new}/deactivate").status_code == 400   # it is the default now


# ── tenant isolation ─────────────────────────────────────────────────────────

def test_other_tenants_branch_is_404_and_untouched(client, db, make_tenant):
    b_client, _ = make_tenant("Shop B", "ownerB")
    foreign = db.query(Branch).filter_by(client_id=b_client.id).one()
    make_tenant("Shop A", "ownerA")
    _login(client, "ownerA")
    assert client.get(f"/api/branches/{foreign.id}").status_code == 404
    assert client.put(f"/api/branches/{foreign.id}", json={"name": "x"}).status_code == 404
    assert client.post(f"/api/branches/{foreign.id}/deactivate").status_code == 404
    assert client.get(f"/api/branches/{foreign.id}/summary").status_code == 404
    assert client.put(f"/api/branches/{foreign.id}/users", json={"user_ids": []}).status_code == 404
    assert client.get("/api/sales", params={"branch_id": foreign.id}).status_code == 403


def test_cannot_assign_a_foreign_users_or_the_owner(client, db, make_tenant):
    b_client, _ = make_tenant("Shop B", "ownerB")
    foreign_emp = _employee(db, b_client, [], "empB")
    a_client, a_owner = make_tenant("Shop A", "ownerA")
    _login(client, "ownerA")
    bid = db.query(Branch).filter_by(client_id=a_client.id).one().id
    assert client.put(f"/api/branches/{bid}/users", json={"user_ids": [foreign_emp.id]}).status_code == 400
    assert client.put(f"/api/branches/{bid}/users", json={"user_ids": [a_owner.id]}).status_code == 400
    assert client.put(f"/api/branches/{bid}/users", json={"user_ids": "1"}).status_code == 400
    assert db.query(UserBranch).count() == 0


# ── user assignment + active branch ──────────────────────────────────────────

def test_assigned_employee_only_sees_and_uses_assigned_branch(client, db, make_tenant):
    c, _ = make_tenant()
    _set_limit(db, c, 3)
    emp = _employee(db, c, ["billing.create", "billing.view"], "cash")
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    assert client.put(f"/api/branches/{civil}/users", json={"user_ids": [emp.id]}).status_code == 200
    assert client.get(f"/api/branches/{civil}/users").json()["assigned_user_ids"] == [emp.id]

    emp_client = TestClient(app)
    _login(emp_client, "cash", "pw-12345678")
    j = emp_client.get("/api/branches").json()
    assert [b["id"] for b in j["branches"]] == [civil] and "limit" not in j
    prod = _product(db, c)
    _move(client, main, civil, prod.id, 5)   # D38: stock is branch-wise, so the Civil branch needs its own units
    h = lambda b: {"X-Branch-Id": str(b)}
    body = {"items": [{"product_id": prod.id, "quantity": 1}]}
    assert emp_client.post("/api/sales", json=body, headers=h(main)).status_code == 403   # not assigned
    ok = emp_client.post("/api/sales", json=body, headers=h(civil))
    assert ok.status_code == 200
    assert db.query(Sale).filter_by(id=ok.json()["sale_id"]).one().branch_id == civil
    # without a header the first allowed branch is used
    ok2 = emp_client.post("/api/sales", json=body)
    db.expire_all()
    assert db.query(Sale).filter_by(id=ok2.json()["sale_id"]).one().branch_id == civil


def test_unassigned_employee_uses_default_branch_only(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["billing.create", "billing.view"], "cash")
    _login(client, "cash", "pw-12345678")
    main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
    prod = _product(db, c)
    r = client.post("/api/sales", json={"items": [{"product_id": prod.id, "quantity": 1}]})
    assert r.status_code == 200
    assert db.query(Sale).filter_by(id=r.json()["sale_id"]).one().branch_id == main


def test_sale_header_rejects_junk_foreign_and_inactive_branch(client, db, make_tenant):
    other_client, _ = make_tenant("Shop B", "ownerB")
    foreign = db.query(Branch).filter_by(client_id=other_client.id).one().id
    c, _ = make_tenant("Shop A", "ownerA")
    _set_limit(db, c, 3)
    _login(client, "ownerA")
    prod = _product(db, c)
    body = {"items": [{"product_id": prod.id, "quantity": 1}]}
    for bad in ("abc", str(foreign), "999999"):
        assert client.post("/api/sales", json=body, headers={"X-Branch-Id": bad}).status_code == 403
    inactive = client.post("/api/branches", json={"name": "Old", "code": "OLD"}).json()["id"]
    client.post(f"/api/branches/{inactive}/deactivate")
    r = client.post("/api/sales", json=body, headers={"X-Branch-Id": str(inactive)})
    assert r.status_code == 403
    db.expire_all()
    assert db.get(Product, prod.id).stock_qty == 10 and db.query(Sale).count() == 0   # nothing was billed


def test_sales_list_filters_by_branch_and_staff_sees_only_theirs(client, db, make_tenant):
    c, _ = make_tenant()
    _set_limit(db, c, 3)
    emp = _employee(db, c, ["billing.create", "billing.view"], "cash")
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    client.put(f"/api/branches/{civil}/users", json={"user_ids": [emp.id]})
    prod = _product(db, c, 50)
    _move(client, main, civil, prod.id, 20)
    body = {"items": [{"product_id": prod.id, "quantity": 1}]}
    s_main = client.post("/api/sales", json=body, headers={"X-Branch-Id": str(main)}).json()["sale_id"]
    s_civil = client.post("/api/sales", json=body, headers={"X-Branch-Id": str(civil)}).json()["sale_id"]
    assert {s["id"] for s in client.get("/api/sales").json()["sales"]} == {s_main, s_civil}
    assert {s["id"] for s in client.get("/api/sales", params={"branch_id": civil}).json()["sales"]} == {s_civil}

    emp_client = TestClient(app)
    _login(emp_client, "cash", "pw-12345678")
    assert {s["id"] for s in emp_client.get("/api/sales").json()["sales"]} == {s_civil}
    assert emp_client.get("/api/sales", params={"branch_id": main}).status_code == 403
    assert emp_client.get(f"/api/sales/{s_main}").status_code == 404
    assert emp_client.get(f"/api/sales/{s_civil}").status_code == 200


def test_branch_summary_counts_only_that_branch(client, db, make_tenant):
    c, _ = make_tenant()
    _set_limit(db, c, 2)
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    prod = _product(db, c, 50)
    _move(client, main, civil, prod.id, 20)
    body = {"items": [{"product_id": prod.id, "quantity": 2}]}
    client.post("/api/sales", json=body, headers={"X-Branch-Id": str(main)})
    client.post("/api/sales", json=body, headers={"X-Branch-Id": str(main)})
    client.post("/api/sales", json=body, headers={"X-Branch-Id": str(civil)})
    j = client.get(f"/api/branches/{main}/summary").json()
    assert j["all_time"]["bills"] == 2 and j["all_time"]["total"] == 40.0
    assert client.get(f"/api/branches/{civil}/summary").json()["all_time"]["bills"] == 1


# ── Super Admin ──────────────────────────────────────────────────────────────

def _sa(db):
    db.add(SuperAdmin(username="root", password_hash=hash_password(PW), is_active=True))
    db.commit()
    sa = TestClient(app)
    assert sa.post(f"{SA}/login", json={"username": "root", "password": PW}).status_code == 200
    return sa


def test_sa_branch_endpoints_need_super_admin(client, db, make_tenant):
    c, _ = make_tenant()
    for method, url in (("get", f"{SA}/clients/{c.id}/branches"), ("put", f"{SA}/clients/{c.id}/branch-limit")):
        assert getattr(client, method)(url).status_code == 403
    _login(client)   # a client session is not a Super Admin session either
    assert client.get(f"{SA}/clients/{c.id}/branches").status_code == 403


def test_sa_overview_limit_and_audit(db, make_tenant):
    c, _ = make_tenant()
    sa = _sa(db)
    j = sa.get(f"{SA}/clients/{c.id}/branches").json()
    assert j["total_branches"] == 1 and j["active_branches"] == 1
    assert j["limit"] == {"used": 1, "max": 1, "override": None, "plan_max": 1}
    r = sa.put(f"{SA}/clients/{c.id}/branch-limit", json={"max_branches": 4})
    assert r.status_code == 200 and r.json()["limit"]["max"] == 4
    assert db.query(PlatformAuditLog).filter_by(target_client_id=c.id, action="client.branch_limit").count() == 1
    assert sa.put(f"{SA}/clients/{c.id}/branch-limit", json={"max_branches": None}).json()["limit"]["max"] == 1
    for bad in (0, -1, 1001, "3", 2.5, True):
        assert sa.put(f"{SA}/clients/{c.id}/branch-limit", json={"max_branches": bad}).status_code == 400
    assert sa.put(f"{SA}/clients/{c.id}/branch-limit", json={}).status_code == 400
    assert sa.get(f"{SA}/clients/999999/branches").status_code == 404


def test_sa_cannot_lower_limit_below_active_branches(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    _set_limit(db, c, 3)
    client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"})
    client.post("/api/branches", json={"name": "Station Road", "code": "STN"})
    sa = _sa(db)
    assert sa.put(f"{SA}/clients/{c.id}/branch-limit", json={"max_branches": 2}).status_code == 400


def test_sa_activate_deactivate_respects_default_limit_and_tenant(client, db, make_tenant):
    c, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    _set_limit(db, c, 2)
    _login(client)
    extra = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
    sa = _sa(db)
    assert sa.post(f"{SA}/clients/{c.id}/branches/{main}/deactivate").status_code == 400
    assert sa.post(f"{SA}/clients/{c.id}/branches/{extra}/deactivate").status_code == 200
    assert sa.post(f"{SA}/clients/{c.id}/branches/{extra}/activate").status_code == 200
    # a branch id of another client under this client's URL is a plain 404
    foreign = db.query(Branch).filter_by(client_id=other.id).one().id
    assert sa.post(f"{SA}/clients/{c.id}/branches/{foreign}/deactivate").status_code == 404
    assert db.query(PlatformAuditLog).filter_by(target_client_id=c.id, action="branch.deactivate").count() == 1
