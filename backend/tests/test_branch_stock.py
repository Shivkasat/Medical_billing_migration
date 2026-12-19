"""
Branch-wise stock (D38): branch quantities, FEFO inside a branch, purchases / refunds / transfers per branch, website
availability per branch. Written WITHOUT being run (the assistant sandbox had no fastapi / pytest).
Invariant checked everywhere: sum(branch_stock) == products.stock_qty (GET /api/branches/stock-check is empty).
"""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.branch import Branch, BranchStock, StockTransfer
from app.models.business import Product, ProductBatch, Purchase, PurchaseReturn, Sale
from app.models.platform import Client
from app.models.tenant import Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def _setup(client, db, make_tenant, limit=3):
    c, _ = make_tenant()
    row = db.get(Client, c.id)
    row.max_branches = limit
    db.commit()
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    return c, main, civil


def _product(db, c, stock=10, name="Paracetamol"):
    p = Product(client_id=c.id, name=name, selling_price=10, purchase_price=5, stock_qty=stock)
    db.add(p)
    db.commit()
    return p


def _rows(db, pid):
    db.expire_all()
    return {r.branch_id: r.qty for r in db.query(BranchStock).filter_by(product_id=pid).all() if r.qty}


def _balanced(client):
    return client.get("/api/branches/stock-check").json()["mismatches"] == []


H = lambda b: {"X-Branch-Id": str(b)}


def test_product_created_in_a_branch_has_stock_only_there(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    r = client.post("/api/products", json={"name": "Dolo", "selling_price": 30, "stock_qty": 12}, headers=H(civil))
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert _rows(db, pid) == {civil: 12}
    assert db.get(Product, pid).stock_qty == 12
    seen = lambda hdr: {p["id"]: p["stock_qty"] for p in client.get("/api/products", headers=hdr).json()["products"]}[pid]
    assert seen(H(civil)) == 12 and seen(H(main)) == 0
    assert client.get("/api/products").json()["products"][0]["stock_qty"] == 12   # no header = shop total
    assert _balanced(client)


def test_inventory_edit_with_header_sets_that_branch_only(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 10)
    _setup_move = client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 4})
    assert _setup_move.status_code == 200
    body = {"name": "Paracetamol", "selling_price": 10, "purchase_price": 5, "stock_qty": 9}
    assert client.put(f"/api/products/{p.id}", json=body, headers=H(civil)).status_code == 200
    assert _rows(db, p.id) == {main: 6, civil: 9}
    assert db.get(Product, p.id).stock_qty == 15
    assert _balanced(client)


def test_cannot_sell_what_another_branch_holds(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 5)
    body = {"items": [{"product_id": p.id, "quantity": 1}]}
    r = client.post("/api/sales", json=body, headers=H(civil))
    assert r.status_code == 400 and "Available: 0" in r.json()["error"]
    assert client.post("/api/sales", json=body, headers=H(main)).status_code == 200
    assert _rows(db, p.id) == {main: 4}
    assert db.get(Product, p.id).stock_qty == 4 and _balanced(client)


def test_fefo_runs_inside_the_selling_branch(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 0)
    for br, no, days in ((main, "M-EARLY", 30), (civil, "C-LATE", 200)):
        r = client.post("/api/purchases", json={"product_id": p.id, "quantity": 5, "purchase_cost": 4, "batch_no": no,
                                                "expiry_date": (date.today() + timedelta(days=days)).isoformat()}, headers=H(br))
        assert r.status_code == 200, r.text
    assert _rows(db, p.id) == {main: 5, civil: 5} and db.get(Product, p.id).stock_qty == 10
    sid = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 2}]}, headers=H(civil)).json()["sale_id"]
    db.expire_all()
    batches = {b.batch_no: (b.branch_id, b.qty_remaining) for b in db.query(ProductBatch).filter_by(product_id=p.id).all()}
    assert batches == {"M-EARLY": (main, 5), "C-LATE": (civil, 3)}   # Civil sold ITS batch, not the earlier-expiring Main batch
    assert _balanced(client)
    # list endpoints narrow by branch
    assert [b["batch_no"] for b in client.get(f"/api/products/{p.id}/batches", headers=H(main)).json()["batches"]] == ["M-EARLY"]
    assert {x["batch_no"] for x in client.get("/api/purchases", headers=H(civil)).json()["purchases"]} == {"C-LATE"}


def test_bulk_purchase_and_same_batch_number_in_two_branches(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    for br in (main, civil):
        r = client.post("/api/purchases/bulk", json={"items": [{"name": "Azithral", "quantity": 10, "purchase_cost": 20, "batch_no": "SAME1"}]}, headers=H(br))
        assert r.status_code == 200, r.text
    pid = db.query(Product).filter_by(client_id=c.id, name="Azithral").one().id
    assert _rows(db, pid) == {main: 10, civil: 10}
    assert db.query(ProductBatch).filter_by(product_id=pid, batch_no="SAME1").count() == 2
    assert {p.branch_id for p in db.query(Purchase).filter_by(product_id=pid).all()} == {main, civil}
    assert _balanced(client)


def test_refund_returns_units_to_the_selling_branch(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 0)
    client.post("/api/purchases", json={"product_id": p.id, "quantity": 5, "purchase_cost": 4, "batch_no": "CB"}, headers=H(civil))
    sid = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 3}]}, headers=H(civil)).json()["sale_id"]
    item_id = client.get(f"/api/sales/{sid}").json()["items"][0]["id"]
    r = client.post(f"/api/sales/{sid}/refund", json={"items": [{"sale_item_id": item_id, "quantity": 2}]}, headers=H(main))   # refunded from Main's screen
    assert r.status_code == 200, r.text
    assert _rows(db, p.id) == {civil: 4}   # back in Civil, where it was sold
    assert db.query(Sale).filter(Sale.invoice_no.like("REF-%")).one().branch_id == civil
    assert _balanced(client)


def test_sale_edit_uses_the_bills_branch(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 0)
    client.post("/api/purchases", json={"product_id": p.id, "quantity": 5, "purchase_cost": 4, "batch_no": "CB"}, headers=H(civil))
    client.post("/api/purchases", json={"product_id": p.id, "quantity": 5, "purchase_cost": 4, "batch_no": "MB"}, headers=H(main))
    sid = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 2}]}, headers=H(civil)).json()["sale_id"]
    edit_token = client.get(f"/api/sales/{sid}").json()['sale']['edit_token']
    r = client.put(f"/api/sales/{sid}", json={"edit_token": edit_token, "items": [{"product_id": p.id, "quantity": 4}]}, headers=H(main))
    assert r.status_code == 200, r.text
    assert _rows(db, p.id) == {civil: 1, main: 5}
    assert _balanced(client)


def test_purchase_return_takes_stock_from_the_batch_branch(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 0)
    client.post("/api/purchases", json={"product_id": p.id, "quantity": 6, "purchase_cost": 4, "batch_no": "CB"}, headers=H(civil))
    bid = db.query(ProductBatch).filter_by(product_id=p.id, branch_id=civil).one().id
    r = client.post("/api/purchase-returns", json={"batch_id": bid, "quantity": 2, "reason": "Near Expiry"})
    assert r.status_code == 200, r.text
    assert _rows(db, p.id) == {civil: 4}
    assert db.query(PurchaseReturn).one().branch_id == civil
    assert _balanced(client)


def test_purchase_bill_edit_rebooks_in_the_same_branch(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    r = client.post("/api/purchases/bulk", json={"items": [{"name": "Cetzine", "quantity": 8, "purchase_cost": 10, "batch_no": "CZ1"}]}, headers=H(civil))
    assert r.status_code == 200
    pid = db.query(Product).filter_by(client_id=c.id, name="Cetzine").one().id
    ids = [x.id for x in db.query(Purchase).filter_by(product_id=pid).all()]
    from app.core.edit_tokens import token
    tokens = {str(row.id): token(row) for row in db.query(Purchase).filter(Purchase.id.in_(ids))}
    r = client.put("/api/purchases/bill", json={"ids": ids, "edit_tokens": tokens, "items": [{"name": "Cetzine", "quantity": 5, "purchase_cost": 10, "batch_no": "CZ1"}]}, headers=H(main))
    assert r.status_code == 200, r.text
    assert _rows(db, pid) == {civil: 5}   # edited from Main's screen, still booked in Civil
    assert _balanced(client)


# ── transfers ────────────────────────────────────────────────────────────────

def test_transfer_moves_branch_stock_and_batches_not_the_total(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 0)
    client.post("/api/purchases", json={"product_id": p.id, "quantity": 10, "purchase_cost": 4, "batch_no": "B1",
                                         "expiry_date": (date.today() + timedelta(days=90)).isoformat()}, headers=H(main))
    r = client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 4, "note": "restock"})
    assert r.status_code == 200, r.text
    assert _rows(db, p.id) == {main: 6, civil: 4} and db.get(Product, p.id).stock_qty == 10
    b = {x.branch_id: x for x in db.query(ProductBatch).filter_by(product_id=p.id, batch_no="B1").all()}
    assert b[main].qty_remaining == 6 and b[civil].qty_remaining == 4 and b[civil].expiry_date == b[main].expiry_date
    t = db.query(StockTransfer).one()
    assert (t.from_branch_id, t.to_branch_id, t.quantity, t.note) == (main, civil, 4, "restock")
    assert client.get("/api/stock-transfers").json()["transfers"][0]["to_branch"] == "Civil Lines"
    assert _balanced(client)


def test_transfer_validation(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 3)
    go = lambda **kw: client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 1, **kw})
    assert go(quantity=4).status_code == 400            # only 3 in Main
    assert go(to_branch_id=main).status_code == 400     # same branch
    assert go(quantity=0).status_code == 400
    assert go(quantity="2").status_code == 400
    assert go(product_id=999999).status_code == 404
    assert go(to_branch_id=999999).status_code == 404
    client.post(f"/api/branches/{civil}/deactivate")
    assert go().status_code == 400                      # destination inactive
    assert db.query(StockTransfer).count() == 0 and _balanced(client)


def test_transfer_cannot_touch_another_shops_branch_or_unassigned_source(client, db, make_tenant):
    other, _ = make_tenant("Shop B", "ownerB")
    foreign = db.query(Branch).filter_by(client_id=other.id).one().id
    c, main, civil = _setup(client, db, make_tenant)   # ownerA
    p = _product(db, c, 5)
    r = client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": foreign, "product_id": p.id, "quantity": 1})
    assert r.status_code == 404
    # an employee assigned only to Civil cannot ship FROM Main
    role = Role(client_id=c.id, name="stock")
    db.add(role)
    db.flush()
    db.add(RolePermission(role_id=role.id, permission_id=db.query(Permission).filter_by(code="inventory.edit").one().id))
    emp = TenantUser(client_id=c.id, name="Stock", username="stock", password_hash=hash_password("pw-12345678"), role_id=role.id)
    db.add(emp)
    db.commit()
    client.put(f"/api/branches/{civil}/users", json={"user_ids": [emp.id]})
    ec = _login(TestClient(app), "stock", "pw-12345678")
    r = ec.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 1})
    assert r.status_code == 403
    assert _rows(db, p.id) in ({}, {main: 5})


# ── legacy / compatibility ───────────────────────────────────────────────────

def test_single_branch_shop_behaves_exactly_like_before(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    p = _product(db, c, 5)
    assert client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 2}]}).status_code == 200
    p.stock_qty = 9           # an old code path / manual DB edit: the total stays the truth for a single-branch shop
    db.commit()
    r = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 9}]})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(Product, p.id).stock_qty == 0
    assert _balanced(client)


def test_product_without_branch_rows_counts_as_default_branch_stock(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 7)   # inserted directly: no branch_stock rows
    assert client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 1}]}, headers=H(civil)).status_code == 400
    assert client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 1}]}, headers=H(main)).status_code == 200
    assert _rows(db, p.id) == {main: 6}


def test_deleting_a_product_removes_its_branch_rows(client, db, make_tenant):
    c, main, civil = _setup(client, db, make_tenant)
    p = _product(db, c, 5)
    client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 2})
    assert client.delete(f"/api/products/{p.id}").status_code == 200
    assert db.query(BranchStock).filter_by(product_id=p.id).count() == 0
