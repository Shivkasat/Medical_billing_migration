"""
Step 4e — purchases router (app/routers/purchases.py) + batch helper (app/core/batches.py).

Written from the Flask code (app/client/routes.py def lines: get_or_create_batch 88 / api_get_purchases 741 /
api_add_purchase 752 / api_add_purchase_bulk 832 / _purch 1047). The legacy Flask suite has NO purchase tests, so
nothing is ported — every test here is new.

Tags: [D20] = the one decided difference from Flask (the `purchase.create` audit row is written before the commit,
so it is really stored); [1:1] = a Flask quirk that was kept on purpose (D23, default).

Uses the real app (`client` fixture), not the probe. Tests that expect a generic 500 use
`TestClient(app, raise_server_exceptions=False)` (same trick as test_client_products.py).
"""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.auth import hash_password
from app.main import app
from app.models.business import Product, ProductBatch, Purchase, Supplier
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
READONLY = "Subscription expired or account suspended. Read-only mode."
GENERIC_500 = {"success": False, "error": "Something went wrong. Please try again."}

PSHAPE = {
    "id", "product_id", "product_name", "quantity", "purchase_cost", "supplier_id", "date", "notes", "created_at",
    "batch_no", "expiry_date", "hsn_code", "pack_size", "mfg_code", "free_qty", "discount_percent", "gst_percent", "mrp",
    "supplier_invoice_no", "bill_id",
}


# ── helpers ──────────────────────────────────────────────────────────────────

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


def _supplier(db, client_id, name="Sup One"):
    s = Supplier(client_id=client_id, agency_name=name)
    db.add(s)
    db.commit()
    return s.id


def _prod(db, pid):
    db.expire_all()   # the API wrote through another session — never read a stale identity-map copy
    return db.get(Product, pid)


def _purchases(db):
    db.expire_all()
    return db.query(Purchase).order_by(Purchase.id).all()


def _batches(db, pid=None):
    db.expire_all()
    q = db.query(ProductBatch)
    if pid is not None:
        q = q.filter_by(product_id=pid)
    return q.order_by(ProductBatch.id).all()


def _body(pid, **kw):
    base = {"product_id": pid, "quantity": 5}
    base.update(kw)
    return base


def _bulk(items, **top):
    body = {"items": items}
    body.update(top)
    return body


def _item(name="Aspirin 75", quantity=10, **kw):
    base = {"name": name, "quantity": quantity, "purchase_cost": 5}
    base.update(kw)
    return base


def _nothing_saved(db, *, products=None):
    assert db.query(Purchase).count() == 0
    assert db.query(ProductBatch).count() == 0
    if products is not None:
        assert db.query(Product).count() == products


# ── login required on every route ────────────────────────────────────────────

def test_every_route_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Safe", stock_qty=10)
    denied = {"success": False, "error": "Access Denied"}
    for r in (
        client.get("/api/purchases"),
        client.post("/api/purchases", json=_body(pid)),
        client.post("/api/purchases/bulk", json=_bulk([_item()])),
    ):
        assert r.status_code == 403 and r.json() == denied
    assert _prod(db, pid).stock_qty == 10
    _nothing_saved(db, products=1)


# ── GET list ─────────────────────────────────────────────────────────────────

def test_list_is_empty_for_a_new_shop(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/purchases")
    assert r.status_code == 200 and r.json() == {"success": True, "purchases": []}


def test_list_returns_the_flask_shape_newest_first(client, db, make_tenant):
    c, _ = make_tenant()
    sup = _supplier(db, c.id)
    pid = _product(db, c.id, "Amoxicillin")
    db.add(Purchase(client_id=c.id, product_id=pid, product_name="Amoxicillin", quantity=4, purchase_cost=7.5,
                    supplier_id=sup, date=date(2026, 5, 1), notes="n1", batch_no="B1", expiry_date=date(2027, 3, 31),
                    hsn_code="3004", pack_size="10x10", mfg_code="ALPH", free_qty=2, discount_percent=5,
                    gst_percent=12, mrp=20.5))
    db.add(Purchase(client_id=c.id, product_id=pid, product_name="Amoxicillin", quantity=1))
    db.commit()
    _login(client)
    r = client.get("/api/purchases")
    assert r.status_code == 200 and r.json()["success"] is True
    rows = r.json()["purchases"]
    assert len(rows) == 2 and rows[0]["id"] > rows[1]["id"]                 # ORDER BY id DESC
    assert set(rows[0]) == PSHAPE and set(rows[1]) == PSHAPE
    full = rows[1]
    assert (full["product_id"], full["product_name"], full["quantity"], full["purchase_cost"], full["supplier_id"]) == \
        (pid, "Amoxicillin", 4, 7.5, sup)
    assert (full["date"], full["notes"], full["batch_no"], full["expiry_date"]) == ("2026-05-01", "n1", "B1", "2027-03-31")
    assert (full["hsn_code"], full["pack_size"], full["mfg_code"], full["free_qty"], full["discount_percent"],
            full["gst_percent"], full["mrp"]) == ("3004", "10x10", "ALPH", 2, 5, 12, 20.5)
    datetime.fromisoformat(full["created_at"])                              # ISO-8601, same as Flask `.isoformat()`
    sparse = rows[0]
    assert (sparse["batch_no"], sparse["expiry_date"], sparse["mrp"], sparse["supplier_id"]) == (None, None, None, None)
    assert (sparse["free_qty"], sparse["discount_percent"], sparse["gst_percent"]) == (0, 0, 0)


def test_list_turns_null_numbers_into_zero_1to1(client, db, make_tenant):
    """Flask `_purch`: `r.free_qty or 0` etc. — a NULL in the DB is shown as 0 (old rows)."""
    c, _ = make_tenant()
    pid = _product(db, c.id)
    db.add(Purchase(client_id=c.id, product_id=pid, product_name="x", quantity=1))
    db.commit()
    db.execute(text("UPDATE purchases SET free_qty = NULL, discount_percent = NULL, gst_percent = NULL"))
    db.commit()
    _login(client)
    row = client.get("/api/purchases").json()["purchases"][0]
    assert (row["free_qty"], row["discount_percent"], row["gst_percent"]) == (0, 0, 0)


def test_list_only_shows_this_shops_purchases(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa = _product(db, a.id, "A item")
    pb = _product(db, b.id, "B item")
    db.add(Purchase(client_id=a.id, product_id=pa, product_name="A item", quantity=1))
    db.add(Purchase(client_id=b.id, product_id=pb, product_name="B item", quantity=2))
    db.commit()
    _login(client, "ownerA")
    assert [p["product_name"] for p in client.get("/api/purchases").json()["purchases"]] == ["A item"]


def test_list_needs_no_permission_even_for_an_employee_with_none(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, [])
    _login(client, "emp", "pw-12345678")
    assert client.get("/api/purchases").status_code == 200


# ── POST single: the happy path ──────────────────────────────────────────────

def test_create_saves_purchase_batch_stock_and_product_refs(client, db, make_tenant):
    c, _ = make_tenant()
    sup = _supplier(db, c.id)
    pid = _product(db, c.id, "Amoxicillin", stock_qty=10, gst_percent=5)
    _login(client)
    r = client.post("/api/purchases", json={
        "product_id": pid, "quantity": 5, "purchase_cost": 8.5, "supplier_id": sup, "date": "2026-05-01",
        "notes": "  first lot  ", "batch_no": "  B1  ", "expiry_date": "2027-03-31", "mrp": "15.5",
        "hsn_code": " 3004 ", "gst_percent": 12,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["message"] == "Purchase saved & stock updated."
    (pur,) = _purchases(db)
    assert body["id"] == pur.id
    assert (pur.client_id, pur.product_id, pur.product_name, pur.quantity, pur.purchase_cost, pur.supplier_id) == \
        (c.id, pid, "Amoxicillin", 5, 8.5, sup)
    assert (pur.date, pur.notes, pur.batch_no, pur.expiry_date, pur.hsn_code, pur.gst_percent, pur.mrp) == \
        (date(2026, 5, 1), "first lot", "B1", date(2027, 3, 31), "3004", 12.0, 15.5)
    assert (pur.free_qty, pur.pack_size, pur.mfg_code) == (0, None, None)
    (batch,) = _batches(db, pid)
    assert pur.batch_id == batch.id
    assert (batch.client_id, batch.product_id, batch.supplier_id, batch.batch_no) == (c.id, pid, sup, "B1")
    assert (batch.expiry_date, batch.mrp, batch.purchase_price, batch.gst_percent, batch.hsn_code) == \
        (date(2027, 3, 31), 15.5, 8.5, 12.0, "3004")
    assert (batch.qty_received, batch.qty_remaining, batch.received_date) == (5, 5, date(2026, 5, 1))
    p = _prod(db, pid)
    assert (p.stock_qty, p.latest_batch_no, p.latest_expiry_date, p.hsn_code) == (15, "B1", date(2027, 3, 31), "3004")


def test_create_with_only_the_minimum_uses_the_defaults_and_a_placeholder_batch(client, db, make_tenant, monkeypatch):
    monkeypatch.setattr("app.core.batches._now", lambda: datetime(2026, 10, 10, 23, 59, tzinfo=timezone.utc))
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0, gst_percent=18, hsn_code="9999")
    _login(client)
    r = client.post("/api/purchases", json={"product_id": str(pid), "quantity": "3"})   # numeric strings are accepted
    assert r.status_code == 200
    (pur,) = _purchases(db)
    assert pur.date == date.today() and pur.notes == ""
    assert (pur.batch_no, pur.expiry_date, pur.hsn_code, pur.mrp, pur.supplier_id, pur.purchase_cost) == \
        (None, None, None, None, None, 0.0)
    assert pur.gst_percent == 18.0                                   # falls back to the product's own gst_percent
    (batch,) = _batches(db, pid)
    assert batch.batch_no == f"NB-{pid}-20261010"                    # placeholder, UTC date from core/batches._now
    assert (batch.qty_received, batch.qty_remaining, batch.purchase_price, batch.expiry_date, batch.mrp) == \
        (3, 3, 0, None, None)
    assert batch.hsn_code == "9999"                                  # `hsn_code or prod.hsn_code`
    p = _prod(db, pid)
    assert (p.stock_qty, p.latest_batch_no, p.latest_expiry_date, p.hsn_code) == (3, None, None, "9999")   # untouched


def test_two_purchases_without_a_batch_no_the_same_day_top_up_one_placeholder_batch(client, db, make_tenant, monkeypatch):
    monkeypatch.setattr("app.core.batches._now", lambda: datetime(2026, 10, 10, 1, 0, tzinfo=timezone.utc))
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    assert client.post("/api/purchases", json=_body(pid, quantity=5)).status_code == 200
    assert client.post("/api/purchases", json=_body(pid, quantity=3)).status_code == 200
    (batch,) = _batches(db, pid)
    assert (batch.batch_no, batch.qty_received, batch.qty_remaining) == (f"NB-{pid}-20261010", 8, 8)
    assert len(_purchases(db)) == 2 and _prod(db, pid).stock_qty == 8


def test_placeholder_batch_number_rolls_over_with_the_utc_date(client, db, make_tenant, monkeypatch):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    monkeypatch.setattr("app.core.batches._now", lambda: datetime(2026, 10, 10, 23, 59, tzinfo=timezone.utc))
    client.post("/api/purchases", json=_body(pid, quantity=1))
    monkeypatch.setattr("app.core.batches._now", lambda: datetime(2026, 10, 11, 0, 1, tzinfo=timezone.utc))
    client.post("/api/purchases", json=_body(pid, quantity=1))
    assert [b.batch_no for b in _batches(db, pid)] == [f"NB-{pid}-20261010", f"NB-{pid}-20261011"]


def test_a_new_batch_no_makes_a_second_batch_and_updates_latest_batch_no(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    _login(client)
    client.post("/api/purchases", json=_body(pid, quantity=4, batch_no="B1", expiry_date="2027-01-31"))
    client.post("/api/purchases", json=_body(pid, quantity=6, batch_no="B2", expiry_date="2028-02-29"))
    bs = _batches(db, pid)
    assert [(b.batch_no, b.qty_remaining) for b in bs] == [("B1", 4), ("B2", 6)]
    p = _prod(db, pid)
    assert (p.stock_qty, p.latest_batch_no, p.latest_expiry_date) == (10, "B2", date(2028, 2, 29))


def test_same_batch_no_tops_up_and_refreshes_reference_info_the_flask_way_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    s1 = _supplier(db, c.id, "S1")
    pid = _product(db, c.id, stock_qty=0, gst_percent=0)
    _login(client)
    assert client.post("/api/purchases", json=_body(
        pid, quantity=5, batch_no="B1", purchase_cost=8, mrp=10, gst_percent=12, hsn_code="3004", supplier_id=s1,
    )).status_code == 200
    # 2nd: cost 0 (falsy -> kept), mrp given (overwrites), expiry fills the blank, no gst (-> product's 0, which DOES
    # overwrite because the check is `is not None`), no hsn (kept), no supplier (kept).
    assert client.post("/api/purchases", json=_body(
        pid, quantity=3, batch_no="B1", purchase_cost=0, mrp=11, expiry_date="2027-03-31",
    )).status_code == 200
    (b,) = _batches(db, pid)
    assert (b.qty_received, b.qty_remaining) == (8, 8)
    assert (b.purchase_price, b.mrp, b.expiry_date, b.gst_percent, b.hsn_code, b.supplier_id) == \
        (8.0, 11.0, date(2027, 3, 31), 0.0, "3004", s1)
    # 3rd: a different expiry does NOT replace an existing one; no mrp -> mrp kept; a new cost overwrites.
    assert client.post("/api/purchases", json=_body(
        pid, quantity=1, batch_no="B1", purchase_cost=9, expiry_date="2028-01-01",
    )).status_code == 200
    (b,) = _batches(db, pid)
    assert (b.qty_received, b.qty_remaining, b.expiry_date, b.mrp, b.purchase_price) == (9, 9, date(2027, 3, 31), 11.0, 9.0)
    assert _prod(db, pid).stock_qty == 9
    # ... but the product's latest expiry follows the LATEST purchase, not the batch's kept expiry.
    assert _prod(db, pid).latest_expiry_date == date(2028, 1, 1)


def test_top_up_does_not_touch_the_batch_of_another_product_with_the_same_batch_no(client, db, make_tenant):
    c, _ = make_tenant()
    p1 = _product(db, c.id, "One")
    p2 = _product(db, c.id, "Two")
    _login(client)
    client.post("/api/purchases", json=_body(p1, quantity=2, batch_no="SHARED"))
    client.post("/api/purchases", json=_body(p2, quantity=7, batch_no="SHARED"))
    assert [(b.product_id, b.qty_remaining) for b in _batches(db)] == [(p1, 2), (p2, 7)]


def test_hsn_code_on_the_request_is_stored_on_the_product_but_a_missing_one_is_not_cleared(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, hsn_code="1111")
    _login(client)
    client.post("/api/purchases", json=_body(pid, batch_no="B1"))
    assert _prod(db, pid).hsn_code == "1111"
    (pur,) = _purchases(db)
    assert pur.hsn_code is None and _batches(db, pid)[0].hsn_code == "1111"
    client.post("/api/purchases", json=_body(pid, batch_no="B2", hsn_code="2222"))
    assert _prod(db, pid).hsn_code == "2222"


def test_text_fields_are_stripped_and_cut_to_the_column_lengths(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    client.post("/api/purchases", json=_body(pid, batch_no="B" * 80, hsn_code="9" * 30))
    (pur,) = _purchases(db)
    assert pur.batch_no == "B" * 60 and pur.hsn_code == "9" * 20
    assert _batches(db, pid)[0].batch_no == "B" * 60


def test_mrp_zero_is_stored_as_zero_but_blank_or_missing_is_null(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    for mrp in (0, "", None):
        assert client.post("/api/purchases", json=_body(pid, mrp=mrp)).status_code == 200
    assert [p.mrp for p in _purchases(db)] == [0.0, None, None]


def test_float_quantity_is_truncated_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    _login(client)
    assert client.post("/api/purchases", json=_body(pid, quantity=2.7)).status_code == 200
    assert _purchases(db)[0].quantity == 2 and _prod(db, pid).stock_qty == 2


def test_single_has_no_upper_bound_on_quantity_and_accepts_negative_cost_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    _login(client)
    assert client.post("/api/purchases", json=_body(pid, quantity=5_000_000, purchase_cost=-3)).status_code == 200
    assert _prod(db, pid).stock_qty == 5_000_000 and _purchases(db)[0].purchase_cost == -3.0


def test_single_expiry_is_iso_only_and_a_bad_one_is_dropped_not_rejected_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    for bad in ("03/27", "garbage", "2027-13-01"):
        r = client.post("/api/purchases", json=_body(pid, batch_no=f"E-{bad}", expiry_date=bad))
        assert r.status_code == 200
    assert [p.expiry_date for p in _purchases(db)] == [None, None, None]
    assert _prod(db, pid).latest_expiry_date is None


def test_supplier_id_is_int_converted_and_junk_becomes_null(client, db, make_tenant):
    c, _ = make_tenant()
    sup = _supplier(db, c.id)
    pid = _product(db, c.id)
    _login(client)
    for value in (str(sup), "abc", None):
        assert client.post("/api/purchases", json=_body(pid, supplier_id=value)).status_code == 200
    assert [p.supplier_id for p in _purchases(db)] == [sup, None, None]


def test_supplier_id_of_another_shop_is_not_checked_1to1(client, db, make_tenant):
    """Flask never compared supplier_id with the shop's own suppliers (same as products, K24)."""
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    foreign = _supplier(db, b.id, "B's supplier")
    pid = _product(db, a.id)
    _login(client, "ownerA")
    assert client.post("/api/purchases", json=_body(pid, supplier_id=foreign)).status_code == 200
    assert _purchases(db)[0].supplier_id == foreign and _batches(db, pid)[0].supplier_id == foreign


def test_empty_or_broken_json_body_is_400_select_a_product(client, db, make_tenant):
    make_tenant()
    _login(client)
    for kwargs in ({"content": b""}, {"content": b"not json"}, {"json": None}, {"json": []}):
        r = client.post("/api/purchases", **kwargs)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Select a product."}
    _nothing_saved(db)


# ── POST single: validation ──────────────────────────────────────────────────

def test_missing_product_is_400_select_a_product(client, db, make_tenant):
    make_tenant()
    _login(client)
    for body in ({"quantity": 5}, {"product_id": 0, "quantity": 5}, {"product_id": None, "quantity": 5}, {"product_id": "", "quantity": 5}):
        r = client.post("/api/purchases", json=body)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Select a product."}
    _nothing_saved(db)


def test_zero_negative_or_missing_quantity_is_400(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=10)
    _login(client)
    for q in (0, -1, None, "", "0"):
        r = client.post("/api/purchases", json={"product_id": pid, "quantity": q})
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Quantity must be > 0."}
    r = client.post("/api/purchases", json={"product_id": pid})
    assert r.status_code == 400 and r.json()["error"] == "Quantity must be > 0."
    assert _prod(db, pid).stock_qty == 10
    _nothing_saved(db)


def test_product_is_checked_before_quantity_1to1(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/purchases", json={"quantity": 0})
    assert r.json()["error"] == "Select a product."


def test_unknown_product_is_404(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/purchases", json=_body(99999))
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Product not found."}
    _nothing_saved(db)


def test_another_shops_product_is_404_and_untouched(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    foreign = _product(db, b.id, "B only", stock_qty=3)
    _login(client, "ownerA")
    r = client.post("/api/purchases", json=_body(foreign))
    assert r.status_code == 404 and r.json()["error"] == "Product not found."
    assert _prod(db, foreign).stock_qty == 3
    _nothing_saved(db)


@pytest.mark.parametrize("extra", [
    {"product_id": "abc"},
    {"quantity": "2.5"},
    {"quantity": "x"},
    {"purchase_cost": "x"},
    {"gst_percent": "x"},
    {"mrp": "x"},
    {"date": "not-a-date"},
    {"date": 5},
    {"batch_no": 5},
    {"hsn_code": 5},
    {"notes": 5},
    {"expiry_date": 5},
])
def test_unparsable_values_are_a_generic_500_and_save_nothing_1to1(db, make_tenant, extra):
    """Flask wrapped the whole handler in `except Exception` -> generic 500 (not a 400) for all of these."""
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=10)
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        body = {"product_id": pid, "quantity": 2}
        body.update(extra)
        r = cl.post("/api/purchases", json=body)
        assert r.status_code == 500 and r.json() == GENERIC_500
    assert _prod(db, pid).stock_qty == 10
    _nothing_saved(db)
    assert db.query(AuditLog).filter(AuditLog.action.like("purchase.%")).count() == 0


def test_quantity_is_parsed_before_the_zero_product_check_1to1(db, make_tenant):
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        r = cl.post("/api/purchases", json={"product_id": 0, "quantity": "abc"})
        assert r.status_code == 500 and r.json() == GENERIC_500


# ── POST single: audit [D20] ─────────────────────────────────────────────────

def test_single_purchase_writes_a_committed_audit_row_D20(client, db, make_tenant):
    c, owner = make_tenant()
    pid = _product(db, c.id, "Cetirizine")
    _login(client)
    assert client.post("/api/purchases", json=_body(pid, quantity=7, batch_no="CT-1")).status_code == 200
    assert client.post("/api/purchases", json=_body(pid, quantity=2)).status_code == 200
    db.expire_all()
    rows = db.query(AuditLog).filter_by(action="purchase.create").order_by(AuditLog.id).all()   # [D20] really committed
    assert [r.details for r in rows] == ["Purchased 7 x 'Cetirizine' (batch CT-1)", "Purchased 2 x 'Cetirizine'"]
    assert all(r.client_id == c.id and r.user_id == owner.id and r.user_label == owner.name for r in rows)


def test_failed_single_purchase_writes_no_audit_row(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    client.post("/api/purchases", json=_body(pid, quantity=0))
    client.post("/api/purchases", json=_body(99999))
    assert db.query(AuditLog).filter_by(action="purchase.create").count() == 0


def test_audit_row_in_support_mode_names_the_real_actor_D20(client, db, make_tenant):
    c, owner = make_tenant()
    pid = _product(db, c.id, "Via support")
    db.add(SupportHandoff(token="tok-purch", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-purch", follow_redirects=False).status_code == 302
    assert client.post("/api/purchases", json=_body(pid)).status_code == 200
    db.expire_all()
    row = db.query(AuditLog).filter_by(action="purchase.create").one()
    assert row.user_label == f"{owner.name} (via Support Mode — Super Admin 'root')"


# ── who may purchase ─────────────────────────────────────────────────────────

def test_employee_without_purchase_create_cannot_use_either_post(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=1)
    _employee(db, c, ["purchase.view", "purchase.return", "inventory.add"])
    _login(client, "emp", "pw-12345678")
    for r in (client.post("/api/purchases", json=_body(pid)),
              client.post("/api/purchases/bulk", json=_bulk([_item()]))):
        assert r.status_code == 403
        assert r.json() == {"success": False, "error": "Missing permission: purchase.create"}
    assert _prod(db, pid).stock_qty == 1
    _nothing_saved(db, products=1)


def test_employee_with_purchase_create_can_use_both_posts(client, db, make_tenant):
    c, emp_owner = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    emp = _employee(db, c, ["purchase.create"])
    _login(client, "emp", "pw-12345678")
    assert client.post("/api/purchases", json=_body(pid, quantity=2)).status_code == 200
    assert client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity=3)])).status_code == 200
    assert _prod(db, pid).stock_qty == 5
    assert db.query(AuditLog).filter_by(action="purchase.create").one().user_id == emp.id


# ── read-only (expired / suspended) ──────────────────────────────────────────

def test_expired_tenant_can_read_but_not_write(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=4)
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/purchases").status_code == 200
    for r in (client.post("/api/purchases", json=_body(pid)),
              client.post("/api/purchases/bulk", json=_bulk([_item()]))):
        assert r.status_code == 403 and r.json()["error"] == READONLY
    assert _prod(db, pid).stock_qty == 4
    _nothing_saved(db, products=1)


def test_suspended_tenant_cannot_write(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=4)
    _login(client)
    c.status = "suspended"
    db.commit()
    assert client.post("/api/purchases", json=_body(pid)).status_code == 403
    assert client.post("/api/purchases/bulk", json=_bulk([_item()])).status_code == 403
    assert _prod(db, pid).stock_qty == 4
    _nothing_saved(db, products=1)


# ── POST bulk: the happy path ────────────────────────────────────────────────

def test_bulk_saves_existing_and_new_products_in_one_go(client, db, make_tenant):
    c, _ = make_tenant()
    sup = _supplier(db, c.id)
    existing = _product(db, c.id, "Paracetamol 500", stock_qty=20, purchase_price=1, gst_percent=5)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk(
        [
            {"product_id": existing, "name": "Paracetamol 500", "quantity": 5, "free_qty": 1, "purchase_cost": 2.5,
             "batch_no": "P-1", "expiry_date": "03/27", "hsn_code": "3004", "pack_size": "10x10", "mfg_code": "ALPH"},
            {"name": " New Syrup ", "quantity": 10, "free_qty": 2, "purchase_cost": 50, "gst_percent": 12, "mrp": 80,
             "brand": " Cipla ", "category": " Syrup ", "hsn_code": "3004", "pack_size": "100ML", "mfg_code": "CIPL",
             "batch_no": "S-1", "expiry_date": "2028-02-29", "discount_percent": 5},
        ],
        supplier_id=str(sup), date="2026-06-15", source="ocr_invoice_scan",
    ))
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["new_products"] == 1 and body["message"] == "2 item(s) saved & stock updated."
    first, second = body["saved"]
    new_pid = second["product_id"]
    assert new_pid != existing
    assert first == {"purchase_id": first["purchase_id"], "product_id": existing, "product_name": "Paracetamol 500",
                     "quantity": 5, "free_qty": 1, "purchase_cost": 2.5, "batch_no": "P-1", "expiry_date": "2027-03-31",
                     "created_new_product": False}
    assert second == {"purchase_id": second["purchase_id"], "product_id": new_pid, "product_name": "New Syrup",
                      "quantity": 10, "free_qty": 2, "purchase_cost": 50.0, "batch_no": "S-1",
                      "expiry_date": "2028-02-29", "created_new_product": True}

    old = _prod(db, existing)           # billed + free both add to physical stock; refs refreshed; gst untouched
    assert (old.stock_qty, old.purchase_price, old.hsn_code, old.pack_size, old.mfg_code, old.latest_batch_no,
            old.latest_expiry_date, old.gst_percent) == (26, 2.5, "3004", "10x10", "ALPH", "P-1", date(2027, 3, 31), 5.0)

    new = _prod(db, new_pid)
    assert (new.client_id, new.name, new.brand, new.category, new.barcode, new.imei) == (c.id, "New Syrup", "Cipla", "Syrup", None, None)
    assert (new.purchase_price, new.selling_price, new.stock_qty, new.gst_percent, new.low_stock_threshold,
            new.supplier_id) == (50.0, 60.0, 12, 12.0, 5, sup)
    assert (new.hsn_code, new.pack_size, new.mfg_code, new.latest_batch_no, new.latest_expiry_date) == \
        ("3004", "100ML", "CIPL", "S-1", date(2028, 2, 29))

    p1, p2 = _purchases(db)
    assert (p1.product_id, p1.product_name, p1.quantity, p1.free_qty, p1.purchase_cost, p1.supplier_id, p1.date) == \
        (existing, "Paracetamol 500", 5, 1, 2.5, sup, date(2026, 6, 15))
    assert (p1.notes, p1.discount_percent, p1.gst_percent, p1.mrp) == ("Added via ocr_invoice_scan", 0.0, 0.0, None)
    assert (p2.quantity, p2.free_qty, p2.discount_percent, p2.gst_percent, p2.mrp, p2.pack_size, p2.mfg_code) == \
        (10, 2, 5.0, 12.0, 80.0, "100ML", "CIPL")
    b1, b2 = _batches(db)
    assert (b1.product_id, b1.batch_no, b1.qty_received, b1.qty_remaining, b1.expiry_date, b1.received_date, b1.supplier_id) == \
        (existing, "P-1", 6, 6, date(2027, 3, 31), date(2026, 6, 15), sup)
    assert (b2.product_id, b2.batch_no, b2.qty_received, b2.qty_remaining, b2.purchase_price, b2.gst_percent, b2.mrp,
            b2.hsn_code) == (new_pid, "S-1", 12, 12, 50.0, 12.0, 80.0, "3004")
    assert (p1.batch_id, p2.batch_id) == (b1.id, b2.id)


def test_bulk_defaults_without_optional_fields(client, db, make_tenant, monkeypatch):
    monkeypatch.setattr("app.core.batches._now", lambda: datetime(2026, 10, 10, 8, 0, tzinfo=timezone.utc))
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([{"name": "Plain", "quantity": 4}]))
    assert r.status_code == 200
    s = r.json()["saved"][0]
    assert (s["free_qty"], s["purchase_cost"], s["batch_no"], s["expiry_date"], s["created_new_product"]) == (0, 0.0, None, None, True)
    (prod,) = db.query(Product).all()
    assert (prod.purchase_price, prod.selling_price, prod.stock_qty, prod.gst_percent, prod.supplier_id) == (0.0, 0, 4, 0.0, None)
    (pur,) = _purchases(db)
    assert pur.date == date.today() and pur.notes == "" and pur.batch_no is None
    (batch,) = _batches(db)
    assert batch.batch_no == f"NB-{prod.id}-20261010" and (batch.qty_received, batch.qty_remaining) == (4, 4)


def test_bulk_selling_price_guess_is_cost_times_1_2_rounded_to_2_places(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([_item("Odd cost", purchase_cost=33.33), _item("Free item", purchase_cost=0)]))
    prods = {p.name: p for p in db.query(Product).all()}
    assert prods["Odd cost"].selling_price == 40.0          # round(33.33 * 1.2, 2) = 40.0
    assert prods["Free item"].selling_price == 0


def test_bulk_notes_keep_what_was_sent_else_added_via_source_else_blank(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, notes="  mine  "), _item(product_id=pid)], source="scan"))
    client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid)]))
    assert [p.notes for p in _purchases(db)] == ["mine", "Added via scan", ""]


def test_bulk_stock_adds_to_what_is_already_there_and_cost_zero_keeps_the_reference_price(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=10, purchase_price=7)
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity=5, purchase_cost=0)]))
    p = _prod(db, pid)
    assert (p.stock_qty, p.purchase_price) == (15, 7.0)
    client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity=1, purchase_cost=9)]))
    assert _prod(db, pid).purchase_price == 9.0


def test_bulk_uses_the_items_gst_not_the_products_1to1(client, db, make_tenant):
    """Unlike the single route there is no `or prod.gst_percent` fallback on bulk."""
    c, _ = make_tenant()
    pid = _product(db, c.id, gst_percent=18)
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid)]))
    assert _purchases(db)[0].gst_percent == 0.0 and _batches(db, pid)[0].gst_percent == 0.0
    assert _prod(db, pid).gst_percent == 18.0


# ── POST bulk: product matching ──────────────────────────────────────────────

def test_bulk_matches_an_existing_product_by_name_case_insensitively(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Paracetamol 500", stock_qty=1)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item("  paracetamol 500  ", quantity=4)]))
    assert r.json()["new_products"] == 0 and r.json()["saved"][0]["product_id"] == pid
    assert db.query(Product).count() == 1 and _prod(db, pid).stock_qty == 5


def test_bulk_never_matches_another_shops_product_by_name(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    theirs = _product(db, b.id, "Shared Name", stock_qty=9)
    _login(client, "ownerA")
    r = client.post("/api/purchases/bulk", json=_bulk([_item("Shared Name", quantity=3)]))
    assert r.status_code == 200 and r.json()["new_products"] == 1
    mine = r.json()["saved"][0]["product_id"]
    assert mine != theirs and _prod(db, mine).client_id == a.id and _prod(db, mine).stock_qty == 3
    assert _prod(db, theirs).stock_qty == 9
    assert all(bt.client_id == a.id for bt in _batches(db))


def test_bulk_ignores_another_shops_product_id_and_falls_back_to_name_then_creates(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    theirs = _product(db, b.id, "B only", stock_qty=9)
    _login(client, "ownerA")
    r = client.post("/api/purchases/bulk", json=_bulk([_item("Brand New", product_id=theirs, quantity=2)]))
    assert r.status_code == 200 and r.json()["new_products"] == 1
    assert r.json()["saved"][0]["product_id"] != theirs
    assert _prod(db, theirs).stock_qty == 9


def test_bulk_junk_or_unknown_product_id_falls_back_to_the_name(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Named", stock_qty=0)
    _login(client)
    for junk in ("abc", 99999, [1], {"a": 1}):
        r = client.post("/api/purchases/bulk", json=_bulk([_item("Named", product_id=junk, quantity=1)]))
        assert r.status_code == 200 and r.json()["saved"][0]["product_id"] == pid
    assert _prod(db, pid).stock_qty == 4 and db.query(Product).count() == 1


def test_bulk_explicit_product_id_wins_over_the_name(client, db, make_tenant):
    c, _ = make_tenant()
    one = _product(db, c.id, "One", stock_qty=0)
    two = _product(db, c.id, "Two", stock_qty=0)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item("Two", product_id=one, quantity=3)]))
    assert r.json()["saved"][0]["product_id"] == one
    assert (_prod(db, one).stock_qty, _prod(db, two).stock_qty) == (3, 0)
    assert _purchases(db)[0].product_name == "One"       # the stored name is the product's, not the scanned text


def test_bulk_same_new_name_twice_in_one_request_creates_one_product(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item("Twice", quantity=2), _item("TWICE", quantity=3)]))
    assert r.status_code == 200 and r.json()["new_products"] == 1
    flags = [s["created_new_product"] for s in r.json()["saved"]]
    assert flags == [True, False]
    (prod,) = db.query(Product).all()
    assert prod.stock_qty == 5 and len(_purchases(db)) == 2


def test_bulk_same_batch_twice_in_one_request_tops_up_one_batch(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([
        _item(product_id=pid, quantity=2, free_qty=1, batch_no="B1"),
        _item(product_id=pid, quantity=4, batch_no="B1"),
        _item(product_id=pid, quantity=1, batch_no="B2"),
    ]))
    assert [(b.batch_no, b.qty_received, b.qty_remaining) for b in _batches(db, pid)] == [("B1", 7, 7), ("B2", 1, 1)]


# ── POST bulk: field parsing ─────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("03/27", date(2027, 3, 31)),
    ("3/27", date(2027, 3, 31)),
    ("03/2027", date(2027, 3, 31)),
    ("02/28", date(2028, 2, 29)),            # leap year -> last day of the month
    ("02/27", date(2027, 2, 28)),
    ("12/99", date(2099, 12, 31)),
    ("2027-03-31", date(2027, 3, 31)),
    ("13/27", None),
    ("00/27", None),
    ("03/27/1", None),
    ("garbage", None),
    ("2027-02-30", None),
    ("", None),
])
def test_bulk_expiry_formats(client, db, make_tenant, raw, expected):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, expiry_date=raw)]))
    assert r.status_code == 200                                      # an unparsable expiry never fails the batch
    assert r.json()["saved"][0]["expiry_date"] == (expected.isoformat() if expected else None)
    assert _purchases(db)[0].expiry_date == expected
    assert _prod(db, pid).latest_expiry_date == expected


def test_bulk_free_qty_rules(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    _login(client)
    cases = [(3, 3), (-2, 0), (100001, 0), (100000, 100000), ("abc", 0), ("", 0), (None, 0), (2.9, 2), ("4", 4)]
    for free, expected in cases:
        r = client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity=1, free_qty=free)]))
        assert r.status_code == 200 and r.json()["saved"][0]["free_qty"] == expected, (free, expected)
    assert _prod(db, pid).stock_qty == sum(1 + e for _, e in cases)


def test_bulk_mrp_discount_and_gst_fall_back_silently_when_unparsable(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([
        _item(product_id=pid, mrp="x", discount_percent="y", gst_percent="z"),   # junk -> defaults, no error
        _item(product_id=pid, mrp=0, discount_percent="7.5", gst_percent="12", batch_no="B2"),
        _item(product_id=pid, mrp="", batch_no="B3"),
    ]))
    assert r.status_code == 200
    a, b, cc = _purchases(db)
    assert (a.mrp, a.discount_percent, a.gst_percent) == (None, 0.0, 0.0)
    assert (b.mrp, b.discount_percent, b.gst_percent) == (0.0, 7.5, 12.0)
    assert cc.mrp is None


def test_bulk_quantity_and_cost_accept_numeric_strings_and_truncate_float_quantity_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity="5", purchase_cost="2.5"),
                                                       _item(product_id=pid, quantity=2.9)]))
    assert r.status_code == 200
    assert [s["quantity"] for s in r.json()["saved"]] == [5, 2] and r.json()["saved"][0]["purchase_cost"] == 2.5
    assert _prod(db, pid).stock_qty == 7


def test_bulk_text_fields_are_stripped_and_cut_to_length(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([_item(
        batch_no=" " + "B" * 80, hsn_code="9" * 30, pack_size="P" * 50, mfg_code="M" * 50,
    )]))
    (pur,) = _purchases(db)
    assert (pur.batch_no, pur.hsn_code, pur.pack_size, pur.mfg_code) == ("B" * 60, "9" * 20, "P" * 40, "M" * 40)


def test_bulk_supplier_id_is_int_converted_junk_becomes_null_and_foreign_id_is_not_checked_1to1(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    foreign = _supplier(db, b.id)
    _login(client, "ownerA")
    client.post("/api/purchases/bulk", json=_bulk([_item("X1")], supplier_id="abc"))
    client.post("/api/purchases/bulk", json=_bulk([_item("X2")], supplier_id=foreign))
    got = {p.product_name: p.supplier_id for p in _purchases(db)}
    assert got == {"X1": None, "X2": foreign}
    assert {p.name: p.supplier_id for p in db.query(Product).all()} == {"X1": None, "X2": foreign}


def test_bulk_explicit_date_is_used_for_the_purchase_and_the_batch(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/purchases/bulk", json=_bulk([_item(batch_no="B1")], date="2026-01-31"))
    assert _purchases(db)[0].date == date(2026, 1, 31) and _batches(db)[0].received_date == date(2026, 1, 31)


# ── POST bulk: validation ────────────────────────────────────────────────────

def test_bulk_without_items_is_400(client, db, make_tenant):
    make_tenant()
    _login(client)
    for body in ({}, {"items": []}, {"items": None}, {"items": "abc"}, {"items": {"a": 1}}, {"items": 5}):
        r = client.post("/api/purchases/bulk", json=body)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "No items to save."}, body
    for raw in (b"", b"not json"):
        r = client.post("/api/purchases/bulk", content=raw)
        assert r.status_code == 400 and r.json()["error"] == "No items to save."
    _nothing_saved(db, products=0)


def test_bulk_item_cap_is_200(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, stock_qty=0)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity=1)] * 201))
    assert r.status_code == 400 and r.json()["error"] == "Too many items in one batch (max 200)."
    _nothing_saved(db)
    r = client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid, quantity=1)] * 200))
    assert r.status_code == 200 and len(r.json()["saved"]) == 200
    assert _prod(db, pid).stock_qty == 200 and len(_purchases(db)) == 200
    assert [b.qty_remaining for b in _batches(db, pid)] == [200]     # all 200 lines topped up one placeholder batch


def test_bulk_invalid_date_is_400_but_a_non_string_date_is_a_500_1to1(db, make_tenant):
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        for bad in ("2026-13-45", "not-a-date", "31/12/2026"):
            r = cl.post("/api/purchases/bulk", json=_bulk([_item()], date=bad))
            assert r.status_code == 400 and r.json() == {"success": False, "error": "Invalid date."}, bad
        r = cl.post("/api/purchases/bulk", json=_bulk([_item()], date=5))
        assert r.status_code == 500 and r.json() == GENERIC_500
    _nothing_saved(db, products=0)


@pytest.mark.parametrize("item, message", [
    ("just a string", "Item 1: malformed item."),
    (None, "Item 1: malformed item."),
    ([1, 2], "Item 1: malformed item."),
    ({"quantity": 1}, "Item 1: product name is required."),
    ({"name": "   ", "quantity": 1}, "Item 1: product name is required."),
    ({"name": "", "quantity": "abc"}, "Item 1: product name is required."),                   # name is checked before numbers
    ({"name": " Aspirin ", "quantity": "abc"}, "Item 1 (Aspirin): quantity/cost must be numbers."),
    ({"name": "Aspirin", "quantity": 1, "purchase_cost": "free"}, "Item 1 (Aspirin): quantity/cost must be numbers."),
    ({"name": "Aspirin", "quantity": "2.5"}, "Item 1 (Aspirin): quantity/cost must be numbers."),
    ({"name": "Aspirin", "quantity": [1]}, "Item 1 (Aspirin): quantity/cost must be numbers."),
    ({"name": "Aspirin"}, "Item 1 (Aspirin): quantity must be > 0."),
    ({"name": "Aspirin", "quantity": 0}, "Item 1 (Aspirin): quantity must be > 0."),
    ({"name": "Aspirin", "quantity": -4}, "Item 1 (Aspirin): quantity must be > 0."),
    ({"name": "Aspirin", "quantity": 100001}, "Item 1 (Aspirin): quantity looks unrealistic."),
    ({"name": "Aspirin", "quantity": 1, "purchase_cost": -0.01}, "Item 1 (Aspirin): cost cannot be negative."),
    ({"name": "Aspirin", "quantity": 0, "purchase_cost": -1}, "Item 1 (Aspirin): quantity must be > 0."),   # qty before cost
])
def test_bulk_item_errors_are_400_with_the_flask_message(client, db, make_tenant, item, message):
    make_tenant()
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([item]))
    assert r.status_code == 400 and r.json() == {"success": False, "error": message}
    _nothing_saved(db, products=0)


def test_bulk_quantity_100000_is_allowed(client, db, make_tenant):
    make_tenant()
    _login(client)
    assert client.post("/api/purchases/bulk", json=_bulk([_item(quantity=100000)])).status_code == 200


def test_bulk_error_message_counts_items_from_one(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item("Good"), _item("Good 2"), {"name": "Bad", "quantity": 0}]))
    assert r.status_code == 400 and r.json()["error"] == "Item 3 (Bad): quantity must be > 0."


def test_bulk_is_all_or_nothing_when_a_later_item_is_rejected(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Existing", stock_qty=10, purchase_price=3)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([
        _item(product_id=pid, quantity=5, purchase_cost=9, batch_no="B1", expiry_date="03/27"),   # would be fine alone
        _item("Brand New", quantity=2),                                                            # would create a product
        {"name": "Broken", "quantity": 0},                                                         # -> 400
    ]))
    assert r.status_code == 400 and r.json()["error"] == "Item 3 (Broken): quantity must be > 0."
    p = _prod(db, pid)
    assert (p.stock_qty, p.purchase_price, p.latest_batch_no, p.latest_expiry_date) == (10, 3.0, None, None)
    _nothing_saved(db, products=1)


def test_bulk_is_all_or_nothing_when_a_later_item_crashes_with_a_500_1to1(db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id, "Existing", stock_qty=10)
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        r = cl.post("/api/purchases/bulk", json=_bulk([
            _item(product_id=pid, quantity=5),
            _item("New one", quantity=1),
            {"name": "Crash", "quantity": 1, "batch_no": 5},            # `(5 or "").strip()` -> AttributeError -> 500
        ]))
        assert r.status_code == 500 and r.json() == GENERIC_500
    assert _prod(db, pid).stock_qty == 10
    _nothing_saved(db, products=1)


@pytest.mark.parametrize("item", [
    {"name": "X", "quantity": 1, "brand": 5},
    {"name": "X", "quantity": 1, "notes": 5},
    {"name": "X", "quantity": 1, "pack_size": 5},
    {"name": "X", "quantity": 1, "expiry_date": 5},
    {"name": 5, "quantity": 1},
])
def test_bulk_non_string_text_values_are_a_generic_500_1to1(db, make_tenant, item):
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        r = cl.post("/api/purchases/bulk", json=_bulk([item]))
        assert r.status_code == 500 and r.json() == GENERIC_500
    _nothing_saved(db, products=0)


def test_bulk_non_string_source_is_a_generic_500_1to1(db, make_tenant):
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        r = cl.post("/api/purchases/bulk", json=_bulk([_item()], source=5))
        assert r.status_code == 500 and r.json() == GENERIC_500
    _nothing_saved(db, products=0)


def test_bulk_infinite_free_qty_is_a_generic_500_1to1(db, make_tenant):
    """`int(float('inf'))` raises OverflowError, which Flask's `_num` did not catch (only ValueError / TypeError)."""
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as cl:
        _login(cl)
        raw = b'{"items":[{"name":"Inf","quantity":1,"free_qty":Infinity}]}'
        r = cl.post("/api/purchases/bulk", content=raw, headers={"Content-Type": "application/json"})
        assert r.status_code == 500 and r.json() == GENERIC_500
    _nothing_saved(db, products=0)


# ── POST bulk: audit (none — kept 1:1) ───────────────────────────────────────

def test_bulk_writes_no_audit_row_and_neither_does_the_product_it_creates_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    pid = _product(db, c.id)
    _login(client)
    r = client.post("/api/purchases/bulk", json=_bulk([_item(product_id=pid), _item("Brand New Item")]))
    assert r.status_code == 200 and r.json()["new_products"] == 1
    assert db.query(AuditLog).filter(
        AuditLog.action.like("purchase.%") | AuditLog.action.like("inventory.%")
    ).count() == 0


# ── tenant isolation, end to end ─────────────────────────────────────────────

def test_two_shops_never_see_or_change_each_others_purchases_or_batches(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa = _product(db, a.id, "Same", stock_qty=0)
    pb = _product(db, b.id, "Same", stock_qty=0)
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        assert ca.post("/api/purchases", json=_body(pa, quantity=2, batch_no="X")).status_code == 200
        assert cb.post("/api/purchases", json=_body(pb, quantity=9, batch_no="X")).status_code == 200
        assert cb.post("/api/purchases", json=_body(pa, quantity=1)).status_code == 404
        assert ca.post("/api/purchases/bulk", json=_bulk([_item("Same", quantity=3, batch_no="X")])).status_code == 200
        assert [p["quantity"] for p in ca.get("/api/purchases").json()["purchases"]] == [3, 2]
        assert [p["quantity"] for p in cb.get("/api/purchases").json()["purchases"]] == [9]
    assert (_prod(db, pa).stock_qty, _prod(db, pb).stock_qty) == (5, 9)
    ba, bb = _batches(db, pa), _batches(db, pb)
    assert [(x.client_id, x.qty_remaining) for x in ba] == [(a.id, 5)]
    assert [(x.client_id, x.qty_remaining) for x in bb] == [(b.id, 9)]
