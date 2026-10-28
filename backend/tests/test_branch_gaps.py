"""
D40 — gaps found by the branch-scoping audit: customer ledger / list, sale + purchase-bill payments, invoice email / WhatsApp,
sales CSV, full backup, held bills (drafts) and the audit-log history. Written WITHOUT being run in the assistant sandbox.
"""
from datetime import date

from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.branch import Branch
from app.models.business import Product, PurchaseBill, Sale, Supplier
from app.models.platform import Client
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"
H = lambda b: {"X-Branch-Id": str(b)}
ALL = {"X-Branch-Id": "all"}
PERMS = ["billing.create", "billing.edit", "billing.delete", "export.use", "backup.export", "backup.import", "purchase.create",
         "purchase.view", "notifications.invoice_email", "billing.whatsapp_invoice", "inventory.edit"]


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def _world(client, db, make_tenant):
    """Owner on `client`. Main: bill 10 rs (customer Asha). Civil: bill 20 rs (customer Asha, same phone) + bill 30 rs (Ravi).
    `cash` = employee assigned to Civil only (all PERMS)."""
    c, _ = make_tenant()
    db.get(Client, c.id).max_branches = 3
    db.commit()
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    p = Product(client_id=c.id, name="Paracetamol", selling_price=10, purchase_price=5, stock_qty=0)
    db.add(p)
    role = Role(client_id=c.id, name="cashier2")
    db.add(role)
    db.flush()
    for code in PERMS:
        db.add(RolePermission(role_id=role.id, permission_id=db.query(Permission).filter_by(code=code).one().id))
    emp = TenantUser(client_id=c.id, name="Cash", username="cash", password_hash=hash_password("pw-12345678"), role_id=role.id)
    db.add(emp)
    db.commit()
    for br in (main, civil):
        assert client.post("/api/purchases", json={"product_id": p.id, "quantity": 50, "purchase_cost": 4, "batch_no": f"B{br}"}, headers=H(br)).status_code == 200
    client.put(f"/api/branches/{civil}/users", json={"user_ids": [emp.id]})

    def sell(br, qty, name, phone):
        r = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": qty}], "customer_name": name,
                                            "customer_phone": phone, "is_due": True}, headers=H(br))
        assert r.status_code == 200, r.text
        return r.json()["sale_id"]
    s_main = sell(main, 1, "Asha", "9000000001")
    s_civ1 = sell(civil, 2, "Asha", "9000000001")
    s_civ2 = sell(civil, 3, "Ravi", "9000000002")
    staff = _login(TestClient(app), "cash", "pw-12345678")
    return c, main, civil, p, staff, (s_main, s_civ1, s_civ2)


# ── customers ────────────────────────────────────────────────────────────────

def test_customer_list_ledger_and_merged_follow_the_selector(client, db, make_tenant):
    c, main, civil, p, staff, (s_main, s_civ1, s_civ2) = _world(client, db, make_tenant)
    by = lambda url, h, key: {x["customer_name"]: x for x in client.get(url, headers=h).json()[key]}
    for url, key in (("/api/customers", "customers"), ("/api/customers/merged", "customers")):
        civ = by(url, H(civil), key)
        assert set(civ) == {"Asha", "Ravi"} and civ["Asha"]["total_bills"] == 1 and civ["Asha"]["total_amount"] == 20.0
        mn = by(url, H(main), key)
        assert set(mn) == {"Asha"} and mn["Asha"]["total_amount"] == 10.0
        al = by(url, ALL, key)
        assert al["Asha"]["total_bills"] == 2 and al["Asha"]["total_amount"] == 30.0
    led = lambda h: client.get("/api/customers/9000000001/ledger", headers=h).json()
    assert len(led(H(civil))["ledger"]) == 1 and len(led(H(main))["ledger"]) == 1 and len(led(ALL)["ledger"]) == 2


def test_staff_customer_views_are_limited_to_their_branch(client, db, make_tenant):
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    assert {x["customer_name"] for x in staff.get("/api/customers").json()["customers"]} == {"Asha", "Ravi"}
    assert staff.get("/api/customers", headers=ALL).status_code == 403
    assert len(staff.get("/api/customers/9000000001/ledger").json()["ledger"]) == 1            # Civil's bill only
    assert staff.get("/api/customers/9000000001/ledger").json()["total_due"] == 20.0


def test_other_tenants_customers_never_leak(client, db, make_tenant):
    other, _ = make_tenant("Shop B", "ownerB")
    db.add(Sale(client_id=other.id, invoice_no="B-1", customer_name="Zed", customer_phone="9111111111", grand_total=99,
                subtotal=99, amount_paid=0))
    db.commit()
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    assert "Zed" not in {x["customer_name"] for x in client.get("/api/customers", headers=ALL).json()["customers"]}
    assert client.get("/api/customers/9111111111/ledger", headers=ALL).json()["ledger"] == []


# ── payments / invoice sends ─────────────────────────────────────────────────

def test_staff_cannot_read_or_pay_a_bill_of_another_branch(client, db, make_tenant):
    c, main, civil, p, staff, (s_main, s_civ1, s_civ2) = _world(client, db, make_tenant)
    assert staff.get(f"/api/sales/{s_main}/payments").status_code == 404
    assert staff.post(f"/api/sales/{s_main}/payments", json={"amount": 1}).status_code == 404
    assert staff.get(f"/api/sales/{s_civ1}/payments").status_code == 200
    assert staff.post(f"/api/sales/{s_civ1}/payments", json={"amount": 5, "mode": "Cash"}).status_code == 200
    db.expire_all()
    assert db.get(Sale, s_main).amount_paid in (0, None) or db.get(Sale, s_main).amount_paid == 0
    assert client.post(f"/api/sales/{s_main}/payments", json={"amount": 1}).status_code == 200      # owner: any branch


def test_staff_cannot_send_or_inspect_another_branchs_invoice(client, db, make_tenant):
    c, main, civil, p, staff, (s_main, s_civ1, s_civ2) = _world(client, db, make_tenant)
    assert staff.get(f"/api/email/invoice-context/{s_main}").status_code == 404
    assert staff.post(f"/api/email/send-invoice/{s_main}", json={"to": "a@b.com"}).status_code == 404
    assert staff.post(f"/api/whatsapp/send-invoice/{s_main}").status_code == 404
    assert staff.get(f"/api/email/invoice-context/{s_civ1}").status_code == 200


def test_staff_cannot_pay_a_purchase_bill_of_another_branch(client, db, make_tenant):
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    sup = Supplier(client_id=c.id, agency_name="Alkem")
    db.add(sup)
    db.flush()
    bills = {}
    for br in (main, civil):
        b = PurchaseBill(client_id=c.id, supplier_id=sup.id, invoice_no=f"I{br}", bill_date=date.today(), total=100.0,
                         amount_paid=0, status="due", payment_mode="credit", branch_id=br)
        db.add(b)
        db.flush()
        bills[br] = b.id
    db.commit()
    assert staff.post(f"/api/purchase-bills/{bills[main]}/payments", json={"amount": 10, "mode": "Cash"}).status_code == 404
    assert staff.post(f"/api/purchase-bills/{bills[civil]}/payments", json={"amount": 10, "mode": "Cash"}).status_code == 200


# ── exports ──────────────────────────────────────────────────────────────────

def test_sales_csv_follows_the_selector_and_staff_scope(client, db, make_tenant):
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    rows = lambda r: len(r.text.strip().splitlines()) - 1
    assert rows(client.get("/api/export/sales-csv", headers=H(main))) == 1
    assert rows(client.get("/api/export/sales-csv", headers=H(civil))) == 2
    assert rows(client.get("/api/export/sales-csv", headers=ALL)) == 3 and rows(client.get("/api/export/sales-csv")) == 3
    assert rows(staff.get("/api/export/sales-csv")) == 2
    assert staff.get("/api/export/sales-csv", headers=ALL).status_code == 403


def test_full_backup_is_for_staff_who_see_every_branch_only(client, db, make_tenant):
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    assert staff.get("/api/backup/export").status_code == 403                      # Civil only
    assert staff.post("/api/backup/import", json={"products": [{"name": "x"}]}).status_code == 403
    assert client.get("/api/backup/export").status_code == 200                     # owner
    emp = db.query(TenantUser).filter_by(username="cash").one()
    client.put(f"/api/branches/{main}/users", json={"user_ids": [emp.id]})         # now Main + Civil = every branch
    assert staff.get("/api/backup/export").status_code == 200


# ── drafts + audit log ───────────────────────────────────────────────────────

def test_held_bills_belong_to_their_branch(client, db, make_tenant):
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    r = staff.post("/api/drafts", json={"label": "Civil hold", "items": []})
    assert r.status_code == 200
    did = r.json()["id"]
    labels = lambda cl, h: [d["label"] for d in cl.get("/api/drafts", headers=h).json()["drafts"]]
    assert labels(client, H(civil)) == ["Civil hold"] and labels(client, H(main)) == [] and labels(client, ALL) == ["Civil hold"]
    assert labels(staff, {}) == ["Civil hold"]
    assert client.post("/api/drafts", json={"label": "x", "items": []}, headers=ALL).status_code == 400   # "all" is not a place to write
    # a Main-only user cannot delete Civil's hold: simulate with the owner's Main view? delete is by id for the owner, so check staff of Main
    other_role = db.query(Role).filter_by(name="cashier2").one()
    emp2 = TenantUser(client_id=c.id, name="Main Cash", username="maincash", password_hash=hash_password("pw-12345678"), role_id=other_role.id)
    db.add(emp2)
    db.commit()
    mc = _login(TestClient(app), "maincash", "pw-12345678")          # no assignment = default branch (Main)
    assert mc.get("/api/drafts").json()["drafts"] == []
    mc.delete(f"/api/drafts/{did}")
    assert labels(client, H(civil)) == ["Civil hold"]                  # still there


def test_audit_history_follows_the_selector(client, db, make_tenant):
    c, main, civil, p, staff, ids = _world(client, db, make_tenant)
    body = {"name": "Paracetamol", "selling_price": 11, "purchase_price": 5, "stock_qty": 50}
    assert client.put(f"/api/products/{p.id}", json=body, headers=H(civil)).status_code == 200
    db.expire_all()
    log = db.query(AuditLog).filter_by(client_id=c.id, action="inventory.edit").order_by(AuditLog.id.desc()).first()
    assert log.branch_id == civil
    acts = lambda h: [x["action"] for x in client.get("/api/audit-logs", headers=h).json()["logs"]]
    assert "inventory.edit" in acts(H(civil)) and "inventory.edit" in acts(ALL) and "inventory.edit" in acts({})
    assert "inventory.edit" not in acts(H(main))
    assert staff.get("/api/audit-logs").status_code == 403                  # still owner only
    # a header the caller may not use is never recorded as the branch of the action
    r = staff.put(f"/api/products/{p.id}", json=body, headers=H(main))
    assert r.status_code == 403
