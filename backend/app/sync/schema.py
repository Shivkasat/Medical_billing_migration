"""What travels and how a row becomes JSON and back (contract: sync-server/docs/API_CONTRACT.md).

Generic by design: the columns come from the real SQLAlchemy tables, foreign keys to synced tables become `<name>_uuid` (the other device has other integer ids),
foreign keys to anything else (clients, storefront assets) and user ids (`created_by`) are dropped. Derived caches never travel (DATA_CATEGORIES section 4).
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import sqlalchemy as sa

from app.models.sync import SYNC_MASTER_TABLES, SYNC_TABLES

EVENT_SCHEMA_VERSION = 1

# derived or per-device columns that are NEVER sent (stock counters, paid amounts, status, profit are recomputed by the receiver)
NEVER_SENT = {
    "products": {"stock_qty", "latest_batch_no", "latest_expiry_date"},
    "product_batches": {"qty_remaining"},
    "sales": {"amount_paid", "profit", "status"},
    "purchase_bills": {"amount_paid", "status"},
}
ALWAYS_SKIPPED = {"id", "client_id", "created_by", "device_id"}          # integer pk, tenant, user ids (users are local-only)
# columns that changing alone is NOT a change of the master row (the stock moved, nothing about the product did)
DERIVED_ONLY = {"stock_qty", "latest_batch_no", "latest_expiry_date", "qty_remaining", "row_version", "updated_at"}

# master table -> (policy group / event prefix); branches are never deleted
MASTERS = {
    "products": "product", "product_batches": "product_batch", "product_categories": "product_category", "customers": "customer", "customer_contacts": "customer_contact",
    "doctors": "doctor", "manufacturers": "manufacturer", "suppliers": "supplier", "branches": "branch",
}
assert set(MASTERS) == set(SYNC_MASTER_TABLES)
NO_DELETE = {"branches"}

# document tables: parent -> children (table, fk column on the child, key in the payload)
DOCS = {
    "sales": [("sale_items", "sale_id", "items"), ("sale_payments", "sale_id", "payments")],
    "purchase_bills": [("purchases", "bill_id", "lines"), ("purchase_payments", "bill_id", "payments")],
}
SIMPLE_DOCS = {"purchase_returns": "purchase_return.created", "stock_transfers": "stock_transfer.created", "expenses": "expense.created"}
# the tables whose rows an event creates, for "is this row part of a document event?"
CHILD_TABLES = {c[0]: (parent, c[1]) for parent, kids in DOCS.items() for c in kids}

_META = sa.MetaData()


def table_of(obj) -> str:
    return obj.__table__.name


def model_for(table: str):
    from app.database import Base
    for m in Base.registry.mappers:
        if m.local_table.name == table:
            return m.class_
    raise KeyError(table)


def fk_target(col: sa.Column) -> str | None:
    for fk in col.foreign_keys:
        return fk.column.table.name
    return None


def columns_for(table: str, *, skip_fk: str | None = None) -> list[sa.Column]:
    cls = model_for(table)
    out = []
    for c in cls.__table__.c:
        if c.name in ALWAYS_SKIPPED or c.name in NEVER_SENT.get(table, ()) or c.name == skip_fk or c.name == "sync_uuid":
            continue
        t = fk_target(c)
        if t is not None and t not in SYNC_TABLES:
            continue                                               # clients, storefront assets: not a synced identity
        out.append(c)
    return out


def uuid_key(col_name: str) -> str:
    return (col_name[:-3] if col_name.endswith("_id") else col_name) + "_uuid"


def to_json_value(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return str(v)


def from_json_value(col: sa.Column, v):
    if v is None:
        return None
    t = col.type
    if isinstance(t, sa.DateTime):
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    if isinstance(t, sa.Date):
        return date.fromisoformat(str(v)[:10])
    if isinstance(t, sa.Numeric) and not isinstance(t, sa.Float):
        return Decimal(str(v))
    if isinstance(t, sa.Float):
        return float(v)
    if isinstance(t, sa.Uuid):
        return uuid.UUID(str(v))
    return v


def parse_payload(text: str) -> dict:
    return json.loads(text)
