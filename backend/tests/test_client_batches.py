"""Step 4f — GET /api/products/{pid}/batches, ported from Flask routes.py L1070."""
from datetime import date

from app.models.business import Product, ProductBatch

PW = "correct-horse-battery"
SHAPE = {
    "id", "product_id", "supplier_id", "batch_no", "expiry_date", "mrp", "purchase_price", "gst_percent",
    "hsn_code", "qty_received", "qty_remaining", "received_date",
}


def _login(client, username="ownerA"):
    response = client.post("/api/auth/login", json={"username": username, "password": PW})
    assert response.status_code == 200


def _product(db, client_id, name="Medicine"):
    product = Product(client_id=client_id, name=name)
    db.add(product)
    db.commit()
    return product.id


def _batch(db, client_id, product_id, batch_no, expiry, remaining):
    batch = ProductBatch(
        client_id=client_id, product_id=product_id, batch_no=batch_no, expiry_date=expiry,
        qty_received=5, qty_remaining=remaining, received_date=date(2026, 1, 2),
        purchase_price=3.5, gst_percent=5, hsn_code="3004",
    )
    db.add(batch)
    db.commit()
    return batch.id


def test_batches_require_login(client, db, make_tenant):
    tenant, _ = make_tenant()
    product_id = _product(db, tenant.id)
    response = client.get(f"/api/products/{product_id}/batches")
    assert response.status_code == 403
    assert response.json() == {"success": False, "error": "Access Denied"}


def test_batches_are_tenant_scoped_and_unknown_product_is_404(client, db, make_tenant):
    first, _ = make_tenant("Shop A", "ownerA")
    other, _ = make_tenant("Shop B", "ownerB")
    foreign_id = _product(db, other.id)
    _login(client)
    response = client.get(f"/api/products/{foreign_id}/batches")
    assert response.status_code == 404
    assert response.json() == {"success": False, "error": "Product not found."}
    assert db.query(Product).filter_by(client_id=first.id).count() == 0


def test_batches_default_filters_empty_and_orders_expiry_null_last(client, db, make_tenant):
    tenant, _ = make_tenant()
    product_id = _product(db, tenant.id)
    _batch(db, tenant.id, product_id, "NULL", None, 2)
    _batch(db, tenant.id, product_id, "LATE", date(2027, 6, 1), 3)
    _batch(db, tenant.id, product_id, "EMPTY", date(2026, 1, 1), 0)
    _batch(db, tenant.id, product_id, "EARLY", date(2026, 4, 1), 1)
    _login(client)
    response = client.get(f"/api/products/{product_id}/batches")
    assert response.status_code == 200
    rows = response.json()["batches"]
    assert [row["batch_no"] for row in rows] == ["EARLY", "LATE", "NULL"]
    assert all(set(row) == SHAPE for row in rows)
    assert rows[0]["expiry_date"] == "2026-04-01" and rows[0]["received_date"] == "2026-01-02"


def test_all_one_includes_empty_batches_without_changing_expiry_order(client, db, make_tenant):
    tenant, _ = make_tenant()
    product_id = _product(db, tenant.id)
    _batch(db, tenant.id, product_id, "LATE", date(2027, 6, 1), 3)
    _batch(db, tenant.id, product_id, "EMPTY", date(2026, 1, 1), 0)
    _batch(db, tenant.id, product_id, "NULL", None, 2)
    _login(client)
    rows = client.get(f"/api/products/{product_id}/batches?all=1").json()["batches"]
    assert [row["batch_no"] for row in rows] == ["EMPTY", "LATE", "NULL"]


def test_batch_read_does_not_require_permission(client, db, make_tenant):
    from tests.test_client_purchases import _employee

    tenant, _ = make_tenant()
    product_id = _product(db, tenant.id)
    _batch(db, tenant.id, product_id, "B1", date(2027, 6, 1), 1)
    _employee(db, tenant, [], username="read_only")
    response = client.post("/api/auth/login", json={"username": "read_only", "password": "pw-12345678"})
    assert response.status_code == 200
    assert client.get(f"/api/products/{product_id}/batches").status_code == 200