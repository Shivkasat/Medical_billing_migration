"""Reports enhancement: sales summary (day / week / month + date range), bill-wise report, Low Stock and Valuation filters + pagination."""
import csv
import io
from datetime import datetime

from app.models.business import Product, Sale, SalePayment
from tests.test_client_purchases import _employee
from tests.test_client_sales import EMPLOYEE_PW, _login


def _s(db, tid, inv, when, total, profit=0.0, **kw):
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, grand_total=total, profit=profit, **kw)
    db.add(s)
    db.commit()
    return s.id


def _p(db, tid, name, qty, buy, sell, **kw):
    db.add(Product(client_id=tid, name=name, stock_qty=qty, purchase_price=buy, selling_price=sell, **kw))


# ── sales summary ────────────────────────────────────────────────────────────

def test_sales_summary_day_week_month(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    _s(db, tid, "1", datetime(2026, 10, 12, 9, 0), 100.0, 10.0, subtotal=100.0)    # Monday
    _s(db, tid, "2", datetime(2026, 10, 18, 9, 0), 50.0, 5.0, subtotal=50.0)       # Sunday of the SAME week
    _s(db, tid, "3", datetime(2026, 10, 19, 9, 0), 20.0, 2.0, subtotal=20.0)       # next Monday
    _s(db, tid, "4", datetime(2026, 9, 30, 9, 0), 10.0, 1.0, subtotal=10.0)
    _s(db, tid, "5", datetime(2026, 10, 19, 10, 0), -5.0, -1.0, subtotal=-5.0)     # refund: reduces money, is not a bill
    _login(client)

    day = client.get("/api/reports/sales-summary?group=day").json()
    assert [r["period"] for r in day["report"]] == ["2026-10-19", "2026-10-18", "2026-10-12", "2026-09-30"]
    assert day["report"][0]["bill_count"] == 1 and day["report"][0]["refund_count"] == 1 and day["report"][0]["total"] == 15.0

    week = client.get("/api/reports/sales-summary?group=week").json()
    assert [(r["period"], r["period_end"]) for r in week["report"]] == [
        ("2026-10-19", "2026-10-25"), ("2026-10-12", "2026-10-18"), ("2026-09-28", "2026-10-04")]
    assert week["report"][1]["bill_count"] == 2 and week["report"][1]["total"] == 150.0

    month = client.get("/api/reports/sales-summary?group=month").json()
    assert [r["period"] for r in month["report"]] == ["2026-10", "2026-09"]
    assert month["totals"]["total"] == 175.0 and month["totals"]["bill_count"] == 4 and month["totals"]["refund_count"] == 1


def test_sales_summary_date_range_timezone_and_paging(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    _s(db, tid, "1", datetime(2026, 10, 11, 20, 0), 100.0, subtotal=100.0)    # 20:00 UTC = 01:30 IST on the 12th
    _s(db, tid, "2", datetime(2026, 10, 14, 9, 0), 40.0, subtotal=40.0)
    _s(db, tid, "3", datetime(2026, 10, 20, 9, 0), 7.0, subtotal=7.0)
    _login(client)
    d = client.get("/api/reports/sales-summary?group=day&tz_offset=-330&date_from=2026-10-12&date_to=2026-10-14").json()
    assert [r["period"] for r in d["report"]] == ["2026-10-14", "2026-10-12"]
    assert d["totals"]["total"] == 140.0
    p1 = client.get("/api/reports/sales-summary?group=day&page_size=2").json()
    p2 = client.get("/api/reports/sales-summary?group=day&page_size=2&page=2").json()
    assert (p1["total"], p1["pages"]) == (3, 2) and len(p1["report"]) == 2 and len(p2["report"]) == 1
    assert p1["totals"]["total"] == 147.0          # totals cover every page


def test_sales_summary_permissions_and_bad_input(client, db, make_tenant):
    tenant, _ = make_tenant()
    _employee(db, tenant, ["reports.daily"], username="daily")
    _login(client, "daily", EMPLOYEE_PW)
    assert client.get("/api/reports/sales-summary?group=day").status_code == 200
    assert client.get("/api/reports/sales-summary?group=week").status_code == 200
    assert client.get("/api/reports/sales-summary?group=month").status_code == 403    # needs reports.monthly
    assert client.get("/api/reports/sales-summary?group=year").status_code == 400
    assert client.get("/api/reports/sales-summary?date_from=2026-10-20&date_to=2026-10-01").status_code == 400
    assert client.get("/api/reports/sales-summary?date_from=nope").status_code == 400


# ── bill-wise ────────────────────────────────────────────────────────────────

def _bills(db, tid):
    _s(db, tid, "B1", datetime(2026, 10, 12, 9, 0), 100.0, 20.0, subtotal=100.0, status="paid", amount_paid=100.0,
       customer_name="Asha", payment_mode="Cash")
    _s(db, tid, "B2", datetime(2026, 10, 12, 10, 0), 200.0, 30.0, subtotal=200.0, status="due", amount_paid=0.0,
       customer_name="Ravi", customer_phone="98765", payment_mode="Cash")
    sid = _s(db, tid, "B3", datetime(2026, 10, 13, 10, 0), 300.0, 40.0, subtotal=300.0, status="partial", amount_paid=100.0,
             customer_name="Meena", payment_mode="UPI")
    db.add(SalePayment(client_id=tid, sale_id=sid, amount=150.0, mode="UPI"))     # more than amount_paid: the larger one counts
    _s(db, tid, "R1", datetime(2026, 10, 13, 11, 0), -50.0, -10.0, subtotal=-50.0, status="paid", customer_name="Asha")
    db.commit()


def test_billwise_rows_totals_and_filters(client, db, make_tenant):
    tenant, _ = make_tenant()
    _bills(db, tenant.id)
    _login(client)
    d = client.get("/api/reports/billwise").json()
    assert [r["invoice_no"] for r in d["report"]] == ["R1", "B3", "B2", "B1"]               # newest first
    rows = {r["invoice_no"]: r for r in d["report"]}
    assert rows["R1"]["is_refund"] is True and rows["R1"]["due"] == 0.0
    assert (rows["B3"]["amount_paid"], rows["B3"]["due"]) == (150.0, 150.0)
    assert (rows["B2"]["due"], rows["B1"]["due"]) == (200.0, 0.0)
    t = d["totals"]
    assert (t["bill_count"], t["refund_count"], t["grand_total"], t["due"]) == (3, 1, 550.0, 350.0)

    assert [r["invoice_no"] for r in client.get("/api/reports/billwise?status=due").json()["report"]] == ["B2"]
    assert [r["invoice_no"] for r in client.get("/api/reports/billwise?kind=refunds").json()["report"]] == ["R1"]
    assert [r["invoice_no"] for r in client.get("/api/reports/billwise?payment_mode=upi").json()["report"]] == ["B3"]
    assert [r["invoice_no"] for r in client.get("/api/reports/billwise?q=98765").json()["report"]] == ["B2"]
    assert client.get("/api/reports/billwise?q=%25").json()["total"] == 0                    # a typed % is a character, not a wildcard
    one_day = client.get("/api/reports/billwise?date_from=2026-10-13&date_to=2026-10-13&sort=amount_desc").json()
    assert [r["invoice_no"] for r in one_day["report"]] == ["B3", "R1"]
    paged = client.get("/api/reports/billwise?page_size=3&page=2").json()
    assert [r["invoice_no"] for r in paged["report"]] == ["B1"] and paged["total"] == 4 and paged["totals"]["grand_total"] == 550.0
    for bad in ("status=x", "kind=x", "sort=x", "date_from=x"):
        assert client.get(f"/api/reports/billwise?{bad}").status_code == 400


def test_billwise_export_and_permission(client, db, make_tenant):
    tenant, _ = make_tenant()
    _bills(db, tenant.id)
    _employee(db, tenant, [], username="nobody")
    _login(client)
    r = client.get("/api/reports/billwise/export?status=due")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][0] == "Invoice" and [x[0] for x in rows[1:]] == ["B2"] and rows[1][12] == "200.0"
    client.get("/api/auth/logout")
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.get("/api/reports/billwise").status_code == 403
    assert client.get("/api/reports/billwise/export").status_code == 403


# ── low stock ────────────────────────────────────────────────────────────────

def test_low_stock_pagination_and_filters(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    for i in range(25):
        _p(db, tid, f"Low{i:02d}", i % 3, 1.0, 2.0, low_stock_threshold=5, category="Tablets" if i < 10 else None)
    _p(db, tid, "Plenty", 90, 1.0, 2.0, low_stock_threshold=5)
    db.commit()
    _login(client)
    p1 = client.get("/api/reports/low-stock?page_size=10").json()
    p3 = client.get("/api/reports/low-stock?page_size=10&page=3").json()
    assert (p1["total"], p1["pages"], len(p1["report"]), len(p3["report"])) == (25, 3, 10, 5)
    seen = [p["id"] for n in (1, 2, 3) for p in client.get(f"/api/reports/low-stock?page_size=10&page={n}").json()["report"]]
    assert len(seen) == len(set(seen)) == 25                                                  # no row repeated or skipped across pages
    assert client.get("/api/reports/low-stock?category=Tablets").json()["total"] == 10
    assert client.get("/api/reports/low-stock?category=__none__").json()["total"] == 15
    assert client.get("/api/reports/low-stock?q=low07").json()["total"] == 1
    assert client.get("/api/reports/low-stock?page=999&page_size=10").json()["page"] == 3     # out-of-range page is clamped


# ── valuation ────────────────────────────────────────────────────────────────

def test_valuation_filters_groups_and_paging(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    _p(db, tid, "Para", 10, 2.0, 3.0, category="Tablets")
    _p(db, tid, "Cetri", 5, 4.0, 6.0, category="tablets")        # same category, different case
    _p(db, tid, "Syrup", 1, 10.0, 12.0, category="Liquids")
    _p(db, tid, "Mystery", 0, 9.0, 9.0)
    db.commit()
    _login(client)
    v = client.get("/api/reports/stock-valuation").json()
    assert [p["name"] for p in v["report"]] == ["Cetri", "Mystery", "Para", "Syrup"]
    assert (v["total_purchase_value"], v["total_selling_value"], v["total_potential_profit"]) == (50.0, 72.0, 22.0)
    tab = client.get("/api/reports/stock-valuation?category=TABLETS").json()
    assert [p["name"] for p in tab["report"]] == ["Cetri", "Para"] and tab["total_purchase_value"] == 40.0
    assert [p["name"] for p in client.get("/api/reports/stock-valuation?in_stock_only=1").json()["report"]] == ["Cetri", "Para", "Syrup"]
    p2 = client.get("/api/reports/stock-valuation?page_size=3&page=2").json()
    assert [p["name"] for p in p2["report"]] == ["Syrup"] and p2["total_purchase_value"] == 50.0    # totals ignore the paging
    cat = client.get("/api/reports/stock-valuation?group=category").json()
    names = {r["category"].lower(): r for r in cat["report"]}
    assert set(names) == {"liquids", "tablets", "uncategorized"} and names["tablets"]["product_count"] == 2
    assert names["tablets"]["purchase_value"] == 40.0 and cat["total"] == 3
    assert client.get("/api/reports/stock-valuation?group=x").status_code == 400
    cats = client.get("/api/reports/stock-categories").json()
    assert cats["has_uncategorized"] is True and len(cats["categories"]) == 2          # "Tablets" / "tablets" listed once
    assert {c.lower() for c in cats["categories"]} == {"liquids", "tablets"}
