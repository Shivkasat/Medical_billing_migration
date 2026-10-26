"""Steps 4o / 4p / 4q — dashboard, reports, CSV export and backup, ported from Flask routes.py L391-L466, L1451-L1658."""
import csv
import io
import json
from datetime import date, datetime

import pytest

from app.models.business import (DraftBill, Product, ProductBatch, Purchase, Sale, SaleItem, ShopSetting, Supplier)
from app.models.tenant import AuditLog
from tests.test_client_purchases import _employee
from tests.test_client_sales import DENIED, EMPLOYEE_PW, GENERIC, _login

TODAY = date(2026, 10, 12)


@pytest.fixture(autouse=True)
def _pin(monkeypatch):
    monkeypatch.setattr("app.routers.dashboard._today", lambda: TODAY)
    monkeypatch.setattr("app.routers.export._today", lambda: TODAY)


def _s(db, tid, inv, when, total, profit=0.0, **kw):
    s = Sale(client_id=tid, invoice_no=inv, sale_date=when, grand_total=total, profit=profit, **kw)
    db.add(s)
    db.commit()
    return s.id


# ── 4o dashboard ─────────────────────────────────────────────────────────────

def test_dashboard_requires_login(client):
    r = client.get("/api/dashboard")
    assert r.status_code == 403 and r.json() == DENIED


def test_dashboard_numbers(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    db.add_all([
        Product(client_id=tid, name="Low", stock_qty=2, selling_price=10.0, low_stock_threshold=5),
        Product(client_id=tid, name="Ok", stock_qty=10, selling_price=3.0, low_stock_threshold=5),
        Product(client_id=tid, name="Zero", stock_qty=0, selling_price=7.0, low_stock_threshold=0),   # 0 < 0 is false
    ])
    db.commit()
    pid = db.query(Product).filter_by(name="Ok").one().id
    for no, exp, qty in (("E1", date(2026, 10, 1), 3), ("E0", date(2026, 9, 1), 0), ("S1", date(2026, 12, 1), 3),
                         ("S2", date(2027, 1, 10), 3), ("F1", date(2027, 6, 1), 3), ("N1", None, 3)):
        db.add(ProductBatch(client_id=tid, product_id=pid, batch_no=no, expiry_date=exp, qty_received=qty, qty_remaining=qty))
    db.commit()
    _s(db, tid, "Y1", datetime(2026, 10, 11, 10, 0), 50.0, 10.0)
    _s(db, tid, "T1", datetime(2026, 10, 12, 10, 0), 100.0, 30.0, customer_name="A", status="paid")
    _s(db, tid, "T2", datetime(2026, 10, 12, 11, 0), -20.0, -5.0)
    _login(client)
    d = client.get("/api/dashboard").json()
    assert d["success"] is True
    assert (d["total_products"], d["total_stock"], d["stock_value"]) == (3, 12, 50.0)
    assert (d["today_sales_count"], d["today_sales_total"]) == (2, 80.0)
    assert (d["total_revenue"], d["total_profit"]) == (130.0, 35.0)
    assert d["low_stock_count"] == 1 and [p["name"] for p in d["low_stock_products"]] == ["Low"]
    assert d["expired_batch_count"] == 1
    assert d["expiring_soon_batch_count"] == 2          # 2026-12-01 and 2027-01-10 (= today + 90 days, inclusive); 2027-06-01 is outside
    assert [s["invoice_no"] for s in d["recent_sales"]] == ["T2", "T1", "Y1"]
    assert set(d["recent_sales"][1]) == {"id", "invoice_no", "sale_date", "customer_name", "customer_phone", "grand_total", "status"}
    assert set(d["low_stock_products"][0]) == {"id", "name", "brand", "stock_qty", "low_stock_threshold", "selling_price"}


def test_dashboard_recent_sales_limit_and_isolation(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    for i in range(8):
        _s(db, a.id, f"A{i}", datetime(2026, 10, 12, 9, i), 1.0)
    _s(db, b.id, "B0", datetime(2026, 10, 12, 9, 0), 5.0)
    _login(client, "ownerB")
    d = client.get("/api/dashboard").json()
    assert [s["invoice_no"] for s in d["recent_sales"]] == ["B0"] and d["total_revenue"] == 5.0
    client.get("/api/auth/logout")
    _login(client, "ownerA")
    assert len(client.get("/api/dashboard").json()["recent_sales"]) == 6


def test_dashboard_empty_shop(client, make_tenant):
    make_tenant()
    _login(client)
    d = client.get("/api/dashboard").json()
    assert d["total_products"] == 0 and d["total_stock"] == 0 and d["stock_value"] == 0.0 and d["recent_sales"] == []


# ── 4p reports ───────────────────────────────────────────────────────────────

def test_report_permissions(client, db, make_tenant):
    tenant, _ = make_tenant()
    _employee(db, tenant, [], username="nobody")
    _login(client, "nobody", EMPLOYEE_PW)
    for path in ("daily-sales", "monthly-sales", "profit"):
        assert client.get(f"/api/reports/{path}").status_code == 403
    assert client.get("/api/reports/low-stock").status_code == 200       # login-only, like Flask
    assert client.get("/api/reports/stock-valuation").status_code == 200
    client.get("/api/auth/logout")
    _employee(db, tenant, ["reports.daily", "reports.monthly", "reports.profit"], username="rep")
    _login(client, "rep", EMPLOYEE_PW)
    for path in ("daily-sales", "monthly-sales", "profit"):
        assert client.get(f"/api/reports/{path}").status_code == 200


def test_daily_and_monthly_sales_group_and_order(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    _s(db, tid, "1", datetime(2026, 10, 12, 9, 0), 112.0, 40.0, subtotal=100.0, discount=0.0, gst_amount=12.0)
    _s(db, tid, "2", datetime(2026, 10, 12, 18, 0), 56.0, 20.0, subtotal=50.0, discount=0.0, gst_amount=6.0)
    _s(db, tid, "3", datetime(2026, 9, 30, 9, 0), 10.0, 1.0, subtotal=10.0, discount=0.0, gst_amount=0.0)
    _s(db, tid, "4", datetime(2026, 10, 3, 9, 0), -10.0, -1.0, subtotal=-10.0, discount=0.0, gst_amount=0.0)
    _login(client)
    daily = client.get("/api/reports/daily-sales").json()["report"]
    assert [r["day"] for r in daily] == ["2026-10-12", "2026-10-03", "2026-09-30"]
    assert daily[0] == {"day": "2026-10-12", "bill_count": 2, "subtotal": 150.0, "discount": 0.0,
                        "gst_amount": 18.0, "total": 168.0, "profit": 60.0}
    monthly = client.get("/api/reports/monthly-sales").json()["report"]
    assert [r["month"] for r in monthly] == ["2026-10", "2026-09"]
    assert (monthly[0]["bill_count"], monthly[0]["total"], monthly[0]["profit"]) == (3, 158.0, 59.0)


def test_reports_are_per_shop(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _s(db, a.id, "1", datetime(2026, 10, 12, 9, 0), 99.0)
    _login(client, "ownerB")
    assert client.get("/api/reports/daily-sales").json() == {"success": True, "report": []}
    assert client.get("/api/reports/monthly-sales").json()["report"] == []


def test_profit_report(client, db, make_tenant):
    # #20: product revenue is NET of the bill discount (pro-rata), so product rows add up to the bill totals.
    tenant, _ = make_tenant()
    tid = tenant.id
    sid = _s(db, tid, "1", datetime(2026, 10, 12, 9, 0), 285.0, 104.0, subtotal=305.0, discount=20.0)
    db.add_all([
        SaleItem(client_id=tid, sale_id=sid, product_name="A", quantity=2, unit_price=100.0, purchase_price=60.0, total_price=200.0),
        SaleItem(client_id=tid, sale_id=sid, product_name="B", quantity=1, unit_price=5.0, purchase_price=1.0, total_price=5.0),
        SaleItem(client_id=tid, sale_id=sid, product_name="A", quantity=1, unit_price=100.0, purchase_price=60.0, total_price=100.0),
    ])
    db.commit()
    _login(client)
    d = client.get("/api/reports/profit").json()
    assert (d["total_revenue"], d["total_cost"], d["total_profit"]) == (285.0, 181.0, 104.0)
    rows = {r["product_name"]: r for r in d["report"]}
    assert [r["product_name"] for r in d["report"]] == ["A", "B"]           # default sort = highest profit
    assert (rows["A"]["total_qty"], rows["A"]["revenue"], rows["A"]["cost"], rows["A"]["profit"]) == (3, 280.33, 180.0, 100.33)
    assert (rows["B"]["total_qty"], rows["B"]["revenue"], rows["B"]["cost"], rows["B"]["profit"]) == (1, 4.67, 1.0, 3.67)
    assert round(rows["A"]["profit"] + rows["B"]["profit"], 2) == d["total_profit"]


def test_low_stock_and_valuation(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    db.add_all([
        Product(client_id=tid, name="Zed", stock_qty=2, purchase_price=3.0, selling_price=5.0, low_stock_threshold=5),
        Product(client_id=tid, name="Alpha", stock_qty=1, purchase_price=10.0, selling_price=15.0, low_stock_threshold=5),
        Product(client_id=tid, name="Plenty", stock_qty=50, purchase_price=1.0, selling_price=2.0, low_stock_threshold=5),
    ])
    db.commit()
    _login(client)
    low = client.get("/api/reports/low-stock").json()["report"]
    assert [p["name"] for p in low] == ["Alpha", "Zed"]           # stock ascending
    assert "id" in low[0] and "selling_price" in low[0]
    v = client.get("/api/reports/stock-valuation").json()
    assert [p["name"] for p in v["report"]] == ["Alpha", "Plenty", "Zed"]   # name ascending
    alpha = v["report"][0]
    assert (alpha["purchase_value"], alpha["selling_value"], alpha["potential_profit"]) == (10.0, 15.0, 5.0)
    assert (v["total_purchase_value"], v["total_selling_value"], v["total_potential_profit"]) == (66.0, 125.0, 59.0)


# ── 4q export / backup ───────────────────────────────────────────────────────

def test_export_and_backup_require_login(client):
    rs = (client.get("/api/export/sales-csv"), client.get("/api/backup/export"), client.post("/api/backup/import", json={}))
    assert all(r.status_code == 403 and r.json() == DENIED for r in rs)


def test_sales_csv(client, db, make_tenant):
    tenant, _ = make_tenant()
    _s(db, tenant.id, "INV-1", datetime(2026, 10, 12, 9, 0), 112.0, 40.0, customer_name="Asha", customer_phone="111",
       subtotal=100.0, discount=0.0, discount_type="amount", gst_percent=12.0, gst_amount=12.0, payment_mode="Cash")
    _login(client)
    r = client.get("/api/export/sales-csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == "attachment; filename=sales_history.csv"
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["Invoice No", "Date", "Customer", "Phone", "Subtotal", "Discount", "Discount Type", "GST %",
                       "GST Amount", "Grand Total", "Payment", "Profit"]
    assert rows[1][0] == "INV-1" and rows[1][2:4] == ["Asha", "111"] and rows[1][9:12] == ["112.0", "Cash", "40.0"]


def test_export_permissions(client, db, make_tenant):
    tenant, _ = make_tenant()
    _employee(db, tenant, [], username="nobody")
    _login(client, "nobody", EMPLOYEE_PW)
    assert client.get("/api/export/sales-csv").status_code == 403
    assert client.get("/api/backup/export").status_code == 403
    assert client.post("/api/backup/import", json={"products": [{"name": "x"}]}).status_code == 403
    client.get("/api/auth/logout")
    _employee(db, tenant, ["export.use", "backup.export"], username="exp")
    _login(client, "exp", EMPLOYEE_PW)
    assert client.get("/api/export/sales-csv").status_code == 200
    assert client.get("/api/backup/export").status_code == 200
    assert client.post("/api/backup/import", json={"products": [{"name": "x"}]}).status_code == 403   # import needs backup.import


def test_backup_export_shape(client, db, make_tenant):
    tenant, _ = make_tenant()
    tid = tenant.id
    db.add_all([ShopSetting(client_id=tid, key="shopName", value="S"), Supplier(client_id=tid, agency_name="Sup"),
                Product(client_id=tid, name="P", stock_qty=3), DraftBill(client_id=tid, label="d", items_json="[]")])
    db.commit()
    _login(client)
    r = client.get("/api/backup/export")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert r.headers["content-disposition"] == "attachment; filename=mobileshop-backup-2026-10-12.json"
    data = json.loads(r.text)
    assert data["version"] == 3 and isinstance(data["exported"], str)
    assert set(data) == {"version", "exported", "settings", "suppliers", "products", "purchases", "sales", "sale_items",
                         "sale_payments", "draft_bills"}
    assert data["settings"] == [{"key": "shopName", "value": "S"}]
    assert data["suppliers"][0]["agency_name"] == "Sup" and data["products"][0]["name"] == "P"
    assert data["draft_bills"][0]["label"] == "d" and data["sales"] == []


def test_backup_import_rejects_files_without_sales_or_products(client, db, make_tenant):
    tenant, _ = make_tenant()
    db.add(Product(client_id=tenant.id, name="keep"))
    db.commit()
    _login(client)
    for body in ({}, {"settings": []}, {"sales": [], "products": []}):
        r = client.post("/api/backup/import", json=body)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Invalid backup file."}
    assert db.query(Product).count() == 1


def test_backup_import_wipes_this_shop_only_and_restores_products_suppliers_settings(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    pa = Product(client_id=a.id, name="Old")
    pb = Product(client_id=b.id, name="Other shop")
    db.add_all([pa, pb, Supplier(client_id=a.id, agency_name="OldSup"), DraftBill(client_id=a.id, label="d"),
                ShopSetting(client_id=a.id, key="old", value="1"), Supplier(client_id=b.id, agency_name="BSup")])
    db.commit()
    sid = _s(db, a.id, "INV-1", datetime(2026, 10, 12, 9, 0), 10.0)
    db.add(Purchase(client_id=a.id, product_id=pa.id, product_name="Old", quantity=1))
    db.add(SaleItem(client_id=a.id, sale_id=sid, product_name="Old", quantity=1, unit_price=1.0, purchase_price=1.0, total_price=1.0))
    db.commit()
    _login(client, "ownerA")
    body = {
        "settings": [{"key": "shopName", "value": "Restored"}],
        "suppliers": [{"agency_name": "NewSup", "mobile": "99"}],
        "products": [{"name": "New", "barcode": "B9", "stock_qty": 4, "selling_price": 9.5}, {}],
        "sales": [{"invoice_no": "ignored"}],
    }
    r = client.post("/api/backup/import", json=body)
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Backup restored (products & settings)."}
    db.expire_all()
    assert [p.name for p in db.query(Product).filter_by(client_id=a.id).order_by(Product.id)] == ["New", ""]
    new = db.query(Product).filter_by(client_id=a.id, name="New").one()
    assert (new.barcode, new.stock_qty, new.selling_price, new.low_stock_threshold) == ("B9", 4, 9.5, 5)
    assert [s.agency_name for s in db.query(Supplier).filter_by(client_id=a.id)] == ["NewSup"]
    assert [(s.key, s.value) for s in db.query(ShopSetting).filter_by(client_id=a.id)] == [("shopName", "Restored")]
    assert db.query(Sale).filter_by(client_id=a.id).count() == 0 and db.query(SaleItem).filter_by(client_id=a.id).count() == 0
    assert db.query(Purchase).filter_by(client_id=a.id).count() == 0 and db.query(DraftBill).filter_by(client_id=a.id).count() == 0
    assert [p.name for p in db.query(Product).filter_by(client_id=b.id)] == ["Other shop"]
    assert [s.agency_name for s in db.query(Supplier).filter_by(client_id=b.id)] == ["BSup"]


def test_d20_backup_import_audit_row_is_persisted(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/backup/import", json={"products": [{"name": "x"}]})
    rows = db.query(AuditLog).filter_by(action="backup.import").all()
    assert len(rows) == 1 and rows[0].details.startswith("Restored backup")


def test_backup_import_error_rolls_everything_back(client, db, make_tenant):
    tenant, _ = make_tenant()
    db.add(Product(client_id=tenant.id, name="keep"))
    db.commit()
    _login(client)
    r = client.post("/api/backup/import", json={"products": [{"name": "x"}], "settings": [{"value": "no key"}]})
    assert r.status_code == 500 and r.json() == GENERIC
    assert [p.name for p in db.query(Product).filter_by(client_id=tenant.id)] == ["keep"]
    assert db.query(AuditLog).filter_by(action="backup.import").count() == 0


def test_suspended_tenant_cannot_import_but_can_export(client, db, make_tenant):
    tenant, _ = make_tenant()
    _login(client)
    tenant.status = "suspended"
    db.add(tenant)
    db.commit()
    assert client.post("/api/backup/import", json={"products": [{"name": "x"}]}).status_code == 403
    assert client.get("/api/backup/export").status_code == 200
    assert client.get("/api/export/sales-csv").status_code == 200
