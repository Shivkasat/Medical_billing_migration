"""LAN Server tables (S4a). Used only in lan_server mode; empty and untouched in cloud and single mode."""
from __future__ import annotations

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.sql import func

from app.database import Base


class DeviceSession(Base):
    """One signed-in browser / PC of one shop user. The cookie carries only `sid`; this row is what makes a session listable and revocable."""
    __tablename__ = "device_sessions"
    id = Column(String(32), primary_key=True)                       # uuid4 hex, random, unguessable
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    tenant_user_id = Column(Integer, ForeignKey("tenant_users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ip_address = Column(String(45), nullable=True)
    device_label = Column(String(120), nullable=True)               # "Edge on Windows", derived from the User-Agent; no raw header is kept
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_reason = Column(String(40), nullable=True)              # logout | owner | logout_all | expired


class IdempotencyKey(Base):
    """Money-writing requests that carry an Idempotency-Key: the first answer is stored and replayed for a retry (S4a item 6)."""
    __tablename__ = "idempotency_keys"
    client_id = Column(Integer, ForeignKey("clients.id"), primary_key=True)
    key = Column(String(128), primary_key=True)
    fingerprint = Column(String(64), nullable=False)                # sha256 of method + path + body: same key with another request is refused
    state = Column(String(10), nullable=False)                      # pending | done
    status_code = Column(Integer, nullable=True)
    content_type = Column(String(80), nullable=True)
    response_body = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
