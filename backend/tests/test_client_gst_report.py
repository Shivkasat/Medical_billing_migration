"""
GST report, module 2 - GET /api/reports/gst and /api/reports/gst/export (core/gst_report.py).

GST in this app is ONE rate per bill (`sales.gst_percent`); taxable = subtotal - discount; refunds are negative REF- rows (credit notes).
Purchases carry the rate per line. Dates are the shopkeeper's LOCAL days, `tz_offset` = JS getTimezoneOffset() (India = -330).

Sales used by most tests (period 12-14 Oct 2026, IST), rate / taxable / GST:
  A  12 Oct 10:00  12 %  subtotal 1000 - discount 100 = 900     GST 108
  B  12 Oct 15:00  12 %  500                                    GST  60
  R  12 Oct 16:00  12 %  REFUND of 250                          GST -30   (credit note)
  C  13 Oct 11:00   5 %  200                                    GST  10
  D  14 Oct 00:30   0 %  300 (00:30 IST = 19:00 UTC the day before -> still the 14th locally)
  G  14 Oct 23:30   5 %  100                                    GST   5
  outside the period: 11 Oct 23:30 IST, 15 Oct 00:30 IST, and another shop's bill
"""
import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.gst_report import split_gst
from app.models.business import Purchase, Sale, Supplier
from tests.test_client_purchases import _employee
from tests.test_client_sales import EMPLOYEE_PW, _login

IST = -330
PERIOD = {"date_from": "2026-10-12", "date_to": "2026-10-14", "tz_offset": IST}


def _ist(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - timedelta(hours=5, minutes=30)


def _bill(db, tid, inv, when, subtotal, rate, discount=0.0, refund=False, **kw):
    taxable = subtotal - discount
    gst = round(taxable * rate / 100, 2)
    sg = -1 if refund else 1
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, subtotal=sg * subtotal, discount=sg * discount, gst_percent=rate,
             gst_amount=sg * gst, grand_total=sg * (taxable + gst), **kw)
    db.add(s)
    db.commit()
    return s.id


def _seed_sales(db, tid):
    _bill(db, tid, "A", _ist(2026, 10, 12, 10), 1000.0, 12, discount=100.0, customer_name="=cmd")
    _bill(db, tid, "B", _ist(2026, 10, 12, 15), 500.0, 12)
    _bill(db, tid, "R", _ist(2026, 10, 12, 16), 250.0, 12, refund=True)
    _bill(db, tid, "C", _ist(2026, 10, 13, 11), 200.0, 5)
    _bill(db, tid, "D", _ist(2026, 10, 14, 0, 30), 300.0, 0)
    _bill(db, tid, "G", _ist(2026, 10, 14, 23, 30), 100.0, 5)
    _bill(db, tid, "OUT1", _ist(2026, 10, 11, 23, 30), 999.0, 18)
    _bill(db, tid, "OUT2", _ist(2026, 10, 15, 0, 30), 999.0, 18)


def _purchase(db, tid, day, qty, cost, gst, disc=0.0, supplier_id=None, inv=None, name="Item"):
    db.add(Purchase(client_id=tid, product_name=name, quantity=qty, purchase_cost=cost, gst_percent=gst, discount_percent=disc,
                    date=day, supplier_id=supplier_id, supplier_invoice_no=inv, hsn_code="3004"))
    db.commit()


def _seed_purchases(db, tid, supplier_id=None):
    _purchase(db, tid, date(2026, 10, 12), 10, 100.0, 12, disc=10.0, supplier_id=supplier_id, inv="H1")      # 900 + 108
    _purchase(db, tid, date(2026, 10, 13), 5, 40.0, 5)                                                       # 200 + 10
    _purchase(db, tid, date(2026, 10, 14), 2, 50.0, 0)                                                       # 100 + 0
    _purchase(db, tid, date(2026, 10, 11), 1, 999.0, 12)                                                     # outside
    _purchase(db, tid, date(2026, 10, 15), 1, 999.0, 12)                                                     # outside


def _get(client, **params):
    r = client.get("/api/reports/gst", params={**PERIOD, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _csv(client, section, **params):
    r = client.get("/api/reports/gst/export", params={"section": section, **PERIOD, **params})
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/csv")
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))


# ── pure ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("total", [0.0, 10.0, 10.01, 7.5, 0.05, -30.0, -0.03, 1234.57])
def test_split_gst_halves_always_add_back_to_the_paisa(total):
    c, s = split_gst(total)
    assert round(c + s, 2) == round(total, 2) and abs(c - s) <= 0.01


# ── sales (output) ───────────────────────────────────────────────────────────

def test_sales_by_rate_local_days_credit_notes_and_cgst_sgst(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    _seed_sales(db, tenant.id)
    _bill(db, other.id, "X", _ist(2026, 10, 13, 10), 5000.0, 12)           # another shop: never counted
    _login(client)
    d = _get(client)
    assert d["period"] == {"from": "2026-10-12", "to": "2026-10-14", "all_time": False}
    by = {r["rate"]: r for r in d["sales"]["rows"]}
    assert list(by) == [0.0, 5.0, 12.0]                                    # sorted by rate; 18 % bills are outside the period
    assert by[0.0] == {"rate": 0.0, "bills": 1, "refunds": 0, "taxable_sales": 300.0, "taxable_returns": 0.0, "net_taxable": 300.0,
                       "gst_sales": 0.0, "gst_returns": 0.0, "net_gst": 0.0, "cgst": 0.0, "sgst": 0.0, "net_total": 300.0}
    assert by[5.0]["bills"] == 2 and by[5.0]["net_taxable"] == 300.0 and by[5.0]["net_gst"] == 15.0
    assert (by[5.0]["cgst"], by[5.0]["sgst"], by[5.0]["net_total"]) == (7.5, 7.5, 315.0)
    r12 = by[12.0]
    assert (r12["bills"], r12["refunds"]) == (2, 1)
    assert (r12["taxable_sales"], r12["taxable_returns"], r12["net_taxable"]) == (1400.0, 250.0, 1150.0)       # 1000-100 + 500, less the refund
    assert (r12["gst_sales"], r12["gst_returns"], r12["net_gst"]) == (168.0, 30.0, 138.0)
    assert (r12["cgst"], r12["sgst"], r12["net_total"]) == (69.0, 69.0, 1288.0)
    t = d["sales"]["totals"]
    assert (t["bills"], t["refunds"]) == (5, 1)
    assert (t["taxable_sales"], t["taxable_returns"], t["net_taxable"]) == (2000.0, 250.0, 1750.0)
    assert (t["gst_sales"], t["gst_returns"], t["net_gst"], t["cgst"], t["sgst"], t["net_total"]) == (183.0, 30.0, 153.0, 76.5, 76.5, 1903.0)


def test_refund_alone_in_the_period_shows_negative_net(client, db, make_tenant):
    tid = make_tenant()[0].id
    _bill(db, tid, "R1", _ist(2026, 10, 13, 10), 100.0, 18, refund=True)    # the original bill was in an earlier month
    _login(client)
    rows = _get(client)["sales"]["rows"]
    assert len(rows) == 1 and (rows[0]["bills"], rows[0]["refunds"]) == (0, 1)
    assert (rows[0]["taxable_sales"], rows[0]["taxable_returns"], rows[0]["net_taxable"], rows[0]["net_gst"]) == (0.0, 100.0, -100.0, -18.0)


def test_all_time_when_no_dates_and_empty_shop(client, db, make_tenant):
    tid = make_tenant()[0].id
    _login(client)
    d = client.get("/api/reports/gst").json()
    assert d["period"]["all_time"] is True and d["sales"]["rows"] == [] and d["purchases"]["rows"] == []
    assert d["sales"]["totals"]["net_gst"] == 0.0 and d["purchases"]["totals"]["lines"] == 0
    _seed_sales(db, tid)
    d = client.get("/api/reports/gst").json()                               # no dates = every bill, 18 % included
    assert 18.0 in [r["rate"] for r in d["sales"]["rows"]]


# ── purchases (input) ────────────────────────────────────────────────────────

def test_purchases_by_rate_uses_bill_date_and_discount(client, db, make_tenant):
    tenant, _ = make_tenant()
    other, _ = make_tenant("Shop B", "ownerB")
    _seed_purchases(db, tenant.id)
    _purchase(db, other.id, date(2026, 10, 13), 100, 100.0, 12)             # another shop
    _login(client)
    p = _get(client)["purchases"]
    assert p["rows"] == [
        {"rate": 0.0, "lines": 1, "taxable": 100.0, "gst": 0.0, "total": 100.0},
        {"rate": 5.0, "lines": 1, "taxable": 200.0, "gst": 10.0, "total": 210.0},
        {"rate": 12.0, "lines": 1, "taxable": 900.0, "gst": 108.0, "total": 1008.0},      # 10 x 100 less 10 % = 900
    ]
    assert p["totals"] == {"lines": 3, "taxable": 1200.0, "gst": 118.0, "total": 1318.0}


# ── validation + permission ──────────────────────────────────────────────────

@pytest.mark.parametrize("params", [{"date_from": "2026-10-14", "date_to": "2026-10-12"}, {"date_from": "12/10/2026"},
                                    {"date_to": "nope"}, {"tz_offset": 99999}])
def test_bad_input_is_a_400_not_a_500(client, db, make_tenant, params):
    make_tenant()
    _login(client)
    assert client.get("/api/reports/gst", params={**PERIOD, **params}).status_code == 400
    assert client.get("/api/reports/gst/export", params={**PERIOD, **params}).status_code == 400
    assert client.get("/api/reports/gst/export", params={**PERIOD, "section": "unknown"}).status_code == 400


def test_permission_reports_daily(client, db, make_tenant):
    tenant, _ = make_tenant()
    _seed_sales(db, tenant.id)
    _employee(db, tenant, [], username="nobody")
    _employee(db, tenant, ["reports.daily"], username="acct")
    assert client.get("/api/reports/gst").status_code == 403                # not logged in
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.get("/api/reports/gst", params=PERIOD).status_code == 403
    for sec in ("rates", "bills", "purchases"):
        assert client.get("/api/reports/gst/export", params={"section": sec, **PERIOD}).status_code == 403
    client.get("/api/auth/logout")
    _login(client, "acct", EMPLOYEE_PW)
    assert client.get("/api/reports/gst", params=PERIOD).status_code == 200


# ── CSV ──────────────────────────────────────────────────────────────────────

def test_export_rates_matches_the_screen(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed_sales(db, tid)
    _seed_purchases(db, tid)
    _login(client)
    rows = _csv(client, "rates")
    assert rows[0] == ["Section", "GST %", "Documents", "Taxable Value", "CGST", "SGST", "GST Amount", "Invoice Value"]
    body = [[r[0], r[1]] + [float(x) if x != "" else None for x in r[2:]] for r in rows[1:]]
    assert body == [
        ["Output - Sales", "0.0", 1, 300.0, 0.0, 0.0, 0.0, 300.0],
        ["Output - Sales", "5.0", 2, 300.0, 7.5, 7.5, 15.0, 315.0],
        ["Output - Sales", "12.0", 2, 1400.0, 84.0, 84.0, 168.0, 1568.0],
        ["Output - Credit notes (refunds)", "12.0", 1, -250.0, -15.0, -15.0, -30.0, -280.0],
        ["Output - NET (sales less credit notes)", "", 5, 1750.0, 76.5, 76.5, 153.0, 1903.0],
        ["Input - Purchases", "0.0", 1, 100.0, None, None, 0.0, 100.0],
        ["Input - Purchases", "5.0", 1, 200.0, None, None, 10.0, 210.0],
        ["Input - Purchases", "12.0", 1, 900.0, None, None, 108.0, 1008.0],
        ["Input - TOTAL", "", 3, 1200.0, None, None, 118.0, 1318.0],
    ]
    net = {r[0]: r for r in rows[1:]}["Output - NET (sales less credit notes)"]
    screen = _get(client)["sales"]["totals"]
    assert float(net[3]) == screen["net_taxable"] and float(net[6]) == screen["net_gst"] and float(net[7]) == screen["net_total"]


def test_export_bills_one_row_per_bill_local_dates_and_formula_guard(client, db, make_tenant):
    tid = make_tenant()[0].id
    _seed_sales(db, tid)
    _login(client)
    rows = _csv(client, "bills")
    assert rows[0][:3] == ["Invoice", "Date (local)", "Type"] and len(rows[0]) == 12
    assert [r[0] for r in rows[1:]] == ["A", "B", "R", "C", "D", "G"]       # oldest first; the bills outside the period are not there
    by = {r[0]: r for r in rows[1:]}
    assert by["A"][1:4] == ["2026-10-12", "Sale", "'=cmd"]                  # a customer name starting with = cannot run as a formula
    assert [float(x) for x in by["A"][5:11]] == [12.0, 900.0, 54.0, 54.0, 108.0, 1008.0]
    assert by["R"][2] == "Credit note (refund)" and [float(x) for x in by["R"][6:11]] == [-250.0, -15.0, -15.0, -30.0, -280.0]
    assert by["D"][1] == "2026-10-14"                                      # 00:30 IST = 13 Oct in UTC, the local day is the 14th


def test_export_purchases_lines_with_supplier_and_gstin(client, db, make_tenant):
    tid = make_tenant()[0].id
    sup = Supplier(client_id=tid, agency_name="=Agency X", gst_number="27ABCDE1234F1Z5")
    db.add(sup)
    db.commit()
    _seed_purchases(db, tid, supplier_id=sup.id)
    _login(client)
    rows = _csv(client, "purchases")
    assert rows[0][:5] == ["Date", "Supplier Invoice No", "Supplier", "Supplier GSTIN", "Product"] and len(rows[0]) == 13
    assert [r[0] for r in rows[1:]] == ["2026-10-12", "2026-10-13", "2026-10-14"]
    first = rows[1]
    assert first[1:4] == ["H1", "'=Agency X", "27ABCDE1234F1Z5"] and first[5] == "3004"
    assert [float(x) for x in first[6:]] == [10.0, 100.0, 10.0, 900.0, 12.0, 108.0, 1008.0]
    assert rows[2][2] == "" and rows[2][3] == ""                            # no supplier chosen: blank, not an error
