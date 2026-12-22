"""Stockist ledger: bill header + payments on Bill Entry, edit, payments, ledger endpoints, date filter, guards (2026-10-23)."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.purchase_bills import lines_total, parse_payment, pick_total, rupee_round, status_for
from app.main import app
from app.models.business import Product, Purchase, PurchaseBill, PurchasePayment, Supplier
from fastapi import HTTPException

PW = "correct-horse-battery"


@pytest.fixture()
def shop(db, make_tenant):
    c, _ = make_tenant(shop_name="Ledger Shop", username="pb_own")
    oc = TestClient(app)
    assert oc.post("/api/auth/login", json={"username": "pb_own", "password": PW}).status_code == 200
    sup = Supplier(client_id=c.id, agency_name="Jaju Agencies", mobile="9111111111")
    db.add(sup); db.commit()
    return c, oc, sup


def _bill(oc, sup, mode=None, qty=10, rate=100.0, gst=12, disc=0, inv="H1", d=None, **kw):
    body = {"supplier_id": sup.id if sup else None, "invoice_no": inv, "date": d or date.today().isoformat(),
            "items": [{"name": "Dolo 650", "quantity": qty, "purchase_cost": rate, "gst_percent": gst, "discount_percent": disc, "batch_no": "B1"}]}
    if mode:
        body["payment_mode"] = mode
    body.update(kw)
    return oc.post("/api/purchases/bulk", json=body)


# net of the default bill: 10 x 100 = 1000, +12% GST = 1120
def test_pure_helpers():
    assert rupee_round(0.5) == 1 and rupee_round(2.5) == 3 and rupee_round(1.49) == 1
    assert pick_total(1000, 1001) == 1001 and pick_total(1000, 1500) == 1000 and pick_total(1000, "x") == 1000
    assert pick_total(1000, True) == 1000 and pick_total(1000, -5) == 1000 and pick_total(1000, None) == 1000
    assert status_for(100, 100) == "paid" and status_for(100, 40) == "partial" and status_for(100, 0) == "due" and status_for(0, 0) == "paid"


def test_no_payment_mode_means_no_header(db, shop):
    c, oc, sup = shop
    r = _bill(oc, sup)
    assert r.status_code == 200 and "bill_id" not in r.json()
    assert db.query(PurchaseBill).count() == 0 and db.query(Purchase).one().bill_id is None


@pytest.mark.parametrize("mode", ["Cash", "UPI", "Card", "Bank Transfer", "Cheque"])
def test_full_payment_modes(db, shop, mode):
    c, oc, sup = shop
    r = _bill(oc, sup, mode)
    assert r.status_code == 200, r.text
    b = db.get(PurchaseBill, r.json()["bill_id"])
    assert (b.total, b.amount_paid, b.status, b.payment_mode, b.invoice_no) == (1120.0, 1120.0, "paid", mode, "H1")
    p = db.query(PurchasePayment).one()
    assert p.amount == 1120.0 and p.mode == mode and p.bill_id == b.id
    assert db.query(Purchase).one().bill_id == b.id


def test_due_and_split(db, shop):
    c, oc, sup = shop
    b1 = db.get(PurchaseBill, _bill(oc, sup, "Due", inv="D1").json()["bill_id"])
    assert (b1.status, b1.amount_paid, b1.total) == ("due", 0, 1120.0) and db.query(PurchasePayment).count() == 0
    r = _bill(oc, sup, "Split", inv="S1", payment_splits=[{"mode": "Cash", "amount": 500}, {"mode": "UPI", "amount": 100}, {"mode": "Cash", "amount": 0}])
    b2 = db.get(PurchaseBill, r.json()["bill_id"])
    assert (b2.status, b2.amount_paid) == ("partial", 600.0)
    assert sorted((p.mode, p.amount) for p in db.query(PurchasePayment).filter_by(bill_id=b2.id)) == [("Cash", 500.0), ("UPI", 100.0)]
    b3 = db.get(PurchaseBill, _bill(oc, sup, "Split", inv="S2", payment_splits=[{"mode": "Cash", "amount": 1120}]).json()["bill_id"])
    assert b3.status == "paid"


def test_validation_errors_save_nothing(db, shop):
    c, oc, sup = shop
    assert _bill(oc, sup, "Barter").status_code == 400
    assert _bill(oc, sup, "Split", payment_splits=[]).status_code == 400
    assert _bill(oc, sup, "Split", payment_splits=[{"mode": "Cash", "amount": 5000}]).status_code == 400        # more than the bill
    assert _bill(oc, sup, "Split", payment_splits=[{"mode": "Gold", "amount": 5}]).status_code == 400
    assert _bill(oc, sup, "Split", payment_splits=[{"mode": "Cash", "amount": "abc"}]).status_code == 400
    assert _bill(oc, None, "Due").status_code == 400                                                             # due needs a stockist
    assert _bill(oc, None, "Split", payment_splits=[{"mode": "Cash", "amount": 10}]).status_code == 400
    assert _bill(oc, sup, "Cash", supplier_id=987654).status_code == 400                                         # not this shop's stockist
    assert db.query(Purchase).count() == 0 and db.query(PurchaseBill).count() == 0 and db.query(Product).count() == 0
    assert _bill(oc, None, "Cash").status_code == 200                                                            # fully paid without stockist is fine


def test_bill_total_hint(db, shop):
    c, oc, sup = shop
    assert db.get(PurchaseBill, _bill(oc, sup, "Cash", bill_total=1121).json()["bill_id"]).total == 1121.0       # within rounding noise
    assert db.get(PurchaseBill, _bill(oc, sup, "Cash", inv="H2", bill_total=9999).json()["bill_id"]).total == 1120.0   # far off: server wins


def test_record_payment_flow_and_limits(db, shop):
    c, oc, sup = shop
    bid = _bill(oc, sup, "Due").json()["bill_id"]
    r = oc.post(f"/api/purchase-bills/{bid}/payments", json={"amount": 400, "mode": "UPI", "note": "part"})
    assert r.status_code == 200 and r.json()["status"] == "partial" and r.json()["balance"] == 720.0
    assert oc.post(f"/api/purchase-bills/{bid}/payments", json={"amount": 721}).status_code == 400            # more than balance
    for bad in ({"amount": 0}, {"amount": -1}, {"amount": "x"}, {"amount": 5, "mode": "Gold"}):
        assert oc.post(f"/api/purchase-bills/{bid}/payments", json=bad).status_code == 400
    r = oc.post(f"/api/purchase-bills/{bid}/payments", json={"amount": 720})
    assert r.json()["status"] == "paid" and r.json()["balance"] == 0
    assert oc.post(f"/api/purchase-bills/{bid}/payments", json={"amount": 1}).status_code == 400              # already paid
    assert oc.post("/api/purchase-bills/99999/payments", json={"amount": 1}).status_code == 404
    db.expire_all()
    assert db.get(PurchaseBill, bid).amount_paid == 1120.0 and db.query(PurchasePayment).count() == 2


def test_stockists_and_ledger(db, shop):
    c, oc, sup = shop
    other = Supplier(client_id=c.id, agency_name="Alpha Meds"); db.add(other); db.commit()
    _bill(oc, sup, "Due", inv="A")
    _bill(oc, sup, "Split", inv="B", payment_splits=[{"mode": "Cash", "amount": 120}])
    _bill(oc, sup, "Cash", inv="C")
    rows = oc.get("/api/purchase-bills/stockists").json()["stockists"]
    assert [r["agency_name"] for r in rows] == ["Alpha Meds", "Jaju Agencies"]            # sorted by name, empty stockist listed too
    assert rows[0]["total_bills"] == 0 and rows[0]["total_due"] == 0
    j = rows[1]
    assert (j["total_bills"], j["total_amount"], j["total_paid"], j["total_due"]) == (3, 3360.0, 1240.0, 2120.0)
    d = oc.get(f"/api/purchase-bills/stockists/{sup.id}/ledger").json()
    assert (d["total_billed"], d["total_paid"], d["total_due"]) == (3360.0, 1240.0, 2120.0)
    assert [b["invoice_no"] for b in d["ledger"]] == ["C", "B", "A"]                        # newest first
    b = d["ledger"][1]
    assert b["balance"] == 1000.0 and b["payments"][0]["amount"] == 120.0 and b["items"][0]["product_name"] == "Dolo 650"
    assert oc.get("/api/purchase-bills/stockists/99999/ledger").status_code == 404


def test_list_bills_and_purchases_date_filter(db, shop):
    c, oc, sup = shop
    today, old = date.today(), date.today() - timedelta(days=10)
    _bill(oc, sup, "Cash", inv="NEW", d=today.isoformat())
    _bill(oc, sup, "Due", inv="OLD", d=old.isoformat())
    names = lambda r, k: sorted(x["invoice_no"] if k == "bills" else x["supplier_invoice_no"] for x in r.json()[k])
    assert names(oc.get("/api/purchase-bills"), "bills") == ["NEW", "OLD"]
    q = f"date_from={today.isoformat()}&date_to={today.isoformat()}"
    assert names(oc.get(f"/api/purchase-bills?{q}"), "bills") == ["NEW"]
    assert names(oc.get(f"/api/purchases?{q}"), "purchases") == ["NEW"]
    assert names(oc.get(f"/api/purchases?date_to={(old + timedelta(days=1)).isoformat()}"), "purchases") == ["OLD"]
    assert oc.get(f"/api/purchases?date_from={today}&date_to={old}").status_code == 400
    assert oc.get(f"/api/purchase-bills?date_from={today}&date_to={old}").status_code == 400
    assert all(p["bill_id"] for p in oc.get("/api/purchases").json()["purchases"])


def _edit(oc, sup, ids, qty, **kw):
    body = {"ids": ids, "supplier_id": sup.id, "invoice_no": "H1", "date": date.today().isoformat(),
            "items": [{"name": "Dolo 650", "quantity": qty, "purchase_cost": 100.0, "gst_percent": 12, "batch_no": "B1"}]}
    body.update(kw)
    body['edit_tokens'] = {str(row['id']): row['edit_token'] for row in oc.get('/api/purchases').json()['purchases'] if row['id'] in ids}
    return oc.put("/api/purchases/bill", json=body)


def test_purchase_edit_requires_current_snapshot_before_reversing_stock(db, shop):
    _, oc, sup = shop
    assert _bill(oc, sup, 'Due').status_code == 200
    original = oc.get('/api/purchases').json()['purchases'][0]
    body = {'ids': [original['id']], 'supplier_id': sup.id, 'invoice_no': 'H1',
            'items': [{'name': 'Dolo 650', 'quantity': 20, 'purchase_cost': 100, 'batch_no': 'B1'}]}
    assert oc.put('/api/purchases/bill', json=body).status_code == 428
    row = db.get(Purchase, original['id'])
    row.purchase_cost = 101  # another committed correction while the old form stays open
    db.commit()
    body['edit_tokens'] = {str(original['id']): original['edit_token']}
    assert oc.put('/api/purchases/bill', json=body).status_code == 409
    db.expire_all()
    assert db.query(Purchase).one().purchase_cost == 101
    assert db.query(Product).one().stock_qty == 10


def test_edit_keeps_header_and_payments(db, shop):
    c, oc, sup = shop
    bid = _bill(oc, sup, "Split", payment_splits=[{"mode": "Cash", "amount": 500}]).json()["bill_id"]
    ids = [p.id for p in db.query(Purchase).all()]
    r = _edit(oc, sup, ids, 20, payment_mode="Cash")      # payment fields are ignored for a bill that has a header
    assert r.status_code == 200 and r.json()["bill_id"] == bid, r.text
    db.expire_all()
    b = db.get(PurchaseBill, bid)
    assert (b.total, b.amount_paid, b.status) == (2240.0, 500.0, "partial") and db.query(PurchasePayment).count() == 1
    assert [p.bill_id for p in db.query(Purchase).all()] == [bid] and db.query(PurchaseBill).count() == 1
    # shrink below what was paid -> paid, balance never negative
    ids = [p.id for p in db.query(Purchase).all()]
    assert _edit(oc, sup, ids, 2).status_code == 200
    db.expire_all()
    b = db.get(PurchaseBill, bid)
    assert (b.total, b.status) == (224.0, "paid") and oc.get(f"/api/purchase-bills?").json()["bills"][0]["balance"] == 0


def test_edit_old_bill_joins_ledger_only_with_payment_mode(db, shop):
    c, oc, sup = shop
    _bill(oc, sup)
    ids = [p.id for p in db.query(Purchase).all()]
    assert "bill_id" not in _edit(oc, sup, ids, 5).json() and db.query(PurchaseBill).count() == 0
    ids = [p.id for p in db.query(Purchase).all()]
    r = _edit(oc, sup, ids, 5, payment_mode="Due")
    assert r.status_code == 200 and db.get(PurchaseBill, r.json()["bill_id"]).total == 560.0


def test_edit_header_bill_cannot_lose_stockist_while_owing(db, shop):
    c, oc, sup = shop
    _bill(oc, sup, "Due")
    ids = [p.id for p in db.query(Purchase).all()]
    assert _edit(oc, sup, ids, 10, supplier_id=None).status_code == 400
    db.expire_all()
    assert db.query(Purchase).one().quantity == 10 and db.query(Product).one().stock_qty == 10     # rolled back


def test_permissions_and_isolation(db, shop, make_tenant):
    c, oc, sup = shop
    bid = _bill(oc, sup, "Due").json()["bill_id"]
    make_tenant(shop_name="Other", username="pb_other")
    other = TestClient(app)
    assert other.post("/api/auth/login", json={"username": "pb_other", "password": PW}).status_code == 200
    assert other.post(f"/api/purchase-bills/{bid}/payments", json={"amount": 5}).status_code == 404
    assert other.get(f"/api/purchase-bills/stockists/{sup.id}/ledger").status_code == 404
    assert other.get("/api/purchase-bills").json()["bills"] == [] and other.get("/api/purchase-bills/stockists").json()["stockists"] == []
    assert TestClient(app).get("/api/purchase-bills").status_code in (401, 403)


def test_delete_stockist_guard(db, shop):
    c, oc, sup = shop
    bid = _bill(oc, sup, "Due").json()["bill_id"]
    r = oc.delete(f"/api/suppliers/{sup.id}")
    assert r.status_code == 400 and db.query(Supplier).filter_by(id=sup.id).count() == 1
    assert oc.post(f"/api/purchase-bills/{bid}/payments", json={"amount": 1120}).status_code == 200
    assert oc.delete(f"/api/suppliers/{sup.id}").status_code == 200   # (supplier_id -> NULL is the database's ON DELETE SET NULL; SQLite does not enforce it)


def test_parse_payment_unit():
    assert parse_payment({}, 100) is None and parse_payment({"payment_mode": "  "}, 100) is None
    with pytest.raises(HTTPException):
        parse_payment({"payment_mode": 5}, 100)
    assert parse_payment({"payment_mode": "Cash"}, 0).rows == []


def test_retired_backup_import_preserves_bills_of_both_shops(db, shop, make_tenant):
    c, oc, sup = shop
    _bill(oc, sup, "Split", payment_splits=[{"mode": "Cash", "amount": 100}])
    o, _ = make_tenant(shop_name="Other 2", username="pb_other2")
    osup = Supplier(client_id=o.id, agency_name="Theirs"); db.add(osup); db.flush()
    ob = PurchaseBill(client_id=o.id, supplier_id=osup.id, invoice_no="X", total=5, amount_paid=0, status="due"); db.add(ob); db.flush()
    db.add(PurchasePayment(client_id=o.id, bill_id=ob.id, amount=1)); db.commit()
    assert oc.post("/api/backup/import", json={"products": [{"name": "x", "purchase_price": 1, "selling_price": 2, "stock_qty": 1}]}).status_code == 410
    assert db.query(PurchaseBill).filter_by(client_id=c.id).count() == 1 and db.query(PurchasePayment).filter_by(client_id=c.id).count() == 1
    assert db.query(PurchaseBill).filter_by(client_id=o.id).count() == 1 and db.query(PurchasePayment).filter_by(client_id=o.id).count() == 1
