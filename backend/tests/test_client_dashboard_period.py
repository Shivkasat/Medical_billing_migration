"""
Dashboard upgrade, module 1 - period selector (today / week / month), comparison with the previous window, 30-day trend,
top 5 products and total udhaar (GET /api/dashboard?period=&local_date=&tz_offset=; core/dashboard_stats.py).

Dates are the shopkeeper's LOCAL days; `tz_offset` = JS getTimezoneOffset() (India = -330), `local_date` = the browser's today.
The old keys of /api/dashboard stay (tests/test_client_dashboard_reports_export.py); this file only covers what was added.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.dashboard_stats import period_ranges
from app.models.business import Sale, SaleItem, SalePayment
from tests.test_client_sales import _login

IST = -330
TODAY = date(2026, 10, 12)


@pytest.fixture(autouse=True)
def _pin(monkeypatch):
    monkeypatch.setattr("app.routers.dashboard._today", lambda: TODAY)


def _ist(y, m, d, hh, mm=0):
    """A local IST wall-clock time as the UTC timestamp the app stores."""
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)


def _s(db, tid, inv, when, total, profit=0.0, **kw):
    """One sale row; subtotal = grand_total (no GST / discount), a negative total is a refund row."""
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=total, discount=0.0, grand_total=total, profit=profit, **kw)
    db.add(s)
    db.commit()
    return s.id


def _items(db, tid, inv, when, items, refund=False):
    """items = [(name, qty, unit_price, unit_cost)] - the same shape billing / refunds write."""
    sg = -1 if refund else 1
    subtotal = sum(i[1] * i[2] for i in items)
    cost = sum(i[1] * i[3] for i in items)
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=sg * subtotal, discount=0.0, grand_total=sg * subtotal,
             profit=sg * (subtotal - cost))
    db.add(s)
    db.flush()
    for name, qty, unit, ucost in items:
        db.add(SaleItem(client_id=tid, sale_id=s.id, product_name=name, quantity=qty, unit_price=unit, purchase_price=ucost,
                        total_price=sg * qty * unit))
    db.commit()


def _get(client, **params):
    params = {"local_date": TODAY.isoformat(), "tz_offset": IST, **params}
    r = client.get("/api/dashboard", params=params)
    assert r.status_code == 200, r.text
    return r.json()


# ── windows (pure) ───────────────────────────────────────────────────────────

def test_period_ranges():
    assert period_ranges("today", date(2026, 10, 12)) == (date(2026, 10, 12), date(2026, 10, 12), date(2026, 10, 11), date(2026, 10, 11))
    assert period_ranges("today", date(2026, 3, 1))[2:] == (date(2026, 2, 28), date(2026, 2, 28))                 # month rollover
    assert period_ranges("week", date(2026, 10, 12)) == (date(2026, 10, 6), date(2026, 10, 12), date(2026, 9, 29), date(2026, 10, 5))
    assert period_ranges("month", date(2026, 10, 12)) == (date(2026, 10, 1), date(2026, 10, 12), date(2026, 9, 1), date(2026, 9, 12))
    assert period_ranges("month", date(2026, 3, 30))[2:] == (date(2026, 2, 1), date(2026, 2, 28))                 # clamped to Feb's end
    assert period_ranges("month", date(2026, 3, 31))[2:] == (date(2026, 2, 1), date(2026, 2, 28))
    assert period_ranges("month", date(2026, 1, 15))[2:] == (date(2025, 12, 1), date(2025, 12, 15))               # year rollover
    assert period_ranges("month", date(2026, 10, 1))[2:] == (date(2026, 9, 1), date(2026, 9, 1))                  # 1st = one day


# ── period stats + comparison ────────────────────────────────────────────────

def test_today_vs_yesterday_on_the_local_day(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    tid = tenant.id
    _s(db, tid, "S1", _ist(2026, 10, 12, 10), 200.0, 80.0)
    _s(db, tid, "S2", _ist(2026, 10, 12, 15), 50.0, -20.0)
    _s(db, tid, "R1", _ist(2026, 10, 12, 16), -100.0, -40.0)          # refund row: nets out, is not a bill
    _s(db, tid, "E1", _ist(2026, 10, 12, 0, 30), 40.0, 10.0)          # 00:30 IST = 19:00 UTC the day before -> still TODAY locally
    _s(db, tid, "F1", _ist(2026, 10, 13, 0, 30), 999.0, 0.0)          # 00:30 IST tomorrow -> not today
    _s(db, tid, "Y1", _ist(2026, 10, 11, 23, 30), 100.0, 40.0)        # 23:30 IST yesterday
    _s(db, other.id, "B1", _ist(2026, 10, 12, 10), 5000.0, 900.0)     # another shop: never counted
    _login(client)
    ps = _get(client)["period_stats"]
    assert ps["period"] == "today" and ps["compare_label"] == "yesterday" and ps["local_date"] == "2026-10-12"
    assert (ps["current"]["from"], ps["current"]["to"]) == ("2026-10-12", "2026-10-12")
    assert (ps["current"]["sales"], ps["current"]["profit"], ps["current"]["bills"], ps["current"]["refunds"]) == (190.0, 30.0, 3, 1)
    assert (ps["previous"]["from"], ps["previous"]["to"]) == ("2026-10-11", "2026-10-11")
    assert (ps["previous"]["sales"], ps["previous"]["profit"], ps["previous"]["bills"]) == (100.0, 40.0, 1)
    assert ps["change"] == {"has_data": True, "sales_pct": 90.0, "profit_pct": -25.0, "bills_pct": 200.0}


def test_change_is_none_when_nothing_to_compare_with(client, db, make_tenant):
    tenant, _ = make_tenant()
    _s(db, tenant.id, "S1", _ist(2026, 10, 12, 10), 200.0, 80.0)
    _login(client)
    ch = _get(client)["period_stats"]["change"]
    assert ch == {"has_data": False, "sales_pct": None, "profit_pct": None, "bills_pct": None}      # not 0 %, not +inf


def test_change_pct_none_when_only_the_previous_value_is_zero(client, db, make_tenant):
    tenant, _ = make_tenant()
    _s(db, tenant.id, "S1", _ist(2026, 10, 12, 10), 200.0, 80.0)
    _s(db, tenant.id, "Y1", _ist(2026, 10, 11, 10), 100.0, 0.0)       # sold yesterday at zero profit
    _login(client)
    ch = _get(client)["period_stats"]["change"]
    assert ch["has_data"] is True and ch["sales_pct"] == 100.0 and ch["profit_pct"] is None


def test_week_window_and_previous_week(client, db, make_tenant):
    tid = make_tenant()[0].id
    _s(db, tid, "A", _ist(2026, 10, 12, 10), 100.0, 40.0)             # today
    _s(db, tid, "B", _ist(2026, 10, 6, 10), 100.0, 40.0)              # 6 Oct = first day of the 7
    _s(db, tid, "C", _ist(2026, 10, 5, 23, 30), 300.0, 0.0)           # 5 Oct = last day of the previous 7
    _s(db, tid, "D", _ist(2026, 9, 29, 10), 100.0, 0.0)               # 29 Sep = first day of the previous 7
    _s(db, tid, "E", _ist(2026, 9, 28, 10), 777.0, 0.0)               # before both
    _login(client)
    ps = _get(client, period="week")["period_stats"]
    assert ps["compare_label"] == "previous 7 days"
    assert (ps["current"]["from"], ps["current"]["to"], ps["previous"]["from"], ps["previous"]["to"]) == ("2026-10-06", "2026-10-12", "2026-09-29", "2026-10-05")
    assert (ps["current"]["sales"], ps["current"]["profit"], ps["current"]["bills"]) == (200.0, 80.0, 2)
    assert (ps["previous"]["sales"], ps["previous"]["bills"]) == (400.0, 2)
    assert ps["change"]["sales_pct"] == -50.0


def test_month_window_compares_the_same_days_of_last_month(client, db, make_tenant):
    tid = make_tenant()[0].id
    _s(db, tid, "A", _ist(2026, 10, 12, 10), 60.0, 20.0)
    _s(db, tid, "B", _ist(2026, 10, 1, 0, 30), 40.0, 10.0)            # 00:30 IST on the 1st (UTC is still 30 Sep) -> this month
    _s(db, tid, "C", _ist(2026, 9, 30, 23, 30), 999.0, 0.0)           # last month, after the compared span (1-12 Sep)
    _s(db, tid, "D", _ist(2026, 9, 5, 10), 50.0, 5.0)                 # inside 1-12 Sep
    _s(db, tid, "E", _ist(2026, 9, 13, 10), 888.0, 0.0)               # 13 Sep: after the compared span
    _login(client)
    ps = _get(client, period="month")["period_stats"]
    assert ps["compare_label"] == "same days last month"
    assert (ps["current"]["from"], ps["previous"]["from"], ps["previous"]["to"]) == ("2026-10-01", "2026-09-01", "2026-09-12")
    assert (ps["current"]["sales"], ps["current"]["profit"], ps["current"]["bills"]) == (100.0, 30.0, 2)
    assert (ps["previous"]["sales"], ps["previous"]["profit"], ps["previous"]["bills"]) == (50.0, 5.0, 1)
    assert ps["change"] == {"has_data": True, "sales_pct": 100.0, "profit_pct": 500.0, "bills_pct": 100.0}


def test_defaults_without_new_params_and_old_keys_kept(client, db, make_tenant):
    tid = make_tenant()[0].id
    _s(db, tid, "S1", datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc), 100.0, 30.0)
    _login(client)
    r = client.get("/api/dashboard")                                  # the old call: no period / local_date / tz_offset
    assert r.status_code == 200
    d = r.json()
    assert d["period_stats"]["period"] == "today" and d["period_stats"]["local_date"] == "2026-10-12"
    assert (d["total_revenue"], d["total_profit"], d["today_sales_total"]) == (100.0, 30.0, 100.0)    # untouched legacy numbers
    assert set(d) >= {"trend", "top_products", "udhaar", "recent_sales", "low_stock_products"}


@pytest.mark.parametrize("params", [{"period": "year"}, {"local_date": "12-10-2026"}, {"local_date": "nope"}, {"tz_offset": 99999}])
def test_bad_input_is_a_400_not_a_500(client, db, make_tenant, params):
    make_tenant()
    _login(client)
    assert client.get("/api/dashboard", params=params).status_code == 400


# ── 30-day trend ─────────────────────────────────────────────────────────────

def test_trend_has_every_day_and_buckets_by_local_day(client, db, make_tenant):
    tid = make_tenant()[0].id
    _s(db, tid, "A", _ist(2026, 10, 12, 10), 100.0, 0.0)
    _s(db, tid, "R", _ist(2026, 10, 12, 12), -30.0, 0.0)              # refund: money but not a bill
    _s(db, tid, "B", _ist(2026, 9, 13, 0, 30), 25.0, 0.0)             # 00:30 IST 13 Sep (UTC = 12 Sep) -> first point
    _s(db, tid, "C", _ist(2026, 9, 20, 15), 10.0, 0.0)
    _s(db, tid, "D", _ist(2026, 9, 12, 23, 30), 500.0, 0.0)           # day 31 back: outside
    _login(client)
    tr = _get(client, period="month")["trend"]                        # the trend does not depend on the period
    pts = tr["points"]
    assert tr["days"] == 30 and len(pts) == 30 and (tr["from"], tr["to"]) == ("2026-09-13", "2026-10-12")
    assert pts[0] == {"date": "2026-09-13", "sales": 25.0, "bills": 1}
    assert pts[1] == {"date": "2026-09-14", "sales": 0.0, "bills": 0}                    # a day without a sale is a zero, not a gap
    assert pts[-1] == {"date": "2026-10-12", "sales": 70.0, "bills": 1}
    assert [p["date"] for p in pts] == sorted({p["date"] for p in pts})                  # one point per day, in order
    assert tr["total_sales"] == 105.0


# ── top 5 products ───────────────────────────────────────────────────────────

def test_top_products_by_revenue_top_five_only(client, db, make_tenant):
    tid = make_tenant()[0].id
    _items(db, tid, "S1", _ist(2026, 10, 12, 10), [("A", 2, 100.0, 60.0), ("B", 1, 50.0, 20.0), ("C", 1, 50.0, 20.0), ("D", 1, 40.0, 10.0),
                                                   ("E", 1, 30.0, 10.0), ("F", 1, 20.0, 5.0), ("G", 1, 10.0, 2.0)])
    _items(db, tid, "R1", _ist(2026, 10, 12, 11), [("A", 1, 100.0, 60.0)], refund=True)      # one A comes back
    _items(db, tid, "Y1", _ist(2026, 10, 11, 10), [("H", 1, 999.0, 1.0)])                    # yesterday
    _login(client)
    rows = _get(client)["top_products"]["rows"]
    assert [r["product_name"] for r in rows] == ["A", "B", "C", "D", "E"]                     # H is not today's; F, G cut; B/C tie -> by name
    assert rows[0] == {"product_name": "A", "total_qty": 1, "revenue": 100.0, "profit": 40.0}  # refund line signed -1
    assert rows[1]["profit"] == 30.0
    week = _get(client, period="week")["top_products"]
    assert week["by"] == "revenue" and week["rows"][0]["product_name"] == "H"                 # the week reaches yesterday


def test_top_products_empty_period(client, db, make_tenant):
    make_tenant()
    _login(client)
    assert _get(client)["top_products"]["rows"] == []


# ── total udhaar ─────────────────────────────────────────────────────────────

def test_udhaar_counts_every_unpaid_bill_once(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    tid, when = tenant.id, _ist(2026, 10, 1, 10)
    _s(db, tid, "U1", when, 500.0, customer_phone="9000000001", status="due", amount_paid=0.0)                       # 500
    _s(db, tid, "U2", when, 300.0, customer_phone="9000000002", status="partial", amount_paid=100.0)                # 200 (amount_paid only)
    u3 = _s(db, tid, "U3", when, 400.0, customer_phone="9000000003", status="partial", amount_paid=0.0)             # 200 (payment rows bigger)
    db.add_all([SalePayment(client_id=tid, sale_id=u3, amount=150.0, mode="Cash"), SalePayment(client_id=tid, sale_id=u3, amount=50.0, mode="UPI")])
    db.commit()
    _s(db, tid, "P1", when, 250.0, customer_phone="9000000004", status="paid", amount_paid=250.0)                   # paid by one mode: no rows, 0
    _s(db, tid, "W1", when, 70.0, status="due", amount_paid=0.0)                                                    # walk-in, no phone: still owed
    _s(db, tid, "RF", when, -90.0, customer_phone="9000000001")                                                     # refund: not netted, not counted
    _s(db, other.id, "X1", when, 1000.0, status="due", amount_paid=0.0)                                             # another shop
    _login(client)
    assert _get(client)["udhaar"] == {"total": 970.0, "bills": 4}
    assert _get(client, period="month")["udhaar"] == {"total": 970.0, "bills": 4}           # all time: the period does not move it


def test_udhaar_zero_when_everything_is_paid(client, db, make_tenant):
    tid = make_tenant()[0].id
    _s(db, tid, "P1", _ist(2026, 10, 12, 10), 250.0, status="paid", amount_paid=250.0)
    _login(client)
    assert _get(client)["udhaar"] == {"total": 0.0, "bills": 0}
