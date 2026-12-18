from datetime import date, datetime, timezone

from app.models.business import Expense, Sale, SalePayment
from tests.test_client_sales import _login


def test_cash_closing_counts_receipts_on_collection_day_and_stores_snapshot(client, db, make_tenant):
    tenant, _ = make_tenant()
    today = datetime(2026, 10, 13, 9, tzinfo=timezone.utc)
    yesterday = datetime(2026, 10, 12, 9, tzinfo=timezone.utc)
    old_due = Sale(client_id=tenant.id, sale_date=yesterday, invoice_no="INV-DUE",
                   grand_total=80, amount_paid=30, payment_mode="Due")
    db.add_all([
        old_due,
        Sale(client_id=tenant.id, sale_date=today, invoice_no="INV-CASH", grand_total=100, amount_paid=100, payment_mode="Cash"),
        Sale(client_id=tenant.id, sale_date=today, invoice_no="INV-UPI", grand_total=40, amount_paid=40, payment_mode="UPI"),
        Sale(client_id=tenant.id, sale_date=today, invoice_no="REF-X", grand_total=-25, payment_mode="Refund"),
        Expense(client_id=tenant.id, expense_date=date(2026, 10, 13), category="Travel", amount=10, payment_mode="Cash"),
    ])
    db.flush()
    db.add(SalePayment(client_id=tenant.id, sale_id=old_due.id, amount=30, mode="Cash", paid_at=today))
    db.commit()
    _login(client)

    url = "/api/reports/cash-closing?day=2026-10-13&tz_offset=-330"
    main_branch = client.get("/api/branches").json()["default_branch_id"]
    assert client.get(url, headers={"X-Branch-Id": "all"}).status_code == 400
    headers = {"X-Branch-Id": str(main_branch)}
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "activity": {"cash": 130, "upi": 40, "card": 0, "other": 0, "cash_expenses": 10, "total_refunds": 25, "cash_refunds_recorded": 0},
        "closing": None,
    }
    response = client.put(url, json={"opening": 50, "counted": 149, "cash_refunds": 20}, headers=headers)
    assert response.status_code == 200, response.text
    closing = response.json()["closing"]
    assert closing["expected"] == 150 and closing["difference"] == -1
    assert client.get(url, headers=headers).json()["closing"] == closing
