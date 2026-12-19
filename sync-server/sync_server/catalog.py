"""Event catalogue v1 (the contract with S5c): which event types exist, which entity group (= policy switch) and which D9 category each belongs to.

The CATEGORY IS DERIVED HERE from event_type; a device cannot claim a category. Event types of local-only or cloud-only tables do not exist here:
they are refused (`not_syncable` for the known local/cloud tables, `unknown_event_type` otherwise). Adding an event type later is backward compatible.
"""
from __future__ import annotations

import re

LEDGER, MASTER = "synced-ledger", "synced-master"
# S5d: 2 adds OPTIONAL fields to master upserts / deletes (base_version, base, changed). Versions are only ever ADDED; a version listed here stays accepted for ever.
EVENT_SCHEMA_VERSIONS = (1, 2, 3)

# entity group -> (category, event types, DATA_CATEGORIES.md tables it carries)
_GROUPS: dict[str, tuple[str, tuple[str, ...], str]] = {
    # ---- synced-ledger (D9): immutable facts, never merged
    "sales":             (LEDGER, ("sale.created", "sale.refunded", "sale.payment_added", "sale.corrected"), "sales, sale_items, sale_payments"),
    "purchases":         (LEDGER, ("purchase.bill_created", "purchase.line_created", "purchase.payment_added", "purchase.corrected"), "purchase_bills, purchases, purchase_payments"),
    "purchase_returns":  (LEDGER, ("purchase_return.created",), "purchase_returns"),
    "stock_transfers":   (LEDGER, ("stock_transfer.created",), "stock_transfers"),
    "expenses":          (LEDGER, ("expense.created", "expense.voided"), "expenses"),
    "stock_adjustments": (LEDGER, ("stock.adjusted",), "inventory_movements that belong to no document (opening balance, manual adjustment)"),
    # ---- synced-master (D9): per-field merge, deletes are tombstones
    "products":          (MASTER, ("product.upserted", "product.deleted"), "products"),
    "product_batches":   (MASTER, ("product_batch.upserted", "product_batch.deleted"), "product_batches (identity only)"),
    "product_categories": (MASTER, ("product_category.upserted", "product_category.deleted"), "product_categories"),
    "customers":         (MASTER, ("customer.upserted", "customer.deleted"), "customers"),
    "customer_contacts": (MASTER, ("customer_contact.upserted", "customer_contact.deleted"), "customer_contacts"),
    "doctors":           (MASTER, ("doctor.upserted", "doctor.deleted"), "doctors"),
    "manufacturers":     (MASTER, ("manufacturer.upserted", "manufacturer.deleted"), "manufacturers"),
    "suppliers":         (MASTER, ("supplier.upserted", "supplier.deleted"), "suppliers"),
    "branches":          (MASTER, ("branch.upserted",), "branches (never deleted, only deactivated)"),
    "shop_settings":     (MASTER, ("shop_setting.changed",), "shop_settings (3 allow-listed keys)"),
}

GROUPS: dict[str, str] = {g: v[0] for g, v in _GROUPS.items()}                     # group -> category
GROUP_TABLES: dict[str, str] = {g: v[2] for g, v in _GROUPS.items()}
EVENT_TYPES: dict[str, tuple[str, str]] = {t: (g, v[0]) for g, v in _GROUPS.items() for t in v[1]}     # event_type -> (group, category)
DEFAULT_POLICY: dict[str, bool] = {g: True for g in _GROUPS}                      # D9: everything of the two synced categories is on

# event-type prefixes of things that are deliberately NOT synced (local-only / cloud-only tables, DATA_CATEGORIES.md): a clear code instead of "unknown"
NOT_SYNCABLE_PREFIXES = ("draft_bill", "branch_stock", "tenant_user", "user", "role", "permission", "audit", "reminder", "notification", "client", "subscription",
                         "storefront", "website", "whatsapp", "super_admin", "sales_executive", "broadcast", "payment_subscription")

EVENT_TYPE_RE = re.compile(r"^[a-z][a-z_]*\.[a-z_]+$")

MOVEMENT_REASONS = ("sale", "purchase", "refund", "purchase_return", "adjustment", "transfer", "opening")      # = app/models/sync.py MOVEMENT_REASONS
# derived caches: stock and money are NEVER copied between devices (D4, DATA_CATEGORIES.md section 4); an event that carries one is refused
FORBIDDEN_KEYS = frozenset({"stock_qty", "qty_remaining", "latest_batch_no", "latest_expiry_date", "branch_stock", "branch_qty", "amount_paid", "profit"})
INTEGER_ID_KEYS = frozenset({"product_id", "batch_id", "branch_id", "id", "client_id"})                       # inside `movements` only: integer ids are per device and must never travel


def classify(event_type: str) -> tuple[str, str] | str:
    """(group, category) for a known event type, otherwise the rejection code."""
    hit = EVENT_TYPES.get(event_type)
    if hit:
        return hit
    head = event_type.split(".", 1)[0]
    if any(head == p or head.startswith(p + "_") for p in NOT_SYNCABLE_PREFIXES):
        return "not_syncable"
    return "unknown_event_type"
