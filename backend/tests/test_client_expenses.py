"""
Expenses, module 5 - /api/expenses (routers/expenses.py, core/expenses.py) and Net Profit in GET /api/reports/profit.

An expense is shop spending that is NOT stock (rent, salary, electricity...). `expense_date` is a plain calendar day. Net Profit =
gross profit - the expenses of the same days (and branch scope); stock purchases are not expenses.
Written WITHOUT being run in the assistant sandbox.
"""
import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from app.models.branch import Branch
from app.models.business import Expense, Sale
from app.models.platform import Client
from app.models.tenant import AuditLog, Permission
from tests.test_client_purchases import _employee
from tests.test_client_sales import EMPLOYEE_PW, _login

TODAY = date.today().isoformat()


def _add(client, **kw):
    return client.post("/api/expenses", json={"expense_date": "2026-10-12", "category": "Rent", "amount": 100, "payment_mode": "Cash", "note": "", **kw})


def _ok(client, **kw):
    r = _add(client, **kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _rows(client, **params):
    r = client.get("/api/expenses", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _ist(y, m, d, hh=10, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)


# ── catalog / migration ──────────────────────────────────────────────────────

def test_expense_permissions_exist_in_the_catalog(db):
    Permission.seed_defaults(db)
    codes = {p.code for p in db.query(Permission).all()}
    assert {"expense.view", "expense.create", "expense.edit", "expense.delete"} <= codes
    assert "reports.expense" not in codes                                   # the retired mobile-shop code is NOT brought back


# ── create / read / update / delete ──────────────────────────────────────────

def test_add_list_update_delete_with_audit_rows(client, db, make_tenant):
    tenant, _ = make_tenant()
    _login(client)
    eid = _ok(client, expense_date="2026-10-12", category="Rent", amount=1500.5, payment_mode="UPI", note="October shop rent")
    d = _rows(client)
    assert d["total"] == 1 and d["summary"] == {"amount": 1500.5, "count": 1, "by_category": [{"category": "Rent", "amount": 1500.5, "count": 1}]}
    row = d["rows"][0]
    assert (row["id"], row["expense_date"], row["category"], row["amount"], row["payment_mode"], row["note"]) == (eid, "2026-10-12", "Rent", 1500.5, "UPI", "October shop rent")
    assert row["created_by"]                                                # who typed it
    r = client.put(f"/api/expenses/{eid}", json={"expense_date": "2026-10-13", "category": "Electricity", "amount": 800, "payment_mode": "cash", "note": "bill"})
    assert r.status_code == 200 and r.json()["message"] == "Expense updated."
    row = _rows(client)["rows"][0]
    assert (row["expense_date"], row["category"], row["amount"], row["payment_mode"]) == ("2026-10-13", "Electricity", 800.0, "Cash")
    assert client.delete(f"/api/expenses/{eid}").status_code == 200
    assert _rows(client)["total"] == 0 and db.query(Expense).count() == 0
    acts = [a.action for a in db.query(AuditLog).filter_by(client_id=tenant.id).order_by(AuditLog.id).all() if a.action.startswith("expense.")]
    assert acts == ["expense.create", "expense.edit", "expense.delete"]


def test_amount_is_kept_to_two_decimals(client, db, make_tenant):
    make_tenant()
    _login(client)
    _ok(client, amount="100.456")                                           # a number typed as text works too
    assert _rows(client)["rows"][0]["amount"] == 100.46


# ── validation ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [
    {"expense_date": ""}, {"expense_date": "12/10/2026"}, {"expense_date": "1999-12-31"}, {"expense_date": "2100-01-01"},
    {"category": ""}, {"category": "   "}, {"category": "x" * 61},
    {"amount": None}, {"amount": ""}, {"amount": 0}, {"amount": -5}, {"amount": "abc"}, {"amount": True}, {"amount": "nan"},
    {"amount": "inf"}, {"amount": 100000001},
    {"payment_mode": "Bitcoin"}, {"note": "n" * 501},
])
def test_bad_input_is_a_400_and_creates_nothing(client, db, make_tenant, bad):
    make_tenant()
    _login(client)
    assert _add(client, **bad).status_code == 400
    assert db.query(Expense).count() == 0


def test_body_that_is_not_an_object_is_a_400(client, db, make_tenant):
    make_tenant()
    _login(client)
    assert client.post("/api/expenses", json=["x"]).status_code == 400
    assert client.post("/api/expenses", content=b"not json", headers={"Content-Type": "application/json"}).status_code == 400


def test_category_spelling_is_unified(client, db, make_tenant):
    make_tenant()
    _login(client)
    _ok(client, category="rent")                                            # a default name: the default's spelling wins
    _ok(client, category="  Tea   money ")                                  # new name, spaces tidied
    _ok(client, category="TEA MONEY")                                       # same name again: first spelling wins
    cats = [c["category"] for c in _rows(client)["summary"]["by_category"]]
    assert sorted(cats) == ["Rent", "Tea money"]
    names = client.get("/api/expenses/categories").json()
    assert names["categories"][:3] == ["Rent", "Salary", "Electricity"] and names["categories"].count("Tea money") == 1
    assert "UPI" in names["modes"]


def test_update_validates_before_lookup_and_unknown_id_is_404(client, db, make_tenant):
    make_tenant()
    _login(client)
    ok = {"expense_date": "2026-10-12", "category": "Rent", "amount": 10}
    assert client.put("/api/expenses/999", json={**ok, "amount": 0}).status_code == 400
    assert client.put("/api/expenses/999", json=ok).status_code == 404
    assert client.delete("/api/expenses/999").status_code == 404


# ── filters / summary / paging ───────────────────────────────────────────────

def test_filters_summary_and_paging(client, db, make_tenant):
    make_tenant()
    _login(client)
    _ok(client, expense_date="2026-10-01", category="Rent", amount=1000, note="first")
    _ok(client, expense_date="2026-10-12", category="Salary", amount=500, note="Ravi, helper")
    _ok(client, expense_date="2026-10-12", category="Rent", amount=250, note="godown")
    _ok(client, expense_date="2026-10-20", category="Electricity", amount=300)
    d = _rows(client)
    assert [r["expense_date"] for r in d["rows"]] == ["2026-10-20", "2026-10-12", "2026-10-12", "2026-10-01"]       # newest day first
    assert d["summary"]["amount"] == 2050.0 and [c["category"] for c in d["summary"]["by_category"]] == ["Rent", "Salary", "Electricity"]
    r = _rows(client, date_from="2026-10-12", date_to="2026-10-20")                                                 # both ends are included
    assert r["total"] == 3 and r["summary"]["amount"] == 1050.0
    assert _rows(client, category="rent")["summary"] == {"amount": 1250.0, "count": 2, "by_category": [{"category": "Rent", "amount": 1250.0, "count": 2}]}
    assert [x["note"] for x in _rows(client, q="ravi")["rows"]] == ["Ravi, helper"]
    p1 = _rows(client, page=1, page_size=3)
    p2 = _rows(client, page=2, page_size=3)
    assert (p1["total"], p1["pages"], len(p1["rows"]), len(p2["rows"])) == (4, 2, 3, 1)
    assert p1["summary"]["amount"] == 2050.0                                                                       # the summary covers every page
    assert _rows(client, page=99, page_size=3)["page"] == 2                                                         # clamped, never a 500
    assert _rows(client, date_from="2027-01-01")["total"] == 0


@pytest.mark.parametrize("params", [{"date_from": "nope"}, {"date_to": "12-10-2026"}, {"date_from": "2026-10-20", "date_to": "2026-10-01"}])
def test_bad_filters_are_a_400(client, db, make_tenant, params):
    make_tenant()
    _login(client)
    assert client.get("/api/expenses", params=params).status_code == 400
    assert client.get("/api/expenses/export", params=params).status_code == 400


def test_another_shops_expenses_are_invisible_and_untouchable(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    db.add(Expense(client_id=other.id, expense_date=date(2026, 10, 12), category="Rent", amount=9999.0))
    db.commit()
    foreign = db.query(Expense).filter_by(client_id=other.id).one().id
    _login(client)
    assert _rows(client)["total"] == 0 and client.get("/api/expenses/categories").json()["categories"].count("Rent") == 1
    ok = {"expense_date": "2026-10-12", "category": "Rent", "amount": 1}
    assert client.put(f"/api/expenses/{foreign}", json=ok).status_code == 404
    assert client.delete(f"/api/expenses/{foreign}").status_code == 404
    assert db.query(Expense).filter_by(id=foreign).one().amount == 9999.0


# ── permissions ──────────────────────────────────────────────────────────────

def test_each_permission_guards_its_own_action(client, db, make_tenant):
    tenant, _ = make_tenant()
    _login(client)
    eid = _ok(client)
    client.get("/api/auth/logout")
    ok = {"expense_date": "2026-10-12", "category": "Rent", "amount": 5}
    _employee(db, tenant, [], username="nobody")
    _employee(db, tenant, ["expense.view"], username="viewer")
    _employee(db, tenant, ["expense.create"], username="creator")
    _employee(db, tenant, ["expense.edit"], username="editor")
    _employee(db, tenant, ["expense.delete"], username="deleter")
    assert client.get("/api/expenses").status_code == 403                                    # not logged in
    _login(client, "nobody", EMPLOYEE_PW)
    assert [client.get("/api/expenses").status_code, client.get("/api/expenses/categories").status_code, client.get("/api/expenses/export").status_code,
            client.post("/api/expenses", json=ok).status_code, client.put(f"/api/expenses/{eid}", json=ok).status_code,
            client.delete(f"/api/expenses/{eid}").status_code] == [403] * 6
    client.get("/api/auth/logout")
    _login(client, "viewer", EMPLOYEE_PW)
    assert _rows(client)["total"] == 1 and client.get("/api/expenses/export").status_code == 200
    assert [client.post("/api/expenses", json=ok).status_code, client.put(f"/api/expenses/{eid}", json=ok).status_code,
            client.delete(f"/api/expenses/{eid}").status_code] == [403] * 3
    client.get("/api/auth/logout")
    _login(client, "creator", EMPLOYEE_PW)
    assert client.post("/api/expenses", json=ok).status_code == 200 and client.get("/api/expenses").status_code == 403    # may add, may not browse
    client.get("/api/auth/logout")
    _login(client, "editor", EMPLOYEE_PW)
    assert client.put(f"/api/expenses/{eid}", json=ok).status_code == 200 and client.delete(f"/api/expenses/{eid}").status_code == 403
    client.get("/api/auth/logout")
    _login(client, "deleter", EMPLOYEE_PW)
    assert client.delete(f"/api/expenses/{eid}").status_code == 200


# ── branches ─────────────────────────────────────────────────────────────────

def test_branches_entries_follow_the_active_branch(client, db, make_tenant):
    tenant, _ = make_tenant()
    db.get(Client, tenant.id).max_branches = 3
    db.commit()
    _login(client)
    main = db.query(Branch).filter_by(client_id=tenant.id, is_default=True).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"]
    body = {"expense_date": "2026-10-12", "category": "Rent", "amount": 100}
    e_main = client.post("/api/expenses", json=body, headers={"X-Branch-Id": str(main)}).json()["id"]
    e_civil = client.post("/api/expenses", json={**body, "amount": 40}, headers={"X-Branch-Id": str(civil)}).json()["id"]
    total = lambda h=None: _rows_h(client, h)["summary"]["amount"]
    assert (total(), total({"X-Branch-Id": "all"}), total({"X-Branch-Id": str(main)}), total({"X-Branch-Id": str(civil)})) == (140.0, 140.0, 100.0, 40.0)
    staff = _employee(db, tenant, ["expense.view", "expense.edit", "expense.delete"], username="civilstaff")
    assert client.put(f"/api/branches/{civil}/users", json={"user_ids": [staff.id]}).status_code == 200
    client.get("/api/auth/logout")
    _login(client, "civilstaff", EMPLOYEE_PW)
    assert total() == 40.0                                                   # staff see only their branch, even with no header
    ok = {"expense_date": "2026-10-12", "category": "Rent", "amount": 1}
    assert client.put(f"/api/expenses/{e_civil}", json=ok).status_code == 200
    assert client.put(f"/api/expenses/{e_main}", json=ok).status_code == 403          # another branch's entry
    assert client.delete(f"/api/expenses/{e_main}").status_code == 403


def _rows_h(client, headers):
    r = client.get("/api/expenses", headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


# ── CSV ──────────────────────────────────────────────────────────────────────

def test_export_csv_matches_the_filters_and_guards_formulas(client, db, make_tenant):
    make_tenant()
    _login(client)
    _ok(client, expense_date="2026-10-12", category="Rent", amount=250, note="=HYPERLINK(1)", payment_mode="UPI")
    _ok(client, expense_date="2026-10-01", category="Salary", amount=500, note="Ravi")
    r = client.get("/api/expenses/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == ["Date", "Category", "Amount", "Payment Mode", "Note", "Added By"]
    assert [x[0] for x in rows[1:]] == ["2026-10-01", "2026-10-12"]                                  # oldest first in the file
    assert rows[2][1:5] == ["Rent", "250.0", "UPI", "'=HYPERLINK(1)"]                                # a note starting with = cannot run as a formula
    only = list(csv.reader(io.StringIO(client.get("/api/expenses/export", params={"category": "salary"}).content.decode("utf-8-sig"))))
    assert len(only) == 2 and only[1][1] == "Salary"
    assert sum(float(x[2]) for x in rows[1:]) == _rows(client)["summary"]["amount"]                  # file total = screen total


# ── Net Profit in the profit report ──────────────────────────────────────────

def _sale(db, tid, inv, when, revenue, profit):
    db.add(Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=revenue, discount=0.0, grand_total=revenue, profit=profit))
    db.commit()


PROFIT = {"date_from": "2026-10-12", "date_to": "2026-10-14", "tz_offset": -330}


def test_net_profit_is_gross_profit_minus_the_expenses_of_the_same_days(client, db, make_tenant):
    tid = make_tenant()[0].id
    _sale(db, tid, "A", _ist(2026, 10, 12, 10), 600.0, 200.0)
    _sale(db, tid, "B", _ist(2026, 10, 14, 23, 30), 400.0, 100.0)
    _login(client)
    _ok(client, expense_date="2026-10-12", category="Rent", amount=100)                      # first day of the period: counted
    _ok(client, expense_date="2026-10-14", category="Salary", amount=50)                     # last day: counted
    _ok(client, expense_date="2026-10-11", category="Rent", amount=999)                      # day before: not counted
    _ok(client, expense_date="2026-10-15", category="Rent", amount=999)                      # day after: not counted
    d = client.get("/api/reports/profit", params=PROFIT).json()
    assert d["kpis"]["gross_profit"] == 300.0 and d["total_profit"] == 300.0                 # the gross figures are untouched
    ex = d["expenses"]
    assert (ex["total"], ex["count"], ex["net_profit"], ex["net_margin_pct"]) == (150.0, 2, 150.0, 15.0)        # 150 / revenue 1000
    assert [(c["category"], c["amount"]) for c in ex["top_categories"]] == [("Rent", 100.0), ("Salary", 50.0)]
    allt = client.get("/api/reports/profit").json()["expenses"]                              # no dates = all time
    assert (allt["total"], allt["count"], allt["net_profit"]) == (2148.0, 4, 300.0 - 2148.0)


def test_net_profit_with_no_expenses_equals_gross_profit(client, db, make_tenant):
    tid = make_tenant()[0].id
    _sale(db, tid, "A", _ist(2026, 10, 12, 10), 600.0, 200.0)
    _login(client)
    ex = client.get("/api/reports/profit", params=PROFIT).json()["expenses"]
    assert (ex["total"], ex["count"], ex["net_profit"], ex["top_categories"]) == (0.0, 0, 200.0, [])


def test_net_profit_comparison_and_a_loss(client, db, make_tenant):
    tid = make_tenant()[0].id
    _sale(db, tid, "A", _ist(2026, 10, 12, 10), 1000.0, 300.0)
    _sale(db, tid, "P", _ist(2026, 10, 10, 10), 500.0, 100.0)                                # previous period 9-11 Oct
    _login(client)
    _ok(client, expense_date="2026-10-13", category="Rent", amount=150)
    _ok(client, expense_date="2026-10-11", category="Rent", amount=999)
    d = client.get("/api/reports/profit", params={**PROFIT, "compare_from": "2026-10-09", "compare_to": "2026-10-11"}).json()
    assert d["expenses"]["net_profit"] == 150.0
    prev = d["comparison"]["expenses"]
    assert (prev["total"], prev["net_profit"]) == (999.0, 100.0 - 999.0)                    # a loss is a negative number, not hidden
    assert d["comparison"]["net_profit_change_pct"] == pytest.approx(116.69, abs=0.01)       # (150 - (-899)) / |-899|
    plain = client.get("/api/reports/profit", params=PROFIT).json()
    assert plain["comparison"] is None


def test_expenses_do_not_change_the_dashboard_or_the_gross_numbers(client, db, make_tenant):
    tid = make_tenant()[0].id
    _sale(db, tid, "A", datetime.now(timezone.utc), 600.0, 200.0)
    _login(client)
    before = client.get("/api/dashboard").json()
    _ok(client, expense_date=TODAY, category="Rent", amount=5000)
    after = client.get("/api/dashboard").json()
    assert (after["total_profit"], after["total_revenue"], after["period_stats"]["current"]["profit"]) == \
           (before["total_profit"], before["total_revenue"], before["period_stats"]["current"]["profit"])        # cashiers never see expenses here
