"""Regression checks for confirmed external-audit findings; isolated fixture DB."""
import pytest
from fastapi import HTTPException

from app.core.financial_input import nonnegative
from app.models.business import Product, Sale, Supplier
from tests.test_client_sales import _login, _product


@pytest.mark.parametrize("value", [-1, "NaN", "Infinity", "-Infinity"])
def test_invalid_money_rejected(value):
    with pytest.raises(HTTPException) as exc:
        nonnegative(value, "Amount")
    assert exc.value.status_code == 400


@pytest.mark.parametrize("extra", [
    {"discount_value": -1}, {"discount_value": "NaN"},
    {"discount_type": "percent", "discount_value": 101},
    {"gst_percent": -1}, {"gst_percent": "Infinity"},
    {"payment_splits": [{"amount": -10}, {"amount": 110}]},
    {"payment_splits": [{"amount": "NaN"}]},
    {"payment_splits": [{"amount": 20}]},
    {"payment_splits": [{"amount": 1e308}, {"amount": 1e308}]},
])
def test_sale_rejection_does_not_change_stock_or_create_bill(client, db, make_tenant, extra):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id)
    _login(client)
    result = client.post("/api/sales", json={"items": [{"product_id": pid, "quantity": 1}], **extra})
    assert result.status_code == 400, result.text
    db.expire_all()
    assert db.get(Product, pid).stock_qty == 10
    assert db.query(Sale).count() == 0


@pytest.mark.parametrize("route", ["/api/products", "/api/purchases", "/api/purchases/bulk"])
def test_foreign_supplier_rejected_without_payment_fields(client, db, make_tenant, route):
    mine, _ = make_tenant()
    other, _ = make_tenant(username="other_owner", shop_name="Other")
    supplier = Supplier(client_id=other.id, agency_name="Foreign supplier")
    db.add(supplier); db.commit()
    pid = _product(db, mine.id)
    _login(client)
    body = {"supplier_id": supplier.id, "name": "New product", "product_id": pid,
            "quantity": 1, "purchase_cost": 10,
            "items": [{"name": "New product", "quantity": 1, "purchase_cost": 10}]}
    result = client.post(route, json=body)
    assert result.status_code == 400, result.text


def test_sync_filter_bypassed_only_while_applying():
    from types import SimpleNamespace
    from app.sync.capture import session_applying
    state = SimpleNamespace(session=SimpleNamespace(info={}))
    assert not session_applying(state)
    state.session.info["sync_applying"] = True
    assert session_applying(state)


def test_duplicate_product_lines_cannot_oversell(client, db, make_tenant):
    tenant, _ = make_tenant()
    pid = _product(db, tenant.id, stock=10)
    _login(client)
    response = client.post("/api/sales", json={"items": [
        {"product_id": pid, "quantity": 6}, {"product_id": pid, "quantity": 6},
    ]})
    assert response.status_code == 400
    db.expire_all()
    assert db.get(Product, pid).stock_qty == 10
    assert db.query(Sale).count() == 0


@pytest.mark.parametrize("cell", ["=SUM(A1:A2)", "\t=1+1", "\r=1+1", "  +1", "@SUM(A1)"])
def test_csv_text_cannot_become_formula(cell):
    from app.core.csv_export import safe_cell
    assert safe_cell(cell) == "'" + cell
    assert safe_cell(-10.5) == -10.5


def test_bearer_header_does_not_bypass_cookie_scanner_csrf(monkeypatch):
    import asyncio
    from starlette.requests import Request
    from app.core import csrf
    from dataclasses import replace
    monkeypatch.setattr(csrf, "settings", replace(csrf.settings, csrf_enabled=True))
    request = Request({"type": "http", "method": "POST", "scheme": "https", "path": "/api/scanner/counters",
                       "headers": [(b"host", b"shop.example"), (b"authorization", b"Bearer irrelevant")]})
    async def must_not_run(_):
        raise AssertionError("CSRF check bypassed")
    response = asyncio.run(csrf.csrf_middleware(request, must_not_run))
    assert response.status_code == 400


def test_scanner_wildcards_are_not_production_origins(monkeypatch):
    from types import SimpleNamespace
    from app.routers import scanner
    from dataclasses import replace
    monkeypatch.setattr(scanner, "settings", replace(scanner.settings, debug=False))
    assert not scanner._origin_allowed(SimpleNamespace(headers={"host": "shop.example", "origin": "https://other.trycloudflare.com"}))
    assert scanner._origin_allowed(SimpleNamespace(headers={"host": "shop.trycloudflare.com", "origin": "https://shop.trycloudflare.com"}))


def test_sync_pending_page_does_not_starve_later_dependency(db, make_tenant, monkeypatch):
    import json
    import uuid
    from app.models.sync import SyncInbox
    from app.sync import apply
    tenant, _ = make_tenant()
    device = str(uuid.uuid4())
    for ready in (False, False, True):
        db.add(SyncInbox(client_id=tenant.id, event_uuid=uuid.uuid4(), event_type="test",
                         payload=json.dumps({"device_id": device, "ready": ready})))
    db.commit()
    def execute(self, event):
        if not event["ready"]:
            raise apply.Missing("products", "dependency")
        return "applied"
    monkeypatch.setattr(apply.Applier, "apply", execute)
    counts = apply.apply_pending(db, tenant.id, limit=2, max_passes=1)
    assert counts["applied"] == 1
    assert counts["pending"] == 2


def test_empty_sync_change_set_cannot_overwrite_columns(db, make_tenant):
    from app.sync.apply import Applier
    tenant, _ = make_tenant()
    product = Product(client_id=tenant.id, name="Original", stock_qty=1, selling_price=10, purchase_price=5)
    db.add(product); db.flush()
    applier = Applier(db, tenant.id)
    applier._merge_v2("products", product, {"name": "Wrong"}, {"base_version": 1, "changed": [], "base": {}})
    assert product.name == "Original"


@pytest.mark.parametrize("version", [True, 0, -1, "invalid", 1.5])
def test_invalid_sync_base_version_rejected(db, make_tenant, version):
    from app.sync.apply import Applier
    tenant, _ = make_tenant()
    product = Product(client_id=tenant.id, name="Original", stock_qty=1, selling_price=10, purchase_price=5)
    with pytest.raises(ValueError, match="base_version"):
        Applier(db, tenant.id)._merge_v2("products", product, {"name": "Wrong"}, {"base_version": version, "changed": [], "base": {}})
    assert product.name == "Original"
