"""Step 4h — purchase returns routes, ported from Flask routes.py L1139-L1224."""
from datetime import date

from app.core.auth import hash_password
from app.models.business import Product, ProductBatch, PurchaseReturn
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
EMPLOYEE_PW = "pw-12345678"


def _login(client, username="ownerA", password=PW):
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200


def _employee(db, tenant, permission_codes, username="return_user"):
    role = Role(client_id=tenant.id, name=f"Role-{username}")
    db.add(role)
    db.flush()
    for code in permission_codes:
        permission = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    user = TenantUser(
        client_id=tenant.id, name="Return User", username=username,
        password_hash=hash_password(EMPLOYEE_PW), role_id=role.id,
    )
    db.add(user)
    db.commit()


def _stock(db, tenant_id, *, product_name="Amoxicillin", quantity=20, remaining=10, cost=4.25):
    product = Product(client_id=tenant_id, name=product_name, stock_qty=quantity)
    db.add(product)
    db.commit()
    batch = ProductBatch(
        client_id=tenant_id, product_id=product.id, batch_no="B-1", expiry_date=date(2027, 3, 31),
        qty_received=remaining, qty_remaining=remaining, purchase_price=cost, supplier_id=None,
    )
    db.add(batch)
    db.commit()
    return product.id, batch.id


def test_all_purchase_return_routes_require_login(client):
    denied = {"success": False, "error": "Access Denied"}
    responses = (
        client.get("/api/purchase-returns"),
        client.post("/api/purchase-returns", json={"batch_id": 1, "quantity": 1}),
        client.put("/api/purchase-returns/1", json={"mark_credited": True}),
    )
    assert all(response.status_code == 403 and response.json() == denied for response in responses)


def test_get_returns_is_tenant_scoped_newest_first_with_flask_shape(client, db, make_tenant):
    tenant_a, _ = make_tenant("Shop A", "ownerA")
    tenant_b, _ = make_tenant("Shop B", "ownerB")
    product_a, batch_a = _stock(db, tenant_a.id)
    product_b, batch_b = _stock(db, tenant_b.id, product_name="Foreign")
    db.add_all([
        PurchaseReturn(client_id=tenant_a.id, batch_id=batch_a, product_id=product_a, product_name="A", quantity=1),
        PurchaseReturn(client_id=tenant_b.id, batch_id=batch_b, product_id=product_b, product_name="B", quantity=1),
    ])
    db.commit()
    _login(client)
    response = client.get("/api/purchase-returns")
    assert response.status_code == 200
    rows = response.json()["returns"]
    assert len(rows) == 1 and rows[0]["product_name"] == "A"
    assert set(rows[0]) == {
        "id", "batch_id", "product_id", "product_name", "batch_no", "expiry_date", "supplier_id",
        "quantity", "unit_cost", "total_value", "reason", "credit_note_no", "status", "return_date", "notes",
    }


def test_permissions_are_purchase_view_and_purchase_return(client, db, make_tenant):
    tenant, _ = make_tenant()
    _employee(db, tenant, [], username="no_return_access")
    _login(client, "no_return_access", EMPLOYEE_PW)
    assert client.get("/api/purchase-returns").status_code == 403
    assert client.post("/api/purchase-returns", json={"batch_id": 1, "quantity": 1}).status_code == 403
    assert client.put("/api/purchase-returns/1", json={}).status_code == 403


def test_create_validates_batch_quantity_and_available_stock(client, db, make_tenant):
    tenant, _ = make_tenant()
    _, batch_id = _stock(db, tenant.id)
    _login(client)
    missing = client.post("/api/purchase-returns", json={"quantity": 1})
    zero = client.post("/api/purchase-returns", json={"batch_id": batch_id, "quantity": 0})
    too_many = client.post("/api/purchase-returns", json={"batch_id": batch_id, "quantity": 11})
    assert (missing.status_code, missing.json()["error"]) == (400, "Select a batch to return.")
    assert (zero.status_code, zero.json()["error"]) == (400, "Quantity must be > 0.")
    assert (too_many.status_code, too_many.json()["error"]) == (
        400, "Only 10 unit(s) left in batch 'B-1'.",
    )
    assert db.query(PurchaseReturn).count() == 0


def test_foreign_batch_is_not_found(client, db, make_tenant):
    tenant_a, _ = make_tenant("Shop A", "ownerA")
    tenant_b, _ = make_tenant("Shop B", "ownerB")
    _, foreign_batch_id = _stock(db, tenant_b.id)
    _login(client)
    response = client.post("/api/purchase-returns", json={"batch_id": foreign_batch_id, "quantity": 1})
    assert response.status_code == 404 and response.json()["error"] == "Batch not found."
    assert db.query(PurchaseReturn).filter_by(client_id=tenant_a.id).count() == 0


def test_create_updates_stock_and_persists_d20_audit_before_commit(client, db, make_tenant):
    tenant, owner = make_tenant()
    product_id, batch_id = _stock(db, tenant.id)
    _login(client)
    response = client.post("/api/purchase-returns", json={
        "batch_id": batch_id, "quantity": 3, "reason": "Damaged", "credit_note_no": " CN-7 ", "notes": " check ",
    })
    assert response.status_code == 200
    body = response.json()
    assert body["success"] and body["message"] == "Return logged & stock updated."
    db.expire_all()
    item = db.get(PurchaseReturn, body["id"])
    product = db.get(Product, product_id)
    batch = db.get(ProductBatch, batch_id)
    assert (item.quantity, item.unit_cost, item.total_value, item.reason, item.credit_note_no, item.notes) == (
        3, 4.25, 12.75, "Damaged", "CN-7", "check",
    )
    assert (batch.qty_remaining, product.stock_qty) == (7, 17)
    audit = db.query(AuditLog).filter_by(client_id=tenant.id, action="purchase.return").one()
    assert audit.user_id == owner.id and audit.details == "Returned 3 x 'Amoxicillin' (batch B-1) to supplier — Damaged"


def test_update_marks_credited_and_persists_d20_audit_before_commit(client, db, make_tenant):
    tenant, owner = make_tenant()
    product_id, batch_id = _stock(db, tenant.id)
    item = PurchaseReturn(
        client_id=tenant.id, batch_id=batch_id, product_id=product_id, product_name="Amoxicillin", status="pending",
    )
    db.add(item)
    db.commit()
    item_id = item.id
    _login(client)
    response = client.put(f"/api/purchase-returns/{item_id}", json={"credit_note_no": " CN-8 ", "mark_credited": True})
    assert response.status_code == 200 and response.json() == {"success": True, "message": "Return updated."}
    db.expire_all()
    saved = db.get(PurchaseReturn, item_id)
    audit = db.query(AuditLog).filter_by(client_id=tenant.id, action="purchase.return").one()
    assert (saved.credit_note_no, saved.status) == ("CN-8", "credited")
    assert audit.user_id == owner.id and audit.details == f"Updated return #{item_id} for 'Amoxicillin' (status=credited)"


def test_update_unknown_return_is_404(client, make_tenant):
    make_tenant()
    _login(client)
    response = client.put("/api/purchase-returns/99999", json={})
    assert response.status_code == 404 and response.json()["error"] == "Return not found."