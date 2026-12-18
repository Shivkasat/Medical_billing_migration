"""Smoke tests for the ported models."""
from sqlalchemy.orm import configure_mappers

from app.database import Base

# Derived from the ORIGINAL Flask model files (__tablename__ values) — 24 tables + `manufacturers` (Config B1, migration 0003) + `customers` + `doctors` (D34, migration 0004) = 27, + later tables; `expenses` (migration 0023) added in Local-First S0.
EXPECTED_TABLES = set("branch_stock,branches,broadcasts,cash_closings,clients,customer_contacts,customers,device_info,device_sessions,doctors,draft_bills,expenses,gmail_authorizations,gmail_connections,gmail_policies,gmail_submissions,idempotency_keys,inventory_movements,manufacturers,notification_logs,numbering_counters,payments,permissions,platform_audit_logs,product_batches,product_categories,products,purchase_bills,purchase_payments,purchase_returns,purchases,reminder_campaigns,reminder_recipients,reminder_rules,reminder_settings,return_handoffs,role_permissions,roles,sale_items,sale_payments,sales,sales_executives,scanner_audit_logs,scanner_barcode_mappings,scanner_configs,scanner_counters,scanner_devices,scanner_pairing_sessions,scanner_scan_events,shop_settings,stock_transfers,storefront_assets,storefront_configs,storefront_domains,storefront_offers,storefront_order_events,storefront_order_items,storefront_orders,storefront_products,subscription_plans,super_admins,supplier_orders,suppliers,support_handoffs,sync_conflicts,sync_inbox,sync_log,sync_merge,sync_outbox,sync_state,tenant_audit_logs,tenant_users,tombstones,user_branches,website_build_env,website_builds,website_files,website_packages,website_publications,website_publish_events,website_versions,whatsapp_connections,whatsapp_messages".split(","))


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
