"""Steps 4i / 4j — billing core + sales read, ported from Flask routes.py L1229-L1413 (+ K4 invoice-number lock, D25)."""
import json
from datetime import date

import pytest

from app.models.business import Product, ProductBatch, Sale, SaleItem, SalePayment
from app.models.tenant import AuditLog
from tests.test_client_purchases import _employee

PW = "correct-horse-battery"
EMPLOYEE_PW = "pw-12345678"
DENIED = {"success": False, "error": "Access Denied"}
GENERIC = {"success": False, "error": "Something went wrong. Please try again."}
TODAY = date(2026, 10, 12)


@pytest.fixture(autouse=True)
def _pin_today(monkeypatch):
    monkeypatch.setattr("app.core.billing._today", lambda: TODAY)


def _login(client, username="ownerA", password=PW):
    assert client.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200


def _product(db, tenant_id, *, name="Paracetamol", stock=10, sell=100.0, cost=60.0, gst=12.0):
    p = Product(client_id=tenant_id, name=name, stock_qty=stock, selling_price=sell, purchase_price=cost,
                gst_percent=gst, barcode="BC1", imei="")
    db.add(p)
    db.commit()
    return p.id


def _batch(db, tenant_id, product_id, batch_no, expiry, remaining):
    b = ProductBatch(client_id=tenant_id, product_id=product_id, batch_no=batch_no, expiry_date=expiry,
                     qty_received=remaining, qty_remaining=remaining, purchase_price=1)
    db.add(b)
    db.commit()
    return b.id


def _bill(client, pid, qty=1, **extra):
    return client.post("/api/sales", json={"items": [{"product_id": pid, "quantity": qty}], **extra})


def _stock(db, pid):
    db.expire_all()
    return db.get(Product, pid).stock_qty


def test_item_gst_apportions_discount_and_refunds_original_tax(client, db, make_tenant):
    tenant, _ = make_tenant()
    first = _product(db, tenant.id, gst=5)
    second = _product(db, tenant.id, name="Second medicine", gst=18)
    db.get(Product, first).hsn_code = "3004"
    db.get(Product, second).hsn_code = "3003"
    db.commit()
    _login(client)
    response = client.post("/api/sales", json={
        "gst_by_item": True, "discount_type": "percent", "discount_value": 10,
        "items": [{"product_id": first, "quantity": 2}, {"product_id": second, "quantity": 1}],
    })
    assert response.status_code == 200, response.text
    sale_id = response.json()["sale_id"]
    invoice = client.get(f"/api/sales/{sale_id}").json()
    assert invoice["sale"]["gst_amount"] == 25.2
    line = next(item for item in invoice["items"] if item["product_id"] == first)
    assert (line["taxable_amount"], line["tax_amount"], line["hsn_code"]) == (180, 9, "3004")
    url = f"/api/sales/{sale_id}/refund"
    for _ in range(2):
        refund = client.post(url, json={"items": [{"sale_item_id": line["id"], "quantity": 1}]})
        assert refund.status_code == 200, refund.text
        assert refund.json()["refund_amount"] == 94.5
    assert client.post(url, json={"items": [{"sale_item_id": line["id"], "quantity": 1}]}).status_code == 400
    report = client.get("/api/reports/gst").json()
    assert report["sales"]["totals"]["net_gst"] == 16.2
    assert report["sales"]["totals"]["bills"] == 1
    assert [(row["hsn"], row["gst"]) for row in report["sales_hsn"]] == [("3003", 16.2), ("3004", 0)]


def test_strip_medicine_uses_tablets_for_stock_and_snapshots_strip_size(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=30, sell=2)
    db.get(Product, pid).tablets_per_strip = 10
    db.commit()
    _login(client)
    sale = _bill(client, pid, qty=13, gst_by_item=True)
    assert sale.status_code == 200, sale.text
    sale_id = sale.json()["sale_id"]
    assert _stock(db, pid) == 17
    invoice = client.get(f"/api/sales/{sale_id}").json()
    item = invoice["items"][0]
    assert item["quantity"] == 13 and item["tablets_per_strip"] == 10 and item["total_price"] == 26
    refund = client.post(f"/api/sales/{sale_id}/refund", json={"items": [{"sale_item_id": item["id"], "quantity": 3}]})
    assert refund.status_code == 200, refund.text
    assert _stock(db, pid) == 20


# ── auth / permissions ───────────────────────────────────────────────────────

def test_all_routes_require_login(client):
    rs = (client.get("/api/billing/new-invoice-no"), client.post("/api/sales", json={"items": []}),
          client.get("/api/sales"), client.get("/api/sales/1"))
    assert all(r.status_code == 403 and r.json() == DENIED for r in rs)


def test_post_needs_billing_create_but_reads_are_login_only(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _employee(db, tenant, [], username="nobody")
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.post("/api/sales", json={"items": [{"product_id": pid, "quantity": 1}]}).status_code == 403
    assert client.get("/api/billing/new-invoice-no").status_code == 200
    assert client.get("/api/sales").status_code == 200
    assert _stock(db, pid) == 10
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.create"], username="biller")
    _login(client, "biller", EMPLOYEE_PW)
    assert _bill(client, pid).status_code == 200


def test_suspended_tenant_cannot_bill_but_can_read(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    tenant.status = "suspended"
    db.add(tenant)
    db.commit()
    assert _bill(client, pid).status_code == 403
    assert client.get("/api/sales").status_code == 200
    assert _stock(db, pid) == 10


# ── invoice numbers (K4) ─────────────────────────────────────────────────────

def test_new_invoice_no_starts_at_0001_and_follows_sales(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    assert client.get("/api/billing/new-invoice-no").json() == {"success": True, "invoice_no": "INV-20261012-0001"}
    assert _bill(client, pid).json()["invoice_no"] == "INV-20261012-0001"
    assert _bill(client, pid).json()["invoice_no"] == "INV-20261012-0002"
    assert client.get("/api/billing/new-invoice-no").json()["invoice_no"] == "INV-20261012-0003"


def test_invoice_numbers_are_per_tenant(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa, pb = _product(db, a.id), _product(db, b.id)
    _login(client, "ownerA")
    assert _bill(client, pa).json()["invoice_no"].endswith("-0001")
    client.get("/api/auth/logout")
    _login(client, "ownerB")
    assert client.get("/api/billing/new-invoice-no").json()["invoice_no"].endswith("-0001")
    assert _bill(client, pb).json()["invoice_no"].endswith("-0001")


def test_sequence_continues_from_newest_sale_of_today_and_resets_daily(client, db, make_tenant, monkeypatch):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    db.add(Sale(client_id=tenant.id, invoice_no="INV-20261011-0050"))
    db.add(Sale(client_id=tenant.id, invoice_no="INV-20261012-0009"))
    db.add(Sale(client_id=tenant.id, invoice_no="REF-20261012-0077"))   # refunds never feed the INV sequence
    db.commit()
    _login(client)
    assert _bill(client, pid).json()["invoice_no"] == "INV-20261012-0010"
    monkeypatch.setattr("app.core.billing._today", lambda: date(2026, 10, 13))
    assert _bill(client, pid).json()["invoice_no"] == "INV-20261013-0001"


def test_k4_shop_row_is_locked_before_products_and_before_the_invoice_number_is_read(client, db, make_tenant, monkeypatch):
    from sqlalchemy.orm import Query

    import app.routers.sales as sales_mod

    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    order = []
    real_lock, real_gen = Query.with_for_update, sales_mod.generate_invoice_no

    def spy_lock(self, *a, **k):
        order.append(self.column_descriptions[0]["entity"].__name__)
        return real_lock(self, *a, **k)

    def spy_gen(t):
        order.append("invoice")
        return real_gen(t)

    monkeypatch.setattr(Query, "with_for_update", spy_lock)
    monkeypatch.setattr(sales_mod, "generate_invoice_no", spy_gen)
    assert _bill(client, pid).status_code == 200
    assert order[0] == "Client" and order.index("Product") < order.index("invoice")


# ── validation (Flask order) ─────────────────────────────────────────────────

@pytest.mark.parametrize("body", [{}, {"items": []}, {"items": None}])
def test_no_items_is_400(client, make_tenant, body):
    make_tenant()
    _login(client)
    r = client.post("/api/sales", json=body)
    assert r.status_code == 400 and r.json() == {"success": False, "error": "Add at least one product."}


@pytest.mark.parametrize("extra", [{"discount_value": "abc"}, {"gst_percent": "x"}, {"discount": [1]}])
def test_non_numeric_discount_or_gst_is_400(client, db, make_tenant, extra):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    r = _bill(client, pid, **extra)
    assert r.status_code == 400 and r.json()["error"] == "Discount and GST must be numbers."


@pytest.mark.parametrize("qty", [0, -3])
def test_quantity_must_be_positive(client, db, make_tenant, qty):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    r = _bill(client, pid, qty)
    assert r.status_code == 400 and r.json()["error"] == "Quantity must be > 0."


def test_unknown_and_foreign_product_are_404(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    foreign = _product(db, b.id)
    _login(client, "ownerA")
    for pid in (9999, foreign):
        r = _bill(client, pid)
        assert r.status_code == 404 and r.json()["error"] == f"Product id={pid} not found."
    assert _stock(db, foreign) == 10


def test_insufficient_stock_is_400_and_changes_nothing(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, name="Cetirizine", stock=3)
    _login(client)
    r = _bill(client, pid, 4)
    assert r.status_code == 400 and r.json()["error"] == "Insufficient stock for 'Cetirizine'. Available: 3"
    assert _stock(db, pid) == 3 and db.query(Sale).count() == 0


def test_second_line_failing_leaves_first_line_untouched(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    r = client.post("/api/sales", json={"items": [{"product_id": pid, "quantity": 2}, {"product_id": 9999, "quantity": 1}]})
    assert r.status_code == 404
    assert _stock(db, pid) == 10 and db.query(Sale).count() == 0 and db.query(SaleItem).count() == 0


@pytest.mark.parametrize("items", [[{"product_id": "abc", "quantity": 1}], [{"quantity": 1}], ["x"], "abc",
                                   [{"product_id": 1, "quantity": "two"}]])
def test_garbage_items_are_a_generic_500_like_flask(client, db, make_tenant, items):
    tenant, _ = make_tenant()
    _product(db, tenant.id)
    _login(client)
    r = client.post("/api/sales", json={"items": items})
    assert r.status_code == 500 and r.json() == GENERIC


def test_bad_split_amount_is_a_generic_500_and_rolls_back(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    r = _bill(client, pid, payment_splits=[{"amount": "lots", "mode": "Cash"}])
    assert r.status_code == 500 and r.json() == GENERIC
    assert _stock(db, pid) == 10 and db.query(Sale).count() == 0


# ── money math ───────────────────────────────────────────────────────────────

def test_amount_discount_and_gst_math_profit_and_stock(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=100, cost=60)
    _login(client)
    r = _bill(client, pid, 2, discount_value=20, gst_percent=5, customer_name="  Asha ", customer_phone=" 99 ")
    assert r.status_code == 200
    sid = r.json()["sale_id"]
    sale = client.get(f"/api/sales/{sid}").json()["sale"]
    assert (sale["subtotal"], sale["discount"], sale["gst_amount"], sale["grand_total"]) == (200.0, 20.0, 9.0, 189.0)
    assert sale["profit"] == 60.0 and sale["status"] == "paid" and sale["amount_paid"] == 189.0
    assert (sale["customer_name"], sale["customer_phone"], sale["payment_mode"]) == ("Asha", "99", "Cash")
    assert sale["discount_type"] == "amount" and sale["payment_splits"] == "[]"
    assert _stock(db, pid) == 8


def test_percent_discount_and_cap_at_subtotal(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=50, cost=10)
    _login(client)
    s1 = client.get(f"/api/sales/{_bill(client, pid, 2, discount_type='percent', discount_value=10).json()['sale_id']}").json()["sale"]
    assert (s1["subtotal"], s1["discount"], s1["grand_total"]) == (100.0, 10.0, 90.0)
    s2 = client.get(f"/api/sales/{_bill(client, pid, 1, discount_type='percent', discount_value=150).json()['sale_id']}").json()["sale"]
    assert (s2["discount"], s2["grand_total"], s2["amount_paid"]) == (50.0, 0.0, 0.0)
    s3 = client.get(f"/api/sales/{_bill(client, pid, 1, discount_value=999).json()['sale_id']}").json()["sale"]
    assert (s3["discount"], s3["grand_total"]) == (50.0, 0.0)


def test_discount_key_is_the_fallback_for_discount_value(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100)
    _login(client)
    sale = client.get(f"/api/sales/{_bill(client, pid, 1, discount=15).json()['sale_id']}").json()["sale"]
    assert sale["discount"] == 15.0 and sale["discount_value"] == 15.0


def test_rounding_is_two_decimals(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=33.333, cost=10)
    _login(client)
    sale = client.get(f"/api/sales/{_bill(client, pid, 3, gst_percent=7).json()['sale_id']}").json()["sale"]
    assert sale["subtotal"] == 100.0 and sale["gst_amount"] == 7.0 and sale["grand_total"] == 107.0


# ── payments ─────────────────────────────────────────────────────────────────

def test_due_sale_has_zero_paid_and_ignores_splits(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100)
    _login(client)
    r = _bill(client, pid, 1, is_due=True, payment_splits=[{"amount": 50, "mode": "UPI"}])
    sale = client.get(f"/api/sales/{r.json()['sale_id']}").json()
    assert sale["sale"]["status"] == "due" and sale["sale"]["amount_paid"] == 0.0
    assert sale["payments"] == [] and sale["balance"] == 100.0 and sale["total_paid"] == 0.0
    assert db.query(SalePayment).count() == 0


def test_split_payments_create_rows_for_positive_amounts_only(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100)
    _login(client)
    splits = [{"amount": 60, "mode": " UPI "}, {"amount": 0, "mode": "Cash"}, {"amount": "40"}]
    r = _bill(client, pid, 1, payment_splits=splits, payment_mode="Split")
    body = client.get(f"/api/sales/{r.json()['sale_id']}").json()
    assert body["sale"]["amount_paid"] == 100.0 and body["sale"]["payment_mode"] == "Split"
    assert json.loads(body["sale"]["payment_splits"]) == splits
    assert [(p["amount"], p["mode"], p["note"]) for p in body["payments"]] == [(60.0, "UPI", "Split payment"), (40.0, "Cash", "Split payment")]
    assert body["total_paid"] == 100.0 and body["balance"] == 0.0


def test_no_splits_means_no_payment_rows_and_fully_paid(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100, gst=0)
    _login(client)
    body = client.get(f"/api/sales/{_bill(client, pid, 1).json()['sale_id']}").json()
    # no split rows, but paid in full: balance is 0 (it used to read 100.0 = "fully due" - fixed 2026-10-23, core.billing.sale_paid)
    assert body["sale"]["amount_paid"] == 100.0 and body["payments"] == [] and body["total_paid"] == 100.0 and body["balance"] == 0


# ── FEFO ─────────────────────────────────────────────────────────────────────

def _remaining(db, tenant_id):
    db.expire_all()
    return {b.batch_no: b.qty_remaining for b in db.query(ProductBatch).filter_by(client_id=tenant_id)}


def test_fefo_draws_earliest_expiry_first_null_last(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=12)
    _batch(db, tenant.id, pid, "NOEXP", None, 5)
    _batch(db, tenant.id, pid, "LATE", date(2027, 6, 1), 5)
    _batch(db, tenant.id, pid, "EARLY", date(2026, 12, 1), 2)
    _login(client)
    sid = _bill(client, pid, 4).json()["sale_id"]
    assert _remaining(db, tenant.id) == {"NOEXP": 5, "LATE": 3, "EARLY": 0}
    item = client.get(f"/api/sales/{sid}").json()["items"][0]
    assert item["batch_no"] == "EARLY" and item["expiry_date"] == "2026-12-01"
    assert _bill(client, pid, 6).status_code == 200
    assert _remaining(db, tenant.id) == {"NOEXP": 2, "LATE": 0, "EARLY": 0}


def test_fefo_tie_breaks_on_lowest_id_and_skips_empty_batches(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=6)
    _batch(db, tenant.id, pid, "EMPTY", date(2026, 1, 1), 0)
    _batch(db, tenant.id, pid, "FIRST", date(2027, 1, 1), 3)
    _batch(db, tenant.id, pid, "SECOND", date(2027, 1, 1), 3)
    _login(client)
    sid = _bill(client, pid, 2).json()["sale_id"]
    assert _remaining(db, tenant.id) == {"EMPTY": 0, "FIRST": 1, "SECOND": 3}
    assert client.get(f"/api/sales/{sid}").json()["items"][0]["batch_no"] == "FIRST"


def test_legacy_stock_without_batches_still_bills(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=5)
    _login(client)
    sid = _bill(client, pid, 5).json()["sale_id"]
    item = client.get(f"/api/sales/{sid}").json()["items"][0]
    assert item["batch_no"] is None and item["expiry_date"] is None and _stock(db, pid) == 0


def test_batches_cover_only_part_of_the_quantity(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _batch(db, tenant.id, pid, "ONLY", date(2027, 1, 1), 3)
    _login(client)
    sid = _bill(client, pid, 5).json()["sale_id"]
    assert _remaining(db, tenant.id) == {"ONLY": 0} and _stock(db, pid) == 5
    assert client.get(f"/api/sales/{sid}").json()["items"][0]["batch_no"] == "ONLY"


def test_other_tenants_batches_are_never_touched(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa, pb = _product(db, a.id), _product(db, b.id)
    _batch(db, b.id, pb, "B-BATCH", date(2026, 11, 1), 4)
    _login(client, "ownerA")
    assert _bill(client, pa, 3).status_code == 200
    assert _remaining(db, b.id) == {"B-BATCH": 4}


# ── Flask quirks kept 1:1 (D25) ──────────────────────────────────────────────

def test_item_snapshot_fields_come_from_the_product(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, name="Dolo 650", sell=30, cost=18, gst=5)
    _login(client)
    item = client.get(f"/api/sales/{_bill(client, pid, 2).json()['sale_id']}").json()["items"][0]
    assert (item["product_name"], item["barcode"], item["imei"], item["item_gst_percent"]) == ("Dolo 650", "BC1", "", 5.0)
    assert (item["quantity"], item["unit_price"], item["purchase_price"], item["total_price"]) == (2, 30.0, 18.0, 60.0)


def test_sale_writes_no_audit_row_like_flask(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    before = db.query(AuditLog).count()
    assert _bill(client, pid).status_code == 200
    assert db.query(AuditLog).count() == before


def test_duplicate_product_lines_can_oversell_k28_like_flask(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=5)
    _login(client)
    r = client.post("/api/sales", json={"items": [{"product_id": pid, "quantity": 4}, {"product_id": pid, "quantity": 4}]})
    assert r.status_code == 200 and _stock(db, pid) == -3


# ── 4j: sales read ───────────────────────────────────────────────────────────

SALE_KEYS = {"id", "invoice_no", "sale_date", "customer_name", "customer_phone", "subtotal", "discount", "discount_type",
             "discount_value", "gst_percent", "gst_amount", "grand_total", "payment_mode", "payment_splits", "profit",
             "status", "amount_paid", "notes"}


def test_list_sales_search_by_invoice_name_phone_case_insensitive(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=20)
    _login(client)
    _bill(client, pid, customer_name="Ramesh Kumar", customer_phone="98765")
    _bill(client, pid, customer_name="Sita", customer_phone="11111")
    names = lambda q: [r["customer_name"] for r in client.get("/api/sales", params={"q": q}).json()["sales"]]
    assert names("ramesh") == ["Ramesh Kumar"] and names("  98765 ") == ["Ramesh Kumar"]
    assert names("inv-20261012-0002") == ["Sita"] and names("zzz") == [] and len(names("")) == 2


def test_get_sale_full_shape_with_default_shop_info(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100, gst=0)
    _login(client)
    sid = _bill(client, pid, 1, is_due=True).json()["sale_id"]
    body = client.get(f"/api/sales/{sid}").json()
    assert set(body) == {"success", "sale", "items", "shop", "payments", "total_paid", "balance"}
    assert set(body["shop"]) == {"name", "address", "phone"}
    assert body["total_paid"] == 0.0 and body["balance"] == 100.0 and len(body["items"]) == 1


def test_get_sale_balance_is_zero_when_grand_total_is_zero(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=10)
    _login(client)
    sid = _bill(client, pid, 1, discount_value=10).json()["sale_id"]
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 0


def test_get_sale_404s(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pb = _product(db, b.id)
    _login(client, "ownerB")
    foreign = _bill(client, pb).json()["sale_id"]
    client.get("/api/auth/logout")
    _login(client, "ownerA")
    for sid in (foreign, 9999):
        r = client.get(f"/api/sales/{sid}")
        assert r.status_code == 404 and r.json() == {"success": False, "error": "Invoice not found."}
    assert client.get("/api/sales/abc").status_code == 404
