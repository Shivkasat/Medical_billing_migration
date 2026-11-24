"""Cloud Sync preparation (S5a, ADR D4). ADDITIVE ONLY: nothing here changes what any existing code reads or writes.

* `sync_uuid` on the 18 synced tables of DATA_CATEGORIES.md (9 ledger + 9 master; `shop_settings` is keyed by name and has none): a stable identity across devices,
  unique per shop. Integer primary keys stay. New rows get a random UUID from Python; migration 0025 gave every old row one.
* `device_id` on the 9 transactional tables: which device created the row (NULL until the device is registered, S5c).
* `updated_at` / `row_version` on the master tables that lacked them (per-field merge in S5c); `row_version` is bumped by `app.core.ledger` for any changed master row.
* New tables: device_info, sync_outbox, sync_inbox, sync_conflicts, sync_log, sync_state, tombstones, inventory_movements (the append-only stock ledger).
  inventory_movements keeps product / batch / branch ids WITHOUT foreign keys on purpose: history must survive the deletion of a master row (the delete is a tombstone).

Columns are added to the existing declarative classes at import time (one place, no edits to 18 model files). This module is imported at the end of app.models.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text, Uuid, event
from sqlalchemy.orm import attributes
from sqlalchemy.sql import func

from app.database import Base

SYNC_LEDGER_TABLES = ("stock_transfers", "expenses", "purchase_bills", "purchase_payments", "purchase_returns", "purchases", "sale_items", "sale_payments", "sales")
SYNC_MASTER_TABLES = ("branches", "customers", "doctors", "manufacturers", "product_batches", "products", "suppliers", "product_categories", "customer_contacts")
SYNC_TABLES = SYNC_LEDGER_TABLES + SYNC_MASTER_TABLES
NEEDS_UPDATED_AT = tuple(t for t in SYNC_MASTER_TABLES if t != "customer_contacts")      # customer_contacts already has it
MOVEMENT_REASONS = ("sale", "purchase", "refund", "purchase_return", "adjustment", "transfer", "opening")

# S5d (migrations 0026 / 0027)
VOIDABLE_TABLES = ("sales", "purchase_bills", "expenses", "purchase_returns", "stock_transfers")      # ledger documents: voided, never physically deleted by sync (R7)
VOID_REASON_LEN = 120

PkBig = BigInteger().with_variant(Integer, "sqlite")          # SQLite only auto-increments INTEGER PRIMARY KEY


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _model_for_table(name: str):
    for mapper in Base.registry.mappers:
        if mapper.local_table.name == name:
            return mapper.class_
    raise RuntimeError(f"no model for table {name}")


def _add_columns() -> None:
    for name in SYNC_TABLES:
        cls = _model_for_table(name)
        if "sync_uuid" in cls.__table__.c:
            continue
        cls.sync_uuid = Column("sync_uuid", Uuid, nullable=False, default=uuid.uuid4)
    for name in SYNC_LEDGER_TABLES:
        cls = _model_for_table(name)
        if "device_id" not in cls.__table__.c:
            cls.device_id = Column("device_id", Uuid, nullable=True)
    for name in SYNC_MASTER_TABLES:
        cls = _model_for_table(name)
        if name in NEEDS_UPDATED_AT and "updated_at" not in cls.__table__.c:
            cls.updated_at = Column("updated_at", DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
        if "row_version" not in cls.__table__.c:
            cls.row_version = Column("row_version", Integer, nullable=False, default=1, server_default="1")
    sales = _model_for_table("sales")
    if "display_invoice_no" not in sales.__table__.c:            # S5d / 0026: the number that was PRINTED; `invoice_no` stays the internal unique key
        sales.display_invoice_no = Column("display_invoice_no", String(60), nullable=True)
        Index("ix_sales_display_invoice_no", sales.__table__.c.client_id, sales.display_invoice_no)
    for name in VOIDABLE_TABLES:                                 # S5d / 0027: a voided marker instead of a delete
        cls = _model_for_table(name)
        if "voided_at" not in cls.__table__.c:
            cls.voided_at = Column("voided_at", DateTime(timezone=True), nullable=True)
            cls.voided_by_device = Column("voided_by_device", Uuid, nullable=True)
            cls.void_reason = Column("void_reason", String(VOID_REASON_LEN), nullable=True)
    for name in SYNC_TABLES:                                    # indexes after every column exists
        t = _model_for_table(name).__table__
        if not any(i.name == f"uq_{name}_sync_uuid" for i in t.indexes):
            Index(f"uq_{name}_sync_uuid", t.c.client_id, t.c.sync_uuid, unique=True)


_add_columns()


class DeviceInfo(Base):
    """This install's identity for sync: one row. `device_code` is the short code the sync server assigns (S5b), used in document numbers."""
    __tablename__ = "device_info"
    id = Column(Integer, primary_key=True)
    device_id = Column(Uuid, nullable=False, unique=True, default=uuid.uuid4)
    device_code = Column(String(8), nullable=True)
    label = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())


class SyncOutbox(Base):
    """Domain events written in the SAME transaction as the business rows; pushed to the cloud later (S5c)."""
    __tablename__ = "sync_outbox"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    event_uuid = Column(Uuid, nullable=False, unique=True, default=uuid.uuid4)
    device_id = Column(Uuid, nullable=True)
    event_type = Column(String(60), nullable=False)
    entity_type = Column(String(40), nullable=True)
    entity_uuid = Column(Uuid, nullable=True)
    payload = Column(Text, nullable=False)                      # JSON; foreign keys inside are sync_uuids
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    pushed_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    last_error = Column(String(300), nullable=True)


class SyncInbox(Base):
    """Events received from other devices. `event_uuid` UNIQUE makes applying an event idempotent."""
    __tablename__ = "sync_inbox"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    event_uuid = Column(Uuid, nullable=False, unique=True)
    source_device_id = Column(Uuid, nullable=True)
    event_type = Column(String(60), nullable=False)
    payload = Column(Text, nullable=False)
    received_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    applied_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(12), nullable=False, default="received", server_default="received")     # received | applied | conflict | failed
    error = Column(String(300), nullable=True)


class SyncConflict(Base):
    __tablename__ = "sync_conflicts"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    entity_type = Column(String(40), nullable=False)
    entity_uuid = Column(Uuid, nullable=True)
    field = Column(String(60), nullable=True)
    local_value = Column(Text, nullable=True)
    remote_value = Column(Text, nullable=True)
    detected_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolution = Column(String(30), nullable=True)


class SyncLog(Base):
    __tablename__ = "sync_log"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    ts = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    level = Column(String(10), nullable=False, default="info", server_default="info")
    event = Column(String(60), nullable=False)
    detail = Column(Text, nullable=True)


class SyncState(Base):
    __tablename__ = "sync_state"
    key = Column(String(60), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())


class Tombstone(Base):
    """A deleted synced row: the delete travels as an event, the row is gone."""
    __tablename__ = "tombstones"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    entity_type = Column(String(40), nullable=False)
    entity_uuid = Column(Uuid, nullable=False)
    deleted_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    device_id = Column(Uuid, nullable=True)
    reason = Column(String(40), nullable=True)


class InventoryMovement(Base):
    """Append-only stock ledger. One row = a signed quantity for one (product, branch, batch-or-none). Sums reproduce the three counters:
    per product = products.stock_qty, per (product, branch) = branch_stock.qty, per batch = product_batches.qty_remaining."""
    __tablename__ = "inventory_movements"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    movement_uuid = Column(Uuid, nullable=False, unique=True, default=uuid.uuid4)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False)
    product_id = Column(Integer, nullable=False)
    batch_id = Column(Integer, nullable=True)                   # NULL = stock not tracked by a batch row
    branch_id = Column(Integer, nullable=True)
    qty_delta = Column(Integer, nullable=False)
    reason = Column(String(20), nullable=False)                 # MOVEMENT_REASONS
    source_type = Column(String(30), nullable=True)             # sale | refund | purchase | purchase_return | stock_transfer | sale_edit | purchase_edit | stock_edit | product | reconcile
    source_uuid = Column(Uuid, nullable=True)                   # sync_uuid of the document that caused it
    device_id = Column(Uuid, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    note = Column(String(120), nullable=True)
    __table_args__ = (
        CheckConstraint("qty_delta <> 0", name="ck_inventory_movements_nonzero"),
        CheckConstraint("reason IN ('sale','purchase','refund','purchase_return','adjustment','transfer','opening')", name="ck_inventory_movements_reason"),
        Index("ix_inventory_movements_product", "client_id", "product_id"),
        Index("ix_inventory_movements_batch", "batch_id"),
        Index("ix_inventory_movements_branch", "client_id", "product_id", "branch_id"),
        Index("ix_inventory_movements_source", "source_uuid"),
    )


class NumberingCounter(Base):
    """S5d / 0026: the last document number issued by THIS device for a day (`INV-<DEV>-YYYYMMDD-NNNN`, REF shares the sequence). Written in the same transaction as the
    sale, so a rolled-back bill burns no number and a crash never repeats one. The generator also looks at the highest number in `sales`, so a lost or restored counter
    row can never make it issue a number that already exists (core/numbering.py)."""
    __tablename__ = "numbering_counters"
    client_id = Column(Integer, ForeignKey("clients.id"), primary_key=True)
    scope = Column(String(12), primary_key=True)                # the device code
    day = Column(String(8), primary_key=True)                   # YYYYMMDD
    last_no = Column(Integer, nullable=False, default=0, server_default="0")
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())


class SyncMerge(Base):
    """S5d / 0027: one guided merge of a joining device (merge report -> owner approval -> publish). The report is JSON text."""
    __tablename__ = "sync_merge"
    id = Column(PkBig, primary_key=True, autoincrement=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    state = Column(String(16), nullable=False, default="reported", server_default="reported")     # reported | approved | publishing | published | cancelled | rolled_back
    report = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    approved_at = Column(DateTime(timezone=True), nullable=True)
    approved_by = Column(String(60), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    backup_ref = Column(String(300), nullable=True)
    note = Column(String(300), nullable=True)


# ───────────────────────── display number: immutable once issued ─────────────────────────
def _install_display_number_rules() -> None:
    Sale = _model_for_table("sales")

    @event.listens_for(Sale, "before_insert")
    def _display_default(mapper, connection, target):
        if not getattr(target, "display_invoice_no", None):
            target.display_invoice_no = display_of(target.invoice_no)

    @event.listens_for(Sale, "before_update")
    def _display_immutable(mapper, connection, target):
        h = attributes.get_history(target, "display_invoice_no")
        if h.has_changes() and h.deleted and h.deleted[0] not in (None, "") and h.added and h.added[0] != h.deleted[0]:
            raise ValueError("display_invoice_no is immutable once issued (D15.8)")


def display_of(invoice_no: str | None) -> str | None:
    """The printed number of an internal key: the `~xxxx` marker of S5c (unique-key only) is not part of it."""
    if not invoice_no:
        return invoice_no
    head, sep, tail = invoice_no.rpartition("~")
    return head if sep and len(tail) == 4 and all(c in "0123456789abcdef" for c in tail) else invoice_no


_install_display_number_rules()
