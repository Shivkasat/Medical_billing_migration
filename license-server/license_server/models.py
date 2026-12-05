"""Licence server data model (own schema, own Alembic chain; no relation to the desktop or SaaS database)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .db import BigIntPK, JsonType, UTCDateTime


class Base(DeclarativeBase):
    pass


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    tenants: Mapped[list["Tenant"]] = relationship(back_populates="customer")


class Tenant(Base):
    """One tenant = one shop. store_id is the value the desktop uses as clients.client_code (ADR D8), max 20 chars like clients.client_code."""
    __tablename__ = "tenants"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    store_id: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    customer: Mapped[Customer] = relationship(back_populates="tenants")
    licences: Mapped[list["Licence"]] = relationship(back_populates="tenant")


class Licence(Base):
    __tablename__ = "licences"
    __table_args__ = (
        CheckConstraint("device_limit >= 1", name="ck_licences_device_limit"),
        CheckConstraint("term in ('monthly','annual')", name="ck_licences_term"),
        CheckConstraint("status in ('active','revoked')", name="ck_licences_status"),
        CheckConstraint("offline_grace_days between 7 and 15", name="ck_licences_grace"),
        CheckConstraint("expires_at > starts_at", name="ck_licences_dates"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False, index=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)   # sha256 of the normalised key; the key itself is shown once and never stored
    key_hint: Mapped[str] = mapped_column(String(8), nullable=False)                  # last 4 characters, for support screens
    plan: Mapped[str] = mapped_column(String(30), nullable=False)
    device_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    term: Mapped[str] = mapped_column(String(10), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    offline_grace_days: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    limits: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_reason: Mapped[str | None] = mapped_column(String(500))
    renewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    tenant: Mapped[Tenant] = relationship(back_populates="licences")
    devices: Mapped[list["Device"]] = relationship(back_populates="licence")


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        UniqueConstraint("licence_id", "fingerprint_hash", name="uq_devices_licence_fingerprint"),
        CheckConstraint("status in ('active','deactivated')", name="ck_devices_status"),
        Index("ix_devices_licence_status", "licence_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    licence_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("licences.id"), nullable=False)
    fingerprint_hash: Mapped[str] = mapped_column(String(64), nullable=False)   # hash computed by the desktop; no raw hardware id ever arrives
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)        # sha256 of the device secret returned once at activation
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    app_version: Mapped[str | None] = mapped_column(String(40))
    deactivated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    deactivated_by: Mapped[str | None] = mapped_column(String(10))              # 'device' | 'admin'
    licence: Mapped[Licence] = relationship(back_populates="devices")


class Activation(Base):
    """History: one row per activate / refresh / deactivate and per denied attempt on a KNOWN licence."""
    __tablename__ = "activations"
    __table_args__ = (Index("ix_activations_licence_at", "licence_id", "at"),)
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    licence_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("licences.id"))
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id"))
    at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)   # activate | reactivate | refresh | deactivate
    result: Mapped[str] = mapped_column(String(8), nullable=False)    # ok | denied
    error_code: Mapped[str | None] = mapped_column(String(40))
    ip: Mapped[str | None] = mapped_column(String(45))
    app_version: Mapped[str | None] = mapped_column(String(40))


class AdminUser(Base):
    __tablename__ = "admin_users"
    __table_args__ = (CheckConstraint("role in ('owner','support','viewer')", name="ck_admin_users_role"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)   # stored lower-case
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    # S7: TOTP second factor. The secret is stored ENCRYPTED (Fernet, key from LICENSE_MFA_KEY), never returned after set-up.
    totp_secret_enc: Mapped[str | None] = mapped_column(String(200))
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger)          # time step of the last accepted code: a code cannot be used twice


class AdminSession(Base):
    __tablename__ = "admin_sessions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("admin_users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ip: Mapped[str | None] = mapped_column(String(45))


class AuditLog(Base):
    """Append-only. A PostgreSQL trigger (migration 0001) refuses UPDATE and DELETE."""
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"), Index("ix_audit_at", "at"))
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    actor_type: Mapped[str] = mapped_column(String(10), nullable=False)    # admin | device | system
    actor_id: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(20))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    ip: Mapped[str | None] = mapped_column(String(45))


class RequestNonce(Base):
    """Client request nonces already seen (sha256). Pruned by `cli prune`."""
    __tablename__ = "request_nonces"
    nonce_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)


class RateLimitBucket(Base):
    __tablename__ = "rate_limits"
    bucket: Mapped[str] = mapped_column(String(120), primary_key=True)
    window_start: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)   # unix seconds of the window start
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Release(Base):
    """S7: a RELEASE that the owner registered from its signed manifest (the release PC signs, this server only verifies and records; it never signs an update).
    The signed manifest is kept as it was uploaded so it can be shown and re-verified."""
    __tablename__ = "releases"
    __table_args__ = (UniqueConstraint("version", "channel", name="uq_releases_version_channel"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    min_supported_version: Mapped[str] = mapped_column(String(40), nullable=False)
    db_schema_revision: Mapped[str] = mapped_column(String(40), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    installer_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    installer_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    released_at: Mapped[str] = mapped_column(String(30), nullable=False)       # as written in the manifest (UTC text)
    signed_by_kid: Mapped[str] = mapped_column(String(60), nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    registered_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    registered_by: Mapped[str] = mapped_column(String(80), nullable=False)


class SyncNotification(Base):
    """S5c: a device / licence status change that must reach the sync server (revocation push, decision A). Written in the SAME transaction as the change, delivered
    afterwards with retry, so a crash or an unreachable sync server never loses a revocation."""
    __tablename__ = "sync_notifications"
    __table_args__ = (Index("ix_sync_notifications_pending", "status", "next_attempt_at"),)
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    store_id: Mapped[str] = mapped_column(String(20), nullable=False)
    licence_device_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    new_status: Mapped[str] = mapped_column(String(10), nullable=False)               # active | revoked
    reason: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="pending")  # pending | done
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(100))
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
