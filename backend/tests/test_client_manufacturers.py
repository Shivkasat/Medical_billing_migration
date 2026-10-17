"""
Phase 3 - manufacturers router (app/routers/manufacturers.py), Config section B2 / decision D31.

There is NO Flask original: this is a new feature modelled on suppliers (tests/test_client_suppliers.py). The rules
below come from the router's own docstring (Config plan F1 / F2 / Q4) and PROJECT_DOCS section 5.18:

  * list ordered by code, optional `q` over code / name / contact person; reads need no permission code
  * `code` is stored UPPER-case, trimmed, unique per shop -> 400 "Manufacturer code already exists."
  * `code` + `name` required (code is checked first); too-long values are a 400, never a DB error
  * unknown / other shop's id -> 404 "Manufacturer not found." (also on delete, D14 style)
  * POST `inventory.add`, PUT `inventory.edit`, DELETE `inventory.delete` (NOT the supplier.* permissions)
  * audit rows `manufacturer.edit` / `manufacturer.delete` are added BEFORE the single commit (D20 pattern);
    create writes none (same as suppliers / products)
  * editing / deleting a manufacturer never touches products.mfg_code / purchases.mfg_code (plain strings, no FK)

Tests marked [D20] cover the audit-before-commit rule; [race] cover the IntegrityError branch (two requests with the
same code at once) by switching the pre-check off, so the unique constraint is the only guard left.

Uses the real app (`client` fixture), not the probe. NOTE: written in a sandbox that has no pytest / fastapi /
sqlalchemy - run it on your machine first (`pytest tests/test_client_manufacturers.py -q`).
"""
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.auth import hash_password
from app.main import app
from app.models.business import Manufacturer, Product, Purchase
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"

SHAPE = {"id", "code", "name", "contact_person", "mobile", "address", "gst_number", "notes", "created_at"}
READONLY = "Subscription expired or account suspended. Read-only mode."
DUPLICATE = "Manufacturer code already exists."
NOT_FOUND = {"success": False, "error": "Manufacturer not found."}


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


def _mfr(db, client_id, code="ALK", name="Alkem Laboratories", **kw):
    m = Manufacturer(client_id=client_id, code=code, name=name, **kw)
    db.add(m)
    db.commit()
    return m.id


def _get(db, mid):
    db.expire_all()   # the API wrote through another session - never read a stale identity-map copy
    return db.get(Manufacturer, mid)


def _codes(r):
    return [m["code"] for m in r.json()["manufacturers"]]


def _body(**kw):
    """A valid manufacturer body (code + name only), overridable per test."""
    base = {"code": "ALK", "name": "Alkem Laboratories"}
    base.update(kw)
    return base


def _audit(db, action):
    db.expire_all()
    return db.query(AuditLog).filter_by(action=action).all()


# -- login required on every route -------------------------------------------------------------------------------

def test_every_route_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    denied = {"success": False, "error": "Access Denied"}
    for r in (
        client.get("/api/manufacturers"),
        client.get(f"/api/manufacturers/{mid}"),
        client.post("/api/manufacturers", json=_body(code="NEW")),
        client.put(f"/api/manufacturers/{mid}", json=_body(name="X")),
        client.delete(f"/api/manufacturers/{mid}"),
    ):
        assert r.status_code == 403 and r.json() == denied
    assert _get(db, mid).name == "Alkem Laboratories"
    assert db.query(Manufacturer).count() == 1


# -- GET list ----------------------------------------------------------------------------------------------------

def test_list_is_empty_for_a_new_shop(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/manufacturers")
    assert r.status_code == 200 and r.json() == {"success": True, "manufacturers": []}


def test_list_returns_the_documented_shape(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem Laboratories", contact_person="Ravi", mobile="9876543210",
               address="Mumbai", gst_number="27ABCDE1234F1Z5", notes="net 30")
    _login(client)
    r = client.get("/api/manufacturers")
    assert r.status_code == 200 and set(r.json()) == {"success", "manufacturers"}
    row = r.json()["manufacturers"][0]
    assert set(row) == SHAPE
    assert (row["id"], row["code"], row["name"], row["contact_person"], row["mobile"], row["address"],
            row["gst_number"], row["notes"]) == \
        (mid, "ALK", "Alkem Laboratories", "Ravi", "9876543210", "Mumbai", "27ABCDE1234F1Z5", "net 30")
    assert isinstance(row["created_at"], str)
    datetime.fromisoformat(row["created_at"])   # ISO-8601


def test_list_is_ordered_by_code_not_by_id(client, db, make_tenant):
    """It feeds dropdowns, so it is alphabetical by code (suppliers / products are newest-first)."""
    c, _ = make_tenant()
    _mfr(db, c.id, "ZED", "Zed Pharma")
    _mfr(db, c.id, "ALK", "Alkem")
    _mfr(db, c.id, "MAN", "Mankind")
    _login(client)
    assert _codes(client.get("/api/manufacturers")) == ["ALK", "MAN", "ZED"]


def test_list_search_matches_code_name_and_contact_case_insensitively(client, db, make_tenant):
    c, _ = make_tenant()
    _mfr(db, c.id, "ALK", "Alkem Laboratories", contact_person="Anil Kumar")
    _mfr(db, c.id, "MAN", "Mankind Pharma", contact_person="Sunita")
    _mfr(db, c.id, "ZED", "Zed Remedies", contact_person="Raj")
    _login(client)
    assert _codes(client.get("/api/manufacturers", params={"q": "alk"})) == ["ALK"]          # code
    assert _codes(client.get("/api/manufacturers", params={"q": "PHARMA"})) == ["MAN"]       # name
    assert _codes(client.get("/api/manufacturers", params={"q": "anil"})) == ["ALK"]         # contact_person
    assert _codes(client.get("/api/manufacturers", params={"q": "zzz-no-match"})) == []


def test_list_search_trims_and_blank_q_means_all(client, db, make_tenant):
    c, _ = make_tenant()
    _mfr(db, c.id, "ALK", "Alkem")
    _mfr(db, c.id, "MAN", "Mankind")
    _login(client)
    assert _codes(client.get("/api/manufacturers", params={"q": "  alk  "})) == ["ALK"]
    assert _codes(client.get("/api/manufacturers", params={"q": "   "})) == ["ALK", "MAN"]
    assert _codes(client.get("/api/manufacturers", params={"q": ""})) == ["ALK", "MAN"]


def test_list_and_get_need_no_permission_even_for_an_employee_with_none(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    _employee(db, c, [])
    _login(client, "emp", "pw-12345678")
    assert client.get("/api/manufacturers").status_code == 200
    assert client.get(f"/api/manufacturers/{mid}").status_code == 200


def test_list_only_shows_this_shops_manufacturers(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _mfr(db, a.id, "ALK", "A-only")
    _mfr(db, b.id, "BBB", "B-only")
    _login(client, "ownerA")
    assert _codes(client.get("/api/manufacturers")) == ["ALK"]
    assert _codes(client.get("/api/manufacturers", params={"q": "B-only"})) == []


# -- GET one -----------------------------------------------------------------------------------------------------

def test_get_one_returns_the_manufacturer(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem", notes="n")
    _login(client)
    r = client.get(f"/api/manufacturers/{mid}")
    assert r.status_code == 200 and set(r.json()) == {"success", "manufacturer"}
    got = r.json()["manufacturer"]
    assert set(got) == SHAPE
    assert (got["id"], got["code"], got["name"], got["notes"]) == (mid, "ALK", "Alkem", "n")


def test_get_unknown_id_is_404(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/manufacturers/99999")
    assert r.status_code == 404 and r.json() == NOT_FOUND


def test_get_another_shops_manufacturer_is_404(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_mid = _mfr(db, b.id, "BBB", "B-only")
    _login(client, "ownerA")
    r = client.get(f"/api/manufacturers/{b_mid}")
    assert r.status_code == 404 and r.json() == NOT_FOUND


def test_non_numeric_id_is_a_plain_404(client, make_tenant):
    make_tenant()
    _login(client)
    for method in ("get", "put", "delete"):
        r = getattr(client, method)("/api/manufacturers/abc")
        assert r.status_code == 404, method
        assert r.json()["success"] is False


# -- POST create -------------------------------------------------------------------------------------------------

def test_create_saves_a_row_for_this_shop_and_returns_its_id(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json={
        "code": "ALK", "name": "Alkem Laboratories", "contact_person": "Ravi", "mobile": "9876543210",
        "address": "Mumbai", "gst_number": "27ABCDE1234F1Z5", "notes": "net 30"})
    assert r.status_code == 200 and r.json()["success"] is True and set(r.json()) == {"success", "id"}
    m = _get(db, r.json()["id"])
    assert m.client_id == c.id
    assert (m.code, m.name, m.contact_person, m.mobile, m.address, m.gst_number, m.notes) == \
        ("ALK", "Alkem Laboratories", "Ravi", "9876543210", "Mumbai", "27ABCDE1234F1Z5", "net 30")
    assert m.created_at is not None
    assert client.get(f"/api/manufacturers/{m.id}").json()["manufacturer"]["code"] == "ALK"


def test_create_stores_the_code_upper_case_and_strips_whitespace(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json={
        "code": "  alk  ", "name": "  Alkem  ", "contact_person": " Ravi ", "mobile": " 98 ", "gst_number": " G1 "})
    assert r.status_code == 200
    m = _get(db, r.json()["id"])
    assert (m.code, m.name, m.contact_person, m.mobile, m.gst_number) == ("ALK", "Alkem", "Ravi", "98", "G1")


def test_create_without_optional_fields_stores_empty_strings(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json={"code": "x1", "name": "Only Required"})
    assert r.status_code == 200
    m = _get(db, r.json()["id"])
    assert (m.contact_person, m.mobile, m.address, m.gst_number, m.notes) == ("", "", "", "", "")


def test_create_accepts_a_non_string_code_by_converting_it(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json={"code": 123, "name": 456})
    assert r.status_code == 200
    m = _get(db, r.json()["id"])
    assert (m.code, m.name) == ("123", "456")


def test_create_duplicate_code_is_400_whatever_the_case_or_spacing(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    assert client.post("/api/manufacturers", json=_body()).status_code == 200
    for dup in ("ALK", "alk", "Alk", "  alk "):
        r = client.post("/api/manufacturers", json=_body(code=dup, name="Another"))
        assert r.status_code == 400, dup
        assert r.json() == {"success": False, "error": DUPLICATE}
    assert db.query(Manufacturer).filter_by(client_id=c.id).count() == 1


def test_two_shops_can_use_the_same_code(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        assert ca.post("/api/manufacturers", json=_body()).status_code == 200
        assert cb.post("/api/manufacturers", json=_body()).status_code == 200
        assert ca.post("/api/manufacturers", json=_body()).status_code == 400   # still unique inside one shop
    assert db.query(Manufacturer).filter_by(client_id=a.id).count() == 1
    assert db.query(Manufacturer).filter_by(client_id=b.id).count() == 1


@pytest.mark.parametrize("body, message", [
    ({"name": "No Code"}, "Manufacturer code is required."),
    ({"code": "", "name": "Blank Code"}, "Manufacturer code is required."),
    ({"code": "   ", "name": "Spaces Code"}, "Manufacturer code is required."),
    ({"code": None, "name": "Null Code"}, "Manufacturer code is required."),
    ({"code": "ALK"}, "Manufacturer name is required."),
    ({"code": "ALK", "name": "   "}, "Manufacturer name is required."),
    ({"code": "ALK", "name": None}, "Manufacturer name is required."),
    ({}, "Manufacturer code is required."),   # both missing: the code is checked first
])
def test_create_requires_code_and_name(client, db, make_tenant, body, message):
    make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json=body)
    assert r.status_code == 400 and r.json() == {"success": False, "error": message}
    assert db.query(Manufacturer).count() == 0


def test_create_with_a_malformed_or_non_object_body_is_the_required_code_400(client, db, make_tenant):
    make_tenant()
    _login(client)
    for kwargs in ({"content": b"not json"}, {"json": ["ALK", "Alkem"]}, {"json": "ALK"}, {}):
        r = client.post("/api/manufacturers", **kwargs)
        assert r.status_code == 400, kwargs
        assert r.json() == {"success": False, "error": "Manufacturer code is required."}
    assert db.query(Manufacturer).count() == 0


@pytest.mark.parametrize("field, limit, label", [
    ("code", 40, "Code"), ("name", 200, "Name"), ("contact_person", 120, "Contact person"),
    ("mobile", 20, "Mobile"), ("gst_number", 30, "GST number"),
])
def test_create_too_long_value_is_400_but_the_exact_limit_is_fine(client, db, make_tenant, field, limit, label):
    make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json=_body(**{field: "A" * (limit + 1)}))
    assert r.status_code == 400
    assert r.json() == {"success": False, "error": f"{label} is too long (max {limit} characters)."}
    assert db.query(Manufacturer).count() == 0
    ok = client.post("/api/manufacturers", json=_body(**{field: "A" * limit}))
    assert ok.status_code == 200
    assert len(getattr(_get(db, ok.json()["id"]), field)) == limit   # stored whole, never cut


def test_create_allows_long_address_and_notes(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/manufacturers", json=_body(address="x" * 5000, notes="y" * 5000))
    assert r.status_code == 200
    m = _get(db, r.json()["id"])
    assert (len(m.address), len(m.notes)) == (5000, 5000)


def test_create_ignores_client_id_and_id_in_the_body(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _login(client, "ownerA")
    r = client.post("/api/manufacturers", json=_body(client_id=b.id, id=424242))
    assert r.status_code == 200 and r.json()["id"] != 424242
    assert _get(db, r.json()["id"]).client_id == a.id
    assert db.query(Manufacturer).filter_by(client_id=b.id).count() == 0


def test_create_writes_no_audit_row_like_suppliers_and_products(client, db, make_tenant):
    make_tenant()
    _login(client)
    assert client.post("/api/manufacturers", json=_body()).status_code == 200
    assert db.query(AuditLog).filter(AuditLog.action.like("manufacturer.%")).count() == 0


def test_create_race_on_the_unique_code_is_a_400_not_a_500_race(client, db, make_tenant, monkeypatch):
    """Two requests with the same code at once: the pre-check passes for both, the unique constraint stops the second."""
    c, _ = make_tenant()
    _mfr(db, c.id, "ALK", "First")
    _login(client)
    monkeypatch.setattr("app.routers.manufacturers._code_taken", lambda *a, **k: False)   # the pre-check misses it
    r = client.post("/api/manufacturers", json=_body(name="Second"))
    assert r.status_code == 400 and r.json() == {"success": False, "error": DUPLICATE}
    rows = db.query(Manufacturer).filter_by(client_id=c.id).all()
    assert [(m.code, m.name) for m in rows] == [("ALK", "First")]


# -- POST: who may create ----------------------------------------------------------------------------------------

def test_employee_without_inventory_add_cannot_create(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["inventory.view", "inventory.edit", "inventory.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/manufacturers", json=_body())
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.add"}
    assert db.query(Manufacturer).count() == 0


def test_employee_with_inventory_add_can_create(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["inventory.add"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/manufacturers", json=_body())
    assert r.status_code == 200
    assert _get(db, r.json()["id"]).client_id == c.id


def test_supplier_permissions_do_not_open_the_manufacturer_writes(client, db, make_tenant):
    """Manufacturers sit behind inventory.*; the supplier.* permissions (Stockists pane) are a different gate."""
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    _employee(db, c, ["supplier.view", "supplier.create", "supplier.edit", "supplier.delete"])
    _login(client, "emp", "pw-12345678")
    r1 = client.post("/api/manufacturers", json=_body(code="NEW"))
    r2 = client.put(f"/api/manufacturers/{mid}", json=_body(name="Changed"))
    r3 = client.delete(f"/api/manufacturers/{mid}")
    assert [r.status_code for r in (r1, r2, r3)] == [403, 403, 403]
    assert [r.json()["error"] for r in (r1, r2, r3)] == [
        "Missing permission: inventory.add", "Missing permission: inventory.edit", "Missing permission: inventory.delete"]
    assert _get(db, mid).name == "Alkem Laboratories" and db.query(Manufacturer).count() == 1


# -- PUT update --------------------------------------------------------------------------------------------------

def test_update_replaces_every_field_and_logs_audit_D20(client, db, make_tenant):
    c, owner = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Old Name", contact_person="Old C", mobile="1", address="Old A",
               gst_number="G0", notes="old")
    _login(client)
    r = client.put(f"/api/manufacturers/{mid}", json={
        "code": "alk", "name": "  New Name ", "contact_person": "New C", "mobile": "2", "address": "New A",
        "gst_number": "G1", "notes": "new"})
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Manufacturer updated."}
    m = _get(db, mid)
    assert (m.code, m.name, m.contact_person, m.mobile, m.address, m.gst_number, m.notes) == \
        ("ALK", "New Name", "New C", "2", "New A", "G1", "new")
    rows = _audit(db, "manufacturer.edit")   # [D20] really committed
    assert len(rows) == 1
    assert (rows[0].client_id, rows[0].user_id, rows[0].user_label) == (c.id, owner.id, owner.name)
    assert rows[0].details == f"Updated manufacturer 'ALK' (id={mid})"
    assert client.get(f"/api/manufacturers/{mid}").json()["manufacturer"]["name"] == "New Name"


def test_update_is_a_full_replace_omitted_optional_fields_become_empty(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem", contact_person="Ravi", mobile="9", address="A", gst_number="G", notes="N")
    _login(client)
    assert client.put(f"/api/manufacturers/{mid}", json={"code": "ALK", "name": "Alkem 2"}).status_code == 200
    m = _get(db, mid)
    assert m.name == "Alkem 2"
    assert (m.contact_person, m.mobile, m.address, m.gst_number, m.notes) == ("", "", "", "", "")


def test_update_the_code_is_allowed_upper_cased_and_the_audit_names_the_old_one(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    _login(client)
    r = client.put(f"/api/manufacturers/{mid}", json=_body(code=" alkm "))
    assert r.status_code == 200
    assert _get(db, mid).code == "ALKM"
    rows = _audit(db, "manufacturer.edit")
    assert [x.details for x in rows] == [f"Updated manufacturer 'ALKM' (id={mid}), code changed from 'ALK'"]


def test_update_keeping_the_same_code_is_not_a_duplicate(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    _login(client)
    for code in ("ALK", "alk", " Alk "):
        r = client.put(f"/api/manufacturers/{mid}", json=_body(code=code, name="Renamed"))
        assert r.status_code == 200, code
    m = _get(db, mid)
    assert (m.code, m.name) == ("ALK", "Renamed")
    assert all("code changed" not in x.details for x in _audit(db, "manufacturer.edit"))


def test_update_to_another_manufacturers_code_is_400_and_changes_nothing(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    _mfr(db, c.id, "MAN", "Mankind")
    _login(client)
    for code in ("MAN", "man"):
        r = client.put(f"/api/manufacturers/{mid}", json=_body(code=code, name="Hijack"))
        assert r.status_code == 400 and r.json() == {"success": False, "error": DUPLICATE}
    m = _get(db, mid)
    assert (m.code, m.name) == ("ALK", "Alkem")
    assert _audit(db, "manufacturer.edit") == []


def test_update_may_use_a_code_that_exists_only_in_another_shop(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    mid = _mfr(db, a.id, "ALK", "Alkem")
    _mfr(db, b.id, "ZED", "B's Zed")
    _login(client, "ownerA")
    assert client.put(f"/api/manufacturers/{mid}", json=_body(code="ZED")).status_code == 200
    assert _get(db, mid).code == "ZED"


def test_update_race_on_the_unique_code_is_a_400_and_rolls_the_audit_row_back_race(client, db, make_tenant, monkeypatch):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    _mfr(db, c.id, "MAN", "Mankind")
    _login(client)
    monkeypatch.setattr("app.routers.manufacturers._code_taken", lambda *a, **k: False)
    r = client.put(f"/api/manufacturers/{mid}", json=_body(code="MAN", name="Hijack"))
    assert r.status_code == 400 and r.json() == {"success": False, "error": DUPLICATE}
    m = _get(db, mid)
    assert (m.code, m.name) == ("ALK", "Alkem")
    assert _audit(db, "manufacturer.edit") == []   # nothing half-saved


def test_update_with_an_invalid_body_is_400_changes_nothing_and_logs_nothing(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem", notes="keep")
    _login(client)
    for body, message in (
        ({"code": "", "name": "X"}, "Manufacturer code is required."),
        ({"code": "ALK", "name": ""}, "Manufacturer name is required."),
        ({"code": "A" * 41, "name": "X"}, "Code is too long (max 40 characters)."),
        ({"code": "ALK", "name": "X", "mobile": "9" * 21}, "Mobile is too long (max 20 characters)."),
    ):
        r = client.put(f"/api/manufacturers/{mid}", json=body)
        assert r.status_code == 400 and r.json() == {"success": False, "error": message}
    m = _get(db, mid)
    assert (m.code, m.name, m.notes) == ("ALK", "Alkem", "keep")
    assert _audit(db, "manufacturer.edit") == []


def test_update_validates_before_the_id_lookup_so_bad_body_plus_unknown_id_is_400(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.put("/api/manufacturers/99999", json={"code": "", "name": ""})
    assert r.status_code == 400 and r.json()["error"] == "Manufacturer code is required."


def test_update_unknown_id_is_404_and_logs_nothing(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.put("/api/manufacturers/99999", json=_body())
    assert r.status_code == 404 and r.json() == NOT_FOUND
    assert _audit(db, "manufacturer.edit") == []


def test_update_another_shops_manufacturer_is_404_and_leaves_it_untouched(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_mid = _mfr(db, b.id, "BBB", "B-only")
    _login(client, "ownerA")
    r = client.put(f"/api/manufacturers/{b_mid}", json=_body(code="HACK", name="Hacked"))
    assert r.status_code == 404 and r.json() == NOT_FOUND
    m = _get(db, b_mid)
    assert (m.client_id, m.code, m.name) == (b.id, "BBB", "B-only")
    assert _audit(db, "manufacturer.edit") == []


def test_update_cannot_move_a_manufacturer_to_another_shop_or_change_its_id(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    mid = _mfr(db, a.id, "ALK", "Alkem")
    _login(client, "ownerA")
    assert client.put(f"/api/manufacturers/{mid}", json=_body(client_id=b.id, id=777)).status_code == 200
    m = _get(db, mid)
    assert (m.id, m.client_id) == (mid, a.id)


def test_changing_a_code_does_not_rewrite_products_or_purchases(client, db, make_tenant):
    """products.mfg_code / purchases.mfg_code are plain strings with no foreign key (Config plan F2)."""
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    db.add(Product(client_id=c.id, name="Dolo 650", mfg_code="ALK"))
    db.add(Purchase(client_id=c.id, product_name="Dolo 650", quantity=1, mfg_code="ALK"))
    db.commit()
    _login(client)
    assert client.put(f"/api/manufacturers/{mid}", json=_body(code="ALKM")).status_code == 200
    db.expire_all()
    assert db.query(Product).one().mfg_code == "ALK"
    assert db.query(Purchase).one().mfg_code == "ALK"


def test_employee_without_inventory_edit_cannot_update(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    _employee(db, c, ["inventory.view", "inventory.add", "inventory.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.put(f"/api/manufacturers/{mid}", json=_body(name="Should Not Change"))
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.edit"}
    assert _get(db, mid).name == "Alkem Laboratories"
    assert _audit(db, "manufacturer.edit") == []


def test_employee_with_inventory_edit_can_update_and_the_audit_names_them(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    emp = _employee(db, c, ["inventory.edit"])
    _login(client, "emp", "pw-12345678")
    assert client.put(f"/api/manufacturers/{mid}", json=_body(name="By Emp")).status_code == 200
    assert _get(db, mid).name == "By Emp"
    rows = _audit(db, "manufacturer.edit")
    assert len(rows) == 1 and (rows[0].user_id, rows[0].user_label) == (emp.id, "Emp")


# -- DELETE ------------------------------------------------------------------------------------------------------

def test_delete_removes_only_that_row_and_logs_audit_D20(client, db, make_tenant):
    c, owner = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Doomed")
    keep = _mfr(db, c.id, "MAN", "Survivor")
    _login(client)
    r = client.delete(f"/api/manufacturers/{mid}")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Manufacturer deleted."}
    assert _get(db, mid) is None and _get(db, keep) is not None
    rows = _audit(db, "manufacturer.delete")   # [D20] really committed
    assert len(rows) == 1
    assert (rows[0].client_id, rows[0].user_id, rows[0].user_label) == (c.id, owner.id, owner.name)
    assert rows[0].details == f"Deleted manufacturer 'ALK' (id={mid})"
    assert client.get(f"/api/manufacturers/{mid}").status_code == 404


def test_delete_leaves_products_and_purchases_that_carry_the_code(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    db.add(Product(client_id=c.id, name="Dolo 650", mfg_code="ALK"))
    db.add(Purchase(client_id=c.id, product_name="Dolo 650", quantity=1, mfg_code="ALK"))
    db.commit()
    _login(client)
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 200
    db.expire_all()
    assert db.query(Product).one().mfg_code == "ALK"
    assert db.query(Purchase).one().mfg_code == "ALK"


def test_a_deleted_code_can_be_created_again(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Alkem")
    _login(client)
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 200
    assert client.post("/api/manufacturers", json=_body()).status_code == 200


def test_delete_unknown_id_is_404_and_logs_nothing(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.delete("/api/manufacturers/99999")
    assert r.status_code == 404 and r.json() == NOT_FOUND
    assert _audit(db, "manufacturer.delete") == []


def test_delete_another_shops_manufacturer_is_404_and_deletes_nothing(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_mid = _mfr(db, b.id, "BBB", "B-only")
    _login(client, "ownerA")
    r = client.delete(f"/api/manufacturers/{b_mid}")
    assert r.status_code == 404 and r.json() == NOT_FOUND
    assert _get(db, b_mid) is not None
    assert _audit(db, "manufacturer.delete") == []


def test_delete_twice_is_200_then_404_and_audits_once(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    _login(client)
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 200
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 404
    assert len(_audit(db, "manufacturer.delete")) == 1


def test_employee_without_inventory_delete_cannot_delete(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    _employee(db, c, ["inventory.view", "inventory.add", "inventory.edit"])
    _login(client, "emp", "pw-12345678")
    r = client.delete(f"/api/manufacturers/{mid}")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.delete"}
    assert _get(db, mid) is not None
    assert _audit(db, "manufacturer.delete") == []


def test_employee_with_inventory_delete_can_delete(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id)
    _employee(db, c, ["inventory.delete"])
    _login(client, "emp", "pw-12345678")
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 200
    assert _get(db, mid) is None


# -- database rule behind the API --------------------------------------------------------------------------------

def test_the_unique_code_per_shop_is_enforced_by_the_database_too(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _mfr(db, a.id, "ALK", "A's Alkem")
    _mfr(db, b.id, "ALK", "B's Alkem")   # another shop: fine
    with pytest.raises(IntegrityError):
        _mfr(db, a.id, "ALK", "Duplicate in A")
    db.rollback()
    assert db.query(Manufacturer).count() == 2


# -- backup / restore: manufacturers are NOT part of it (A104, decided default in Phase 3) ------------------------

def test_backup_export_does_not_contain_manufacturers_A104(client, db, make_tenant):
    c, _ = make_tenant()
    _mfr(db, c.id, "ALK", "Alkem")
    _login(client)
    r = client.get("/api/backup/export")
    assert r.status_code == 200
    assert "manufacturers" not in r.json()


def test_backup_import_neither_wipes_nor_restores_manufacturers_A104(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _mfr(db, a.id, "ALK", "Alkem")
    _mfr(db, b.id, "BBB", "B-only")
    _login(client, "ownerA")
    r = client.post("/api/backup/import", json={"products": [{"name": "New medicine"}], "manufacturers": [{"code": "ZZZ", "name": "Ignored"}]})
    assert r.status_code == 200
    assert _codes(client.get("/api/manufacturers")) == ["ALK"]   # not wiped, and the file's "manufacturers" is ignored
    db.expire_all()
    assert db.query(Manufacturer).count() == 2


# -- read-only (expired / suspended) -----------------------------------------------------------------------------

def test_expired_tenant_can_read_but_not_write(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Frozen")
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/manufacturers").status_code == 200
    assert client.get(f"/api/manufacturers/{mid}").status_code == 200
    for r in (
        client.post("/api/manufacturers", json=_body(code="NEW")),
        client.put(f"/api/manufacturers/{mid}", json=_body(name="Changed")),
        client.delete(f"/api/manufacturers/{mid}"),
    ):
        assert r.status_code == 403 and r.json()["error"] == READONLY
    assert _codes(client.get("/api/manufacturers")) == ["ALK"]
    assert _get(db, mid).name == "Frozen"
    assert db.query(AuditLog).filter(AuditLog.action.like("manufacturer.%")).count() == 0


def test_suspended_tenant_cannot_write(client, db, make_tenant):
    c, _ = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Frozen")
    _login(client)
    c.status = "suspended"
    db.commit()
    assert client.post("/api/manufacturers", json=_body(code="NEW")).status_code == 403
    assert client.put(f"/api/manufacturers/{mid}", json=_body(name="Changed")).status_code == 403
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 403
    assert _get(db, mid).name == "Frozen"


# -- tenant isolation, end to end --------------------------------------------------------------------------------

def test_two_shops_never_see_or_change_each_others_manufacturers(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        a_mid = ca.post("/api/manufacturers", json=_body(code="AAA", name="Only A")).json()["id"]
        b_mid = cb.post("/api/manufacturers", json=_body(code="BBB", name="Only B")).json()["id"]
        assert _codes(ca.get("/api/manufacturers")) == ["AAA"]
        assert _codes(cb.get("/api/manufacturers")) == ["BBB"]
        assert ca.get(f"/api/manufacturers/{b_mid}").status_code == 404
        assert cb.put(f"/api/manufacturers/{a_mid}", json=_body(code="X", name="X")).status_code == 404
        assert cb.delete(f"/api/manufacturers/{a_mid}").status_code == 404
        assert _codes(ca.get("/api/manufacturers")) == ["AAA"]
    assert _get(db, a_mid).client_id == a.id and _get(db, b_mid).client_id == b.id


# -- audit in support mode [D20] ---------------------------------------------------------------------------------

def test_audit_rows_in_support_mode_name_the_real_actor_D20(client, db, make_tenant):
    c, owner = make_tenant()
    mid = _mfr(db, c.id, "ALK", "Via support")
    db.add(SupportHandoff(token="tok-mfr", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-mfr", follow_redirects=False).status_code == 302
    assert client.put(f"/api/manufacturers/{mid}", json=_body(name="Edited")).status_code == 200
    assert client.delete(f"/api/manufacturers/{mid}").status_code == 200
    expected = f"{owner.name} (via Support Mode \u2014 Super Admin 'root')"
    rows = db.query(AuditLog).filter(AuditLog.action.like("manufacturer.%")).all()
    assert sorted(r.action for r in rows) == ["manufacturer.delete", "manufacturer.edit"]
    assert all(r.user_label == expected for r in rows)
