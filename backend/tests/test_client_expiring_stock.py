"""Step 4g — GET /api/reports/expiring-stock, ported from Flask routes.py L1092."""
from datetime import date, timedelta

from app.core.auth import hash_password
from app.models.business import Product, ProductBatch
from app.models.tenant import Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
EMPLOYEE_PW = "pw-12345678"
GENERIC_500 = {"success": False, "error": "Something went wrong. Please try again."}


def _login(client, username="ownerA", password=PW):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200


def _employee(db, tenant, permission_codes, username="report_user"):
    role = Role(client_id=tenant.id, name=f"Role-{username}")
    db.add(role)
    db.flush()
    for code in permission_codes:
        permission = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    user = TenantUser(
        client_id=tenant.id, name="Report User", username=username,
        password_hash=hash_password(EMPLOYEE_PW), role_id=role.id,
    )
    db.add(user)
    db.commit()


def _batch(db, tenant_id, product_id, name, expires, remaining=1, cost=1):
    db.add(ProductBatch(
        client_id=tenant_id, product_id=product_id, batch_no=name, expiry_date=expires,
        qty_received=remaining, qty_remaining=remaining, purchase_price=cost,
    ))
    db.commit()


def test_expiry_report_requires_login(client):
    response = client.get("/api/reports/expiring-stock")
    assert response.status_code == 403
    assert response.json() == {"success": False, "error": "Access Denied"}


def test_expiry_report_requires_reports_expiry_permission(client, db, make_tenant):
    tenant, _ = make_tenant()
    _employee(db, tenant, [], username="no_reports")
    _login(client, "no_reports", EMPLOYEE_PW)
    response = client.get("/api/reports/expiring-stock")
    assert response.status_code == 403
    assert response.json() == {"success": False, "error": "Missing permission: reports.expiry"}


def test_report_filters_stock_and_preserves_status_value_and_shape(client, db, make_tenant):
    tenant, _ = make_tenant()
    product = Product(client_id=tenant.id, name="Amoxicillin")
    db.add(product)
    db.commit()
    today = date.today()
    _batch(db, tenant.id, product.id, "Expired", today - timedelta(days=1), remaining=2, cost=1.11)
    _batch(db, tenant.id, product.id, "Today", today, cost=2)
    _batch(db, tenant.id, product.id, "Critical", today + timedelta(days=30), cost=3)
    _batch(db, tenant.id, product.id, "Warning", today + timedelta(days=31), cost=4)
    _batch(db, tenant.id, product.id, "Notice", today + timedelta(days=61), cost=5)
    _batch(db, tenant.id, product.id, "Beyond", today + timedelta(days=91), cost=100)
    _batch(db, tenant.id, product.id, "Empty", today + timedelta(days=1), remaining=0, cost=100)
    _batch(db, tenant.id, product.id, "No expiry", None, cost=100)
    _login(client)
    response = client.get("/api/reports/expiring-stock")
    assert response.status_code == 200
    body = response.json()
    rows = body["report"]
    assert body["days"] == 90 and body["expired_count"] == 1 and body["total_value"] == 16.22
    assert [row["batch_no"] for row in rows] == ["Expired", "Today", "Critical", "Warning", "Notice"]
    assert [row["status"] for row in rows] == ["expired", "critical", "critical", "warning", "notice"]
    assert all(row["product_name"] == "Amoxicillin" for row in rows)
    assert rows[0]["value"] == 2.22 and rows[0]["days_left"] == -1
    assert set(rows[0]) == {
        "id", "product_id", "supplier_id", "batch_no", "expiry_date", "mrp", "purchase_price", "gst_percent",
        "hsn_code", "qty_received", "qty_remaining", "received_date", "product_name", "days_left", "value", "status",
    }


def test_expiry_report_is_tenant_scoped(client, db, make_tenant):
    tenant_a, _ = make_tenant("Shop A", "ownerA")
    tenant_b, _ = make_tenant("Shop B", "ownerB")
    product_a = Product(client_id=tenant_a.id, name="A")
    product_b = Product(client_id=tenant_b.id, name="B")
    db.add_all([product_a, product_b])
    db.commit()
    expiry = date.today() + timedelta(days=10)
    _batch(db, tenant_a.id, product_a.id, "A1", expiry)
    _batch(db, tenant_b.id, product_b.id, "B1", expiry)
    _login(client)
    rows = client.get("/api/reports/expiring-stock").json()["report"]
    assert [row["batch_no"] for row in rows] == ["A1"]


def test_days_defaults_and_clamps_to_one_through_730(client, db, make_tenant):
    tenant, _ = make_tenant()
    product = Product(client_id=tenant.id, name="Medicine")
    db.add(product)
    db.commit()
    today = date.today()
    _batch(db, tenant.id, product.id, "Soon", today + timedelta(days=2))
    _batch(db, tenant.id, product.id, "Far", today + timedelta(days=731))
    _login(client)
    one_day = client.get("/api/reports/expiring-stock?days=-4").json()
    assert one_day["days"] == 1 and one_day["report"] == []
    max_days = client.get("/api/reports/expiring-stock?days=999").json()
    assert max_days["days"] == 730 and [row["batch_no"] for row in max_days["report"]] == ["Soon"]


def test_invalid_days_returns_flask_generic_500(client, make_tenant):
    make_tenant()
    _login(client)
    response = client.get("/api/reports/expiring-stock?days=abc")
    assert response.status_code == 500 and response.json() == GENERIC_500