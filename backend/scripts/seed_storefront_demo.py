"""
DEV ONLY: create three synthetic demo shops with real rows (tenants, products, batches, offers) and publish them.
  shop1 Modern Green / Product Grid / delivery+pickup   shop2 Professional Blue / Category First / delivery only
  shop3 Minimal White / Offers First / pickup only      owners: demo_shop1 / demo_shop2 / demo_shop3, password below.
Run from backend/:   python -m scripts.seed_storefront_demo
Refuses to run when APP_ENV=production. Safe to re-run (skips shops that already exist).
"""
import json
import os
import sys
from datetime import date, timedelta

from app.config import settings
from app.core.provisioning import create_client_with_owner, default_trial_expiry
from app.database import SessionLocal
from app.models.business import Product, ProductBatch
from app.models.platform import Client, SubscriptionPlan
from app.models.storefront import StorefrontConfig, StorefrontDomain, StorefrontOffer, StorefrontProduct
from app.models.tenant import Permission, TenantUser
from app.core.storefront_host import subdomain_hostname
from app.core.storefront_settings import with_defaults

PASSWORD = "demo-pass-12345"
SHOPS = [
    ("shop1", "Green Cross Medical", "modern_green", "product_grid", True, True),
    ("shop2", "BlueCare Pharmacy", "professional_blue", "category_first", True, False),
    ("shop3", "Minimal Chemist", "minimal_white", "offers_first", False, True),
]
CATALOGUE = [("Paracetamol 500mg", "Cipla", "Fever & Pain", "10 tab", 25.0, 15.0, 100, 12), ("Cetirizine 10mg", "Dr Reddy", "Allergy", "10 tab", 30.0, 18.0, 60, 12),
             ("ORS Powder", "FDC", "Hydration", "21 g", 22.0, 14.0, 8, 5), ("Vitamin C 500", "Abbott", "Vitamins", "15 tab", 90.0, 55.0, 40, 12),
             ("Cough Syrup 100ml", "Dabur", "Cough & Cold", "100 ml", 85.0, 50.0, 25, 12), ("Antiseptic Liquid", "Dettol", "First Aid", "250 ml", 120.0, 80.0, 30, 18)]


def main() -> None:
    if os.environ.get("APP_ENV", "").strip().lower() == "production":
        sys.exit("Refusing to seed demo data in production.")
    with SessionLocal() as db:
        Permission.seed_defaults(db)
        plan = db.query(SubscriptionPlan).first()
        if not plan:
            sys.exit("No subscription plan found. Run the normal seed first (python -m scripts.seed).")
        for slug, name, theme, layout, delivery, pickup in SHOPS:
            if db.query(StorefrontConfig).filter_by(slug=slug).first():
                print(f"{slug}: exists, skipped"); continue
            c = create_client_with_owner(db, shop_name=name, owner_name=f"{name} Owner", mobile="9876500000", email=None, address=f"1 Demo Road, {name}",
                                         gst_number=None, plan_id=plan.id, subscription_expiry=default_trial_expiry(), username=f"demo_{slug}",
                                         password=PASSWORD, is_trial=True, created_by_type="super_admin", created_by_id=1)
            for pname, brand, cat, pack, sp, pp, qty, gst in CATALOGUE:
                p = Product(client_id=c.id, name=pname, brand=brand, category=cat, pack_size=pack, selling_price=sp, purchase_price=pp, stock_qty=qty, gst_percent=gst, low_stock_threshold=10)
                db.add(p); db.flush()
                db.add(ProductBatch(client_id=c.id, product_id=p.id, batch_no="DEMO1", expiry_date=date.today() + timedelta(days=400), qty_received=qty, qty_remaining=qty, purchase_price=pp))
                db.add(StorefrontProduct(client_id=c.id, product_id=p.id, is_listed=True, requires_prescription=False))
            db.add(StorefrontOffer(client_id=c.id, title="10% off vitamins", description="This week only", discount_type="percent", discount_value=10,
                                   applies_to="categories", product_ids="[]", categories=json.dumps(["Vitamins"]), is_active=True))
            s = with_defaults({"store_name": name, "tagline": "Medicines delivered with care", "theme": theme, "layout": layout, "delivery_enabled": delivery,
                               "pickup_enabled": pickup, "phone": "9876500000", "whatsapp_number": "919876500000", "address": f"1 Demo Road, {name}",
                               "primary_color": {"modern_green": "#198754", "professional_blue": "#0d6efd", "minimal_white": "#212529"}[theme],
                               "accent_color": {"modern_green": "#ffc107", "professional_blue": "#20c997", "minimal_white": "#6c757d"}[theme]})
            from datetime import datetime, timezone
            db.add(StorefrontConfig(client_id=c.id, slug=slug, status="published", draft_settings=json.dumps(s), published_settings=json.dumps(s), published_at=datetime.now(timezone.utc)))
            db.add(StorefrontDomain(client_id=c.id, hostname=subdomain_hostname(slug), kind="subdomain", status="active"))
            db.commit()
            print(f"{slug}: created  ->  http://{subdomain_hostname(slug)}:{settings.storefront_public_port or 80}   owner login: demo_{slug} / {PASSWORD}")


if __name__ == "__main__":
    main()
