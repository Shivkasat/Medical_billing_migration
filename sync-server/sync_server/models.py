"""Sync server data model: its OWN schema and Alembic chain, no relation to the SaaS or desktop database.

tenant_id = store id = clients.client_code on the desktop = tenants.store_id of the licence server (max 20 characters).

THE LOG. `events.seq` is per tenant and is assigned from `tenants.last_seq` while the push holds that tenant row locked until its commit:
writers of one store are serialised, so sequence numbers are issued in COMMIT order, and a rolled-back push issues none. A reader that has seen
seq N has therefore seen every seq <= N (gapless for readers), which is what makes `pull after=cursor` safe. A bare BIGSERIAL cannot promise this.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .db import BigIntPK, JsonType, UTCDateTime


class Base(DeclarativeBase):
    pass


class IntegrityCursor(Base):
    __tablename__ = "integrity_cursors"
    tenant_id: Mapped[str] = mapped_column(String(20), ForeignKey("tenants.tenant_id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)


class IntegrityEntity(Base):
    __tablename__ = "integrity_entities"
    tenant_id: Mapped[str] = mapped_column(String(20), ForeignKey("tenants.tenant_id", ondelete="CASCADE"), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(40), primary_key=True)
    entity_uuid: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class IntegrityMovement(Base):
    __tablename__ = "integrity_movements"
    __table_args__ = (Index("ix_integrity_product", "tenant_id", "product_uuid"),)
    tenant_id: Mapped[str] = mapped_column(String(20), ForeignKey("tenants.tenant_id", ondelete="CASCADE"), primary_key=True)
    movement_uuid: Mapped[str] = mapped_column(String(64), primary_key=True)
    product_uuid: Mapped[str | None] = mapped_column(String(64))
    qty: Mapped[int] = mapped_column(BigInteger, nullable=False)


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = (CheckConstraint("status in ('active','suspended')", name="ck_tenants_status"),)
    tenant_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    last_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)          # highest seq issued (committed) for this store
    next_device_ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # A, B, ... Z, AA, AB ...
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class Device(Base):
    """`licence_device_id` = the device id inside the signed token (licence server). `device_id` = the id the desktop uses in its events
    (device_info.device_id); it is NULL only for a device that was revoked before it ever registered."""
    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("status in ('active','revoked')", name="ck_devices_status"),
        UniqueConstraint("tenant_id", "device_id", name="uq_devices_tenant_device"),
        UniqueConstraint("tenant_id", "device_code", name="uq_devices_tenant_code"),
    )
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.tenant_id"), primary_key=True)
    licence_device_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    device_code: Mapped[str | None] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    label: Mapped[str | None] = mapped_column(String(120))
    app_version: Mapped[str | None] = mapped_column(String(40))
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_push_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_pull_cursor: Mapped[int | None] = mapped_column(BigInteger)                      # from the heartbeat: how far the device has applied
    pending_events: Mapped[int | None] = mapped_column(Integer)                          # from the heartbeat: events still in the device's outbox
    events_pushed: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")                # S5d: events of this device in the log (restore detection)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_reason: Mapped[str | None] = mapped_column(String(200))


class TenantPairing(Base):
    """S5e (R18): OPTIONAL server-checked pairing code of a store. No row = no check (the S5d behaviour). With a row, a NEW device can register only with the code.
    Only a salted scrypt hash is stored; the code itself is never stored, logged or returned."""
    __tablename__ = "tenant_pairing"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.tenant_id"), primary_key=True)
    salt: Mapped[str] = mapped_column(String(32), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(64))


class SyncPolicy(Base):
    """Overrides of the default policy. No row = the default (every D9 entity group is enabled)."""
    __tablename__ = "sync_policy"
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.tenant_id"), primary_key=True)
    entity_group: Mapped[str] = mapped_column(String(30), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_by: Mapped[str | None] = mapped_column(String(64))


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "event_uuid", name="uq_events_tenant_event"),
        CheckConstraint("seq >= 1", name="ck_events_seq"),
        ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]),
    )
    tenant_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    event_uuid: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    device_code: Mapped[str] = mapped_column(String(8), nullable=False)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_group: Mapped[str] = mapped_column(String(30), nullable=False)
    category: Mapped[str] = mapped_column(String(14), nullable=False)                     # synced-ledger | synced-master
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_uuid: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)           # the DEVICE's clock (sync_outbox.created_at)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)           # the SERVER's clock
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)                # sha256 of the canonical envelope (everything except event_uuid)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)


class Conflict(Base):
    """Conflict reports uploaded by devices (what sync_conflicts holds locally). Idempotent by conflict_uuid."""
    __tablename__ = "conflicts"
    __table_args__ = (ForeignKeyConstraint(["tenant_id"], ["tenants.tenant_id"]), Index("ix_conflicts_tenant_received", "tenant_id", "received_at"))
    tenant_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    conflict_uuid: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    device_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    event_uuid: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_uuid: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    field: Mapped[str | None] = mapped_column(String(60))
    local_value: Mapped[str | None] = mapped_column(Text)
    remote_value: Mapped[str | None] = mapped_column(Text)
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolution: Mapped[str | None] = mapped_column(String(30))
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class AuditLog(Base):
    """Append-only record of operator actions (revocations, policy changes, registrations). A PostgreSQL trigger (migration 0001) refuses UPDATE and DELETE."""
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_tenant_at", "tenant_id", "at"),)
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(64), nullable=False)                        # ops:<sub> | device:<licence_device_id> | system
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
