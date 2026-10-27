"""
Website builder / storefront tests (NOT RUN YET - written for the next session; run: `python -m pytest tests/test_storefront.py -q`).

Three isolated synthetic shops (in-memory SQLite, conftest forces it):
  shop1  Modern Green      Product Grid    delivery + pickup
  shop2  Professional Blue Category First  delivery only
  shop3  Minimal White     Offers First    pickup only
Public requests use absolute URLs (http://shop1.lvh.me/...) so the Host header is what selects the shop.
True parallel-thread concurrency needs PostgreSQL row locks: see scripts/storefront_concurrency_check.py (SQLite serialises everything).
"""
import base64
import json
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.business import Product, ProductBatch, Sale
from app.models.storefront import StorefrontDomain, StorefrontOrder

PW = "correct-horse-battery"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
SETUPS = {
    "shop1": ("Modern Green", "modern_green", "product_grid", True, True),
    "shop2": ("Professional Blue", "professional_blue", "category_first", True, False),
    "shop3": ("Minimal White", "minimal_white", "offers_first", False, True),
}


def pub(shop, path):
    return f"http://{shop}.lvh.me/api/storefront/public{path}"


def key():
    return uuid.uuid4().hex


class Shop:
    def __init__(self, slug, client, owner_client, product):
        self.slug, self.client, self.owner, self.product = slug, client, owner_client, product

    def a(self, path):
        return f"/api/storefront/admin{path}"


@pytest.fixture()
def shops(db, make_tenant):
    out = {}
    for slug, (name, theme, layout, delivery, pickup) in SETUPS.items():
        c, _ = make_tenant(shop_name=name, username=f"own_{slug}")
        p = Product(client_id=c.id, name=f"Dolo 650 {slug}", brand="Micro", category="Fever", pack_size="15 tab",
                    selling_price=30.0, purchase_price=20.0, stock_qty=10, gst_percent=12, low_stock_threshold=3)
        db.add(p)
        db.flush()
        db.add(ProductBatch(client_id=c.id, product_id=p.id, batch_no="B1", expiry_date=date.today() + timedelta(days=300),
                            qty_received=10, qty_remaining=10, purchase_price=20.0))
        db.commit()
        oc = TestClient(app)
        assert oc.post("/api/auth/login", json={"username": f"own_{slug}", "password": PW}).status_code == 200
        s = Shop(slug, c, oc, p)
        r = oc.put(s.a("/config"), json={"theme": theme, "layout": layout, "delivery_enabled": delivery, "pickup_enabled": pickup,
                                         "store_name": name})
        assert r.status_code == 200, r.text
        assert oc.put(s.a(f"/products/{p.id}"), json={"is_listed": True}).status_code == 200
        out[slug] = s
    return out


def publish(shop, slug=None):
    if slug:
        assert shop.owner.put(shop.a("/subdomain"), json={"slug": slug}).status_code == 200
    r = shop.owner.post(shop.a("/publish"))
    assert r.status_code == 200, r.text


@pytest.fixture()
def live(shops):
    for slug, s in shops.items():
        publish(s, slug)
    return shops


def order_body(shop, qty=1, fulfilment="pickup", **kw):
    b = {"idempotency_key": key(), "items": [{"product_id": shop.product.id, "quantity": qty}], "fulfilment_type": fulfilment,
         "customer_name": "Ravi Kumar", "customer_phone": "9876543210", "delivery_address": "12 MG Road, Pune 411001",
         "delivery_pincode": "411001", "notes": "", "rx_acknowledged": False}
    b.update(kw)
    return b


# 1 / 2 / 10 / 11 ── resolution, themes, draft / publish / unpublish, bad hosts

def test_hostname_resolves_to_the_right_store_with_own_theme_and_layout(live):
    c = TestClient(app)
    for slug, (name, theme, layout, _d, _p) in SETUPS.items():
        r = c.get(pub(slug, "/home"))
        assert r.status_code == 200
        st = r.json()["store"]
        assert (st["store_name"], st["theme"], st["layout"]) == (name, theme, layout)


def test_unknown_and_unclaimed_hosts_fail_safely(live):
    c = TestClient(app)
    for host in ("nope.lvh.me", "lvh.me", "shop1.evil.com", "a.b.shop1.lvh.me"):
        r = c.get(f"http://{host}/api/storefront/public/home")
        assert r.status_code == 404 and r.json() == {"success": False, "error": "Store not found."}


def test_forwarded_host_header_is_ignored_by_default(live):
    r = TestClient(app).get(pub("shop1", "/home"), headers={"X-Forwarded-Host": "shop2.lvh.me"})
    assert r.json()["store"]["store_name"] == "Modern Green"


def test_draft_publish_unpublish(shops):
    s = shops["shop1"]
    assert s.owner.get(s.a("/config")).json()["status"] == "draft"
    assert TestClient(app).get(pub("shop1", "/home")).status_code == 404          # draft is not public
    publish(s, "shop1")
    assert TestClient(app).get(pub("shop1", "/home")).status_code == 200
    s.owner.put(s.a("/config"), json={"tagline": "Draft only"})                  # edit after publish: still the old snapshot
    assert TestClient(app).get(pub("shop1", "/home")).json()["store"]["tagline"] == ""
    assert s.owner.get(s.a("/config")).json()["has_unpublished_changes"] is True
    assert s.owner.post(s.a("/unpublish")).status_code == 200
    assert TestClient(app).get(pub("shop1", "/home")).status_code == 404


def test_publish_requires_valid_settings(shops):
    s = shops["shop1"]
    s.owner.put(s.a("/config"), json={"delivery_enabled": False, "pickup_enabled": False})
    assert s.owner.post(s.a("/publish")).status_code == 400


def test_slug_rules(shops):
    s = shops["shop1"]
    for bad in ("www", "a", "Has Space", "-x-", "api"):
        assert s.owner.put(s.a("/subdomain"), json={"slug": bad}).status_code == 400
    publish(s, "shop1")
    assert shops["shop2"].owner.put(shops["shop2"].a("/subdomain"), json={"slug": "shop1"}).status_code == 409


# 3 / 4 ── independent products, prices, no leaks

def test_catalogue_is_independent_opt_in_and_leaks_nothing(live, db):
    c = TestClient(app)
    p1 = c.get(pub("shop1", "/products")).json()["products"]
    assert [p["name"] for p in p1] == ["Dolo 650 shop1"]
    assert not ({"purchase_price", "stock_qty", "barcode", "supplier_id"} & set(p1[0]))
    hidden = Product(client_id=live["shop1"].client.id, name="Unlisted", selling_price=5, stock_qty=5)
    db.add(hidden); db.commit()
    assert "Unlisted" not in [p["name"] for p in c.get(pub("shop1", "/products")).json()["products"]]
    other = live["shop2"].product.id                                           # another shop's product id on shop1's host
    assert c.get(pub("shop1", f"/products/{other}")).status_code == 404


def test_prices_come_from_the_server(live):
    s = live["shop1"]
    r = TestClient(app).post(pub("shop1", "/cart/quote"), json={"items": [{"product_id": s.product.id, "quantity": 2, "unit_price": "1"}], "fulfilment_type": "pickup"})
    assert r.status_code == 200 and r.json()["totals"]["grand_total"] == "60.00"


# 7 ── offers

def test_offers_validated_and_expired_not_applied(live):
    s = live["shop1"]
    body = {"title": "10% off", "discount_type": "percent", "discount_value": "10", "applies_to": "all"}
    assert s.owner.post(s.a("/offers"), json=body).status_code == 200
    expired = dict(body, title="Old", discount_value="50", ends_on=(date.today() - timedelta(days=1)).isoformat())
    assert s.owner.post(s.a("/offers"), json=expired).status_code == 200
    assert s.owner.post(s.a("/offers"), json=dict(body, discount_value="150")).status_code == 400
    assert s.owner.post(s.a("/offers"), json=dict(body, applies_to="products", product_ids=[live["shop2"].product.id])).status_code == 400
    q = TestClient(app).post(pub("shop1", "/cart/quote"), json={"items": [{"product_id": s.product.id, "quantity": 1}], "fulfilment_type": "pickup"}).json()
    assert q["totals"]["discount_total"] == "3.00" and q["totals"]["grand_total"] == "27.00"
    assert TestClient(app).get(pub("shop2", "/home")).json()["offers"] == []     # other shop unaffected


# 6 / 14 ── order placement without payment, reservation, overselling, duplicates

def test_order_without_payment_and_reservation(live, db):
    s, c = live["shop1"], TestClient(app)
    r = c.post(pub("shop1", "/orders"), json=order_body(s, qty=4))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["order_number"].startswith("WEB-") and d["status"] == "placed" and d["created"] is True
    db.expire_all()
    assert db.get(Product, s.product.id).stock_qty == 10                         # nothing deducted yet
    assert c.get(pub("shop1", "/products")).json()["products"][0]["max_qty"] == 6   # 10 - 4 reserved


def test_overselling_blocked(live):
    s, c = live["shop1"], TestClient(app)
    assert c.post(pub("shop1", "/orders"), json=order_body(s, qty=8)).status_code == 200
    r = c.post(pub("shop1", "/orders"), json=order_body(s, qty=3))
    assert r.status_code == 409 and "Only 2" in r.json()["error"]


def test_duplicate_request_returns_same_order(live, db):
    s, c = live["shop1"], TestClient(app)
    body = order_body(s, qty=2)
    a, b = c.post(pub("shop1", "/orders"), json=body).json(), c.post(pub("shop1", "/orders"), json=body).json()
    assert a["order_number"] == b["order_number"] and a["token"] == b["token"] and b["created"] is False
    assert db.query(StorefrontOrder).count() == 1


def test_fulfilment_rules_per_store(live):
    c = TestClient(app)
    assert c.post(pub("shop2", "/orders"), json=order_body(live["shop2"], fulfilment="pickup")).status_code == 409
    assert c.post(pub("shop2", "/orders"), json=order_body(live["shop2"], fulfilment="delivery")).status_code == 200
    assert c.post(pub("shop3", "/orders"), json=order_body(live["shop3"], fulfilment="delivery")).status_code == 409
    assert c.post(pub("shop3", "/orders"), json=order_body(live["shop3"], fulfilment="pickup")).status_code == 200
    assert c.post(pub("shop1", "/orders"), json=order_body(live["shop1"], fulfilment="delivery", delivery_address="x")).status_code == 400


def test_prescription_products_enquiry_only_by_default(live):
    s, c = live["shop1"], TestClient(app)
    s.owner.put(s.a(f"/products/{s.product.id}"), json={"requires_prescription": True})
    assert c.post(pub("shop1", "/orders"), json=order_body(s)).status_code == 409
    s.owner.put(s.a("/config"), json={"allow_rx_orders": True}); s.owner.post(s.a("/publish"))
    assert c.post(pub("shop1", "/orders"), json=order_body(s)).status_code == 400            # needs acknowledgement
    assert c.post(pub("shop1", "/orders"), json=order_body(s, rx_acknowledged=True)).status_code == 200


# 7 / ─ tracking & isolation

def test_tracking_needs_token_and_is_tenant_isolated(live):
    s, c = live["shop1"], TestClient(app)
    d = c.post(pub("shop1", "/orders"), json=order_body(s)).json()
    ok = c.post(pub("shop1", "/orders/track"), json={"order_number": d["order_number"], "token": d["token"]})
    assert ok.status_code == 200 and "delivery_address" not in json.dumps(ok.json()) and ok.json()["order"]["phone_masked"].endswith("10")
    assert c.post(pub("shop1", "/orders/track"), json={"order_number": d["order_number"], "token": "x" * 40}).status_code == 404
    assert c.post(pub("shop2", "/orders/track"), json={"order_number": d["order_number"], "token": d["token"]}).status_code == 404


def test_owner_sees_only_own_orders_and_cannot_touch_others(live):
    c = TestClient(app)
    c.post(pub("shop1", "/orders"), json=order_body(live["shop1"]))
    oid = live["shop1"].owner.get(live["shop1"].a("/orders")).json()["orders"][0]["id"]
    assert live["shop2"].owner.get(live["shop2"].a("/orders")).json()["orders"] == []
    assert live["shop2"].owner.get(live["shop2"].a(f"/orders/{oid}")).status_code == 404
    assert live["shop2"].owner.post(live["shop2"].a(f"/orders/{oid}/status"), json={"status": "confirmed"}).status_code == 404
    assert TestClient(app).get("/api/storefront/admin/config").status_code in (401, 403)   # no login


# 5 / 6 ── status machine, convert to bill, existing billing

def test_status_machine_and_convert_deducts_once(live, db):
    s, c = live["shop1"], TestClient(app)
    c.post(pub("shop1", "/orders"), json=order_body(s, qty=3))
    oid = s.owner.get(s.a("/orders")).json()["orders"][0]["id"]
    assert s.owner.post(s.a(f"/orders/{oid}/convert"), json={}).status_code == 409           # must confirm first
    assert s.owner.post(s.a(f"/orders/{oid}/status"), json={"status": "ready"}).status_code == 409   # invalid jump
    assert s.owner.post(s.a(f"/orders/{oid}/status"), json={"status": "confirmed"}).status_code == 200
    r1 = s.owner.post(s.a(f"/orders/{oid}/convert"), json={"payment_mode": "Cash"})
    r2 = s.owner.post(s.a(f"/orders/{oid}/convert"), json={"payment_mode": "Cash"})          # retry
    assert r1.status_code == 200 and r1.json()["created"] is True and r2.json()["created"] is False
    assert r1.json()["invoice_no"] == r2.json()["invoice_no"]
    db.expire_all()
    assert db.get(Product, s.product.id).stock_qty == 7                                     # deducted exactly once
    assert db.query(ProductBatch).filter_by(product_id=s.product.id).one().qty_remaining == 7
    assert db.query(Sale).filter_by(client_id=s.client.id).count() == 1
    assert s.owner.post(s.a(f"/orders/{oid}/status"), json={"status": "cancelled"}).status_code == 409   # completed is final


def test_reject_and_cancel_release_reservation(live):
    s, c = live["shop1"], TestClient(app)
    d = c.post(pub("shop1", "/orders"), json=order_body(s, qty=9)).json()
    oid = s.owner.get(s.a("/orders")).json()["orders"][0]["id"]
    assert c.get(pub("shop1", "/products")).json()["products"][0]["availability"] == "low_stock"
    s.owner.post(s.a(f"/orders/{oid}/status"), json={"status": "rejected", "note": "Out of stock"})
    assert c.get(pub("shop1", "/products")).json()["products"][0]["max_qty"] == 10
    assert c.post(pub("shop1", "/orders/cancel"), json={"order_number": d["order_number"], "token": d["token"]}).status_code == 409


def test_existing_billing_unchanged(live, db):
    s = live["shop1"]
    r = s.owner.post("/api/sales", json={"items": [{"product_id": s.product.id, "quantity": 2}], "payment_mode": "Cash"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(Product, s.product.id).stock_qty == 8


# 10 ── uploads, domains, no payment surface

def test_upload_checks_real_bytes(live):
    s = live["shop1"]
    assert s.owner.post(s.a("/assets"), json={"kind": "logo", "data_base64": PNG}).status_code == 200
    svg = base64.b64encode(b"<svg onload=alert(1)></svg>").decode()
    assert s.owner.post(s.a("/assets"), json={"kind": "logo", "data_base64": svg}).status_code == 400
    big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 700_000).decode()
    assert s.owner.post(s.a("/assets"), json={"kind": "banner", "data_base64": big}).status_code in (400, 422)


def test_asset_not_served_across_tenants(live):
    s1, s2 = live["shop1"], live["shop2"]
    aid = s1.owner.post(s1.a("/assets"), json={"kind": "logo", "data_base64": PNG}).json()["asset"]["id"]
    assert s2.owner.get(s2.a(f"/assets/{aid}")).status_code == 404
    assert s2.owner.put(s2.a("/config"), json={"logo_asset_id": aid}).status_code == 400
    s1.owner.put(s1.a("/config"), json={"logo_asset_id": aid}); s1.owner.post(s1.a("/publish"))
    assert TestClient(app).get(pub("shop1", f"/asset/{aid}")).headers["content-type"] == "image/png"
    assert TestClient(app).get(pub("shop2", f"/asset/{aid}")).status_code == 404


def test_custom_domain_inactive_until_activated(live, db):
    s = live["shop1"]
    assert s.owner.post(s.a("/custom-domain"), json={"hostname": "www.mystore.in"}).status_code == 200
    assert live["shop2"].owner.post(live["shop2"].a("/custom-domain"), json={"hostname": "www.mystore.in"}).status_code == 409
    assert TestClient(app).get("http://www.mystore.in/api/storefront/public/home").status_code == 404
    d = db.query(StorefrontDomain).filter_by(hostname="www.mystore.in").one()
    d.status = "active"; db.commit()
    assert TestClient(app).get("http://www.mystore.in/api/storefront/public/home").json()["store"]["store_name"] == "Modern Green"


def test_no_payment_surface_in_storefront_routes():
    paths = [p for p in app.openapi()["paths"] if p.startswith("/api/storefront") or p.startswith("/api/superadmin/storefront")]
    assert paths and not any(w in p.lower() for p in paths for w in ("pay", "razorpay", "stripe", "upi", "webhook"))


def test_product_photo_and_home_sections(live):
    s, c = live["shop1"], TestClient(app)
    r = s.owner.post(s.a(f"/products/{s.product.id}/image"), json={"data_base64": PNG})
    assert r.status_code == 200, r.text
    home = c.get(pub("shop1", "/home")).json()
    url = home["trending"][0]["image_url"]
    assert url and home["categories"][0]["image_url"] == url and home["category_rows"][0]["products"]
    assert c.get("http://shop1.lvh.me" + url).headers["content-type"] == "image/png"
    assert TestClient(app).get("http://shop2.lvh.me" + url).status_code == 404          # other shop cannot read it
    assert s.owner.post(s.a(f"/products/{live['shop2'].product.id}/image"), json={"data_base64": PNG}).status_code == 404
    svg = base64.b64encode(b"<svg></svg>").decode()
    assert s.owner.post(s.a(f"/products/{s.product.id}/image"), json={"data_base64": svg}).status_code == 400
    s.owner.put(s.a(f"/products/{s.product.id}"), json={"is_listed": False})            # unlisted -> photo no longer public
    assert TestClient(app).get("http://shop1.lvh.me" + url).status_code == 404
    assert s.owner.delete(s.a(f"/products/{s.product.id}/image")).status_code == 200


def test_offer_shows_discount_pct_on_product(live):
    s = live["shop1"]
    s.owner.post(s.a("/offers"), json={"title": "10% off", "discount_type": "percent", "discount_value": "10", "applies_to": "all"})
    p = TestClient(app).get(pub("shop1", "/home")).json()["deals"][0]
    assert p["discount_pct"] == 10 and p["offer_price"] == "27.00"


def test_whatsapp_link_uses_store_number_and_server_prices(live):
    s = live["shop1"]
    r = TestClient(app).post(pub("shop1", "/whatsapp-link"), json={"items": [{"product_id": s.product.id, "quantity": 2}]})
    assert r.status_code == 200 and r.json()["url"].startswith("https://wa.me/91")
    assert "Rs%2060.00" in r.json()["url"] or "60.00" in r.json()["url"]


def test_banner_and_about_switches_are_published_settings(live):
    s = live["shop1"]
    st = TestClient(app).get(pub("shop1", "/home")).json()["store"]
    assert st["show_banner"] is True and st["show_about"] is True               # defaults (also for sites saved before these existed)
    assert s.owner.put(s.a("/config"), json={"show_banner": False, "show_about": False, "description": "Family pharmacy"}).status_code == 200
    assert TestClient(app).get(pub("shop1", "/home")).json()["store"]["show_banner"] is True   # draft only until published
    assert s.owner.post(s.a("/publish")).status_code == 200
    st = TestClient(app).get(pub("shop1", "/home")).json()["store"]
    assert st["show_banner"] is False and st["show_about"] is False
    assert s.owner.put(s.a("/config"), json={"show_banner": "no"}).status_code == 400          # must be a real boolean


def test_asset_bytes_are_served_as_bytes(live):
    """PostgreSQL returns bytea as memoryview; the response must still be built from real bytes."""
    s = live["shop1"]
    aid = s.owner.post(s.a("/assets"), json={"kind": "logo", "data_base64": PNG}).json()["asset"]["id"]
    r = s.owner.get(s.a(f"/assets/{aid}"))
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")


# D38 ── one shared website, several branches: the customer picks a branch, availability is that branch's only

def _second_branch(db, s):
    from app.models.platform import Client
    db.get(Client, s.client.id).max_branches = 3
    db.commit()
    r = s.owner.post("/api/branches", json={"name": "Civil Lines", "code": "CIV", "address": "5 Civil Lines"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_branch_list_is_public_and_per_store(live, db):
    s1, s2, c = live["shop1"], live["shop2"], TestClient(app)
    civil = _second_branch(db, s1)
    j = c.get(pub("shop1", "/branches")).json()
    assert [b["name"] for b in j["branches"]] == ["Main Store", "Civil Lines"] and j["default_branch_id"] != civil
    assert set(j["branches"][1]) == {"id", "name", "address", "phone"}      # nothing else is exposed
    assert [b["name"] for b in c.get(pub("shop2", "/branches")).json()["branches"]] == ["Main Store"]


def test_availability_reservation_and_order_follow_the_chosen_branch(live, db):
    s, c = live["shop1"], TestClient(app)
    civil = _second_branch(db, s)
    main = db.query(__import__("app.models.branch", fromlist=["Branch"]).Branch).filter_by(client_id=s.client.id, is_default=True).one().id
    qty = lambda b: c.get(pub("shop1", f"/products?branch={b}")).json()["products"][0]["max_qty"]
    assert qty(main) == 10 and qty(civil) == 0                                  # all 10 units are in Main
    assert s.owner.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": s.product.id, "quantity": 4}).status_code == 200
    assert qty(main) == 6 and qty(civil) == 4 and c.get(pub("shop1", "/products")).json()["products"][0]["max_qty"] == 6   # no ?branch = default branch
    r = c.post(pub("shop1", "/orders"), json=order_body(s, qty=5, branch_id=civil))
    assert r.status_code == 409 and "Only 4" in r.json()["error"]
    r = c.post(pub("shop1", "/orders"), json=order_body(s, qty=3, branch_id=civil))
    assert r.status_code == 200, r.text
    assert db.query(StorefrontOrder).one().branch_id == civil
    assert qty(civil) == 1 and qty(main) == 6                                    # the reservation hit Civil only
    tracked = c.post(pub("shop1", "/orders/track"), json={"order_number": r.json()["order_number"], "token": r.json()["token"]}).json()["order"]
    assert tracked["branch"]["name"] == "Civil Lines"


def test_foreign_or_inactive_branch_is_a_plain_404(live, db):
    s1, s2, c = live["shop1"], live["shop2"], TestClient(app)
    other = db.query(__import__("app.models.branch", fromlist=["Branch"]).Branch).filter_by(client_id=s2.client.id).one().id
    assert c.get(pub("shop1", f"/products?branch={other}")).status_code == 404
    assert c.get(pub("shop1", "/home?branch=999999")).status_code == 404
    assert c.post(pub("shop1", "/orders"), json=order_body(s1, branch_id=other)).status_code == 404
    civil = _second_branch(db, s1)
    s1.owner.post(f"/api/branches/{civil}/deactivate")
    assert c.get(pub("shop1", f"/products?branch={civil}")).status_code == 404
    assert db.query(StorefrontOrder).count() == 0
