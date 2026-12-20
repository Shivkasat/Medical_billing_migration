"""A bill paid in full by ONE mode (Cash / UPI / Card) has amount_paid = grand_total but no sale_payments rows.
The Ledger, the invoice (GET /api/sales/{id}) and GET /api/sales/{id}/payments used to add up the rows only and showed such a bill as fully DUE.
Fixed 2026-10-23: paid = max(payment rows, amount_paid) (core.billing.sale_paid)."""
import pytest

from tests.test_client_sales import PW, _bill, _login, _product  # noqa: F401

PHONE = "9185540921"


def _sale(client, pid, **extra):
    r = _bill(client, pid, 2, customer_name="Vainum", customer_phone=PHONE, **extra)   # 2 x 120 = 240
    assert r.status_code == 200, r.text
    return r.json()["sale_id"]


def _ledger(client):
    d = client.get(f"/api/customers/{PHONE}/ledger").json()
    return d, d["ledger"][0]


@pytest.mark.parametrize("mode", ["Cash", "UPI", "Card"])
def test_single_mode_full_payment_is_not_due(client, db, make_tenant, mode):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=120.0, cost=60.0, gst=0.0)
    _login(client)
    sid = _sale(client, pid, payment_mode=mode)
    d, row = _ledger(client)
    assert d["total_due"] == 0 and row["balance"] == 0 and row["total_paid"] == 240.0
    s = client.get(f"/api/sales/{sid}").json()
    assert s["balance"] == 0 and s["total_paid"] == 240.0
    p = client.get(f"/api/sales/{sid}/payments").json()
    assert p["balance"] == 0 and p["total_paid"] == 240.0


def test_due_and_partial_still_show_due(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=120.0, cost=60.0, gst=0.0)
    _login(client)
    sid = _sale(client, pid, payment_mode="Due", is_due=True)
    d, row = _ledger(client)
    assert d["total_due"] == 240.0 and row["balance"] == 240.0
    assert client.post(f"/api/sales/{sid}/payments", json={"amount": 100, "mode": "Cash"}).status_code == 200
    d, row = _ledger(client)
    assert row["balance"] == 140.0 and row["total_paid"] == 100.0
    assert client.get(f"/api/sales/{sid}").json()["balance"] == 140.0
    # An underfunded Split is rejected; partial collections belong to a Due bill.
    rejected = _bill(client, pid, 2, payment_mode="Split", payment_splits=[{"mode": "Cash", "amount": 100}, {"mode": "UPI", "amount": 40}])
    assert rejected.status_code == 400
    sid2 = _sale(client, pid, payment_mode="Due", is_due=True)
    for mode, amount in (("Cash", 100), ("UPI", 40)):
        assert client.post(f"/api/sales/{sid2}/payments", json={"amount": amount, "mode": mode}).status_code == 200
    assert client.get(f"/api/sales/{sid2}").json()["balance"] == 100.0
