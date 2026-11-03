"""
Dead / slow stock + top sellers, module 3 - GET /api/reports/stock-movement and /export (core/stock_movement.py).

Window = the last N local days ending `local_date` (default 90: 2026-07-15 .. 2026-10-12 for local_date 2026-10-12), IST = tz_offset -330.
Products (all created 2026-01-01 unless noted), stock / cost:
  DEAD      10 / 20   one unit sold 1 May (outside the window)                  -> dead, value 200
  NEVER      5 / 100  never sold                                                -> dead, value 500
  REFUNDED   7 / 50   3 sold + 3 refunded inside the window (net 0)             -> dead, value 350
  SLOW     100 / 10   10 sold in the window: 100 / (10 / 90) = 900 days of cover -> slow, value 1000
  FAST      10 / 5    90 sold in the window: 10 days of cover                   -> healthy (top seller only)
  NEW        4 / 30   created 2026-09-20 (inside the window), unsold            -> NOT judged
  RESTOCKED  6 / 30   old, but a purchase line on 2026-10-01, unsold            -> NOT judged
  GONE       0 / 10   no stock, unsold                                          -> ignored
  OUT        0 / 10   20 sold in the window, stock now 0                        -> top seller, out of stock
"""
import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from app.models.business import Product, Purchase, Sale, SaleItem
from tests.test_client_purchases import _employee
from tests.test_client_sales import EMPLOYEE_PW, _login

IST = -330
BASE = {"local_date": "2026-10-12", "tz_offset": IST}
OLD = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)


def _ist(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)


def _prod(db, tid, name, stock, cost, created=OLD, price=None):
    p = Product(client_id=tid, name=name, stock_qty=stock, purchase_price=cost, selling_price=price or cost * 2, created_at=created)
    db.add(p)
    db.commit()
    return p.id


def _sell(db, tid, inv, when, pid, name, qty, price, refund=False):
    """One bill with one line. Refund rows follow routers/refunds.py: positive quantity, NEGATIVE total_price, negative bill totals."""
    sg = -1 if refund else 1
    total = qty * price
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=sg * total, discount=0.0, grand_total=sg * total)
    db.add(s)
    db.flush()
    db.add(SaleItem(client_id=tid, sale_id=s.id, product_id=pid, product_name=name, quantity=qty, unit_price=price,
                    purchase_price=0.0, total_price=sg * total))
    db.commit()


def _seed(db, tid):
    ids = {}
    for name, stock, cost in [("DEAD", 10, 20.0), ("NEVER", 5, 100.0), ("REFUNDED", 7, 50.0), ("SLOW", 100, 10.0), ("FAST", 10, 5.0),
                              ("RESTOCKED", 6, 30.0), ("GONE", 0, 10.0), ("OUT", 0, 10.0)]:
        ids[name] = _prod(db, tid, name, stock, cost)
    ids["NEW"] = _prod(db, tid, "NEW", 4, 30.0, created=_ist(2026, 9, 20, 10))
    db.add(Purchase(client_id=tid, product_id=ids["RESTOCKED"], product_name="RESTOCKED", quantity=6, purchase_cost=30.0, date=date(2026, 10, 1)))
    db.commit()
    _sell(db, tid, "S0", _ist(2026, 5, 1, 10), ids["DEAD"], "DEAD", 1, 40.0)                     # last sold 1 May: outside the window
    _sell(db, tid, "S1", _ist(2026, 8, 1, 10), ids["REFUNDED"], "REFUNDED", 3, 100.0)
    _sell(db, tid, "S1R", _ist(2026, 8, 2, 10), ids["REFUNDED"], "REFUNDED", 3, 100.0, refund=True)
    _sell(db, tid, "S2", _ist(2026, 8, 5, 10), ids["SLOW"], "SLOW", 10, 20.0)
    _sell(db, tid, "S3", _ist(2026, 9, 1, 10), ids["FAST"], "FAST", 60, 10.0)
    _sell(db, tid, "S4", _ist(2026, 10, 12, 10), ids["FAST"], "FAST", 30, 10.0)
    _sell(db, tid, "S5", _ist(2026, 10, 2, 10), ids["OUT"], "OUT", 20, 5.0)
    return ids


def _get(client, **params):
    r = client.get("/api/reports/stock-movement", params={**BASE, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _csv(client, **params):
    r = client.get("/api/reports/stock-movement/export", params={**BASE, **params})
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/csv")
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))


# ── dead stock ───────────────────────────────────────────────────────────────

def test_dead_stock_rules_and_value_order(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    _seed(db, tenant.id)
    _prod(db, other.id, "OTHERSHOP", 50, 99.0)                                  # another shop: never listed
    _login(client)
    d = _get(client, view="dead")
    assert d["window"] == {"days": 90, "from": "2026-07-15", "to": "2026-10-12"}
    assert [r["product_name"] for r in d["rows"]] == ["NEVER", "REFUNDED", "DEAD"]          # biggest cost value first
    by = {r["product_name"]: r for r in d["rows"]}
    assert (by["NEVER"]["stock_value"], by["NEVER"]["last_sold"], by["NEVER"]["days_since_sale"], by["NEVER"]["qty_sold"]) == (500.0, None, None, 0)
    assert (by["REFUNDED"]["stock_value"], by["REFUNDED"]["qty_sold"]) == (350.0, 0)                                    # 3 sold - 3 refunded
    assert (by["DEAD"]["stock_value"], by["DEAD"]["last_sold"], by["DEAD"]["days_since_sale"]) == (200.0, "2026-05-01", 164)
    assert by["DEAD"]["selling_value"] == 400.0 and by["DEAD"]["days_of_cover"] is None
    s = d["summary"]
    assert (s["dead_count"], s["dead_value"], s["slow_count"], s["slow_value"], s["too_new"], s["in_stock_products"]) == (3, 1050.0, 1, 1000.0, 2, 7)
    assert d["total"] == 3 and d["pages"] == 1


def test_new_and_restocked_products_are_not_judged(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    names = [r["product_name"] for r in _get(client, view="dead")["rows"] + _get(client, view="slow")["rows"]]
    assert "NEW" not in names and "RESTOCKED" not in names and "GONE" not in names
    assert _get(client, view="dead", days=7)["summary"]["too_new"] == 0           # a 7-day window: both were stocked more than 7 days ago


def test_window_changes_the_verdict(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    # 30 days (2026-09-13..10-12): SLOW sold on 5 Aug -> now dead too; REFUNDED's pair is also outside; FAST still sells (30 on 12 Oct)
    d = _get(client, view="dead", days=30)
    assert [r["product_name"] for r in d["rows"]] == ["SLOW", "NEVER", "REFUNDED", "DEAD"] and d["summary"]["slow_count"] == 0
    assert d["summary"]["too_new"] == 2 and "NEW" not in [r["product_name"] for r in d["rows"]]                      # NEW (20 Sep) is inside 30 days: not judged


def test_paging_is_stable(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    p1 = _get(client, view="dead", page=1, page_size=2)
    p2 = _get(client, view="dead", page=2, page_size=2)
    assert [r["product_name"] for r in p1["rows"]] == ["NEVER", "REFUNDED"] and [r["product_name"] for r in p2["rows"]] == ["DEAD"]
    assert (p1["total"], p1["pages"]) == (3, 2) and p1["summary"]["dead_count"] == 3                  # cards cover all pages
    assert _get(client, view="dead", page=99, page_size=2)["page"] == 2                               # clamped, never a 500


def test_search_and_category_filters(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    db.query(Product).filter(Product.name == "NEVER").update({"category": "Syrups"})
    db.commit()
    _login(client)
    assert [r["product_name"] for r in _get(client, view="dead", q="neve")["rows"]] == ["NEVER"]
    assert [r["product_name"] for r in _get(client, view="dead", category="Syrups")["rows"]] == ["NEVER"]
    assert _get(client, view="dead", q="neve")["summary"]["dead_count"] == 1                           # cards follow the filters too


# ── slow stock ───────────────────────────────────────────────────────────────

def test_slow_stock_cover_threshold(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    d = _get(client, view="slow")
    assert [r["product_name"] for r in d["rows"]] == ["SLOW"]
    r = d["rows"][0]
    assert (r["qty_sold"], r["days_of_cover"], r["stock_value"], r["last_sold"]) == (10, 900.0, 1000.0, "2026-08-05")
    assert _get(client, view="slow", cover_days=365)["rows"][0]["product_name"] == "SLOW"            # 900 >= 365
    assert _get(client, view="slow", cover_days=365)["summary"]["slow_count"] == 1


# ── top sellers ──────────────────────────────────────────────────────────────

def test_top_sellers_by_units_and_revenue_with_stock_and_cover(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    d = _get(client, view="top")
    assert [(r["rank"], r["product_name"], r["qty_sold"]) for r in d["rows"]] == [(1, "FAST", 90), (2, "OUT", 20), (3, "SLOW", 10)]
    fast, out = d["rows"][0], d["rows"][1]
    assert (fast["revenue"], fast["stock_qty"], fast["days_of_cover"], fast["out_of_stock"]) == (900.0, 10, 10.0, False)
    assert (out["stock_qty"], out["out_of_stock"], out["days_of_cover"]) == (0, True, 0.0)           # a best seller with no stock is flagged
    assert d["can_see_revenue"] is True and d["sort"] == "qty"
    rev = _get(client, view="top", sort="revenue")["rows"]
    assert [r["product_name"] for r in rev] == ["FAST", "SLOW", "OUT"]                              # 900, 200, 100
    assert [r["product_name"] for r in _get(client, view="top", top_n=5)["rows"]][:1] == ["FAST"]
    assert "REFUNDED" not in [r["product_name"] for r in d["rows"]]                                  # net 0 is not a seller


def test_top_n_is_clamped(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    assert _get(client, view="top", top_n=1)["top_n"] == 5 and _get(client, view="top", top_n=9999)["top_n"] == 50


# ── validation + permissions ─────────────────────────────────────────────────

@pytest.mark.parametrize("params", [{"view": "fast"}, {"days": 45}, {"cover_days": 10}, {"sort": "profit"}, {"local_date": "nope"}, {"tz_offset": 99999}])
def test_bad_input_is_a_400_not_a_500(client, db, make_tenant, params):
    make_tenant()
    _login(client)
    assert client.get("/api/reports/stock-movement", params={**BASE, **params}).status_code == 400
    assert client.get("/api/reports/stock-movement/export", params={**BASE, **params}).status_code == 400


def test_permissions_and_revenue_is_hidden_without_reports_daily(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed(db, tenant.id)
    _employee(db, tenant, [], username="nobody")
    _employee(db, tenant, ["inventory.view"], username="stock")
    _employee(db, tenant, ["inventory.view", "reports.daily"], username="boss")
    assert client.get("/api/reports/stock-movement").status_code == 403                  # not logged in
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.get("/api/reports/stock-movement", params=BASE).status_code == 403
    assert client.get("/api/reports/stock-movement/export", params=BASE).status_code == 403
    client.get("/api/auth/logout")
    _login(client, "stock", EMPLOYEE_PW)
    d = _get(client, view="top")
    assert d["can_see_revenue"] is False and all(r["revenue"] is None for r in d["rows"])            # units yes, sales money no
    assert client.get("/api/reports/stock-movement", params={**BASE, "view": "top", "sort": "revenue"}).status_code == 403
    assert "Revenue" not in _csv(client, view="top")[0]
    assert _get(client, view="dead")["summary"]["dead_count"] == 3
    client.get("/api/auth/logout")
    _login(client, "boss", EMPLOYEE_PW)
    assert _get(client, view="top")["rows"][0]["revenue"] == 900.0 and "Revenue" in _csv(client, view="top")[0]


# ── CSV ──────────────────────────────────────────────────────────────────────

def test_export_dead_matches_the_screen_and_guards_formulas(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    db.query(Product).filter(Product.name == "NEVER").update({"name": "=SUM(A1)", "brand": "Acme"})
    db.commit()
    _login(client)
    rows = _csv(client, view="dead")
    assert rows[0][:4] == ["Product", "Brand", "Category", "Stock"] and len(rows[0]) == 12
    assert [r[0] for r in rows[1:]] == ["'=SUM(A1)", "REFUNDED", "DEAD"]                                  # same order as the screen
    assert rows[1][1] == "Acme" and rows[1][8] == "Never sold" and rows[1][9] == ""
    assert rows[3][8] == "2026-05-01" and rows[3][9] == "164"
    assert sum(float(r[5]) for r in rows[1:]) == _get(client, view="dead")["summary"]["dead_value"]       # file total = card


def test_export_all_rows_not_just_one_page_and_top_and_slow(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed(db, tid)
    _login(client)
    assert len(_csv(client, view="dead", page_size=1)) == 4                                              # header + 3: paging params do not cut the file
    slow = _csv(client, view="slow")
    assert slow[1][0] == "SLOW" and slow[1][10] == "900.0"
    top = _csv(client, view="top")
    assert top[0][:4] == ["Rank", "Product", "Category", "Units Sold"] and [r[1] for r in top[1:]] == ["FAST", "OUT", "SLOW"]
    assert top[2][-1] == "Yes"                                                                           # OUT is out of stock
