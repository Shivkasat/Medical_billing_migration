"""
D39 — every screen follows the branch selector; "All branches" is the OWNER's only; staff are limited to their own branches
even when they send no header. Written WITHOUT being run in the assistant sandbox.
"""
from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.branch import Branch
from app.models.business import Product
from app.models.platform import Client
from app.models.tenant import Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
H = lambda b: {"X-Branch-Id": str(b)}
PERMS = ["billing.create", "billing.view", "purchase.view", "purchase.create", "reports.daily", "reports.monthly",
         "reports.profit", "reports.expiry", "supplier.view", "inventory.add", "inventory.edit"]


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def _world(client, db, make_tenant):
    """Owner logged in on `client`; Main has 10 units, Civil got 4 of them; Main sold 1 (10 rs), Civil sold 2 (20 rs);
    a Civil employee `cash` exists (assigned to Civil only)."""
    c, _ = make_tenant()
    db.get(Client, c.id).max_branches = 3
    db.commit()
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    p = Product(client_id=c.id, name="Paracetamol", selling_price=10, purchase_price=5, stock_qty=10, low_stock_threshold=5)
    db.add(p)
    role = Role(client_id=c.id, name="cashier2")
    db.add(role)
    db.flush()
    for code in PERMS:
        db.add(RolePermission(role_id=role.id, permission_id=db.query(Permission).filter_by(code=code).one().id))
    emp = TenantUser(client_id=c.id, name="Cash", username="cash", password_hash=hash_password("pw-12345678"), role_id=role.id)
    db.add(emp)
    db.commit()
    assert client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 4}).status_code == 200
    client.put(f"/api/branches/{civil}/users", json={"user_ids": [emp.id]})
    body = lambda n: {"items": [{"product_id": p.id, "quantity": n}]}
    assert client.post("/api/sales", json=body(1), headers=H(main)).status_code == 200
    assert client.post("/api/sales", json=body(2), headers=H(civil)).status_code == 200
    staff = _login(TestClient(app), "cash", "pw-12345678")
    return c, main, civil, p, staff


def test_dashboard_follows_the_selected_branch_and_all(client, db, make_tenant):
    c, main, civil, p, staff = _world(client, db, make_tenant)
    d = lambda h=None: client.get("/api/dashboard", headers=h or {}).json()
    assert (d()["today_sales_count"], d()["today_sales_total"]) == (2, 30.0)                 # no header = owner, all branches
    assert (d({"X-Branch-Id": "all"})["today_sales_count"], d({"X-Branch-Id": "all"})["total_stock"]) == (2, 7)
    m, v = d(H(main)), d(H(civil))
    assert (m["today_sales_count"], m["today_sales_total"], m["total_stock"]) == (1, 10.0, 5)     # Main: 10 - 4 moved - 1 sold
    assert (v["today_sales_count"], v["today_sales_total"], v["total_stock"]) == (2, 20.0, 2)     # Civil: 4 received - 2 sold
    assert v["stock_value"] == 20.0 and v["low_stock_count"] == 1                                 # 2 < threshold 5 in Civil
    assert [s["grand_total"] for s in v["recent_sales"]] == [20.0]


def test_staff_dashboard_is_their_branch_even_without_a_header(client, db, make_tenant):
    c, main, civil, p, staff = _world(client, db, make_tenant)
    j = staff.get("/api/dashboard").json()
    assert (j["today_sales_count"], j["today_sales_total"], j["total_stock"]) == (1, 20.0, 2)


def test_all_branches_is_owner_only(client, db, make_tenant):
    c, main, civil, p, staff = _world(client, db, make_tenant)
    assert staff.get("/api/dashboard", headers={"X-Branch-Id": "all"}).status_code == 403
    assert staff.get("/api/dashboard", headers=H(main)).status_code == 403          # not assigned to Main
    assert staff.get("/api/products", headers={"X-Branch-Id": "all"}).status_code == 403
    assert client.get("/api/dashboard", headers={"X-Branch-Id": "ALL"}).status_code == 200


def test_all_branches_view_cannot_write(client, db, make_tenant):
    c, main, civil, p, staff = _world(client, db, make_tenant)
    A = {"X-Branch-Id": "all"}
    r = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 1}]}, headers=A)
    assert r.status_code == 400 and "specific branch" in r.json()["error"]
    r = client.post("/api/purchases/bulk", json={"items": [{"name": "X", "quantity": 1, "purchase_cost": 1}]}, headers=A)
    assert r.status_code == 400
    body = {"name": "Paracetamol", "selling_price": 10, "purchase_price": 5, "stock_qty": 99}
    assert client.put(f"/api/products/{p.id}", json=body, headers=A).status_code == 400   # shop total has no single branch
    body["stock_qty"] = 7   # unchanged total: a plain edit (price / name) is still fine
    assert client.put(f"/api/products/{p.id}", json=body, headers=A).status_code == 200
    assert client.get("/api/products", headers=A).json()["products"][0]["stock_qty"] == 7


def test_sales_and_purchase_history_follow_the_selector(client, db, make_tenant):
    c, main, civil, p, staff = _world(client, db, make_tenant)
    sales = lambda h=None: {s["grand_total"] for s in client.get("/api/sales", headers=h or {}).json()["sales"]}
    assert sales() == {10.0, 20.0} and sales({"X-Branch-Id": "all"}) == {10.0, 20.0}
    assert sales(H(main)) == {10.0} and sales(H(civil)) == {20.0}
    assert {s["grand_total"] for s in staff.get("/api/sales").json()["sales"]} == {20.0}   # staff, no header
    assert client.post("/api/purchases", json={"product_id": p.id, "quantity": 3, "purchase_cost": 4, "batch_no": "PB"}, headers=H(civil)).status_code == 200
    n = lambda h: len(client.get("/api/purchases", headers=h).json()["purchases"])
    assert (n(H(civil)), n(H(main)), n({"X-Branch-Id": "all"})) == (1, 0, 1)
    assert len(staff.get("/api/purchases").json()["purchases"]) == 1
    assert staff.get("/api/purchases", headers=H(main)).status_code == 403


def test_reports_follow_the_selector(client, db, make_tenant):
    c, main, civil, p, staff = _world(client, db, make_tenant)
    day = lambda h: client.get("/api/reports/daily-sales", headers=h).json()["report"]
    assert day({"X-Branch-Id": "all"})[0]["bill_count"] == 2 and day({"X-Branch-Id": "all"})[0]["total"] == 30.0
    assert (day(H(main))[0]["bill_count"], day(H(main))[0]["total"]) == (1, 10.0)
    assert (day(H(civil))[0]["bill_count"], day(H(civil))[0]["total"]) == (1, 20.0)
    prof = lambda h: client.get("/api/reports/profit", headers=h).json()
    assert prof(H(civil))["kpis"]["bills"] == 1 and prof(H(civil))["kpis"]["revenue"] == 20.0
    assert prof(H(main))["kpis"]["revenue"] == 10.0 and prof({"X-Branch-Id": "all"})["kpis"]["revenue"] == 30.0
    val = lambda h: client.get("/api/reports/stock-valuation", headers=h).json()
    assert val(H(civil))["total_selling_value"] == 20.0 and val(H(main))["total_selling_value"] == 50.0
    assert val({"X-Branch-Id": "all"})["total_selling_value"] == 70.0
    assert [x["id"] for x in client.get("/api/reports/low-stock", headers=H(civil)).json()["report"]] == [p.id]   # 2 < 5
    # staff cannot widen the view
    assert staff.get("/api/reports/profit", headers={"X-Branch-Id": "all"}).status_code == 403
    assert staff.get("/api/reports/profit").json()["kpis"]["revenue"] == 20.0


def test_stockist_ledger_and_bills_follow_the_selector(client, db, make_tenant):
    from datetime import date
    from app.models.business import PurchaseBill, Supplier
    c, main, civil, p, staff = _world(client, db, make_tenant)
    sup = Supplier(client_id=c.id, agency_name="Alkem Agency")
    db.add(sup)
    db.flush()
    for br, total in ((main, 100.0), (civil, 40.0)):
        db.add(PurchaseBill(client_id=c.id, supplier_id=sup.id, invoice_no=f"I{br}", bill_date=date.today(), total=total,
                            amount_paid=0, status="due", payment_mode="credit", branch_id=br))
    db.commit()
    owed = lambda h: [s for s in client.get("/api/purchase-bills/stockists", headers=h).json()["stockists"] if s["id"] == sup.id][0]["total_due"]
    assert (owed(H(main)), owed(H(civil)), owed({"X-Branch-Id": "all"}), owed({})) == (100.0, 40.0, 140.0, 140.0)
    led = lambda h: client.get(f"/api/purchase-bills/stockists/{sup.id}/ledger", headers=h).json()
    assert led(H(civil))["total_billed"] == 40.0 and len(led(H(main))["ledger"]) == 1
    assert {b["total"] for b in client.get("/api/purchase-bills", headers=H(civil)).json()["bills"]} == {40.0}
    assert {b["total"] for b in client.get("/api/purchase-bills").json()["bills"]} == {100.0, 40.0}
