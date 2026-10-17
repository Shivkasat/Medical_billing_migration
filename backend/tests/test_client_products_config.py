"""
Phase 3 - the NEW parts of the products router (Config section B3 / decision D31): app/routers/products.py.

Existing coverage stays where it is (tests/test_client_products.py, 64 tests, passed on the user's machine). This file
adds only what Phase 1 introduced, written from the router docstring and PROJECT_DOCS section 5.7b:

  * `pack_size` / `mfg_code` / `hsn_code` on POST and PUT: applied ONLY when the key is in the body (blank / null clears
    the column), cut to 40 / 40 / 20, `mfg_code` stored as typed (NOT upper-cased); never part of `_validate_product`,
    so the Inventory page's PUT (which never sends them) leaves them alone
  * 400 "Medicine already exists." - only on CREATE and on a RENAME that changes the name (ignoring case); a name is
    compared trimmed + case-insensitive; old duplicate rows stay editable; no DB constraint, other shops are unaffected
  * POST /api/products/import-codes (`inventory.add`): distinct non-blank mfg_code of this shop's products + purchases
    -> manufacturers rows (code UPPER, name = code, at most 40 chars); existing codes are skipped

NOTE: written in a sandbox that has no pytest / fastapi / sqlalchemy - run it on your machine first
(`pytest tests/test_client_products_config.py -q`).
"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.business import Manufacturer, Product, Purchase
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
READONLY = "Subscription expired or account suspended. Read-only mode."
EXISTS = {"success": False, "error": "Medicine already exists."}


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


def _product(db, client_id, name="Dolo 650", **kw):
    p = Product(client_id=client_id, name=name, **kw)
    db.add(p)
    db.commit()
    return p.id


def _purchase(db, client_id, mfg_code, product_name="Some medicine"):
    db.add(Purchase(client_id=client_id, product_name=product_name, quantity=1, mfg_code=mfg_code))
    db.commit()


def _get(db, pid):
    db.expire_all()   # the API wrote through another session - never read a stale identity-map copy
    return db.get(Product, pid)


def _body(**kw):
    """A valid product body (the legacy tests' minimum), overridable per test."""
    base = {"name": "Boat Speaker", "selling_price": 2999, "purchase_price": 2200, "stock_qty": 12}
    base.update(kw)
    return base


def _mfr_codes(db, client_id):
    db.expire_all()
    return sorted(m.code for m in db.query(Manufacturer).filter_by(client_id=client_id).all())


# == POST: pack_size / mfg_code / hsn_code ===========================================================================

def test_create_stores_the_three_medical_fields_when_they_are_sent(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(name="Dolo 650", pack_size="15 tab", mfg_code="alph", hsn_code="3004"))
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert (p.client_id, p.pack_size, p.mfg_code, p.hsn_code) == (c.id, "15 tab", "alph", "3004")
    got = client.get(f"/api/products/{p.id}").json()["product"]
    assert (got["pack_size"], got["mfg_code"], got["hsn_code"]) == ("15 tab", "alph", "3004")


def test_create_without_the_keys_stores_null(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body())
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert (p.pack_size, p.mfg_code, p.hsn_code) == (None, None, None)


def test_create_blank_or_null_values_are_stored_as_null(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(pack_size="   ", mfg_code=None, hsn_code=""))
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert (p.pack_size, p.mfg_code, p.hsn_code) == (None, None, None)


def test_create_mfg_code_is_stored_as_typed_not_upper_cased(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(mfg_code="  Alph  "))
    assert _get(db, r.json()["id"]).mfg_code == "Alph"   # stripped, case kept (the React screens send UPPER themselves)


def test_create_strips_first_then_cuts_to_40_40_20(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(pack_size="P" * 60, mfg_code="  " + "m" * 45, hsn_code="H" * 30))
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert (p.pack_size, p.mfg_code, p.hsn_code) == ("P" * 40, "m" * 40, "H" * 20)


def test_create_converts_a_number_to_text(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(hsn_code=3004, pack_size=10))
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert (p.hsn_code, p.pack_size) == ("3004", "10")


def test_create_with_an_invalid_body_saves_nothing_even_when_medical_fields_are_sent(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(name="", pack_size="15 tab"))
    assert r.status_code == 400 and r.json() == {"success": False, "error": "Product name is required."}
    assert db.query(Product).count() == 0


# == PUT: pack_size / mfg_code / hsn_code ============================================================================

@pytest.mark.parametrize("key, new", [("pack_size", "15 tab"), ("mfg_code", "MAN"), ("hsn_code", "3005")])
def test_update_changes_only_the_medical_keys_that_are_in_the_body(client, db, make_tenant, key, new):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Dolo 650", pack_size="10x10", mfg_code="ALPH", hsn_code="3004")
    _login(client)
    r = client.put(f"/api/products/{pid}", json=_body(name="Dolo 650", **{key: new}))
    assert r.status_code == 200
    expected = {"pack_size": "10x10", "mfg_code": "ALPH", "hsn_code": "3004"}
    expected[key] = new
    p = _get(db, pid)
    assert (p.pack_size, p.mfg_code, p.hsn_code) == (expected["pack_size"], expected["mfg_code"], expected["hsn_code"])


def test_update_without_any_of_the_keys_leaves_all_three_alone_like_the_inventory_page(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Dolo 650", pack_size="10x10", mfg_code="ALPH", hsn_code="3004",
                   latest_batch_no="B1", latest_expiry_date=date(2027, 1, 31))
    _login(client)
    r = client.put(f"/api/products/{pid}", json=_body(name="Dolo 650", selling_price=55))
    assert r.status_code == 200
    p = _get(db, pid)
    assert p.selling_price == 55
    assert (p.pack_size, p.mfg_code, p.hsn_code) == ("10x10", "ALPH", "3004")
    assert (p.latest_batch_no, p.latest_expiry_date) == ("B1", date(2027, 1, 31))


def test_update_blank_or_null_value_clears_the_column(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Dolo 650", pack_size="10x10", mfg_code="ALPH", hsn_code="3004")
    _login(client)
    r = client.put(f"/api/products/{pid}", json=_body(name="Dolo 650", pack_size="", mfg_code=None, hsn_code="  "))
    assert r.status_code == 200
    p = _get(db, pid)
    assert (p.pack_size, p.mfg_code, p.hsn_code) == (None, None, None)


def test_update_strips_cuts_and_keeps_the_case_of_mfg_code(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Dolo 650")
    _login(client)
    r = client.put(f"/api/products/{pid}", json=_body(name="Dolo 650", pack_size="P" * 60,
                                                      mfg_code="  alph ", hsn_code="H" * 30))
    assert r.status_code == 200
    p = _get(db, pid)
    assert (p.pack_size, p.mfg_code, p.hsn_code) == ("P" * 40, "alph", "H" * 20)


def test_update_with_an_invalid_body_does_not_apply_the_medical_fields(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Dolo 650", pack_size="10x10", mfg_code="ALPH", hsn_code="3004")
    _login(client)
    r = client.put(f"/api/products/{pid}", json=_body(name="", pack_size="NEW", mfg_code="NEW", hsn_code="NEW"))
    assert r.status_code == 400
    p = _get(db, pid)
    assert (p.pack_size, p.mfg_code, p.hsn_code) == ("10x10", "ALPH", "3004")


# == "Medicine already exists." ======================================================================================

def test_create_a_duplicate_name_is_400_and_saves_nothing(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    assert client.post("/api/products", json=_body(name="Dolo 650")).status_code == 200
    r = client.post("/api/products", json=_body(name="Dolo 650"))
    assert r.status_code == 400 and r.json() == EXISTS
    assert db.query(Product).filter_by(client_id=c.id).count() == 1


@pytest.mark.parametrize("dup", ["dolo 650", "DOLO 650", "  Dolo 650  ", "dOlO 650"])
def test_create_a_duplicate_is_found_whatever_the_case_or_spacing(client, db, make_tenant, dup):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650")
    _login(client)
    r = client.post("/api/products", json=_body(name=dup))
    assert r.status_code == 400 and r.json() == EXISTS
    assert db.query(Product).count() == 1


def test_create_is_compared_with_the_stored_name_trimmed_too(client, db, make_tenant):
    """An old row saved with stray spaces (the API strips, imports / old data may not) still counts as the same name."""
    c, _ = make_tenant()
    _product(db, c.id, "  Dolo 650 ")
    _login(client)
    r = client.post("/api/products", json=_body(name="dolo 650"))
    assert r.status_code == 400 and r.json() == EXISTS


def test_create_similar_but_different_names_are_fine(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650")
    _login(client)
    for name in ("Dolo 500", "Dolo", "Dolo 650 Plus"):
        assert client.post("/api/products", json=_body(name=name)).status_code == 200, name
    assert db.query(Product).count() == 4


def test_two_shops_can_have_a_medicine_with_the_same_name(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        assert ca.post("/api/products", json=_body(name="Dolo 650")).status_code == 200
        assert cb.post("/api/products", json=_body(name="Dolo 650")).status_code == 200
        assert ca.post("/api/products", json=_body(name="dolo 650")).status_code == 400
    assert db.query(Product).filter_by(client_id=a.id).count() == 1
    assert db.query(Product).filter_by(client_id=b.id).count() == 1


def test_the_name_is_checked_after_the_other_validation(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650")
    _login(client)
    r = client.post("/api/products", json=_body(name="Dolo 650", purchase_price="abc"))
    assert r.status_code == 400
    assert r.json() == {"success": False, "error": "Numeric fields must be valid numbers."}


def test_old_duplicate_rows_can_still_be_edited_without_renaming(client, db, make_tenant):
    """Dev data has two rows named 'test'; there is no DB constraint, and a PUT that keeps the name must not fail."""
    c, _ = make_tenant()
    first = _product(db, c.id, "Test")
    second = _product(db, c.id, "Test")   # accepted by the database: the rule is API-level only
    assert first != second and db.query(Product).count() == 2
    _login(client)
    r = client.put(f"/api/products/{first}", json=_body(name="Test", selling_price=10))
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Product updated."}
    assert _get(db, first).selling_price == 10
    r = client.put(f"/api/products/{second}", json=_body(name="TEST ", selling_price=20))   # only case / spacing differs
    assert r.status_code == 200
    assert _get(db, second).name == "TEST" and _get(db, second).selling_price == 20


def test_renaming_to_another_medicines_name_is_400_and_changes_nothing(client, db, make_tenant):
    c, _ = make_tenant()
    mine = _product(db, c.id, "Dolo 650", selling_price=5)
    _product(db, c.id, "Crocin")
    _login(client)
    for new_name in ("Crocin", "CROCIN", "  crocin "):
        r = client.put(f"/api/products/{mine}", json=_body(name=new_name, selling_price=99))
        assert r.status_code == 400 and r.json() == EXISTS, new_name
    p = _get(db, mine)
    assert (p.name, p.selling_price) == ("Dolo 650", 5)
    assert db.query(AuditLog).filter_by(action="inventory.edit").count() == 0


def test_renaming_to_a_free_name_works_and_the_old_name_becomes_free(client, db, make_tenant):
    c, _ = make_tenant()
    mine = _product(db, c.id, "Dolo 650")
    _login(client)
    assert client.put(f"/api/products/{mine}", json=_body(name="Dolo 500")).status_code == 200
    assert _get(db, mine).name == "Dolo 500"
    assert client.post("/api/products", json=_body(name="Dolo 650")).status_code == 200


def test_changing_only_the_case_of_your_own_name_is_not_a_duplicate(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Dolo 650")
    _login(client)
    assert client.put(f"/api/products/{pid}", json=_body(name="DOLO 650")).status_code == 200
    assert _get(db, pid).name == "DOLO 650"


def test_update_unknown_id_is_404_even_when_the_name_exists_elsewhere(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650")
    _login(client)
    r = client.put("/api/products/99999", json=_body(name="Dolo 650"))
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}


# == POST /api/products/import-codes =================================================================================

def test_import_codes_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650", mfg_code="alk")
    r = client.post("/api/products/import-codes")
    assert r.status_code == 403 and r.json() == {"success": False, "error": "Access Denied"}
    assert db.query(Manufacturer).count() == 0


def test_import_codes_needs_inventory_add(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650", mfg_code="alk")
    _employee(db, c, ["inventory.view", "inventory.edit", "inventory.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/products/import-codes")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.add"}
    assert db.query(Manufacturer).count() == 0


def test_import_codes_works_for_an_employee_with_inventory_add(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Dolo 650", mfg_code="alk")
    _employee(db, c, ["inventory.add"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200 and r.json()["codes"] == ["ALK"]


def test_import_codes_builds_manufacturers_from_products_and_purchases(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "P1", mfg_code="alk")
    _product(db, c.id, "P2", mfg_code="ALK ")   # same code once trimmed + upper-cased
    _product(db, c.id, "P3", mfg_code="man")
    _product(db, c.id, "P4", mfg_code=None)
    _product(db, c.id, "P5", mfg_code="")
    _purchase(db, c.id, "zed")                  # only used on a purchase
    _purchase(db, c.id, "   ")
    _purchase(db, c.id, "Alk")
    _login(client)
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200
    assert r.json() == {"success": True, "created": 3, "skipped": 0, "codes": ["ALK", "MAN", "ZED"]}
    db.expire_all()
    rows = db.query(Manufacturer).filter_by(client_id=c.id).all()
    assert sorted((m.code, m.name) for m in rows) == [("ALK", "ALK"), ("MAN", "MAN"), ("ZED", "ZED")]   # name = code
    assert {p.mfg_code for p in db.query(Product).all()} == {"alk", "ALK ", "man", None, ""}           # nothing rewritten
    assert [m["code"] for m in client.get("/api/manufacturers").json()["manufacturers"]] == ["ALK", "MAN", "ZED"]


def test_import_codes_skips_codes_that_already_exist_and_keeps_their_details(client, db, make_tenant):
    c, _ = make_tenant()
    db.add(Manufacturer(client_id=c.id, code="ALK", name="Alkem Laboratories", contact_person="Ravi"))
    db.commit()
    _product(db, c.id, "P1", mfg_code="alk")
    _product(db, c.id, "P2", mfg_code="man")
    _login(client)
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200
    assert r.json() == {"success": True, "created": 1, "skipped": 1, "codes": ["MAN"]}
    db.expire_all()
    alk = db.query(Manufacturer).filter_by(client_id=c.id, code="ALK").one()
    assert (alk.name, alk.contact_person) == ("Alkem Laboratories", "Ravi")
    assert db.query(Manufacturer).filter_by(client_id=c.id).count() == 2


def test_import_codes_run_twice_creates_nothing_the_second_time(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "P1", mfg_code="alk")
    _purchase(db, c.id, "man")
    _login(client)
    assert client.post("/api/products/import-codes").json()["created"] == 2
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200
    assert r.json() == {"success": True, "created": 0, "skipped": 2, "codes": []}
    assert db.query(Manufacturer).filter_by(client_id=c.id).count() == 2


def test_import_codes_on_a_shop_without_codes_is_a_clean_zero(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "P1")
    _login(client)
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200
    assert r.json() == {"success": True, "created": 0, "skipped": 0, "codes": []}
    assert db.query(Manufacturer).count() == 0


def test_import_codes_cuts_a_very_long_code_to_40_characters(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "P1", mfg_code="q" * 50)   # SQLite does not enforce the VARCHAR(40); Postgres would refuse this row
    _login(client)
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200 and r.json()["codes"] == ["Q" * 40]


def test_import_codes_only_reads_this_shop_and_only_checks_this_shops_manufacturers(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _product(db, a.id, "A-med", mfg_code="alk")
    _product(db, b.id, "B-med", mfg_code="bbb")
    _purchase(db, b.id, "ccc")
    db.add(Manufacturer(client_id=b.id, code="ALK", name="B's own ALK"))   # exists in shop B only
    db.commit()
    _login(client, "ownerA")
    r = client.post("/api/products/import-codes")
    assert r.status_code == 200
    assert r.json() == {"success": True, "created": 1, "skipped": 0, "codes": ["ALK"]}
    assert _mfr_codes(db, a.id) == ["ALK"]
    assert _mfr_codes(db, b.id) == ["ALK"]   # shop B untouched: still only its own row
    db.expire_all()
    assert db.query(Manufacturer).filter_by(client_id=b.id).one().name == "B's own ALK"


def test_import_codes_is_blocked_for_an_expired_shop(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "P1", mfg_code="alk")
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    r = client.post("/api/products/import-codes")
    assert r.status_code == 403 and r.json()["error"] == READONLY
    assert db.query(Manufacturer).count() == 0
