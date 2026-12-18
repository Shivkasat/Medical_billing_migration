from app.models.business import Sale, SaleItem
from datetime import datetime, timezone
from app.core.outstanding import outstanding_by_phone
from app.core.tenancy import TenantScope
from tests.test_client_refunds_payments import _refund
from tests.test_client_sales import _bill, _login, _product


def setup_invoice(client, db, make_tenant, paid=0):
    tenant, _ = make_tenant()
    product = _product(db, tenant.id, stock=10, sell=10, cost=5)
    _login(client)
    sale_id = _bill(client, product, 2, is_due=True, customer_phone="9000000001").json()["sale_id"]
    if paid:
        assert client.post(f"/api/sales/{sale_id}/payments", json={"amount": paid, "mode": "Cash"}).status_code == 200
    item_id = db.query(SaleItem).filter_by(sale_id=sale_id).one().id
    return sale_id, item_id


def test_unpaid_return_reduces_due_and_never_counts_credit_as_cash(client, db, make_tenant):
    sid, iid = setup_invoice(client, db, make_tenant)
    result = _refund(client, sid, items=[{"sale_item_id": iid, "quantity": 1}]).json()
    assert (result["credit_adjustment"], result["payout_amount"]) == (10, 0)
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 10
    assert client.get("/api/customers/9000000001/ledger").json()["total_due"] == 10
    sale = db.get(Sale, sid)
    outstanding = outstanding_by_phone(TenantScope(db, sale.client_id), datetime.now(timezone.utc).date(), timezone.utc)
    assert outstanding["9000000001"].total == 10
    activity = client.get(f"/api/reports/cash-closing?day={sale.sale_date.date().isoformat()}").json()["activity"]
    assert activity["cash"] == activity["other"] == activity["cash_refunds_recorded"] == 0
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 11, "mode": "Cash"}).status_code == 400
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 10, "mode": "Cash"}).status_code == 200
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 0


def test_partial_payment_return_credits_due_then_pays_only_the_excess(client, db, make_tenant):
    sid, iid = setup_invoice(client, db, make_tenant, paid=15)
    response = _refund(client, sid, items=[{"sale_item_id": iid, "quantity": 1}])
    assert response.status_code == 200, response.text
    assert (response.json()["credit_adjustment"], response.json()["payout_amount"]) == (5, 5)
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 0
    sale = db.get(Sale, sid)
    url = f"/api/reports/cash-closing?day={sale.sale_date.date().isoformat()}"
    activity = client.get(url).json()["activity"]
    assert (activity["cash"], activity["other"], activity["cash_refunds_recorded"]) == (15, 0, 5)
    assert client.put(url, json={"opening": 0, "counted": 10, "cash_refunds": 0}).status_code == 400
    assert client.put(url, json={"opening": 0, "counted": 10, "cash_refunds": 5}).json()["closing"]["difference"] == 0


def test_non_cash_payout_does_not_reduce_the_cash_drawer(client, db, make_tenant):
    sid, iid = setup_invoice(client, db, make_tenant, paid=20)
    result = _refund(client, sid, items=[{"sale_item_id": iid, "quantity": 1}], refund_mode="UPI").json()
    assert (result["credit_adjustment"], result["payout_amount"], result["payout_mode"]) == (0, 10, "UPI")
    sale = db.get(Sale, sid)
    activity = client.get(f"/api/reports/cash-closing?day={sale.sale_date.date().isoformat()}").json()["activity"]
    assert activity["cash"] == 20 and activity["cash_refunds_recorded"] == 0


def test_legacy_partial_payment_is_preserved_before_return_credit(client, db, make_tenant):
    sid, iid = setup_invoice(client, db, make_tenant)
    sale = db.get(Sale, sid)
    sale.amount_paid, sale.payment_mode = 5, "Cash"
    db.commit()
    result = _refund(client, sid, items=[{"sale_item_id": iid, "quantity": 1}]).json()
    assert result["credit_adjustment"] == 10 and result["payout_amount"] == 0
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 5
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 5}).status_code == 200
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 0


def test_zero_or_fractional_quantity_cannot_trigger_a_full_refund(client, db, make_tenant):
    sid, iid = setup_invoice(client, db, make_tenant)
    for quantity in (0, 0.5, True):
        assert _refund(client, sid, items=[{"sale_item_id": iid, "quantity": quantity}]).status_code == 400
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 20
