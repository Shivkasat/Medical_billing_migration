"""Smoke tests for the ported models."""
from sqlalchemy.orm import configure_mappers

from app.database import Base

# Derived from the ORIGINAL Flask model files (__tablename__ values) — 24 tables + `manufacturers` (Config B1, migration 0003) + `customers` + `doctors` (D34, migration 0004) = 27, + later tables; `expenses` (migration 0023) added in Local-First S0.
EXPECTED_TABLES = set("broadcasts,clients,customers,doctors,draft_bills,manufacturers,payments,permissions,platform_audit_logs,product_batches,products,purchase_returns,purchases,return_handoffs,role_permissions,roles,sale_items,sale_payments,sales,sales_executives,shop_settings,subscription_plans,super_admins,suppliers,support_handoffs,tenant_audit_logs,tenant_users,whatsapp_connections,whatsapp_messages,storefront_configs,storefront_domains,storefront_assets,storefront_products,storefront_offers,storefront_orders,storefront_order_items,storefront_order_events,customer_contacts,notification_logs,reminder_settings,reminder_rules,reminder_campaigns,reminder_recipients,product_categories,purchase_bills,purchase_payments,branches,user_branches,branch_stock,stock_transfers,website_versions,website_packages,website_builds,website_files,website_publications,website_publish_events,website_build_env,expenses".split(","))


def test_mappers_configure():
    # Fails loudly on any broken relationship() / back_populates.
    configure_mappers()


def test_all_expected_tables_registered():
    registered = {t.name for t in Base.metadata.sorted_tables}
    assert registered == EXPECTED_TABLES


def test_permission_seed_is_idempotent():
    from app.database import SessionLocal
    from app.models.tenant import Permission

    with SessionLocal() as db:
        Permission.seed_defaults(db)
        first = db.query(Permission).count()
        Permission.seed_defaults(db)
        second = db.query(Permission).count()
    assert first > 0
    assert first == second
