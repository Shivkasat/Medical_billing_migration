"""D34 (Config P1 backend) - smoke tests for the merged P1 work: /api/customers (saved), /api/customers/merged,
/api/doctors, and doctor_name / doctor_reg_no on POST /api/sales + invoice dict.

Small on purpose: the full P3 test file (permissions matrix, audit rows, race branch, mutation script) is still to come."""
from datetime import date

import pytest

from app.models.business import Customer, Doctor, Product, Sale
from tests.test_client_sales import PW, _bill, _login, _product


@pytest.fixture(autouse=True)
def _pin_today(monkeypatch):
    monkeypatch.setattr("app.core.billing._today", lambda: date(2026, 10, 12))


def test_customer_crud_and_unique_mobile(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/customers", json={"name": " Ravi ", "mobile": " 9876543210 ", "address": "A"})
    assert r.status_code == 200 and r.json()["success"] is True
    cid = r.json()["id"]
    assert db.get(Customer, cid).mobile == "9876543210"                       # trimmed, stored as typed
    dup = client.post("/api/customers", json={"name": "Other", "mobile": "9876543210"})
    assert dup.status_code == 400
    assert client.post("/api/customers", json={"name": "", "mobile": "1"}).status_code == 400
    assert client.post("/api/customers", json={"name": "x", "mobile": ""}).status_code == 400
    assert client.get(f"/api/customers/{cid}").json()["customer"]["name"] == "Ravi"
    assert client.put(f"/api/customers/{cid}", json={"name": "Ravi K", "mobile": "9876543210"}).status_code == 200
    assert client.delete(f"/api/customers/{cid}").status_code == 200
    assert client.get(f"/api/customers/{cid}").status_code == 404


def test_old_customer_routes_still_work_next_to_new_ones(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    assert _bill(client, pid, customer_name="Walk In", customer_phone="111").status_code == 200
    assert client.get("/api/customers").status_code == 200                    # old customers.py (derived from bills)
    assert client.get("/api/customers/111/ledger").status_code == 200          # old ledger route not shadowed
    assert client.get("/api/customers/merged").status_code == 200              # new route not eaten by {phone}


def test_merged_folds_saved_customer_with_bill_totals(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10, sell=100.0, gst=0.0)
    _login(client)
    client.post("/api/customers", json={"name": "Saved Sam", "mobile": "222"})
    client.post("/api/customers", json={"name": "No Bills", "mobile": "333"})
    assert _bill(client, pid, customer_name="Sam", customer_phone="222").status_code == 200
    assert _bill(client, pid, customer_name="Bill Only", customer_phone="444").status_code == 200
    rows = client.get("/api/customers/merged").json()["customers"]
    by_phone = {r["customer_phone"]: r for r in rows}
    assert by_phone["222"]["source"] == "saved" and by_phone["222"]["total_bills"] == 1
    assert by_phone["333"]["source"] == "saved" and by_phone["333"]["total_bills"] == 0
    assert by_phone["444"]["source"] == "bills"
    assert len([r for r in rows if r["customer_phone"] == "222"]) == 1        # not listed twice


def test_doctor_crud_regno_upper_and_unique(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/doctors", json={"name": "Dr Mehta", "registration_no": " mh-123 "})
    assert r.status_code == 200
    did = r.json()["id"]
    assert client.get(f"/api/doctors/{did}").json()["doctor"]["registration_no"] == "MH-123"
    assert client.post("/api/doctors", json={"name": "Dr Other", "registration_no": "MH-123"}).status_code == 400
    assert client.post("/api/doctors", json={"name": "Dr A"}).status_code == 200      # blank reg no -> NULL
    assert client.post("/api/doctors", json={"name": "Dr B"}).status_code == 200      # two blanks allowed
    assert any(d["name"] == "Dr Mehta" for d in client.get("/api/doctors?q=meh").json()["doctors"])
    assert client.put(f"/api/doctors/{did}", json={"name": "Dr Mehta Jr", "registration_no": "MH-123"}).status_code == 200
    assert client.delete(f"/api/doctors/{did}").status_code == 200
    assert client.get(f"/api/doctors/{did}").status_code == 404


def test_sale_stores_doctor_and_invoice_shows_it(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    r = _bill(client, pid, doctor_name="  Dr Mehta ", doctor_reg_no=" mh-123 ")
    assert r.status_code == 200
    db.expire_all()
    s = db.query(Sale).filter_by(client_id=tenant.id).one()
    assert (s.doctor_name, s.doctor_reg_no) == ("Dr Mehta", "MH-123")
    inv = client.get(f"/api/sales/{s.id}").json()
    assert "doctor_name" in str(inv) and "MH-123" in str(inv)


def test_sale_without_doctor_is_null_and_too_long_is_400(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    assert _bill(client, pid).status_code == 200
    db.expire_all()
    s = db.query(Sale).filter_by(client_id=tenant.id).one()
    assert s.doctor_name is None and s.doctor_reg_no is None
    assert _bill(client, pid, doctor_name="x" * 121).status_code == 400
    assert _bill(client, pid, doctor_reg_no="y" * 41).status_code == 400
    assert db.get(Product, pid).stock_qty == 9                                  # the two rejected bills took no stock


def test_new_doctor_permissions_are_seeded(db, seeded):
    from app.models.tenant import Permission
    codes = {p.code for p in db.query(Permission).all()}
    assert {"doctor.view", "doctor.create", "doctor.edit", "doctor.delete"} <= codes
