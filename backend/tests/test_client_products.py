"""
Step 4d — products router (app/routers/products.py).

Written from the Flask code (app/client/routes.py def lines: _validate_product 581 / _prod 618 / api_get_products 635 /
api_get_product 654 / api_get_product_by_barcode 666 / api_generate_barcode 678 / api_add_product 684 /
api_update_product 701 / api_delete_product 723) and ported from the legacy suite:
  * tests/test_products_api.py (11 tests)                       -> the *_legacy_port tests in the "legacy ports" block
  * tests/test_tenant_isolation.py (3 product tests)            -> same block
  * tests/test_permissions.py (2 of 3 — the third needs /api/dashboard, which is not ported yet, Step 4o)
Everything else is new. Tests marked [D14] / [D20] cover the two decided differences from Flask (foreign / unknown id on
DELETE -> 404; audit row written before the commit); tests marked [1:1] pin a Flask quirk that was kept on purpose (D22).

Uses the real app (`client` fixture), not the probe: /api/products is a real route now.
"""
import re
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.business import Product, Supplier
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"

SHAPE = {
    "id", "name", "brand", "category", "imei", "barcode", "warranty_months", "purchase_price", "selling_price",
    "stock_qty", "gst_percent", "low_stock_threshold", "supplier_id", "created_at",
    "hsn_code", "pack_size", "mfg_code", "shelf_location", "tablets_per_strip", "latest_batch_no", "latest_expiry_date",
}
READONLY = "Subscription expired or account suspended. Read-only mode."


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


def _product(db, client_id, name="Paracetamol 500", **kw):
    p = Product(client_id=client_id, name=name, **kw)
    db.add(p)
    db.commit()
    return p.id


def _get(db, pid):
    db.expire_all()   # the API wrote through another session — never read a stale identity-map copy
    return db.get(Product, pid)


def _names(r):
    return [p["name"] for p in r.json()["products"]]


def _body(**kw):
    """A valid product body (the legacy tests' minimum), overridable per test."""
    base = {"name": "Boat Speaker", "selling_price": 2999, "purchase_price": 2200, "stock_qty": 12}
    base.update(kw)
    return base


# ── login required on every route ────────────────────────────────────────────

def test_every_route_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Safe", barcode="B1")
    denied = {"success": False, "error": "Access Denied"}
    for r in (
        client.get("/api/products"),
        client.get(f"/api/products/{pid}"),
        client.get("/api/products/barcode/B1"),
        client.get("/api/products/generate-barcode"),
        client.post("/api/products", json=_body()),
        client.put(f"/api/products/{pid}", json=_body(name="Hack")),
        client.delete(f"/api/products/{pid}"),
    ):
        assert r.status_code == 403 and r.json() == denied
    p = _get(db, pid)
    assert p is not None and p.name == "Safe"
    assert db.query(Product).count() == 1


# ── GET list ─────────────────────────────────────────────────────────────────

def test_list_is_empty_for_a_new_shop(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/products")
    assert r.status_code == 200 and r.json() == {"success": True, "products": []}


def test_list_returns_the_flask_shape_newest_first(client, db, make_tenant):
    c, _ = make_tenant()
    first = _product(db, c.id, "First", brand="Cipla", category="Tablet", imei="IM1", barcode="BC1",
                     warranty_months=3, purchase_price=10.5, selling_price=15.25, stock_qty=40,
                     gst_percent=12, low_stock_threshold=8)
    second = _product(db, c.id, "Second")
    _login(client)
    r = client.get("/api/products")
    assert r.status_code == 200 and r.json()["success"] is True
    rows = r.json()["products"]
    assert [p["id"] for p in rows] == [second, first]          # ORDER BY id DESC
    assert set(rows[1]) == SHAPE
    one = rows[1]
    assert (one["name"], one["brand"], one["category"], one["imei"], one["barcode"], one["warranty_months"]) == \
        ("First", "Cipla", "Tablet", "IM1", "BC1", 3)
    assert (one["purchase_price"], one["selling_price"], one["stock_qty"], one["gst_percent"],
            one["low_stock_threshold"], one["supplier_id"]) == (10.5, 15.25, 40, 12, 8, None)
    assert isinstance(one["created_at"], str)
    datetime.fromisoformat(one["created_at"])                  # ISO-8601, same as Flask `.isoformat()`


def test_list_shows_the_medical_fields_and_iso_expiry(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Amoxicillin", hsn_code="3004", pack_size="10x10", mfg_code="ALPH",
             latest_batch_no="B-77", latest_expiry_date=date(2027, 3, 31))
    _product(db, c.id, "Plain")
    _login(client)
    rows = {p["name"]: p for p in client.get("/api/products").json()["products"]}
    a = rows["Amoxicillin"]
    assert (a["hsn_code"], a["pack_size"], a["mfg_code"], a["latest_batch_no"], a["latest_expiry_date"]) == \
        ("3004", "10x10", "ALPH", "B-77", "2027-03-31")
    p = rows["Plain"]
    assert (p["hsn_code"], p["pack_size"], p["mfg_code"], p["latest_batch_no"], p["latest_expiry_date"]) == \
        (None, None, None, None, None)


def test_list_search_matches_name_brand_category_imei_and_barcode_case_insensitively(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Crocin Advance", brand="GSK", category="Fever", imei="111", barcode="8901")
    _product(db, c.id, "Dolo 650", brand="Micro Labs", category="Painkiller", imei="222", barcode="8902")
    _product(db, c.id, "Vicks", brand="P&G", category="Cold", imei="333", barcode="7703")
    _login(client)
    assert _names(client.get("/api/products", params={"q": "CROCIN"})) == ["Crocin Advance"]     # name
    assert _names(client.get("/api/products", params={"q": "micro"})) == ["Dolo 650"]           # brand
    assert _names(client.get("/api/products", params={"q": "cold"})) == ["Vicks"]               # category
    assert _names(client.get("/api/products", params={"q": "222"})) == ["Dolo 650"]             # imei
    assert sorted(_names(client.get("/api/products", params={"q": "890"}))) == ["Crocin Advance", "Dolo 650"]   # barcode
    assert _names(client.get("/api/products", params={"q": "zzz-no-match"})) == []


def test_list_search_trims_and_blank_q_means_all(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Alpha")
    _product(db, c.id, "Beta")
    _login(client)
    assert _names(client.get("/api/products", params={"q": "  alpha  "})) == ["Alpha"]
    assert sorted(_names(client.get("/api/products", params={"q": "   "}))) == ["Alpha", "Beta"]
    assert sorted(_names(client.get("/api/products", params={"q": ""}))) == ["Alpha", "Beta"]


def test_list_only_shows_this_shops_products(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _product(db, a.id, "A-only")
    _product(db, b.id, "B-only")
    _login(client, "ownerA")
    assert _names(client.get("/api/products")) == ["A-only"]
    assert _names(client.get("/api/products", params={"q": "B-only"})) == []   # search can't reach B either


def test_reads_need_no_permission_even_for_an_employee_with_none(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, barcode="BC-READ")
    _employee(db, c, [])
    _login(client, "emp", "pw-12345678")
    assert client.get("/api/products").status_code == 200            # Flask GETs have no @permission_required
    assert client.get(f"/api/products/{pid}").status_code == 200
    assert client.get("/api/products/barcode/BC-READ").status_code == 200
    assert client.get("/api/products/generate-barcode").status_code == 200


# ── GET one ──────────────────────────────────────────────────────────────────

def test_get_one_returns_the_product(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Solo", selling_price=99.5, stock_qty=3)
    _login(client)
    r = client.get(f"/api/products/{pid}")
    assert r.status_code == 200 and r.json()["success"] is True
    assert set(r.json()) == {"success", "product"}
    assert set(r.json()["product"]) == SHAPE
    got = r.json()["product"]
    assert (got["id"], got["name"], got["selling_price"], got["stock_qty"]) == (pid, "Solo", 99.5, 3)


def test_get_unknown_id_is_404_product_not_found(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/products/99999")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}


def test_get_another_shops_product_is_404(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_pid = _product(db, b.id, "B-only")
    _login(client, "ownerA")
    r = client.get(f"/api/products/{b_pid}")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}


def test_non_numeric_id_is_a_plain_404_like_flasks_int_converter_1to1(client, make_tenant):
    make_tenant()
    _login(client)
    for method in ("get", "put", "delete"):
        r = getattr(client, method)("/api/products/abc")
        assert r.status_code == 404, method
        assert r.json()["success"] is False


# ── GET by barcode ───────────────────────────────────────────────────────────

def test_barcode_lookup_returns_the_product(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Scanned", barcode="8901234567890")
    _product(db, c.id, "Other", barcode="1111111111111")
    _login(client)
    r = client.get("/api/products/barcode/8901234567890")
    assert r.status_code == 200 and r.json()["success"] is True
    assert (r.json()["product"]["id"], r.json()["product"]["name"]) == (pid, "Scanned")


def test_barcode_lookup_is_exact_and_misses_are_404(client, db, make_tenant):
    c, _ = make_tenant()
    _product(db, c.id, "Scanned", barcode="8901234567890")
    _login(client)
    for code in ("890123456789", "8901234567891", "nope"):      # a prefix / a different code / junk
        r = client.get(f"/api/products/barcode/{code}")
        assert r.status_code == 404 and r.json() == {"success": False, "error": "No product with that barcode."}, code


def test_barcode_route_is_not_swallowed_by_the_numeric_id_route(client, db, make_tenant):
    """/barcode/<digits> must look up by barcode, never by primary key."""
    c, _ = make_tenant()
    _product(db, c.id, "Id-1 has barcode 2", barcode="2")
    second = _product(db, c.id, "Id-2 has barcode 1", barcode="1")
    _login(client)
    r = client.get("/api/products/barcode/1")
    assert r.status_code == 200 and r.json()["product"]["id"] == second


def test_barcode_lookup_never_returns_another_shops_product(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _product(db, b.id, "B-only", barcode="SECRET-1")
    _login(client, "ownerA")
    assert client.get("/api/products/barcode/SECRET-1").status_code == 404


# ── GET generate-barcode ─────────────────────────────────────────────────────

def test_generate_barcode_returns_bc_plus_ten_digits_and_saves_nothing(client, db, make_tenant):
    make_tenant()
    _login(client)
    for _ in range(5):
        r = client.get("/api/products/generate-barcode")
        assert r.status_code == 200 and r.json()["success"] is True
        assert set(r.json()) == {"success", "barcode"}
        assert re.fullmatch(r"BC\d{10}", r.json()["barcode"]), r.json()
    assert db.query(Product).count() == 0


# ── POST create ──────────────────────────────────────────────────────────────

def test_create_saves_a_row_and_returns_its_id(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/products", json={
        "name": "Boat Speaker", "brand": "JBL", "category": "Audio", "imei": "IM-9", "barcode": "BC-77",
        "warranty_months": 6, "purchase_price": 2200, "selling_price": 2999.5, "stock_qty": 12,
        "gst_percent": 18, "low_stock_threshold": 2})
    assert r.status_code == 200 and r.json()["success"] is True
    assert set(r.json()) == {"success", "id"}
    pid = r.json()["id"]
    p = _get(db, pid)
    assert (p.client_id, p.name, p.brand, p.category, p.imei, p.barcode) == \
        (c.id, "Boat Speaker", "JBL", "Audio", "IM-9", "BC-77")
    assert (p.warranty_months, p.purchase_price, p.selling_price, p.stock_qty, p.gst_percent,
            p.low_stock_threshold, p.supplier_id) == (6, 2200.0, 2999.5, 12, 18.0, 2, None)
    assert p.created_at is not None
    assert (p.hsn_code, p.pack_size, p.mfg_code, p.latest_batch_no, p.latest_expiry_date) == (None,) * 5
    fetched = client.get(f"/api/products/{pid}").json()["product"]
    assert fetched["name"] == "Boat Speaker" and fetched["stock_qty"] == 12


def test_create_strips_whitespace_and_defaults_missing_fields(client, db, make_tenant):
    make_tenant()
    _login(client)
    pid = client.post("/api/products", json={"name": "  Padded Name  ", "brand": " JBL ", "barcode": " 123 "}).json()["id"]
    p = _get(db, pid)
    assert (p.name, p.brand, p.barcode) == ("Padded Name", "JBL", "123")
    assert (p.category, p.imei) == ("", "")                      # '' not NULL, like Flask
    assert (p.warranty_months, p.purchase_price, p.selling_price, p.stock_qty, p.gst_percent) == (0, 0.0, 0.0, 0, 0.0)
    assert p.low_stock_threshold == 5 and p.supplier_id is None


def test_create_accepts_numeric_strings_and_truncates_float_stock_1to1(client, db, make_tenant):
    """The legacy page sends form-field strings; Flask's float() / int() accept them. int(7.9) == 7 (truncation)."""
    make_tenant()
    _login(client)
    a = client.post("/api/products", json=_body(name="Str", purchase_price="12.5", selling_price="20", stock_qty="7",
                                                gst_percent="5", warranty_months="2", low_stock_threshold="4"))
    assert a.status_code == 200
    p = _get(db, a.json()["id"])
    assert (p.purchase_price, p.selling_price, p.stock_qty, p.gst_percent, p.warranty_months, p.low_stock_threshold) == \
        (12.5, 20.0, 7, 5.0, 2, 4)
    b = client.post("/api/products", json=_body(name="Float", stock_qty=7.9))
    assert b.status_code == 200 and _get(db, b.json()["id"]).stock_qty == 7
    c = client.post("/api/products", json=_body(name="Float string", stock_qty="7.5"))   # int("7.5") raises ValueError
    assert c.status_code == 400 and c.json() == {"success": False, "error": "Numeric fields must be valid numbers."}


def test_create_without_a_name_is_400(client, db, make_tenant):
    make_tenant()
    _login(client)
    bad_bodies = (
        {"json": {}}, {"json": {"name": ""}}, {"json": {"name": "   "}}, {"json": {"name": None, "stock_qty": 1}},
        {"json": {"stock_qty": 1}},
        {"content": b""}, {"content": b"{not json"}, {"content": b"[]"}, {"content": b'"x"'},
    )
    for kwargs in bad_bodies:
        r = client.post("/api/products", **kwargs)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Product name is required."}, kwargs
    assert db.query(Product).count() == 0


def test_create_rejects_non_numeric_fields_with_one_message(client, db, make_tenant):
    make_tenant()
    _login(client)
    for field, value in (
        ("purchase_price", "not-a-number"), ("selling_price", "abc"), ("stock_qty", "abc"),
        ("warranty_months", "x"), ("gst_percent", "12%"), ("low_stock_threshold", "many"),
        ("selling_price", [1]), ("stock_qty", {"a": 1}),
    ):
        r = client.post("/api/products", json=_body(**{field: value}))
        assert r.status_code == 400, (field, value)
        assert r.json() == {"success": False, "error": "Numeric fields must be valid numbers."}, (field, value)
    assert db.query(Product).count() == 0


def test_create_rejects_negative_price_or_stock_but_allows_zero(client, db, make_tenant):
    make_tenant()
    _login(client)
    for field in ("purchase_price", "selling_price", "stock_qty"):
        r = client.post("/api/products", json=_body(**{field: -1}))
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Price and stock cannot be negative."}, field
    assert db.query(Product).count() == 0
    ok = client.post("/api/products", json={"name": "Zero Stock Item", "selling_price": 0, "purchase_price": 0, "stock_qty": 0})
    assert ok.status_code == 200
    assert db.query(Product).count() == 1


def test_create_negative_gst_warranty_and_threshold_are_NOT_rejected_1to1(client, db, make_tenant):
    """Flask only checks purchase_price / selling_price / stock_qty for < 0."""
    make_tenant()
    _login(client)
    r = client.post("/api/products", json=_body(gst_percent=-5, warranty_months=-1, low_stock_threshold=-3))
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert (p.gst_percent, p.warranty_months, p.low_stock_threshold) == (-5.0, -1, -3)


def test_create_checks_name_first_then_number_format_then_negatives(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/products", json={"name": "  ", "purchase_price": "abc", "stock_qty": -1})
    assert r.json()["error"] == "Product name is required."
    r = client.post("/api/products", json={"name": "X", "purchase_price": "abc", "stock_qty": -1})
    assert r.json()["error"] == "Numeric fields must be valid numbers."
    r = client.post("/api/products", json={"name": "X", "purchase_price": 1, "stock_qty": -1})
    assert r.json()["error"] == "Price and stock cannot be negative."


def test_create_low_stock_threshold_zero_or_blank_becomes_5_1to1(client, db, make_tenant):
    make_tenant()
    _login(client)
    zero = client.post("/api/products", json=_body(name="Zero", low_stock_threshold=0)).json()["id"]
    blank = client.post("/api/products", json=_body(name="Blank", low_stock_threshold="")).json()["id"]
    three = client.post("/api/products", json=_body(name="Three", low_stock_threshold=3)).json()["id"]
    assert (_get(db, zero).low_stock_threshold, _get(db, blank).low_stock_threshold, _get(db, three).low_stock_threshold) == (5, 5, 3)


def test_create_supplier_id_is_stored_as_int_and_junk_becomes_null(client, db, make_tenant):
    c, _ = make_tenant()
    sup = Supplier(client_id=c.id, agency_name="Acme")
    db.add(sup)
    db.commit()
    _login(client)
    as_int = client.post("/api/products", json=_body(name="Int", supplier_id=sup.id)).json()["id"]
    as_str = client.post("/api/products", json=_body(name="Str", supplier_id=str(sup.id))).json()["id"]   # what the legacy form sends
    junk = client.post("/api/products", json=_body(name="Junk", supplier_id="abc")).json()["id"]
    null = client.post("/api/products", json=_body(name="Null", supplier_id=None)).json()["id"]
    assert (_get(db, as_int).supplier_id, _get(db, as_str).supplier_id) == (sup.id, sup.id)
    assert (_get(db, junk).supplier_id, _get(db, null).supplier_id) == (None, None)


def test_create_ignores_client_id_and_id_in_the_body(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _login(client, "ownerA")
    r = client.post("/api/products", json=_body(name="Mine", client_id=b.id, id=424242))
    assert r.status_code == 200
    p = _get(db, r.json()["id"])
    assert p.client_id == a.id and p.id != 424242
    assert db.query(Product).filter_by(client_id=b.id).count() == 0


def test_create_writes_no_audit_row_because_flask_never_logged_it_1to1(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/products", json=_body(name="Quiet"))
    assert db.query(AuditLog).filter(AuditLog.action.like("inventory.%")).count() == 0


def test_create_does_not_create_a_batch_row_1to1(client, db, make_tenant):
    """stock_qty goes straight on the product; Flask creates product_batches rows only from purchases (4e)."""
    from app.models.business import ProductBatch
    make_tenant()
    _login(client)
    assert client.post("/api/products", json=_body(stock_qty=50)).status_code == 200
    assert db.query(ProductBatch).count() == 0


def test_create_non_string_value_is_a_500_like_flask_1to1(db, make_tenant):
    """Flask: `(123 or "").strip()` raises -> generic 500; nothing is saved."""
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as c:
        _login(c)
        for body in (_body(name=123), _body(brand=5)):
            r = c.post("/api/products", json=body)
            assert r.status_code == 500
            assert r.json() == {"success": False, "error": "Something went wrong. Please try again."}
    assert db.query(Product).count() == 0


# ── POST: who may create ─────────────────────────────────────────────────────

def test_employee_without_inventory_add_cannot_create(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["inventory.view", "inventory.edit", "inventory.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/products", json=_body(name="Should Not Be Allowed"))
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.add"}
    assert db.query(Product).count() == 0


def test_employee_with_inventory_add_can_create(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["inventory.add"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/products", json=_body(name="Allowed"))
    assert r.status_code == 200
    assert _get(db, r.json()["id"]).client_id == c.id


# ── PUT update ───────────────────────────────────────────────────────────────

def test_update_replaces_the_validated_fields_and_logs_audit_D20(client, db, make_tenant):
    c, owner = make_tenant()
    pid = _product(db, c.id, "Old Name", brand="Old B", category="Old C", imei="1", barcode="OLD", warranty_months=1,
                   purchase_price=80, selling_price=100, stock_qty=5, gst_percent=5, low_stock_threshold=2)
    _login(client)
    r = client.put(f"/api/products/{pid}", json={
        "name": "  New Name ", "brand": "New B", "category": "New C", "imei": "2", "barcode": "NEW", "warranty_months": 9,
        "purchase_price": 85, "selling_price": 150, "stock_qty": 7, "gst_percent": 12, "low_stock_threshold": 4})
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Product updated."}
    p = _get(db, pid)
    assert (p.name, p.brand, p.category, p.imei, p.barcode, p.warranty_months) == ("New Name", "New B", "New C", "2", "NEW", 9)
    assert (p.purchase_price, p.selling_price, p.stock_qty, p.gst_percent, p.low_stock_threshold) == (85.0, 150.0, 7, 12.0, 4)
    row = db.query(AuditLog).filter_by(action="inventory.edit").one()      # [D20] really committed
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert row.details == f"Updated product 'New Name' (id={pid})"
    assert client.get(f"/api/products/{pid}").json()["product"]["selling_price"] == 150


def test_update_is_a_full_replace_of_the_validated_fields_and_leaves_medical_fields_alone_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Keep?", brand="Brand", category="Cat", imei="9", barcode="BC", warranty_months=4,
                   purchase_price=50, selling_price=70, stock_qty=9, gst_percent=12, low_stock_threshold=2,
                   hsn_code="3004", pack_size="10x10", mfg_code="ALPH", latest_batch_no="B1",
                   latest_expiry_date=date(2027, 1, 31))
    created = _get(db, pid).created_at
    _login(client)
    assert client.put(f"/api/products/{pid}", json={"name": "Keep?"}).status_code == 200
    p = _get(db, pid)
    assert (p.brand, p.category, p.imei, p.barcode) == ("", "", "", "")                         # omitted -> ''
    assert (p.warranty_months, p.purchase_price, p.selling_price, p.stock_qty, p.gst_percent) == (0, 0.0, 0.0, 0, 0.0)
    assert (p.low_stock_threshold, p.supplier_id) == (5, None)                                  # omitted -> 5 / NULL
    assert (p.hsn_code, p.pack_size, p.mfg_code, p.latest_batch_no, p.latest_expiry_date) == \
        ("3004", "10x10", "ALPH", "B1", date(2027, 1, 31))                                      # PUT never touches these
    assert p.created_at == created


def test_update_with_invalid_body_is_400_changes_nothing_and_logs_nothing(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Stay", selling_price=10, stock_qty=3)
    _login(client)
    cases = (
        ({"json": {}}, "Product name is required."),
        ({"json": {"name": "  "}}, "Product name is required."),
        ({"content": b"nope"}, "Product name is required."),
        ({"json": {"name": "X", "selling_price": "abc"}}, "Numeric fields must be valid numbers."),
        ({"json": {"name": "X", "stock_qty": -5}}, "Price and stock cannot be negative."),
    )
    for kwargs, message in cases:
        r = client.put(f"/api/products/{pid}", **kwargs)
        assert r.status_code == 400 and r.json() == {"success": False, "error": message}, kwargs
    p = _get(db, pid)
    assert (p.name, p.selling_price, p.stock_qty) == ("Stay", 10.0, 3)
    assert db.query(AuditLog).filter_by(action="inventory.edit").count() == 0


def test_update_validates_before_the_id_lookup_so_bad_body_plus_unknown_id_is_400_1to1(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.put("/api/products/99999", json={"name": ""})
    assert r.status_code == 400 and r.json()["error"] == "Product name is required."
    r = client.put("/api/products/99999", json=_body(selling_price=-1))
    assert r.status_code == 400 and r.json()["error"] == "Price and stock cannot be negative."


def test_update_unknown_id_is_404_and_logs_nothing(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.put("/api/products/99999", json=_body(name="Ghost"))
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}
    assert db.query(AuditLog).filter_by(action="inventory.edit").count() == 0


def test_update_another_shops_product_is_404_and_leaves_it_untouched(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_pid = _product(db, b.id, "B-original", selling_price=59999, stock_qty=3)
    _login(client, "ownerA")
    r = client.put(f"/api/products/{b_pid}", json={"name": "HACKED", "selling_price": 1, "purchase_price": 1, "stock_qty": 999})
    assert r.status_code == 404 and r.json()["error"] == "Product not found."
    p = _get(db, b_pid)
    assert (p.name, p.selling_price, p.stock_qty) == ("B-original", 59999.0, 3)
    assert db.query(AuditLog).filter_by(action="inventory.edit").count() == 0


def test_update_cannot_move_a_product_to_another_shop_or_change_its_id(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pid = _product(db, a.id, "Mine")
    _login(client, "ownerA")
    r = client.put(f"/api/products/{pid}", json=_body(name="Still mine", client_id=b.id, id=99999))
    assert r.status_code == 200
    p = _get(db, pid)
    assert p.client_id == a.id and p.name == "Still mine"
    assert db.get(Product, 99999) is None


def test_employee_without_inventory_edit_cannot_update(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Safe")
    _employee(db, c, ["inventory.view", "inventory.add", "inventory.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.put(f"/api/products/{pid}", json=_body(name="Hack"))
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.edit"}
    assert _get(db, pid).name == "Safe"
    assert db.query(AuditLog).filter_by(action="inventory.edit").count() == 0


def test_employee_with_inventory_edit_can_update_and_audit_names_them(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Before")
    emp = _employee(db, c, ["inventory.edit"])
    _login(client, "emp", "pw-12345678")
    assert client.put(f"/api/products/{pid}", json=_body(name="After")).status_code == 200
    assert _get(db, pid).name == "After"
    assert db.query(AuditLog).filter_by(action="inventory.edit").one().user_id == emp.id


# ── DELETE ───────────────────────────────────────────────────────────────────

def test_delete_removes_the_product_and_logs_audit_D20(client, db, make_tenant):
    c, owner = make_tenant()
    pid = _product(db, c.id, "Doomed")
    keep = _product(db, c.id, "Survivor")
    _login(client)
    r = client.delete(f"/api/products/{pid}")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Product deleted."}
    assert _get(db, pid) is None and _get(db, keep) is not None
    row = db.query(AuditLog).filter_by(action="inventory.delete").one()   # [D20] really committed
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert row.details == f"Deleted product 'Doomed' (id={pid})"
    assert client.get(f"/api/products/{pid}").status_code == 404


def test_delete_unknown_id_is_404_not_a_silent_200_D14(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.delete("/api/products/99999")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}
    assert db.query(AuditLog).filter_by(action="inventory.delete").count() == 0


def test_delete_another_shops_product_is_404_and_deletes_nothing_D14(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_pid = _product(db, b.id, "B-only")
    _login(client, "ownerA")
    r = client.delete(f"/api/products/{b_pid}")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}
    assert _get(db, b_pid) is not None
    assert db.query(AuditLog).filter_by(action="inventory.delete").count() == 0


def test_delete_twice_is_200_then_404_and_audits_once(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Once")
    _login(client)
    assert client.delete(f"/api/products/{pid}").status_code == 200
    assert client.delete(f"/api/products/{pid}").status_code == 404
    assert db.query(AuditLog).filter_by(action="inventory.delete").count() == 1


def test_employee_without_inventory_delete_cannot_delete(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Safe")
    _employee(db, c, ["inventory.view", "inventory.add", "inventory.edit"])
    _login(client, "emp", "pw-12345678")
    r = client.delete(f"/api/products/{pid}")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: inventory.delete"}
    assert _get(db, pid) is not None
    assert db.query(AuditLog).filter_by(action="inventory.delete").count() == 0


def test_employee_with_inventory_delete_can_delete(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Bye")
    _employee(db, c, ["inventory.delete"])
    _login(client, "emp", "pw-12345678")
    assert client.delete(f"/api/products/{pid}").status_code == 200
    assert _get(db, pid) is None


# ── read-only (expired / suspended) ──────────────────────────────────────────

def test_expired_tenant_can_read_but_not_write(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Frozen", barcode="BC-F")
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/products").status_code == 200
    assert client.get(f"/api/products/{pid}").status_code == 200
    assert client.get("/api/products/barcode/BC-F").status_code == 200
    assert client.get("/api/products/generate-barcode").status_code == 200
    for r in (
        client.post("/api/products", json=_body(name="New")),
        client.put(f"/api/products/{pid}", json=_body(name="Changed")),
        client.delete(f"/api/products/{pid}"),
    ):
        assert r.status_code == 403 and r.json()["error"] == READONLY
    assert _names(client.get("/api/products")) == ["Frozen"]
    assert db.query(AuditLog).filter(AuditLog.action.like("inventory.%")).count() == 0


def test_suspended_tenant_cannot_write(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Frozen")
    _login(client)
    c.status = "suspended"
    db.commit()
    assert client.post("/api/products", json=_body(name="New")).status_code == 403
    assert client.put(f"/api/products/{pid}", json=_body(name="Changed")).status_code == 403
    assert client.delete(f"/api/products/{pid}").status_code == 403
    assert _get(db, pid).name == "Frozen"


# ── tenant isolation, end to end ─────────────────────────────────────────────

def test_two_shops_never_see_or_change_each_others_products(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        a_pid = ca.post("/api/products", json=_body(name="Only A")).json()["id"]
        b_pid = cb.post("/api/products", json=_body(name="Only B")).json()["id"]
        assert _names(ca.get("/api/products")) == ["Only A"]
        assert _names(cb.get("/api/products")) == ["Only B"]
        assert ca.get(f"/api/products/{b_pid}").status_code == 404
        assert cb.put(f"/api/products/{a_pid}", json=_body(name="X")).status_code == 404
        assert cb.delete(f"/api/products/{a_pid}").status_code == 404           # D14
        assert _names(ca.get("/api/products")) == ["Only A"]
    assert _get(db, a_pid).client_id == a.id and _get(db, b_pid).client_id == b.id


# ── legacy ports (billing_app_full/tests) ────────────────────────────────────

def test_create_and_fetch_product_legacy_port(client, make_tenant):
    """tests/test_products_api.py::test_create_and_fetch_product"""
    make_tenant()
    _login(client)
    created = client.post("/api/products", json={
        "name": "Boat Speaker", "brand": "JBL", "selling_price": 2999, "purchase_price": 2200, "stock_qty": 12})
    assert created.status_code == 200
    pid = created.json()["id"]
    fetched = client.get(f"/api/products/{pid}").json()
    assert fetched["product"]["name"] == "Boat Speaker"
    assert fetched["product"]["stock_qty"] == 12


def test_empty_and_missing_name_are_rejected_legacy_port(client, make_tenant):
    """tests/test_products_api.py::test_empty_name_is_rejected + test_missing_name_is_rejected"""
    make_tenant()
    _login(client)
    resp = client.post("/api/products", json={"name": "   ", "selling_price": 10, "purchase_price": 5, "stock_qty": 1})
    assert resp.status_code == 400
    assert "name" in resp.json()["error"].lower()
    resp = client.post("/api/products", json={"selling_price": 10, "purchase_price": 5, "stock_qty": 1})
    assert resp.status_code == 400


def test_negative_price_negative_stock_and_non_numeric_are_rejected_legacy_port(client, make_tenant):
    """tests/test_products_api.py::test_negative_price_is_rejected / test_negative_stock_is_rejected / test_non_numeric_price_is_rejected"""
    make_tenant()
    _login(client)
    assert client.post("/api/products", json={"name": "Bad Price", "selling_price": -1, "purchase_price": 5, "stock_qty": 1}).status_code == 400
    assert client.post("/api/products", json={"name": "Bad Stock", "selling_price": 10, "purchase_price": 5, "stock_qty": -5}).status_code == 400
    assert client.post("/api/products", json={"name": "Bad Type", "selling_price": "not-a-number", "purchase_price": 5, "stock_qty": 1}).status_code == 400


def test_zero_price_and_stock_are_allowed_legacy_port(client, make_tenant):
    """tests/test_products_api.py::test_zero_price_and_stock_are_allowed"""
    make_tenant()
    _login(client)
    resp = client.post("/api/products", json={"name": "Zero Stock Item", "selling_price": 0, "purchase_price": 0, "stock_qty": 0})
    assert resp.status_code == 200


def test_update_product_legacy_port(client, make_tenant):
    """tests/test_products_api.py::test_update_product"""
    make_tenant()
    _login(client)
    pid = client.post("/api/products", json={"name": "Old Name", "selling_price": 100, "purchase_price": 80, "stock_qty": 5}).json()["id"]
    updated = client.put(f"/api/products/{pid}", json={"name": "New Name", "selling_price": 150, "purchase_price": 80, "stock_qty": 5})
    assert updated.status_code == 200
    fetched = client.get(f"/api/products/{pid}").json()
    assert fetched["product"]["name"] == "New Name"
    assert fetched["product"]["selling_price"] == 150


def test_delete_product_and_nonexistent_get_legacy_port(client, make_tenant):
    """tests/test_products_api.py::test_delete_product + test_get_nonexistent_product_404s"""
    make_tenant()
    _login(client)
    pid = client.post("/api/products", json={"name": "To Delete", "selling_price": 10, "purchase_price": 5, "stock_qty": 1}).json()["id"]
    assert client.delete(f"/api/products/{pid}").status_code == 200
    assert client.get(f"/api/products/{pid}").status_code == 404
    assert client.get("/api/products/999999").status_code == 404


def test_unauthenticated_request_is_blocked_legacy_port(client):
    """tests/test_products_api.py::test_unauthenticated_request_is_blocked"""
    assert client.get("/api/products").status_code == 403


def test_product_created_by_a_is_invisible_to_b_legacy_port(make_tenant):
    """tests/test_tenant_isolation.py::test_product_created_by_a_is_invisible_to_b"""
    make_tenant("Shop A", "ownerA")
    make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        resp = ca.post("/api/products", json={"name": "iPhone 15", "brand": "Apple", "selling_price": 79999,
                                              "purchase_price": 70000, "stock_qty": 5})
        assert resp.status_code == 200
        product_id = resp.json()["id"]
        listing = cb.get("/api/products").json()
        assert all(p["id"] != product_id for p in listing["products"])
        assert cb.get(f"/api/products/{product_id}").status_code == 404


def test_b_cannot_edit_or_delete_a_product_by_guessing_its_id_legacy_port(make_tenant):
    """tests/test_tenant_isolation.py::test_b_cannot_edit_or_delete_a_product_by_guessing_its_id — the test that FAILED against
    Flask (delete answered 200); passes here because of D14."""
    make_tenant("Shop A", "ownerA")
    make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        product_id = ca.post("/api/products", json={"name": "Samsung S24", "selling_price": 59999,
                                                    "purchase_price": 50000, "stock_qty": 3}).json()["id"]
        edit_attempt = cb.put(f"/api/products/{product_id}", json={"name": "HACKED", "selling_price": 1,
                                                                   "purchase_price": 1, "stock_qty": 999})
        assert edit_attempt.status_code == 404
        delete_attempt = cb.delete(f"/api/products/{product_id}")
        assert delete_attempt.status_code == 404
        still_there = ca.get(f"/api/products/{product_id}").json()
        assert still_there["product"]["name"] == "Samsung S24"


def test_barcode_lookup_is_scoped_per_shop_legacy_port(make_tenant):
    """tests/test_tenant_isolation.py::test_barcode_lookup_is_scoped_per_shop"""
    make_tenant("Shop A", "ownerA")
    make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        ca.post("/api/products", json={"name": "A's Widget", "barcode": "8901234567890",
                                       "selling_price": 100, "purchase_price": 80, "stock_qty": 1})
        cb.post("/api/products", json={"name": "B's Widget", "barcode": "8901234567890",
                                       "selling_price": 200, "purchase_price": 150, "stock_qty": 1})
        found_by_a = ca.get("/api/products/barcode/8901234567890").json()
        found_by_b = cb.get("/api/products/barcode/8901234567890").json()
        assert found_by_a["product"]["name"] == "A's Widget"
        assert found_by_b["product"]["name"] == "B's Widget"


def test_employee_without_inventory_permission_is_blocked_legacy_port(client, db, make_tenant):
    """tests/test_permissions.py::test_employee_without_inventory_permission_is_blocked (role with NO inventory permissions)"""
    c, _ = make_tenant()
    _employee(db, c, ["billing.view"])
    _login(client, "emp", "pw-12345678")
    blocked = client.post("/api/products", json={"name": "Should Not Be Allowed", "selling_price": 10,
                                                 "purchase_price": 5, "stock_qty": 1})
    assert blocked.status_code == 403


def test_owner_is_never_blocked_by_permissions_legacy_port(client, make_tenant):
    """tests/test_permissions.py::test_owner_is_never_blocked_by_permissions"""
    make_tenant()
    _login(client)
    resp = client.post("/api/products", json={"name": "Owner Can Always Add This", "selling_price": 10,
                                              "purchase_price": 5, "stock_qty": 1})
    assert resp.status_code == 200


# ── audit in support mode [D20] ──────────────────────────────────────────────

def test_audit_rows_in_support_mode_name_the_real_actor_D20(client, db, make_tenant):
    c, owner = make_tenant()
    pid = _product(db, c.id, "Via support")
    db.add(SupportHandoff(token="tok-prod", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-prod", follow_redirects=False).status_code == 302
    assert client.put(f"/api/products/{pid}", json=_body(name="Edited")).status_code == 200
    assert client.delete(f"/api/products/{pid}").status_code == 200
    expected = f"{owner.name} (via Support Mode — Super Admin 'root')"
    rows = db.query(AuditLog).filter(AuditLog.action.like("inventory.%")).all()
    assert sorted(r.action for r in rows) == ["inventory.delete", "inventory.edit"]
    assert all(r.user_label == expected for r in rows)
