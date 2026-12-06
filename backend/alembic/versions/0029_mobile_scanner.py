"""Mobile QR & barcode scanner tables (counters, devices, pairing sessions, mappings, events, audit, config)."""

from alembic import op
import sqlalchemy as sa

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scanner_counters",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("active_module", sa.String(40), nullable=False, server_default="retail_billing"),
        sa.Column("active_draft_token", sa.String(64), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("client_id", "code", name="uq_scanner_counter_code_per_client"),
    )

    op.create_table(
        "scanner_devices",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("counter_id", sa.Integer(), sa.ForeignKey("scanner_counters.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("device_name", sa.String(120), nullable=False, server_default="Mobile Scanner"),
        sa.Column("device_type", sa.String(32), nullable=False, server_default="mobile_web"),
        sa.Column("connection_mode", sa.String(24), nullable=False, server_default="wifi_lan"),
        sa.Column("paired_by_user_id", sa.Integer(), sa.ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("token_hash", sa.String(64), nullable=False, index=True),
        sa.Column("is_revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(60), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_ip", sa.String(45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "scanner_pairing_sessions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("counter_id", sa.Integer(), sa.ForeignKey("scanner_counters.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("module", sa.String(40), nullable=False, server_default="retail_billing"),
        sa.Column("connection_mode", sa.String(24), nullable=False, server_default="wifi_lan"),
        sa.Column("pairing_code", sa.String(16), nullable=False, index=True),
        sa.Column("pairing_token_hash", sa.String(64), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.String(32), sa.ForeignKey("scanner_devices.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("draft_token", sa.String(64), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_scanner_pairing_client_status", "scanner_pairing_sessions", ["client_id", "status"])

    op.create_table(
        "scanner_barcode_mappings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("barcode", sa.String(128), nullable=False),
        sa.Column("barcode_type", sa.String(40), nullable=False, server_default="EAN_13"),
        sa.Column("gtin", sa.String(32), nullable=True, index=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("client_id", "barcode", name="uq_scanner_barcode_per_client"),
    )

    op.create_table(
        "scanner_scan_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("session_id", sa.String(32), sa.ForeignKey("scanner_pairing_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("device_id", sa.String(32), sa.ForeignKey("scanner_devices.id", ondelete="SET NULL"), nullable=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("counter_id", sa.Integer(), sa.ForeignKey("scanner_counters.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("raw_code", sa.Text(), nullable=False),
        sa.Column("barcode_format", sa.String(40), nullable=True),
        sa.Column("classification", sa.String(40), nullable=False, server_default="product"),
        sa.Column("resolved_product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolved_batch_no", sa.String(60), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="accepted"),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("session_id", "event_id", name="uq_scanner_event_idempotency"),
    )

    op.create_table(
        "scanner_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("branch_id", sa.Integer(), sa.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("device_id", sa.String(32), nullable=True),
        sa.Column("session_id", sa.String(32), nullable=True),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_scanner_audit_client_created", "scanner_audit_logs", ["client_id", "created_at"])

    op.create_table(
        "scanner_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id"), nullable=False, index=True),
        sa.Column("mobile_scanner_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("wifi_lan_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("usb_tethering_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cloud_remote_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("direct_mobile_billing_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("max_devices_per_counter", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("max_devices_per_store", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("pairing_expiry_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("session_inactivity_seconds", sa.Integer(), nullable=False, server_default="3600"),
        sa.Column("auto_increment_qty", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("duplicate_debounce_ms", sa.Integer(), nullable=False, server_default="1500"),
        sa.Column("continuous_mode_default", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sound_feedback_default", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("vibration_feedback_default", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("allow_unknown_barcode_mapping", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("batch_selection_policy", sa.String(30), nullable=False, server_default="fefo"),
        sa.Column("allowed_modules_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("allowed_formats_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("custom_server_url", sa.String(255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("client_id", name="uq_scanner_config_per_client"),
    )


def downgrade():
    op.drop_table("scanner_configs")
    op.drop_index("ix_scanner_audit_client_created", table_name="scanner_audit_logs")
    op.drop_table("scanner_audit_logs")
    op.drop_table("scanner_scan_events")
    op.drop_table("scanner_barcode_mappings")
    op.drop_index("ix_scanner_pairing_client_status", table_name="scanner_pairing_sessions")
    op.drop_table("scanner_pairing_sessions")
    op.drop_table("scanner_devices")
    op.drop_table("scanner_counters")
