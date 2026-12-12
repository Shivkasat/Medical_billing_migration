from app.models.business import Product, Supplier
from tests.test_client_sales import _login


def test_supplier_order_receipts_track_pending_without_posting_stock(client, db, make_tenant):
    tenant, _ = make_tenant()
    medicine = Product(client_id=tenant.id, name="Test medicine", stock_qty=2)
    supplier = Supplier(client_id=tenant.id, agency_name="Test distributor")
    db.add_all([medicine, supplier])
    db.commit()
    medicine_id = medicine.id
    supplier_id = supplier.id
    _login(client)

    url = "/api/purchase-bills/supplier-orders"
    response = client.post(url, json={"supplier_id": supplier_id, "lines": [{"product_id": medicine_id, "quantity": 12}]})
    assert response.status_code == 200, response.text
    order = response.json()
    assert order["status"] == "Ordered"
    receipt_url = f"{url}/{order['id']}/receipt"
    line_key = str(medicine_id)
    response = client.put(receipt_url, json={"previous": {line_key: 0}, "received": {line_key: 5}})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "Part received"
    assert client.put(receipt_url, json={"previous": {line_key: 0}, "received": {line_key: 7}}).status_code == 409
    response = client.put(receipt_url, json={"previous": {line_key: 5}, "received": {line_key: 12}})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "Received"
    db.expire_all()
    assert db.get(Product, medicine_id).stock_qty == 2
