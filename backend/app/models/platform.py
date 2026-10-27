"""
PLATFORM-LEVEL models — Super Admins, Sales Executives, Clients (tenants),
Plans, Payments, and platform-wide audit logs.
"""
import uuid
from datetime import datetime, timezone, date

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


def _now():
    return datetime.now(timezone.utc)


def _age_seconds(created_at):
    """Seconds since created_at. SQLite (tests) returns naive datetimes even for DateTime(timezone=True);
    Postgres returns aware ones — treat naive as UTC so both work (Postgres behaviour unchanged)."""
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return (_now() - created_at).total_seconds()


def gen_client_code():
    """Short, human-shareable unique client identifier, e.g. CL-7F3A9B."""
    return "CL-" + uuid.uuid4().hex[:8].upper()


class SuperAdmin(Base):
    __tablename__ = "super_admins"

    id            = Column(Integer, primary_key=True)
    username      = Column(String(80), unique=True, nullable=False, index=True)
    email         = Column(String(255), unique=True, nullable=True)
    password_hash = Column(String(255), nullable=False)
    is_active     = Column(Boolean, default=True, nullable=False)
    created_at    = Column(DateTime(timezone=True), default=_now)
    last_login_at = Column(DateTime(timezone=True), nullable=True)


class SalesExecutive(Base):
    __tablename__ = "sales_executives"

    id                 = Column(Integer, primary_key=True)
    name               = Column(String(120), nullable=False)
    username           = Column(String(80), unique=True, nullable=False, index=True)
    email              = Column(String(255), nullable=True)
    mobile             = Column(String(20), nullable=True)
    password_hash      = Column(String(255), nullable=False)
    commission_percent = Column(Float, default=0.0)
    is_active          = Column(Boolean, default=True, nullable=False)
    created_at         = Column(DateTime(timezone=True), default=_now)
    last_login_at      = Column(DateTime(timezone=True), nullable=True)

    clients = relationship("Client", back_populates="sales_executive")


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    id                  = Column(Integer, primary_key=True)
    name                = Column(String(50), unique=True, nullable=False)
    price_monthly       = Column(Float, default=0.0)
    max_users           = Column(Integer, default=1)
    max_products        = Column(Integer, default=100)
    max_bills_per_month = Column(Integer, default=100)
    cloud_backup        = Column(Boolean, default=False)
    advanced_reports    = Column(Boolean, default=False)
    barcode_module      = Column(Boolean, default=True)
    multi_user          = Column(Boolean, default=False)
    is_active           = Column(Boolean, default=True)
    max_branches        = Column(Integer, nullable=False, default=1, server_default="1")   # migration 0014

    clients = relationship("Client", back_populates="plan")


class Client(Base):
    """The TENANT. One row per shop/business using the SaaS."""
    __tablename__ = "clients"

    id          = Column(Integer, primary_key=True)
    client_code = Column(String(20), unique=True, nullable=False, default=gen_client_code)

    shop_name  = Column(String(200), nullable=False)
    owner_name = Column(String(120), nullable=False)
    mobile     = Column(String(20), nullable=False)
    email      = Column(String(255), nullable=True)
    address    = Column(Text, nullable=True)
    gst_number = Column(String(30), nullable=True)

    plan_id = Column(Integer, ForeignKey("subscription_plans.id"), nullable=False)
    plan    = relationship("SubscriptionPlan", back_populates="clients")

    subscription_expiry = Column(Date, nullable=False)
    is_trial            = Column(Boolean, default=False)
    status              = Column(String(20), default="active", nullable=False)

    sales_executive_id = Column(Integer, ForeignKey("sales_executives.id"), nullable=True)
    sales_executive    = relationship("SalesExecutive", back_populates="clients")

    created_at         = Column(DateTime(timezone=True), default=_now)
    created_by_type    = Column(String(20), default="super_admin")

    # Bumped by Super Admin "Force Logout" — any client session whose login
    # happened before this timestamp is rejected on the next request.
    force_logout_after = Column(DateTime(timezone=True), nullable=True)

    # Per-client override of plan.max_branches set by the Super Admin (NULL = follow the plan). Migration 0014.
    max_branches = Column(Integer, nullable=True)

    users = relationship("TenantUser", back_populates="client", cascade="all, delete-orphan")

    @property
    def is_expired(self):
        return date.today() > self.subscription_expiry

    @property
    def days_until_expiry(self):
        return (self.subscription_expiry - date.today()).days


class Payment(Base):
    __tablename__ = "payments"

    id               = Column(Integer, primary_key=True)
    client_id        = Column(Integer, ForeignKey("clients.id"), nullable=False)
    client           = relationship("Client")
    payment_date     = Column(Date, default=date.today, nullable=False)
    renewal_date     = Column(Date, nullable=False)
    amount           = Column(Float, nullable=False)
    plan_id          = Column(Integer, ForeignKey("subscription_plans.id"), nullable=False)
    plan             = relationship("SubscriptionPlan")
    status           = Column(String(20), default="paid")
    recorded_by_type = Column(String(20), nullable=True)
    recorded_by_id   = Column(Integer, nullable=True)
    created_at       = Column(DateTime(timezone=True), default=_now)


class PlatformAuditLog(Base):
    __tablename__ = "platform_audit_logs"

    id               = Column(Integer, primary_key=True)
    actor_type       = Column(String(20), nullable=False)
    actor_id         = Column(Integer, nullable=False)
    actor_label      = Column(String(120), nullable=True)
    action           = Column(String(100), nullable=False)
    target_client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)
    details          = Column(Text, nullable=True)
    ip_address       = Column(String(64), nullable=True)
    created_at       = Column(DateTime(timezone=True), default=_now)


class Broadcast(Base):
    __tablename__ = "broadcasts"

    id               = Column(Integer, primary_key=True)
    title            = Column(String(200), nullable=False)
    message          = Column(Text, nullable=False)
    audience         = Column(String(20), default="all")
    target_client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)
    created_by_id    = Column(Integer, nullable=False)
    created_at       = Column(DateTime(timezone=True), default=_now)
    expires_at       = Column(DateTime(timezone=True), nullable=True)


class SupportHandoff(Base):
    """
    One-time token to safely cross from the Super Admin portal into the
    Client portal for "Login as Client" support mode.
    """
    __tablename__ = "support_handoffs"

    id                          = Column(Integer, primary_key=True)
    token                       = Column(String(64), unique=True, nullable=False, index=True)
    tenant_user_id              = Column(Integer, ForeignKey("tenant_users.id"), nullable=False)
    client_id                   = Column(Integer, ForeignKey("clients.id"), nullable=False)
    acting_super_admin_id       = Column(Integer, nullable=False)
    acting_super_admin_username = Column(String(80), nullable=False)
    created_at                  = Column(DateTime(timezone=True), default=_now)
    used_at                     = Column(DateTime(timezone=True), nullable=True)

    @property
    def is_expired(self):
        return _age_seconds(self.created_at) > 60


class ReturnHandoff(Base):
    """Mirror of SupportHandoff for the return trip back to Super Admin."""
    __tablename__ = "return_handoffs"

    id             = Column(Integer, primary_key=True)
    token          = Column(String(64), unique=True, nullable=False, index=True)
    super_admin_id = Column(Integer, ForeignKey("super_admins.id"), nullable=False)
    created_at     = Column(DateTime(timezone=True), default=_now)
    used_at        = Column(DateTime(timezone=True), nullable=True)

    @property
    def is_expired(self):
        return _age_seconds(self.created_at) > 60
