"""Category master list + website category pictures (NOT RUN YET - written for the next session)."""
import base64

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.business import Product
from app.models.storefront import StorefrontProduct

PW = "correct-horse-battery"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()


@pytest.fixture()
def two(db, make_tenant):
    out = []
    for i in (1, 2):
        c, _ = make_tenant(shop_name=f"Cat Shop {i}", username=f"cat_own{i}")
        oc = TestClient(app)
        assert oc.post("/api/auth/login", json={"username": f"cat_own{i}", "password": PW}).status_code == 200
        out.append((c, oc))
    return out


def _prod(db, client_id, name, category):
    p = Product(client_id=client_id, name=name, category=category, selling_price=10.0, purchase_price=5.0, stock_qty=5)
    db.add(p); db.commit()
    return p


def test_create_list_merges_existing_medicine_categories(db, two):
    (c1, o1), (_c2, o2) = two
    _prod(db, c1.id, "Dettol", "First Aid")
    assert o1.post("/api/categories", json={"name": "  Fever   & Pain "}).json()["category"]["name"] == "Fever & Pain"
    again = o1.post("/api/categories", json={"name": "fever & pain"}).json()
    assert again["created"] is False                                             # case-insensitive, no duplicate
    cats = {c["name"]: c for c in o1.get("/api/categories").json()["categories"]}
    assert cats["First Aid"]["id"] is None and cats["First Aid"]["count"] == 1   # used by a medicine, not yet in the list
    assert cats["Fever & Pain"]["id"] is not None
    assert o2.get("/api/categories").json()["categories"] == []                  # other shop sees nothing


def test_rename_updates_medicines_and_delete_is_blocked_while_used(db, two):
    (c1, o1), (_c2, o2) = two
    cid = o1.post("/api/categories", json={"name": "Allergy"}).json()["category"]["id"]
    p = _prod(db, c1.id, "Cetirizine", "Allergy")
    assert o1.put(f"/api/categories/{cid}", json={"name": "Anti Allergy"}).status_code == 200
    db.expire_all()
    assert db.get(Product, p.id).category == "Anti Allergy"
    assert o1.delete(f"/api/categories/{cid}").status_code == 409
    assert o2.put(f"/api/categories/{cid}", json={"name": "X"}).status_code == 404   # not another shop's category
    db.get(Product, p.id).category = ""; db.commit()
    assert o1.delete(f"/api/categories/{cid}").status_code == 200


def test_website_category_picture_wins_over_product_photo(db, two):
    (c1, o1), _ = two
    p = _prod(db, c1.id, "Dettol", "First Aid")
    base = "/api/storefront/admin"
    o1.get(f"{base}/config")
    assert o1.put(f"{base}/products/{p.id}", json={"is_listed": True}).status_code == 200
    rows = o1.get(f"{base}/categories").json()["categories"]
    assert [r["name"] for r in rows] == ["First Aid"]                            # medicine-only category is listed too
    r = o1.put(f"{base}/categories/image", json={"name": "First Aid", "data_base64": PNG})
    assert r.status_code == 200 and r.json()["image_url"]
    assert o1.put(f"{base}/categories/image", json={"name": "Nope", "data_base64": PNG}).status_code == 404
    assert o1.put(f"{base}/categories/image", json={"name": "First Aid", "data_base64": base64.b64encode(b"<svg/>").decode()}).status_code == 400
    # the config tab's logo/banner list must not contain category pictures
    assert o1.get(f"{base}/config").json()["assets"] == []
    assert o1.put(f"{base}/categories/image", json={"name": "First Aid", "data_base64": None}).json()["image_url"] is None


def test_contact_email_prefill_endpoint(db, two):
    (_c1, o1), (_c2, o2) = two
    assert o1.put("/api/email/contacts", json={"phone": "9876543210", "email": "a@b.com"}).status_code == 200
    assert o1.get("/api/email/contact?phone=9876543210").json()["email"] == "a@b.com"
    assert o2.get("/api/email/contact?phone=9876543210").json()["email"] == ""   # per shop


def test_hidden_category_disappears_from_website_navigation(db, two):
    (c1, o1), _ = two
    p = _prod(db, c1.id, "Dettol", "First Aid")
    q = _prod(db, c1.id, "ORS", "Hydration")
    base = "/api/storefront/admin"
    o1.get(f"{base}/config")
    for pr in (p, q):
        assert o1.put(f"{base}/products/{pr.id}", json={"is_listed": True}).status_code == 200
    names = lambda: [c["name"] for c in o1.get(f"{base}/preview/home").json()["categories"]]
    assert names() == ["First Aid", "Hydration"]
    assert o1.put(f"{base}/categories/visibility", json={"name": "first aid", "show": False}).status_code == 200
    assert names() == ["Hydration"]
    assert [r["name"] for r in o1.get(f"{base}/preview/home").json()["category_rows"]] == ["Hydration"]
    row = {r["name"]: r for r in o1.get(f"{base}/categories").json()["categories"]}["First Aid"]
    assert row["show_on_website"] is False                                            # still listed in the owner's tab
    assert o1.put(f"{base}/categories/visibility", json={"name": "Nope", "show": False}).status_code == 404
    assert o1.put(f"{base}/categories/visibility", json={"name": "First Aid", "show": True}).status_code == 200
    assert names() == ["First Aid", "Hydration"]
