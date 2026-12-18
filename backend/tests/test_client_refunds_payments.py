"""Steps 4k / 4l — refunds (+ D13 batch restock) and due payments, ported from Flask routes.py L1750-L1888."""
from datetime import date

import pytest

from app.models.business import Product, ProductBatch, Sale, SaleItem, SalePayment
from app.models.tenant import AuditLog
from tests.test_client_purchases import _employee
from tests.test_client_sales import (
    DENIED, GENERIC, PW, EMPLOYEE_PW, _batch, _bill, _login, _pin_today, _product, _stock,  # noqa: F401
)


def _two(client, pid, **extra):
    """Bill 2 units; returns the sale id."""
    r = _bill(client, pid, 2, **extra)
    assert r.status_code == 200, r.text
    return r.json()["sale_id"]


def _refund(client, sid, **body):
    return client.post(f"/api/sales/{sid}/refund", json=body)


# ── 4k: auth / permissions ───────────────────────────────────────────────────

def test_refund_and_payments_require_login(client):
    rs = (client.post("/api/sales/1/refund", json={}), client.get("/api/sales/1/payments"),
          client.post("/api/sales/1/payments", json={"amount": 5}))
    assert all(r.status_code == 403 and r.json() == DENIED for r in rs)


def test_legacy_partial_refunds_preserve_paise_total(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=0.01, cost=0.0)
    _login(client)
    response = _bill(client, pid, 3, discount_value=0.01, gst_percent=18)
    assert response.status_code == 200, response.text
    sid = response.json()["sale_id"]
    item = db.query(SaleItem).filter_by(sale_id=sid).one()
    total = db.get(Sale, sid).grand_total
    refunds = []
    for _ in range(3):
        result = _refund(client, sid, items=[{"sale_item_id": item.id, "quantity": 1}])
        assert result.status_code == 200, result.text
        refunds.append(result.json()["refund_amount"])
    assert round(sum(refunds), 2) == total
    assert _stock(db, pid) == 10


def test_refund_needs_billing_delete(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    sid = _two(client, pid)
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.create"], username="biller")
    _login(client, "biller", EMPLOYEE_PW)
    assert _refund(client, sid).status_code == 403
    assert _stock(db, pid) == 8
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.delete"], username="deleter")
    _login(client, "deleter", EMPLOYEE_PW)
    assert _refund(client, sid).status_code == 200


# ── 4k: money maths ──────────────────────────────────────────────────────────

def test_full_refund_default_body_creates_negative_ref_sale_and_restocks(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=100.0, cost=60.0, gst=12.0)
    _login(client)
    sid = _two(client, pid, gst_percent=12)          # subtotal 200, gst 24, total 224
    r = _refund(client, sid)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["invoice_no"] == "REF-20261012-0002" and body["refund_amount"] == 224.0
    db.expire_all()
    ref = db.get(Sale, body["refund_sale_id"])
    assert (ref.subtotal, ref.discount, ref.gst_amount, ref.grand_total, ref.profit) == (-200.0, -0.0, -24.0, -224.0, -80.0)
    assert ref.payment_mode == "Refund" and ref.gst_percent == 12
    items = db.query(SaleItem).filter_by(sale_id=ref.id).all()
    assert len(items) == 1 and items[0].quantity == 2 and items[0].total_price == -200.0
    assert _stock(db, pid) == 10
    orig = db.get(Sale, sid)
    assert orig.grand_total == 224.0 and orig.notes == "; Refunded→REF-20261012-0002: Customer Return"


def test_partial_refund_is_pro_rated_including_discount(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=100.0, cost=60.0)
    _login(client)
    sid = _two(client, pid, gst_percent=12, discount_value=20)   # 200 - 20 = 180, gst 21.6, total 201.6
    item_id = db.query(SaleItem).filter_by(sale_id=sid).one().id
    r = _refund(client, sid, items=[{"sale_item_id": item_id, "quantity": 1}], reason="Damaged")
    assert r.json()["refund_amount"] == 100.8            # 100 - 10 discount = 90, gst 10.8
    db.expire_all()
    ref = db.get(Sale, r.json()["refund_sale_id"])
    assert (ref.subtotal, ref.discount, ref.gst_amount, ref.profit) == (-100.0, -10.0, -10.8, -30.0)
    assert _stock(db, pid) == 9
    assert db.get(Sale, sid).notes.endswith("Damaged")


def test_quantity_is_capped_at_the_original_line(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)
    item_id = db.query(SaleItem).filter_by(sale_id=sid).one().id
    assert _refund(client, sid, items=[{"sale_item_id": item_id, "quantity": 99}]).status_code == 200
    assert _stock(db, pid) == 10


def test_bill_level_full_refund_cannot_be_repeated_or_refund_its_credit_note(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)
    first = _refund(client, sid)
    assert first.status_code == 200
    credit_id = first.json()['refund_sale_id']
    assert _refund(client, sid).status_code == 400
    assert _refund(client, credit_id).status_code == 400
    assert _stock(db, pid) == 10
    assert db.query(Sale).count() == 2
    assert client.get(f'/api/sales/{sid}').json()['items'][0]['refundable_quantity'] == 0


def test_bill_level_partial_then_default_refund_only_returns_the_remainder(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=100.0)
    _login(client)
    sid = _two(client, pid, gst_percent=12, discount_value=20)
    item = db.query(SaleItem).filter_by(sale_id=sid).one()
    first = _refund(client, sid, items=[{'sale_item_id': item.id, 'quantity': 1}])
    assert first.status_code == 200
    assert client.get(f'/api/sales/{sid}').json()['items'][0]['refundable_quantity'] == 1
    final = _refund(client, sid)
    assert final.status_code == 200
    assert first.json()['refund_amount'] + final.json()['refund_amount'] == 201.6
    assert _stock(db, pid) == 10
    assert _refund(client, sid).status_code == 400


def test_bill_level_duplicate_request_lines_do_not_return_more_than_was_sold(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)
    item_id = db.query(SaleItem).filter_by(sale_id=sid).one().id
    response = _refund(client, sid, items=[{'sale_item_id': item_id, 'quantity': 2}, {'sale_item_id': item_id, 'quantity': 2}])
    assert response.status_code == 200
    assert _stock(db, pid) == 10
    assert db.query(SaleItem).filter_by(sale_id=response.json()['refund_sale_id']).one().quantity == 2


def test_older_unlinked_credit_note_requires_review_before_another_refund(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)
    item_id = db.query(SaleItem).filter_by(sale_id=sid).one().id
    first = _refund(client, sid, items=[{'sale_item_id': item_id, 'quantity': 1}])
    credit_item = db.query(SaleItem).filter_by(sale_id=first.json()['refund_sale_id']).one()
    credit_item.refund_of_item_uuid = None
    db.commit()
    response = _refund(client, sid)
    assert response.status_code == 400
    assert 'older unlinked return' in response.json()['error']
    assert _stock(db, pid) == 9


def test_unknown_or_other_shops_sale_is_404(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa = _product(db, a.id)
    _login(client, "ownerA")
    sid = _two(client, pa)
    client.get("/api/auth/logout")
    _login(client, "ownerB")
    r = _refund(client, sid)
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Sale not found."}
    assert _refund(client, 99999).status_code == 404
    assert _stock(db, pa) == 8


@pytest.mark.parametrize("items", [[{"sale_item_id": 99999}], [{"sale_item_id": 1, "quantity": -1}]])
def test_no_valid_items_is_400(client, db, make_tenant, items):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    sid = _two(client, pid)
    r = _refund(client, sid, items=items)
    assert r.status_code == 400 and r.json() == {"success": False, "error": "No valid items to refund."}
    assert _stock(db, pid) == 8


def test_garbage_item_is_a_generic_500_and_rolls_back(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    sid = _two(client, pid)
    r = _refund(client, sid, items=[{"quantity": 1}])      # no sale_item_id -> KeyError, like Flask
    assert r.status_code == 500 and r.json() == GENERIC
    assert _stock(db, pid) == 8 and db.query(Sale).count() == 1


def test_item_of_another_sale_is_ignored(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    s1, s2 = _two(client, pid), _two(client, pid)
    other_item = db.query(SaleItem).filter_by(sale_id=s2).one().id
    r = _refund(client, s1, items=[{"sale_item_id": other_item}])
    assert r.status_code == 400 and r.json()["error"] == "No valid items to refund."


def test_deleted_product_line_still_refunds_money_without_restock(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)
    db.query(SaleItem).filter_by(sale_id=sid).update({"product_id": None})
    db.commit()
    assert _refund(client, sid).status_code == 200
    assert _stock(db, pid) == 8


# ── 4k: REF numbers (K29) ────────────────────────────────────────────────────

def test_ref_number_follows_inv_sequence_and_next_bill_reuses_the_inv_number(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)                                   # INV-...-0001
    assert _refund(client, sid).json()["invoice_no"] == "REF-20261012-0002"
    second_sid = _bill(client, pid).json()["sale_id"]          # refunds never feed the INV sequence
    assert db.get(Sale, second_sid).invoice_no == "INV-20261012-0002"
    assert _refund(client, second_sid).json()["invoice_no"] == "REF-20261012-0003"


def test_k29_two_refunds_with_no_bill_between_get_distinct_ref_numbers(client, db, make_tenant):
    """K29 fixed (Local-First S0): the REF- sequence now also looks at existing REF- rows of the day."""
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    sid = _two(client, pid)                                   # INV-...-0001, stock 8
    r1 = _refund(client, sid, items=[{"sale_item_id": db.query(SaleItem).filter_by(sale_id=sid).one().id, "quantity": 1}])
    assert r1.status_code == 200 and r1.json()["invoice_no"] == "REF-20261012-0002"
    r2 = _refund(client, sid, items=[{"sale_item_id": db.query(SaleItem).filter_by(sale_id=sid).one().id, "quantity": 1}])
    assert r2.status_code == 200, r2.text                     # was a generic 500 before the fix
    assert r2.json()["invoice_no"] == "REF-20261012-0003"
    r3 = _refund(client, sid, items=[{"sale_item_id": db.query(SaleItem).filter_by(sale_id=sid).one().id, "quantity": 1}])
    assert r3.status_code == 400                             # already returned all two sold units
    assert _stock(db, pid) == 10
    assert _bill(client, pid).json()["invoice_no"] == "INV-20261012-0002"   # refunds still never feed the INV sequence


# ── 4k: D13 batch restock ────────────────────────────────────────────────────

def test_d13_refund_returns_units_to_the_batch_the_sale_drew_from(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    early = _batch(db, tenant.id, pid, "EARLY", date(2027, 1, 1), 5)
    late = _batch(db, tenant.id, pid, "LATE", date(2028, 1, 1), 5)
    _login(client)
    r = _bill(client, pid, 3)
    sid = r.json()["sale_id"]
    db.expire_all()
    assert db.get(ProductBatch, early).qty_remaining == 2
    assert _refund(client, sid).status_code == 200
    db.expire_all()
    assert db.get(ProductBatch, early).qty_remaining == 5 and db.get(ProductBatch, late).qty_remaining == 5
    assert _stock(db, pid) == 10


def test_d13_partial_refund_restocks_only_the_refunded_quantity(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    bid = _batch(db, tenant.id, pid, "B1", date(2027, 1, 1), 10)
    _login(client)
    sid = _bill(client, pid, 4).json()["sale_id"]
    item_id = db.query(SaleItem).filter_by(sale_id=sid).one().id
    _refund(client, sid, items=[{"sale_item_id": item_id, "quantity": 1}])
    db.expire_all()
    assert db.get(ProductBatch, bid).qty_remaining == 7


def test_d13_untracked_stock_restocks_only_stock_qty_like_flask(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)                    # no batches -> sale item batch_no is NULL
    _login(client)
    sid = _two(client, pid)
    assert db.query(SaleItem).filter_by(sale_id=sid).one().batch_no is None
    assert _refund(client, sid).status_code == 200
    assert _stock(db, pid) == 10 and db.query(ProductBatch).count() == 0


def test_d13_missing_batch_row_is_skipped(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    bid = _batch(db, tenant.id, pid, "GONE", date(2027, 1, 1), 5)
    _login(client)
    sid = _two(client, pid)
    db.query(ProductBatch).filter_by(id=bid).delete()
    db.commit()
    assert _refund(client, sid).status_code == 200
    assert _stock(db, pid) == 10


def test_batch_is_looked_up_inside_the_shop_only(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa = _product(db, a.id, stock=10)
    pb = _product(db, b.id, stock=10)
    _batch(db, a.id, pa, "B1", date(2027, 1, 1), 5)
    other = _batch(db, b.id, pb, "B1", date(2027, 1, 1), 5)    # same batch_no in the other shop
    _login(client, "ownerA")
    sid = _two(client, pa)
    _refund(client, sid)
    db.expire_all()
    assert db.get(ProductBatch, other).qty_remaining == 5


# ── 4k: audit (D20) + lock order (D25) ───────────────────────────────────────

def test_d20_refund_audit_row_is_persisted(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    sid = _two(client, pid, gst_percent=12)
    before = db.query(AuditLog).count()
    ref = _refund(client, sid, reason="Expired").json()
    rows = db.query(AuditLog).filter_by(action="billing.delete").all()
    assert db.query(AuditLog).count() == before + 1 and len(rows) == 1
    assert ref["invoice_no"] in rows[0].details and "Expired" in rows[0].details and "amount=224.0" in rows[0].details


def test_failed_refund_writes_no_audit_row(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    sid = _two(client, pid)
    _refund(client, sid, items=[{"sale_item_id": 99999}])
    assert db.query(AuditLog).filter_by(action="billing.delete").count() == 0


# ── 4l: payments ─────────────────────────────────────────────────────────────

def _due_sale(client, pid, qty=2):
    r = _bill(client, pid, qty, is_due=True)
    assert r.status_code == 200
    return r.json()["sale_id"]


def test_get_payments_for_a_due_sale(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100.0)
    _login(client)
    sid = _due_sale(client, pid)
    r = client.get(f"/api/sales/{sid}/payments")
    assert r.status_code == 200
    assert r.json() == {"success": True, "payments": [], "total_paid": 0.0, "balance": 200.0}


def test_get_payments_unknown_or_foreign_sale_is_404(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa = _product(db, a.id)
    _login(client, "ownerA")
    sid = _due_sale(client, pa)
    client.get("/api/auth/logout")
    _login(client, "ownerB")
    r = client.get(f"/api/sales/{sid}/payments")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Sale not found."}


def test_partial_then_full_payment_moves_due_to_partial_to_paid(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100.0)
    _login(client)
    sid = _due_sale(client, pid)
    r1 = client.post(f"/api/sales/{sid}/payments", json={"amount": 50, "mode": "UPI", "note": " first "})
    assert r1.json() == {"success": True, "total_paid": 50.0, "status": "partial"}
    r2 = client.post(f"/api/sales/{sid}/payments", json={"amount": "150"})
    assert r2.json() == {"success": True, "total_paid": 200.0, "status": "paid"}
    db.expire_all()
    sale = db.get(Sale, sid)
    assert sale.status == "paid" and sale.amount_paid == 200.0
    rows = db.query(SalePayment).filter_by(sale_id=sid).order_by(SalePayment.id).all()
    assert [(p.amount, p.mode, p.note) for p in rows] == [(50.0, "UPI", "first"), (150.0, "Cash", "")]
    g = client.get(f"/api/sales/{sid}/payments").json()
    assert g["total_paid"] == 200.0 and g["balance"] == 0.0 and len(g["payments"]) == 2


def test_overpayment_is_accepted_and_balance_goes_negative_1to1(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100.0)
    _login(client)
    sid = _due_sale(client, pid)
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 250}).json()["status"] == "paid"
    assert client.get(f"/api/sales/{sid}/payments").json()["balance"] == -50.0


@pytest.mark.parametrize("amount", [0, -5, None, ""])
def test_amount_must_be_positive_even_for_an_unknown_sale(client, make_tenant, amount):
    make_tenant()
    _login(client)
    r = client.post("/api/sales/99999/payments", json={"amount": amount})
    assert r.status_code == 400 and r.json() == {"success": False, "error": "Amount must be > 0."}


def test_unknown_sale_is_404_and_unparsable_amount_is_500(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/sales/99999/payments", json={"amount": 10})
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Sale not found."}
    r = client.post("/api/sales/1/payments", json={"amount": "abc"})
    assert r.status_code == 500 and r.json() == GENERIC


def test_payment_needs_billing_edit(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100.0)
    _login(client)
    sid = _due_sale(client, pid)
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.create"], username="biller")
    _login(client, "biller", EMPLOYEE_PW)
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 10}).status_code == 403
    assert db.query(SalePayment).count() == 0
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.edit"], username="editor")
    _login(client, "editor", EMPLOYEE_PW)
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 10}).status_code == 200


def test_d20_payment_audit_row_is_persisted(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100.0)
    _login(client)
    sid = _due_sale(client, pid)
    client.post(f"/api/sales/{sid}/payments", json={"amount": 40})
    rows = db.query(AuditLog).filter_by(action="billing.edit").all()
    assert len(rows) == 1 and "Recorded payment of 40.0" in rows[0].details and "status=partial" in rows[0].details


def test_suspended_tenant_cannot_refund_or_pay_but_can_read(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, sell=100.0)
    _login(client)
    sid = _due_sale(client, pid)
    tenant.status = "suspended"
    db.add(tenant)
    db.commit()
    assert _refund(client, sid).status_code == 403
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 10}).status_code == 403
    assert client.get(f"/api/sales/{sid}/payments").status_code == 200
