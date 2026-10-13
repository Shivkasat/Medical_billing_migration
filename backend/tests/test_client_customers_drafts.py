"""Steps 4m / 4n — customers + ledger and draft bills, ported from Flask routes.py L1693-L1731, L1891-L1936."""
from app.models.business import DraftBill, Sale, SalePayment
from app.models.tenant import AuditLog
from tests.test_client_purchases import _employee
from tests.test_client_sales import DENIED, EMPLOYEE_PW, GENERIC, _login


def _sale(db, tenant_id, inv, name, phone, total, paid, status="paid"):
    s = Sale(client_id=tenant_id, invoice_no=inv, customer_name=name, customer_phone=phone,
             grand_total=total, amount_paid=paid, status=status)
    db.add(s)
    db.commit()
    return s.id


# ── 4m: customers ────────────────────────────────────────────────────────────

def test_customer_routes_require_login(client):
    rs = (client.get("/api/customers"), client.get("/api/customers/111/ledger"))
    assert all(r.status_code == 403 and r.json() == DENIED for r in rs)


def test_customers_group_by_name_and_phone_and_sum_dues(client, db, make_tenant):
    tenant, _ = make_tenant()
    _sale(db, tenant.id, "A1", "Asha", "111", 100.0, 100.0)
    _sale(db, tenant.id, "A2", "Asha", "111", 200.0, 50.0, "partial")
    _sale(db, tenant.id, "A3", "Asha", "111", -50.0, 0.0)        # refund: in bills + amount, never in due
    _sale(db, tenant.id, "B1", "Ben", "222", 80.0, None, "due")  # unpaid: amount_paid 0 (column default)
    _sale(db, tenant.id, "B2", "Ben", "999", 10.0, 10.0)         # same name, other phone = separate row
    _sale(db, tenant.id, "W1", "", "333", 70.0, 70.0)            # blank name excluded
    _sale(db, tenant.id, "W2", None, "444", 70.0, 70.0)          # NULL name excluded
    _login(client)
    r = client.get("/api/customers")
    assert r.status_code == 200
    rows = r.json()["customers"]
    assert [c["customer_name"] for c in rows] == ["Asha", "Ben", "Ben"]       # ordered by name; the two Bens tie
    assert sorted(c["customer_phone"] for c in rows) == ["111", "222", "999"]
    asha = rows[0]
    ben = next(c for c in rows if c["customer_phone"] == "222")
    assert (asha["total_bills"], asha["total_amount"], asha["total_due"]) == (3, 250.0, 150.0)
    assert (ben["total_bills"], ben["total_amount"], ben["total_due"]) == (1, 80.0, 80.0)


def test_customers_are_per_shop(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _sale(db, a.id, "A1", "Asha", "111", 100.0, 100.0)
    _sale(db, b.id, "B1", "Bela", "555", 100.0, 100.0)
    _login(client, "ownerB")
    assert [c["customer_name"] for c in client.get("/api/customers").json()["customers"]] == ["Bela"]


def test_customers_empty_shop(client, make_tenant):
    make_tenant()
    _login(client)
    assert client.get("/api/customers").json() == {"success": True, "customers": []}


# ── 4m: ledger ───────────────────────────────────────────────────────────────

def test_ledger_lists_sales_newest_first_with_payments_and_balance(client, db, make_tenant):
    tenant, _ = make_tenant()
    s1 = _sale(db, tenant.id, "A1", "Asha", "111", 100.0, 100.0)
    s2 = _sale(db, tenant.id, "A2", "Asha", "111", 200.0, 50.0, "partial")
    s3 = _sale(db, tenant.id, "A3", "Asha", "111", -50.0, 0.0)
    _sale(db, tenant.id, "B1", "Ben", "222", 80.0, 0.0, "due")
    db.add(SalePayment(client_id=tenant.id, sale_id=s2, amount=50.0, mode="UPI", note="x"))
    db.commit()
    _login(client)
    r = client.get("/api/customers/111/ledger")
    assert r.status_code == 200
    body = r.json()
    assert [e["id"] for e in body["ledger"]] == [s3, s2, s1]
    by_id = {e["id"]: e for e in body["ledger"]}
    assert (by_id[s2]["total_paid"], by_id[s2]["balance"]) == (50.0, 150.0)
    assert [p["mode"] for p in by_id[s2]["payments"]] == ["UPI"]
    assert by_id[s1]["balance"] == 100.0       # paid_total comes from SalePayment rows (none here), not amount_paid
    assert by_id[s3]["balance"] == 0           # refund: balance forced to 0
    assert body["total_due"] == 250.0
    assert {"invoice_no", "status", "payment_mode", "grand_total"} <= set(by_id[s2])


def test_ledger_unknown_phone_is_empty_and_other_shop_is_invisible(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _sale(db, a.id, "A1", "Asha", "111", 100.0, 0.0, "due")
    _login(client, "ownerB")
    assert client.get("/api/customers/111/ledger").json() == {"success": True, "ledger": [], "total_due": 0.0}
    assert client.get("/api/customers/nope/ledger").json()["ledger"] == []


def test_ledger_phone_may_contain_a_slash_like_flasks_path_converter(client, db, make_tenant):
    tenant, _ = make_tenant()
    sid = _sale(db, tenant.id, "A1", "Asha", "12/34", 10.0, 0.0, "due")
    _login(client)
    assert [e["id"] for e in client.get("/api/customers/12/34/ledger").json()["ledger"]] == [sid]


# ── 4n: drafts ───────────────────────────────────────────────────────────────

ITEMS = [{"product_id": 1, "name": "Para", "price": 10, "qty": 2, "stock": 5}]


def test_draft_routes_require_login(client):
    rs = (client.get("/api/drafts"), client.post("/api/drafts", json={}), client.delete("/api/drafts/1"))
    assert all(r.status_code == 403 and r.json() == DENIED for r in rs)


def test_save_and_list_drafts_newest_first(client, make_tenant):
    make_tenant()
    _login(client)
    r1 = client.post("/api/drafts", json={"label": "  Asha  ", "customer_name": " Asha ", "customer_phone": "111",
                                          "items": ITEMS, "notes": " n "})
    assert r1.status_code == 200 and r1.json()["success"] is True
    r2 = client.post("/api/drafts", json={})
    rows = client.get("/api/drafts").json()["drafts"]
    assert [d["id"] for d in rows] == [r2.json()["id"], r1.json()["id"]]
    first = rows[1]
    assert (first["label"], first["customer_name"], first["customer_phone"], first["notes"]) == ("Asha", "Asha", "111", "n")
    assert first["items"] == ITEMS and isinstance(first["created_at"], str)
    assert (rows[0]["label"], rows[0]["items"], rows[0]["customer_name"]) == ("Draft", [], "")


def test_items_are_stored_unvalidated_and_blank_items_json_reads_as_empty_1to1(client, db, make_tenant):
    tenant, _ = make_tenant()
    _login(client)
    client.post("/api/drafts", json={"items": "abc"})
    db.add(DraftBill(client_id=tenant.id, label="blank", items_json=""))
    db.commit()
    rows = {d["label"]: d for d in client.get("/api/drafts").json()["drafts"]}
    assert rows["Draft"]["items"] == "abc" and rows["blank"]["items"] == []


def test_non_string_label_is_a_generic_500(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/drafts", json={"label": 123})
    assert r.status_code == 500 and r.json() == GENERIC
    assert db.query(DraftBill).count() == 0


def test_drafts_are_per_shop(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _login(client, "ownerA")
    did = client.post("/api/drafts", json={"label": "mine"}).json()["id"]
    client.get("/api/auth/logout")
    _login(client, "ownerB")
    assert client.get("/api/drafts").json()["drafts"] == []
    r = client.delete(f"/api/drafts/{did}")                # silent success, nothing deleted (1:1)
    assert r.status_code == 200 and r.json() == {"success": True}
    assert db.query(DraftBill).count() == 1
    assert db.query(AuditLog).filter_by(action="billing.delete").count() == 0


def test_delete_removes_the_draft_and_writes_a_persisted_audit_row(client, db, make_tenant):
    make_tenant()
    _login(client)
    did = client.post("/api/drafts", json={"label": "x"}).json()["id"]
    r = client.delete(f"/api/drafts/{did}")
    assert r.status_code == 200 and r.json() == {"success": True}
    assert db.query(DraftBill).count() == 0
    rows = db.query(AuditLog).filter_by(action="billing.delete").all()
    assert len(rows) == 1 and rows[0].details == f"Deleted draft bill (id={did})"


def test_delete_unknown_id_is_a_silent_200_without_audit(client, db, make_tenant):
    make_tenant()
    _login(client)
    assert client.delete("/api/drafts/9999").json() == {"success": True}
    assert db.query(AuditLog).filter_by(action="billing.delete").count() == 0
    assert client.delete("/api/drafts/abc").status_code == 404


def test_draft_permissions(client, db, make_tenant):
    tenant, _ = make_tenant()
    _login(client)
    did = client.post("/api/drafts", json={"label": "x"}).json()["id"]
    client.get("/api/auth/logout")
    _employee(db, tenant, [], username="nobody")
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.get("/api/drafts").status_code == 200
    assert client.post("/api/drafts", json={}).status_code == 403
    assert client.delete(f"/api/drafts/{did}").status_code == 403
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.create"], username="biller")
    _login(client, "biller", EMPLOYEE_PW)
    assert client.post("/api/drafts", json={}).status_code == 200
    assert client.delete(f"/api/drafts/{did}").status_code == 403       # delete needs billing.delete
    client.get("/api/auth/logout")
    _employee(db, tenant, ["billing.delete"], username="deleter")
    _login(client, "deleter", EMPLOYEE_PW)
    assert client.delete(f"/api/drafts/{did}").status_code == 200


def test_suspended_tenant_cannot_write_drafts_but_can_read(client, db, make_tenant):
    tenant, _ = make_tenant()
    _login(client)
    tenant.status = "suspended"
    db.add(tenant)
    db.commit()
    assert client.post("/api/drafts", json={}).status_code == 403
    assert client.get("/api/drafts").status_code == 200
    assert client.get("/api/customers").status_code == 200
