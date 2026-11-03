"""
Outstanding ageing, module 4 - GET /api/reports/ageing and /ageing/export (core/outstanding_ageing.py).

Owed = the Dashboard "Total Due" / Ledger rule: bills with grand_total > 0, balance = grand_total - max(payment rows, amount_paid).
Age = days from the bill's LOCAL date to local_date (2026-10-12, IST = tz_offset -330); buckets 0-30 / 31-60 / 61-90 / 90+.

Unpaid bills used by most tests (customer, bill date, total, paid, balance, age, bucket):
  RAM  (9000000001)  R1 10 Oct   100   0 (nothing)            100   2 d  b0
                     R2 12 Sep   200  50 (amount_paid)        150  30 d  b0   <- 30 is still the first bucket
                     R3 11 Sep   300 150 (two payment rows)    150  31 d  b31  <- 31 is the second
  SITA (9000000002)  S1 14 Jul   400   0                      400  90 d  b61  <- 90 is the third
                     S2 13 Jul   500   0                      500  91 d  b90  <- 91 is the last
  Walk-in Customer (no phone)  W1  1 Oct   70   0              70  11 d  b0
  (no name, no phone)          W2  1 Aug   30   0              30  72 d  b61
  Edge (9000000003)  E1 12 Oct 00:30 IST (= 11 Oct 19:00 UTC)  10   0   10   0 d  b0  <- still the 12th locally
  not owed: a fully paid bill (amount_paid = total, no rows), a refund row, another shop's bill
"""
import csv
import io
from datetime import datetime, timedelta, timezone

import pytest

from app.models.business import Sale, SalePayment
from tests.test_client_purchases import _employee
from tests.test_client_sales import EMPLOYEE_PW, _login

IST = -330
BASE = {"local_date": "2026-10-12", "tz_offset": IST}


def _ist(y, m, d, hh=10, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)


def _bill(db, tid, inv, when, total, paid=0.0, name="", phone="", **kw):
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=total, grand_total=total, amount_paid=paid,
             customer_name=name, customer_phone=phone, **kw)
    db.add(s)
    db.commit()
    return s.id


def _seed(db, tid):
    _bill(db, tid, "R1", _ist(2026, 10, 10), 100.0, 0.0, "Ram", "9000000001")
    _bill(db, tid, "R2", _ist(2026, 9, 12), 200.0, 50.0, "Ram", "9000000001")
    r3 = _bill(db, tid, "R3", _ist(2026, 9, 11), 300.0, 0.0, "Ram", "9000000001")
    db.add_all([SalePayment(client_id=tid, sale_id=r3, amount=100.0, mode="Cash"), SalePayment(client_id=tid, sale_id=r3, amount=50.0, mode="UPI")])
    db.commit()
    _bill(db, tid, "S1", _ist(2026, 7, 14), 400.0, 0.0, "Sita", "9000000002")
    _bill(db, tid, "S2", _ist(2026, 7, 13), 500.0, 0.0, "Sita", "9000000002")
    _bill(db, tid, "W1", _ist(2026, 10, 1), 70.0, 0.0, "Walk-in Customer", "")
    _bill(db, tid, "W2", _ist(2026, 8, 1), 30.0, 0.0, "", "")
    _bill(db, tid, "E1", _ist(2026, 10, 12, 0, 30), 10.0, 0.0, "Edge", "9000000003")
    _bill(db, tid, "P1", _ist(2026, 6, 1), 250.0, 250.0, "Paid Pat", "9000000004")             # paid in full by one mode: no rows, not owed
    _bill(db, tid, "RF", _ist(2026, 10, 11), -90.0, 0.0, "Ram", "9000000001")                  # refund row: not netted, not counted


def _get(client, **params):
    r = client.get("/api/reports/ageing", params={**BASE, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _csv(client, section, **params):
    r = client.get("/api/reports/ageing/export", params={"section": section, **BASE, **params})
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/csv")
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))


# ── numbers ──────────────────────────────────────────────────────────────────

def test_buckets_boundaries_and_customer_rows(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    _seed(db, tenant.id)
    _bill(db, other.id, "X1", _ist(2026, 10, 1), 1000.0, 0.0, "Ram", "9000000001")             # another shop: never counted
    _login(client)
    d = _get(client)
    assert d["as_of"] == "2026-10-12"
    s = d["summary"]
    assert (s["total"], s["customers"], s["bills"]) == (1410.0, 5, 8)
    assert [(b["key"], b["amount"], b["customers"], b["bills"]) for b in s["buckets"]] == [
        ("b0", 330.0, 3, 4), ("b31", 150.0, 1, 1), ("b61", 430.0, 2, 2), ("b90", 500.0, 1, 1)]
    assert sum(b["amount"] for b in s["buckets"]) == s["total"]
    names = [c["name"] for c in d["customers"]]
    assert names == ["Sita", "Ram", "Walk-in Customer", "Walk-in (no name)", "Edge"]            # biggest due first
    by = {c["name"]: c for c in d["customers"]}
    ram = by["Ram"]
    assert (ram["bill_count"], ram["b0"], ram["b31"], ram["b61"], ram["b90"], ram["total"]) == (3, 250.0, 150.0, 0.0, 0.0, 400.0)
    assert (ram["oldest_date"], ram["oldest_days"]) == ("2026-09-11", 31)
    sita = by["Sita"]
    assert (sita["b61"], sita["b90"], sita["total"], sita["oldest_days"]) == (400.0, 500.0, 900.0, 91)          # 90 d -> b61, 91 d -> b90
    assert by["Edge"]["oldest_date"] == "2026-10-12" and by["Edge"]["oldest_days"] == 0                           # 00:30 IST is still the 12th
    assert by["Walk-in (no name)"]["phone"] == "" and by["Walk-in (no name)"]["b61"] == 30.0
    assert by["Walk-in Customer"]["total"] == 70.0                                                               # no phone: grouped by name, NOT hidden


def test_bill_detail_is_oldest_first_with_payments(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    bills = {c["name"]: c["bills"] for c in _get(client)["customers"]}["Ram"]
    assert [b["invoice_no"] for b in bills] == ["R3", "R2", "R1"]
    assert [(b["total"], b["paid"], b["balance"], b["age_days"], b["bucket"]) for b in bills] == [
        (300.0, 150.0, 150.0, 31, "b31"),          # two payment rows (150) > amount_paid (0)
        (200.0, 50.0, 150.0, 30, "b0"),            # amount_paid only
        (100.0, 0.0, 100.0, 2, "b0")]
    assert all(b["bill_date"] for b in bills)


def test_total_matches_the_dashboard_total_due(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    ud = client.get("/api/dashboard", params=BASE).json()["udhaar"]
    s = _get(client)["summary"]
    assert (ud["total"], ud["bills"]) == (s["total"], s["bills"]) == (1410.0, 8)                      # two screens, one definition


def test_empty_shop_and_everything_paid(client, db, make_tenant):
    tid = make_tenant()[0].id
    _login(client)
    d = _get(client)
    assert d["customers"] == [] and d["summary"]["total"] == 0.0 and d["summary"]["bills"] == 0 and len(d["summary"]["buckets"]) == 4
    _bill(db, tid, "P1", _ist(2026, 10, 1), 250.0, 250.0, "Pat", "9000000004")
    assert _get(client)["summary"]["total"] == 0.0


# ── filters / sort / paging ──────────────────────────────────────────────────

def test_sorts(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    assert [c["name"] for c in _get(client, sort="oldest")["customers"]] == ["Sita", "Walk-in (no name)", "Ram", "Walk-in Customer", "Edge"]
    assert [c["name"] for c in _get(client, sort="name")["customers"]] == ["Edge", "Ram", "Sita", "Walk-in (no name)", "Walk-in Customer"]


def test_bucket_filter_keeps_the_cards_and_search_changes_them(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    d = _get(client, bucket="b90")
    assert [c["name"] for c in d["customers"]] == ["Sita"] and d["total"] == 1
    assert d["summary"]["total"] == 1410.0                                                         # the cards still show every band
    d = _get(client, q="9000000001")
    assert [c["name"] for c in d["customers"]] == ["Ram"] and d["summary"]["total"] == 400.0        # a search narrows the cards too
    assert [c["name"] for c in _get(client, q="walk")["customers"]] == ["Walk-in Customer", "Walk-in (no name)"]


def test_paging(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    p1, p3 = _get(client, page=1, page_size=2), _get(client, page=3, page_size=2)
    assert [c["name"] for c in p1["customers"]] == ["Sita", "Ram"] and (p1["total"], p1["pages"]) == (5, 3)
    assert [c["name"] for c in p3["customers"]] == ["Edge"]
    assert _get(client, page=99, page_size=2)["page"] == 3                                         # clamped, never a 500
    assert p1["summary"]["customers"] == 5                                                         # cards cover every page


# ── validation + permission ──────────────────────────────────────────────────

@pytest.mark.parametrize("params", [{"sort": "age"}, {"bucket": "b120"}, {"local_date": "nope"}, {"tz_offset": 99999}])
def test_bad_input_is_a_400_not_a_500(client, db, make_tenant, params):
    make_tenant()
    _login(client)
    assert client.get("/api/reports/ageing", params={**BASE, **params}).status_code == 400
    assert client.get("/api/reports/ageing/export", params={**BASE, **params}).status_code == 400
    assert client.get("/api/reports/ageing/export", params={**BASE, "section": "all"}).status_code == 400


def test_permission_reports_daily(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _employee(db, tenant, [], username="nobody")
    _employee(db, tenant, ["reports.daily"], username="acct")
    assert client.get("/api/reports/ageing").status_code == 403                                    # not logged in
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.get("/api/reports/ageing", params=BASE).status_code == 403
    assert client.get("/api/reports/ageing/export", params=BASE).status_code == 403
    client.get("/api/auth/logout")
    _login(client, "acct", EMPLOYEE_PW)
    assert client.get("/api/reports/ageing", params=BASE).status_code == 200


# ── CSV ──────────────────────────────────────────────────────────────────────

def test_export_customers_matches_the_screen(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    rows = _csv(client, "customers")
    assert rows[0] == ["Customer", "Phone", "Unpaid Bills", "0-30 days", "31-60 days", "61-90 days", "90+ days", "Total Due", "Oldest Bill Date",
                       "Oldest Bill Age (days)"]
    assert [r[0] for r in rows[1:]] == ["Sita", "Ram", "Walk-in Customer", "Walk-in (no name)", "Edge"]
    assert rows[1] == ["Sita", "9000000002", "2", "0.0", "0.0", "400.0", "500.0", "900.0", "2026-07-13", "91"]
    assert sum(float(r[7]) for r in rows[1:]) == _get(client)["summary"]["total"]                   # file total = card total
    assert [r[0] for r in _csv(client, "customers", bucket="b90")[1:]] == ["Sita"]                  # the same filters apply to the file


def test_export_bills_one_row_per_unpaid_bill_and_formula_guard(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _bill(db, tid, "F1", _ist(2026, 10, 11), 15.0, 0.0, "=HYPERLINK(1)", "9000000009")
    _login(client)
    rows = _csv(client, "bills")
    assert rows[0] == ["Customer", "Phone", "Invoice", "Bill Date", "Bill Total", "Paid", "Balance", "Age (days)", "Bucket"]
    assert len(rows) == 1 + 9                                                                         # the 8 bills + F1; paid / refund rows are not there
    assert rows[1] == ["Sita", "9000000002", "S2", "2026-07-13", "500.0", "0.0", "500.0", "91", "90+ days"]    # biggest customer, oldest bill first
    assert any(r[0] == "'=HYPERLINK(1)" for r in rows[1:])                                            # a name starting with = cannot run as a formula
