"""Profit analytics (migration-free logic in core/profit_report.py; migration 0013 only adds two indexes).

Dates are the shopkeeper's LOCAL days (inclusive), `tz_offset` = JS getTimezoneOffset() (India = -330), same as Sales History.
Refund = a NEW negative sale row whose items have POSITIVE quantity / purchase_price and NEGATIVE total_price.

Fixed data used by most tests (all IST):
  S1  12 Oct 10:00  A 2 x 100 (cost 60)            subtotal 200  profit +80
  S2  12 Oct 15:00  B 1 x  50 (cost 70)  = a loss   subtotal  50  profit -20
  R1  12 Oct 16:00  REFUND of 1 x A                 subtotal -100 profit -40
  S3   5 Oct 11:00  A 1 x 100 (cost 60)             subtotal 100  profit +40
"""
import csv
import io
from datetime import datetime, timezone

import pytest

from app.models.business import Product, Sale, SaleItem
from tests.test_client_purchases import _employee
from tests.test_client_sales import DENIED, EMPLOYEE_PW, _login

IST = -330


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def _ist(y, m, d, hh, mm=0):
    """A local IST wall-clock time as the UTC timestamp the app stores."""
    from datetime import timedelta
    return _utc(y, m, d, hh, mm) - timedelta(hours=5, minutes=30)


def _sale(db, tid, inv, when, items, discount=0.0, refund=False):
    """items = [(name, qty, unit_price, unit_cost[, product_id])]. Writes the same shape billing / refunds write."""
    subtotal = sum(i[1] * i[2] for i in items)
    cost = sum(i[1] * i[3] for i in items)
    profit = subtotal - cost - discount
    sg = -1 if refund else 1
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=sg * subtotal, discount=sg * discount,
             grand_total=sg * (subtotal - discount), profit=sg * profit)
    db.add(s)
    db.flush()
    for it in items:
        name, qty, unit, ucost = it[:4]
        pid = it[4] if len(it) > 4 else None
        db.add(SaleItem(client_id=tid, sale_id=s.id, product_id=pid, product_name=name, quantity=qty, unit_price=unit,
                        purchase_price=ucost, total_price=sg * qty * unit))
    db.commit()
    return s.id


def _seed(db, tid):
    _sale(db, tid, "S1", _ist(2026, 10, 12, 10), [("A", 2, 100.0, 60.0)])
    _sale(db, tid, "S2", _ist(2026, 10, 12, 15), [("B", 1, 50.0, 70.0)])
    _sale(db, tid, "R1", _ist(2026, 10, 12, 16), [("A", 1, 100.0, 60.0)], refund=True)
    _sale(db, tid, "S3", _ist(2026, 10, 5, 11), [("A", 1, 100.0, 60.0)])


DAY = {"date_from": "2026-10-12", "date_to": "2026-10-12", "tz_offset": IST}


def _get(client, **params):
    r = client.get("/api/reports/profit", params=params)
    assert r.status_code == 200, r.text
    return r.json()


# ── date filter ─────────────────────────────────────────────────────────────

def test_day_filter_uses_local_day_and_only_that_day(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    d = _get(client, **DAY)
    assert d["kpis"]["bills"] == 2 and d["kpis"]["refunds"] == 1
    assert d["kpis"]["revenue"] == 150.0           # 200 + 50 - 100
    assert d["period"] == {"from": "2026-10-12", "to": "2026-10-12", "all_time": False}


def test_bill_at_ist_midnight_edges(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    _sale(db, tid, "LATE", _ist(2026, 10, 11, 23, 59), [("A", 1, 10.0, 5.0)])     # 11 Oct IST
    _sale(db, tid, "FIRST", _ist(2026, 10, 12, 0, 0), [("A", 1, 20.0, 5.0)])      # 12 Oct IST
    _sale(db, tid, "LAST", _ist(2026, 10, 12, 23, 59), [("A", 1, 40.0, 5.0)])     # 12 Oct IST
    _sale(db, tid, "NEXT", _ist(2026, 10, 13, 0, 0), [("A", 1, 80.0, 5.0)])       # 13 Oct IST
    _login(client)
    assert _get(client, **DAY)["kpis"]["revenue"] == 60.0
    assert _get(client, date_from="2026-10-12", date_to="2026-10-12", tz_offset=0)["kpis"]["revenue"] != 60.0   # other zone, other day


def test_all_time_includes_everything_and_flags_it(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    d = _get(client)
    assert d["period"]["all_time"] is True
    assert (d["kpis"]["bills"], d["kpis"]["refunds"], d["kpis"]["revenue"], d["kpis"]["gross_profit"]) == (3, 1, 250.0, 60.0)


def test_custom_range_includes_both_end_days(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    d = _get(client, date_from="2026-10-05", date_to="2026-10-12", tz_offset=IST)
    assert d["kpis"]["bills"] == 3
    d = _get(client, date_from="2026-10-06", date_to="2026-10-12", tz_offset=IST)
    assert d["kpis"]["bills"] == 2


@pytest.mark.parametrize("params", [
    {"date_from": "2026-10-13", "date_to": "2026-10-12"},       # start after end
    {"date_from": "12/10/2026"},                                # not a date
    {"tz_offset": 99999, "date_from": "2026-10-12"},            # impossible zone
    {"sort": "nonsense"},
    {"product_filter": "nonsense"},
    {"compare_from": "2026-10-01"},                             # comparison needs both ends
    {"compare_from": "2026-10-01", "compare_to": "2026-10-05"}, # ...and a dated current period (this one is All time)
])
def test_bad_requests_are_clean_400(client, make_tenant, params):
    make_tenant()
    _login(client)
    r = client.get("/api/reports/profit", params=params)
    assert r.status_code == 400, r.text


# ── KPI definitions ─────────────────────────────────────────────────────────

def test_kpis_net_of_refund_and_discount(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    k = _get(client, **DAY)["kpis"]
    assert k["revenue"] == 150.0
    assert k["gross_profit"] == 20.0                 # 80 - 20 - 40
    assert k["cogs"] == 130.0                        # revenue - gross profit
    assert k["gross_margin_pct"] == 13.33
    assert k["returns_value"] == 100.0
    assert k["bills"] == 2 and k["avg_bill"] == 75.0  # refunds are not bills


def test_bill_discount_reduces_revenue_and_profit(client, db, make_tenant):
    tenant, _ = make_tenant()
    _sale(db, tenant.id, "D1", _ist(2026, 10, 12, 10), [("A", 2, 100.0, 60.0)], discount=20.0)
    _login(client)
    k = _get(client, **DAY)["kpis"]
    assert (k["revenue"], k["gross_profit"], k["cogs"]) == (180.0, 60.0, 120.0)


def test_empty_range_is_zero_with_no_fake_ratios(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    d = _get(client, date_from="2026-01-01", date_to="2026-01-01", tz_offset=IST)
    assert d["kpis"] == {"revenue": 0.0, "cogs": 0.0, "gross_profit": 0.0, "gross_margin_pct": None, "bills": 0,
                         "refunds": 0, "returns_value": 0.0, "avg_bill": None}
    assert d["products"]["total"] == 0 and d["products"]["rows"] == []
    assert d["insights"]["most_profitable"] is None and d["insights"]["loss_count"] == 0
    assert all(p["revenue"] == 0 for p in d["series"]["points"])


def test_legacy_keys_still_present(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    d = _get(client, **DAY)
    assert (d["total_revenue"], d["total_cost"], d["total_profit"]) == (150.0, 130.0, 20.0)
    assert d["report"] == d["products"]["rows"]


# ── products ────────────────────────────────────────────────────────────────

def test_product_rows_net_of_refunds(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    rows = {r["product_name"]: r for r in _get(client, **DAY)["products"]["rows"]}
    a, b = rows["A"], rows["B"]
    # refund row has positive qty / cost in the table: it must SUBTRACT (legacy bug added them)
    assert (a["total_qty"], a["revenue"], a["cost"], a["profit"]) == (1, 100.0, 60.0, 40.0)
    assert a["margin_pct"] == 40.0 and a["profit_per_unit"] == 40.0
    assert (b["total_qty"], b["revenue"], b["cost"], b["profit"]) == (1, 50.0, 70.0, -20.0)
    assert b["margin_pct"] == -40.0


def test_product_profit_adds_up_to_kpi_gross_profit(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _sale(db, tenant.id, "D1", _ist(2026, 10, 12, 12), [("A", 1, 100.0, 60.0), ("C", 3, 10.0, 2.0)], discount=14.0)
    _login(client)
    d = _get(client, **DAY)
    assert round(sum(r["profit"] for r in d["products"]["rows"]), 2) == d["kpis"]["gross_profit"]
    assert round(sum(r["revenue"] for r in d["products"]["rows"]), 2) == d["kpis"]["revenue"]


def test_loss_and_profit_filters(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    assert [r["product_name"] for r in _get(client, **DAY, product_filter="loss")["products"]["rows"]] == ["B"]
    assert [r["product_name"] for r in _get(client, **DAY, product_filter="profit")["products"]["rows"]] == ["A"]


def test_search_and_sorts(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _sale(db, tenant.id, "S4", _ist(2026, 10, 12, 17), [("Cetirizine 10mg", 5, 10.0, 8.0), ("100%_off", 1, 10.0, 1.0)])
    _login(client)
    names = lambda **kw: [r["product_name"] for r in _get(client, **DAY, **kw)["products"]["rows"]]
    assert names(q="ceti") == ["Cetirizine 10mg"]                 # case-insensitive
    assert names(q="%") == ["100%_off"]                           # wildcard characters are literal
    assert names(sort="profit_desc")[0] == "A" and names(sort="profit_asc")[0] == "B"
    assert names(sort="revenue_desc")[0] == "A"                   # 100 vs 50 vs 50 vs 10 (ties by name)
    assert names(sort="qty_desc")[0] == "Cetirizine 10mg"
    assert names(sort="margin_asc")[0] == "B"                     # -40 % is the lowest margin
    assert names(sort="name_asc") == ["100%_off", "A", "B", "Cetirizine 10mg"]


def test_pagination_and_filters_never_change_kpis_or_series(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    for i in range(30):
        _sale(db, tid, f"P{i:02d}", _ist(2026, 10, 12, 9), [(f"Prod{i:02d}", 1, 10.0 + i, 5.0)])
    _login(client)
    base = _get(client, **DAY, page_size=10)
    p3 = _get(client, **DAY, page_size=10, page=3, sort="name_asc")
    filt = _get(client, **DAY, q="Prod0", product_filter="loss")
    assert base["products"]["total"] == 30 and base["products"]["pages"] == 3 and len(base["products"]["rows"]) == 10
    assert [r["product_name"] for r in p3["products"]["rows"]][0] == "Prod20" and p3["products"]["page"] == 3
    assert base["kpis"] == p3["kpis"] == filt["kpis"]
    assert base["series"] == p3["series"] == filt["series"]
    assert base["insights"] == filt["insights"]
    assert _get(client, **DAY, page_size=100000)["products"]["page_size"] == 100       # clamped


def test_category_filter_and_category_list(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    p1 = Product(client_id=tid, name="A", category="Tablets", purchase_price=1.0, selling_price=2.0)
    p2 = Product(client_id=tid, name="B", category="Syrups", purchase_price=1.0, selling_price=2.0)
    db.add_all([p1, p2])
    db.commit()
    _sale(db, tid, "S1", _ist(2026, 10, 12, 9), [("A", 1, 10.0, 5.0, p1.id), ("B", 1, 20.0, 5.0, p2.id)])
    _login(client)
    d = _get(client, **DAY, category="Syrups")
    assert [r["product_name"] for r in d["products"]["rows"]] == ["B"] and d["products"]["rows"][0]["category"] == "Syrups"
    assert d["categories"] == ["Syrups", "Tablets"]
    assert d["kpis"]["revenue"] == 30.0                           # category filter is table-only


def test_history_does_not_move_when_product_price_changes(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    p = Product(client_id=tid, name="A", purchase_price=60.0, selling_price=100.0)
    db.add(p)
    db.commit()
    _sale(db, tid, "S1", _ist(2026, 10, 12, 9), [("A", 1, 100.0, 60.0, p.id)])
    _login(client)
    before = _get(client, **DAY)
    p.purchase_price = 999.0
    db.commit()
    after = _get(client, **DAY)
    assert before["kpis"] == after["kpis"] and before["products"]["rows"] == after["products"]["rows"]


# ── insights ────────────────────────────────────────────────────────────────

def test_insights(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _sale(db, tenant.id, "S5", _ist(2026, 10, 12, 18), [("Thin", 1, 100.0, 95.0)])      # profitable but 5 % margin
    _login(client)
    i = _get(client, **DAY)["insights"]
    assert i["most_profitable"]["product_name"] == "A" and i["highest_revenue"]["product_name"] == "A"
    assert i["loss_count"] == 1 and i["loss_making"][0]["product_name"] == "B"
    assert i["low_margin_count"] == 1 and i["low_margin"][0]["product_name"] == "Thin"
    assert i["low_margin_below_pct"] == 10.0


# ── time series ─────────────────────────────────────────────────────────────

def test_single_day_is_hourly_in_local_time(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    s = _get(client, **DAY)["series"]
    pts = {p["bucket"]: p for p in s["points"]}
    assert s["granularity"] == "hour" and len(s["points"]) == 24
    assert pts["2026-10-12 10"]["revenue"] == 200.0 and pts["2026-10-12 10"]["gross_profit"] == 80.0
    assert pts["2026-10-12 15"]["gross_profit"] == -20.0
    assert pts["2026-10-12 16"]["revenue"] == -100.0
    assert pts["2026-10-12 03"]["revenue"] == 0.0


def test_short_range_daily_long_weekly_year_monthly_all_time_monthly(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    daily = _get(client, date_from="2026-10-05", date_to="2026-10-12", tz_offset=IST)["series"]
    assert daily["granularity"] == "day" and [p["bucket"] for p in daily["points"]][0] == "2026-10-05" and len(daily["points"]) == 8
    assert {p["bucket"]: p["revenue"] for p in daily["points"]}["2026-10-05"] == 100.0

    weekly = _get(client, date_from="2026-08-01", date_to="2026-10-12", tz_offset=IST)["series"]
    by = {p["bucket"]: p["revenue"] for p in weekly["points"]}
    assert weekly["granularity"] == "week" and by["2026-10-12"] == 150.0 and by["2026-10-05"] == 100.0   # Monday-start weeks

    monthly = _get(client, date_from="2026-01-01", date_to="2026-10-12", tz_offset=IST)["series"]
    assert monthly["granularity"] == "month" and len(monthly["points"]) == 10
    assert {p["bucket"]: p["revenue"] for p in monthly["points"]}["2026-10"] == 250.0

    alltime = _get(client)["series"]
    assert alltime["granularity"] == "month" and [p["bucket"] for p in alltime["points"]] == ["2026-10"]


def test_series_totals_equal_kpis(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    d = _get(client, date_from="2026-10-01", date_to="2026-10-31", tz_offset=IST)
    assert round(sum(p["revenue"] for p in d["series"]["points"]), 2) == d["kpis"]["revenue"]
    assert round(sum(p["gross_profit"] for p in d["series"]["points"]), 2) == d["kpis"]["gross_profit"]


# ── comparison ──────────────────────────────────────────────────────────────

def test_comparison_changes(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    c = _get(client, **DAY, compare_from="2026-10-05", compare_to="2026-10-05")["comparison"]
    assert c["has_data"] is True and c["kpis"]["revenue"] == 100.0
    assert c["revenue_change_pct"] == 50.0                 # 150 vs 100
    assert c["gross_profit_change_pct"] == -50.0           # 20 vs 40
    assert c["margin_change_pp"] == -26.67                 # 13.33 % vs 40 %
    assert c["period"] == {"from": "2026-10-05", "to": "2026-10-05"}


def test_comparison_with_empty_previous_period_is_none_not_zero(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    c = _get(client, **DAY, compare_from="2026-10-11", compare_to="2026-10-11")["comparison"]
    assert c["has_data"] is False
    assert c["revenue_change_pct"] is None and c["gross_profit_change_pct"] is None and c["margin_change_pp"] is None


def test_no_comparison_unless_asked(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _login(client)
    assert _get(client, **DAY)["comparison"] is None


# ── security ────────────────────────────────────────────────────────────────

def test_report_is_per_shop(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _seed(db, a.id)
    _login(client, "ownerB")
    d = _get(client)
    assert d["kpis"]["bills"] == 0 and d["products"]["rows"] == [] and d["categories"] == []
    assert client.get("/api/reports/profit/export").text.count("\n") == 1          # header only


def test_needs_reports_profit_permission(client, db, make_tenant):
    tenant, _ = make_tenant()
    _employee(db, tenant, [], username="nobody")
    _login(client, "nobody", EMPLOYEE_PW)
    for path in ("/api/reports/profit", "/api/reports/profit/export"):
        r = client.get(path)
        assert r.status_code == 403 and r.json() == DENIED
    client.get("/api/auth/logout")
    _employee(db, tenant, ["reports.profit"], username="rep")
    _login(client, "rep", EMPLOYEE_PW)
    assert client.get("/api/reports/profit").status_code == 200
    assert client.get("/api/reports/profit/export").status_code == 200


# ── CSV export ──────────────────────────────────────────────────────────────

def _csv(client, **params):
    r = client.get("/api/reports/profit/export", params=params)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    return r, list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))


def test_export_has_all_filtered_rows_not_just_one_page(client, db, make_tenant):
    tenant, _ = make_tenant()
    for i in range(30):
        _sale(db, tenant.id, f"P{i:02d}", _ist(2026, 10, 12, 9), [(f"Prod{i:02d}", 1, 10.0, 5.0)])
    _login(client)
    r, rows = _csv(client, **DAY)
    assert r.text.startswith("\ufeff")
    assert rows[0] == ["Product", "Category", "Quantity Sold", "Net Revenue", "COGS", "Gross Profit", "Gross Margin %", "Profit per Unit"]
    assert len(rows) == 31                                                       # header + all 30, no pagination


def test_export_respects_filters_and_guards_formulas(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _sale(db, tenant.id, "S9", _ist(2026, 10, 12, 18), [("=SUM(1+1)", 1, 10.0, 20.0)])
    _login(client)
    _, rows = _csv(client, **DAY, product_filter="loss", sort="profit_asc")
    assert [r[0] for r in rows[1:]] == ["B", "'=SUM(1+1)"]          # B loses 20, the formula-named row loses 10
    _, rows = _csv(client, **DAY, q="zzz")
    assert len(rows) == 1
    assert client.get("/api/reports/profit/export", params={"date_from": "2026-10-13", "date_to": "2026-10-12"}).status_code == 400
