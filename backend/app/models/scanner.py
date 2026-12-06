"""Mobile QR & Barcode Scanner models — tenant-aware via TenantMixin."""
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from app.database import Base
from app.models.tenant import TenantMixin


def _now() -> datetime:
    return datetime.now(timezone.utc)


SCANNER_MODULES: tuple[str, ...] = (
    "retail_billing",
    "wholesale_billing",
    "inventory",
    "purchase_entry",
    "sales_return",
    "purchase_return",
    "stock_adjustment",
    "stock_verification",
    "expiry_management",
    "stock_transfer",
)

SCANNER_FORMATS: tuple[str, ...] = (
    "QR_CODE",
    "EAN_13",
    "EAN_8",
    "UPC_A",
    "UPC_E",
    "CODE_128",
    "CODE_39",
    "DATA_MATRIX",
    "GS1_128",
)


class ScannerCounter(Base, TenantMixin):
    """Named billing or inventory counter within a branch (e.g., Counter 1, Wholesale Desk)."""

    __tablename__ = "scanner_counters"

    id = Column(Integer, primary_key=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    name = Column(String(80), nullable=False)
    code = Column(String(32), nullable=False)
    active_module = Column(String(40), nullable=False, default="retail_billing")
    active_draft_token = Column(String(64), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("client_id", "code", name="uq_scanner_counter_code_per_client"),
    )


class ScannerDevice(Base, TenantMixin):
    """A paired mobile (or USB-tethered) scanner bound to a tenant, branch, and optional counter."""

    __tablename__ = "scanner_devices"

    id = Column(String(32), primary_key=True)  # uuid4 hex
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    counter_id = Column(Integer, ForeignKey("scanner_counters.id", ondelete="SET NULL"), nullable=True, index=True)
    device_name = Column(String(120), nullable=False, default="Mobile Scanner")
    device_type = Column(String(32), nullable=False, default="mobile_web")  # mobile_web | usb_tether | native_companion
    connection_mode = Column(String(24), nullable=False, default="wifi_lan")  # wifi_lan | usb_tether | cloud
    paired_by_user_id = Column(Integer, ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True)
    token_hash = Column(String(64), nullable=False, index=True)
    is_revoked = Column(Boolean, nullable=False, default=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_reason = Column(String(60), nullable=True)
    last_seen_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    last_ip = Column(String(45), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)


class ScannerPairingSession(Base, TenantMixin):
    """Short-lived pairing + active real-time WebSocket session between a counter and a mobile scanner."""

    __tablename__ = "scanner_pairing_sessions"

    id = Column(String(32), primary_key=True)  # session_id (uuid4 hex)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    counter_id = Column(Integer, ForeignKey("scanner_counters.id", ondelete="SET NULL"), nullable=True, index=True)
    module = Column(String(40), nullable=False, default="retail_billing")
    connection_mode = Column(String(24), nullable=False, default="wifi_lan")
    pairing_code = Column(String(16), nullable=False, index=True)
    pairing_token_hash = Column(String(64), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True)
    device_id = Column(String(32), ForeignKey("scanner_devices.id", ondelete="SET NULL"), nullable=True, index=True)
    draft_token = Column(String(64), nullable=True)  # binds scans to the active bill/draft
    status = Column(String(24), nullable=False, default="pending")  # pending | paired | expired | disconnected | revoked
    expires_at = Column(DateTime(timezone=True), nullable=False)
    connected_at = Column(DateTime(timezone=True), nullable=True)
    disconnected_at = Column(DateTime(timezone=True), nullable=True)
    last_activity_at = Column(DateTime(timezone=True), default=_now, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        Index("ix_scanner_pairing_client_status", "client_id", "status"),
    )


class ScannerBarcodeMapping(Base, TenantMixin):
    """Additional / manufacturer / GTIN barcode aliases mapped to an existing Product (unique per tenant)."""

    __tablename__ = "scanner_barcode_mappings"

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    barcode = Column(String(128), nullable=False)
    barcode_type = Column(String(40), nullable=False, default="EAN_13")
    gtin = Column(String(32), nullable=True, index=True)
    is_primary = Column(Boolean, nullable=False, default=False)
    created_by_user_id = Column(Integer, ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("client_id", "barcode", name="uq_scanner_barcode_per_client"),
    )


class ScannerScanEvent(Base, TenantMixin):
    """Idempotent log of every barcode/QR scan processed for a pairing session."""

    __tablename__ = "scanner_scan_events"

    id = Column(Integer, primary_key=True)
    session_id = Column(String(32), ForeignKey("scanner_pairing_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id = Column(String(32), ForeignKey("scanner_devices.id", ondelete="SET NULL"), nullable=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    counter_id = Column(Integer, ForeignKey("scanner_counters.id", ondelete="SET NULL"), nullable=True)
    event_id = Column(String(64), nullable=False)
    raw_code = Column(Text, nullable=False)
    barcode_format = Column(String(40), nullable=True)
    classification = Column(String(40), nullable=False, default="product")
    resolved_product_id = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    resolved_batch_no = Column(String(60), nullable=True)
    status = Column(String(24), nullable=False, default="accepted")
    detail = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("session_id", "event_id", name="uq_scanner_event_idempotency"),
    )


class ScannerAuditLog(Base, TenantMixin):
    """Security & operational audit trail for pairing, revocations, mappings, and settings."""

    __tablename__ = "scanner_audit_logs"

    id = Column(Integer, primary_key=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    user_id = Column(Integer, ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True)
    device_id = Column(String(32), nullable=True)
    session_id = Column(String(32), nullable=True)
    action = Column(String(60), nullable=False)
    detail = Column(Text, nullable=True)
    ip_address = Column(String(45), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        Index("ix_scanner_audit_client_created", "client_id", "created_at"),
    )


class ScannerConfig(Base, TenantMixin):
    """Per-tenant administrator configuration for Mobile Scanner & Direct Mobile Billing."""

    __tablename__ = "scanner_configs"

    id = Column(Integer, primary_key=True)
    mobile_scanner_enabled = Column(Boolean, nullable=False, default=True)
    wifi_lan_enabled = Column(Boolean, nullable=False, default=True)
    usb_tethering_enabled = Column(Boolean, nullable=False, default=True)
    cloud_remote_enabled = Column(Boolean, nullable=False, default=True)
    direct_mobile_billing_enabled = Column(Boolean, nullable=False, default=True)
    max_devices_per_counter = Column(Integer, nullable=False, default=2)
    max_devices_per_store = Column(Integer, nullable=False, default=10)
    pairing_expiry_seconds = Column(Integer, nullable=False, default=300)
    session_inactivity_seconds = Column(Integer, nullable=False, default=3600)
    auto_increment_qty = Column(Boolean, nullable=False, default=True)
    duplicate_debounce_ms = Column(Integer, nullable=False, default=1500)
    continuous_mode_default = Column(Boolean, nullable=False, default=True)
    sound_feedback_default = Column(Boolean, nullable=False, default=True)
    vibration_feedback_default = Column(Boolean, nullable=False, default=True)
    allow_unknown_barcode_mapping = Column(Boolean, nullable=False, default=True)
    batch_selection_policy = Column(String(30), nullable=False, default="fefo")
    allowed_modules_json = Column(Text, nullable=False, default="[]")
    allowed_formats_json = Column(Text, nullable=False, default="[]")
    custom_server_url = Column(String(255), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("client_id", name="uq_scanner_config_per_client"),
    )
