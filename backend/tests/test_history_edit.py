"""Saved-bill editing and stale-snapshot refusal without unintended stock changes."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.business import Product, ProductBatch, Purchase, Sale

PW = "correct-horse-battery"


@pytest.fixture()
def shop(db, make_tenant):
    c, _ = make_tenant(shop_name="Edit Shop", username="edit_own")
    oc = TestClient(app)
    assert oc.post("/api/auth/login", json={"username": "edit_own", "password": PW}).status_code == 200
    prods = []
    for name, price in (("Dolo", 30.0), ("Crocin", 20.0)):
        p = Product(client_id=c.id, name=name, selling_price=price, purchase_price=10.0, stock_qty=20, gst_percent=12)
        db.add(p); db.flush()
        db.add(ProductBatch(client_id=c.id, product_id=p.id, batch_no=f"B-{name}", expiry_date=date.today() + timedelta(days=300),
                            qty_received=20, qty_remaining=20, purchase_price=10.0))
        prods.append(p)
    db.commit()
    return c, oc, prods


def _bill(oc, items, **kw):
    body = {"items": [{"product_id": p.id, "quantity": q} for p, q in items], "payment_mode": "Cash"}
    body.update(kw)
    r = oc.post("/api/sales", json=body)
    assert r.status_code == 200, r.text
    return r.json()["sale_id"]


def _stock(db, p):
    db.expire_all()
    return db.get(Product, p.id).stock_qty, db.query(ProductBatch).filter_by(product_id=p.id).one().qty_remaining


def _edit(oc, sid, body):
    detail = oc.get(f"/api/sales/{sid}")
    if detail.status_code == 200:
        body = {**body, "edit_token": detail.json()["sale"]["edit_token"]}
    return oc.put(f"/api/sales/{sid}", json=body)


def test_two_open_forms_cannot_overwrite_each_other(db, shop):
    _, oc, (product, _) = shop
    sid = _bill(oc, [(product, 2)])
    stale = oc.get(f'/api/sales/{sid}').json()['sale']['edit_token']
    request = {'edit_token': stale, 'items': [{'product_id': product.id, 'quantity': 3}], 'payment_mode': 'Cash'}
    assert oc.put(f'/api/sales/{sid}', json=request).status_code == 200
    before = _stock(db, product)
    request['items'][0]['quantity'] = 5
    refused = oc.put(f'/api/sales/{sid}', json=request)
    assert refused.status_code == 409 and 'Reload' in refused.json()['error']
    assert _stock(db, product) == before
    assert oc.put(f'/api/sales/{sid}', json={'items': [{'product_id': product.id, 'quantity': 6}]}).status_code == 428
    assert _stock(db, product) == before


def test_sync_correction_cannot_recreate_a_missing_invoice(db, shop):
    import uuid
    from datetime import datetime, timezone
    from app.sync.apply import Applier, Missing
    client, _, _ = shop
    applier = Applier(db, client.id)
    with pytest.raises(Missing):
        applier.apply_sale({'sale': {'sync_uuid': str(uuid.uuid4())}}, datetime.now(timezone.utc), False)
    assert db.query(Sale).count() == 0


def test_edit_sale_quantity_up_down_remove_add(db, shop):
    _c, oc, (dolo, crocin) = shop
    sid = _bill(oc, [(dolo, 5)])
    assert _stock(db, dolo) == (15, 15)
    body = lambda items, **kw: {"items": [{"product_id": p.id, "quantity": q} for p, q in items], "payment_mode": "Cash", **kw}
    r = _edit(oc, sid, body([(dolo, 8)]))                      # up by 3
    assert r.status_code == 200 and r.json()["grand_total"] == 240.0
    assert _stock(db, dolo) == (12, 12)
    assert _edit(oc, sid, body([(dolo, 2)])).status_code == 200  # down by 6
    assert _stock(db, dolo) == (18, 18)
    assert _edit(oc, sid, body([(dolo, 2), (crocin, 4)])).status_code == 200   # add a product
    assert _stock(db, crocin) == (16, 16)
    assert _edit(oc, sid, body([(crocin, 4)])).status_code == 200              # remove the first one
    assert _stock(db, dolo) == (20, 20)
    s = db.get(Sale, sid)
    assert s.invoice_no and s.grand_total == 80.0 and "Edited" in s.notes and s.status == "paid" and s.amount_paid == 80.0


def test_edit_sale_keeps_old_price_and_blocks_oversell(db, shop):
    _c, oc, (dolo, _cr) = shop
    sid = _bill(oc, [(dolo, 1)])
    dolo_row = db.get(Product, dolo.id); dolo_row.selling_price = 99.0; db.commit()   # price changed after the bill
    r = _edit(oc, sid, {"items": [{"product_id": dolo.id, "quantity": 2}], "payment_mode": "Cash"})
    assert r.status_code == 200 and r.json()["grand_total"] == 60.0                  # still billed at 30, not 99
    assert _edit(oc, sid, {"items": [{"product_id": dolo.id, "quantity": 500}], "payment_mode": "Cash"}).status_code == 400
    assert _stock(db, dolo) == (18, 18)                                              # the failed edit changed nothing


def test_edit_sale_due_and_refund_rules(db, shop):
    _c, oc, (dolo, _cr) = shop
    sid = _bill(oc, [(dolo, 2)], payment_mode="Due", is_due=True)
    r = _edit(oc, sid, {"items": [{"product_id": dolo.id, "quantity": 3}], "payment_mode": "Due", "is_due": True})
    assert r.status_code == 200 and db.get(Sale, sid).status == "due" and db.get(Sale, sid).amount_paid == 0
    s = db.get(Sale, sid); s.notes = (s.notes or "") + "; Refunded→REF-1"; db.commit()
    assert _edit(oc, sid, {"items": [{"product_id": dolo.id, "quantity": 1}], "payment_mode": "Cash"}).status_code == 409
    assert oc.put("/api/sales/999999", json={"items": [{"product_id": dolo.id, "quantity": 1}]}).status_code == 404


def test_edit_sale_other_shop_cannot_edit(db, shop, make_tenant):
    _c, oc, (dolo, _cr) = shop
    sid = _bill(oc, [(dolo, 1)])
    make_tenant(shop_name="Other Shop", username="edit_other")
    other = TestClient(app)
    assert other.post("/api/auth/login", json={"username": "edit_other", "password": PW}).status_code == 200
    assert other.put(f"/api/sales/{sid}", json={"items": [{"product_id": dolo.id, "quantity": 1}]}).status_code == 404


def _purchase(oc, p, qty, **kw):
    body = {"supplier_id": None, "invoice_no": "SUP-1", "date": date.today().isoformat(),
            "items": [{"product_id": p.id, "product_name": p.name, "quantity": qty, "purchase_cost": 8, "batch_no": "PB1",
                       "expiry_date": (date.today() + timedelta(days=400)).isoformat()}]}
    body.update(kw)
    r = oc.post("/api/purchases/bulk", json=body)
    assert r.status_code == 200, r.text
    return r

