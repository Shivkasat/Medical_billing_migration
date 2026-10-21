"""Sales History date filter — GET /api/sales and GET /api/export/sales-csv take date_from / date_to / tz_offset.

Dates are the shopkeeper's LOCAL days (inclusive); `sale_date` is stored in UTC; tz_offset is JS getTimezoneOffset()
(India = -330), so the IST day 12 Oct is [11 Oct 18:30 UTC, 12 Oct 18:30 UTC).
"""
import csv
import io
from datetime import datetime, timezone

from app.models.business import Sale
from tests.test_client_sales import _login   # reused login helper

IST = -330


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def _sale(db, tid, inv, when, customer="X"):
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, grand_total=100.0, customer_name=customer)
    db.add(s)
    db.commit()
    return s.id


def _four_around_ist_midnights(db, tid):
    """A = 11 Oct 23:59 IST, B = 12 Oct 00:00 IST, C = 12 Oct 23:59 IST, D = 13 Oct 00:00 IST."""
    _sale(db, tid, "A", _utc(2026, 10, 11, 18, 29), customer="Asha")
    _sale(db, tid, "B", _utc(2026, 10, 11, 18, 30), customer="Bina")
    _sale(db, tid, "C", _utc(2026, 10, 12, 18, 29), customer="Chitra")
    _sale(db, tid, "D", _utc(2026, 10, 12, 18, 30), customer="Dev")


def _invs(client, **params):
    r = client.get("/api/sales", params=params)
    assert r.status_code == 200, r.text
    return [s["invoice_no"] for s in r.json()["sales"]]


def test_no_date_params_returns_everything_as_before(client, db, make_tenant):
    tenant, _ = make_tenant()
    _four_around_ist_midnights(db, tenant.id)
    _login(client)
    assert _invs(client) == ["D", "C", "B", "A"]          # newest first, nothing filtered


def test_single_local_day_respects_tz_offset(client, db, make_tenant):
    tenant, _ = make_tenant()
    _four_around_ist_midnights(db, tenant.id)
    _login(client)
    day = {"date_from": "2026-10-12", "date_to": "2026-10-12"}
    assert _invs(client, **day, tz_offset=IST) == ["C", "B"]       # 00:00 and 23:59 IST both inside
    assert _invs(client, **day, tz_offset=0) == ["D", "C"]         # the same dates read as UTC days


def test_open_ended_ranges(client, db, make_tenant):
    tenant, _ = make_tenant()
    _four_around_ist_midnights(db, tenant.id)
    _login(client)
    assert _invs(client, date_from="2026-10-12", tz_offset=IST) == ["D", "C", "B"]   # from 12 Oct onwards
    assert _invs(client, date_to="2026-10-11", tz_offset=IST) == ["A"]               # up to and incl. 11 Oct
    assert _invs(client, date_from="2026-10-11", date_to="2026-10-13", tz_offset=IST) == ["D", "C", "B", "A"]
    assert _invs(client, date_from="2026-10-20", date_to="2026-10-21", tz_offset=IST) == []


def test_date_filter_combines_with_search_and_stays_tenant_scoped(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _four_around_ist_midnights(db, a.id)
    _sale(db, b.id, "OTHER", _utc(2026, 10, 12, 6, 0), customer="Bina")      # same day + same name, other shop
    _login(client, "ownerA")
    day = {"date_from": "2026-10-12", "date_to": "2026-10-12", "tz_offset": IST}
    assert _invs(client, q="bina", **day) == ["B"]                            # search inside the day, own shop only
    assert _invs(client, q="asha", **day) == []                               # Asha's bill is on 11 Oct


def test_bad_date_params_are_a_clean_400(client, db, make_tenant):
    make_tenant()
    _login(client)
    for params in ({"date_from": "12-10-2026"}, {"date_to": "abc"}, {"tz_offset": "x"}, {"tz_offset": 99999},
                   {"date_from": "2026-10-13", "date_to": "2026-10-12"}):
        r = client.get("/api/sales", params=params)
        assert r.status_code == 400 and r.json()["success"] is False, params


def test_sales_csv_uses_the_same_filter(client, db, make_tenant):
    tenant, _ = make_tenant()
    _four_around_ist_midnights(db, tenant.id)
    _login(client)
    r = client.get("/api/export/sales-csv", params={"date_from": "2026-10-12", "date_to": "2026-10-12", "tz_offset": IST})
    assert r.status_code == 200
    rows = list(csv.reader(io.StringIO(r.text)))
    assert [x[0] for x in rows[1:]] == ["B", "C"]                             # CSV keeps oldest-first order
    assert len(list(csv.reader(io.StringIO(client.get("/api/export/sales-csv").text)))) == 5   # no params = all 4 + header
    bad = client.get("/api/export/sales-csv", params={"date_from": "2026-10-13", "date_to": "2026-10-12"})
    assert bad.status_code == 400 and bad.json()["success"] is False
