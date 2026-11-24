"""initial sync server schema

Revision ID: 0001
Revises:
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
BIGPK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("tenant_id", sa.String(20), primary_key=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("last_seq", sa.BigInteger(), nullable=False),
        sa.Column("next_device_ordinal", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status in ('active','suspended')", name="ck_tenants_status"),
    )
    op.create_table(
        "devices",
        sa.Column("tenant_id", sa.String(20), sa.ForeignKey("tenants.tenant_id"), primary_key=True),
        sa.Column("licence_device_id", sa.Uuid(), primary_key=True),
        sa.Column("device_id", sa.Uuid()),
        sa.Column("device_code", sa.String(8)),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("label", sa.String(120)),
        sa.Column("app_version", sa.String(40)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_push_at", sa.DateTime(timezone=True)),
        sa.Column("last_pull_cursor", sa.BigInteger()),
        sa.Column("pending_events", sa.Integer()),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.String(200)),
        sa.CheckConstraint("status in ('active','revoked')", name="ck_devices_status"),
        sa.UniqueConstraint("tenant_id", "device_id", name="uq_devices_tenant_device"),
        sa.UniqueConstraint("tenant_id", "device_code", name="uq_devices_tenant_code"),
    )
    op.create_table(
        "sync_policy",
        sa.Column("tenant_id", sa.String(20), sa.ForeignKey("tenants.tenant_id"), primary_key=True),
        sa.Column("entity_group", sa.String(30), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64)),
    )
    op.create_table(
        "events",
        sa.Column("tenant_id", sa.String(20), sa.ForeignKey("tenants.tenant_id"), primary_key=True),
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("event_uuid", sa.Uuid(), nullable=False),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("device_code", sa.String(8), nullable=False),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("entity_group", sa.String(30), nullable=False),
        sa.Column("category", sa.String(14), nullable=False),
        sa.Column("entity_type", sa.String(40)),
        sa.Column("entity_uuid", sa.Uuid()),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", JSON, nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.UniqueConstraint("tenant_id", "event_uuid", name="uq_events_tenant_event"),
        sa.CheckConstraint("seq >= 1", name="ck_events_seq"),
    )
    op.create_table(
        "conflicts",
        sa.Column("tenant_id", sa.String(20), sa.ForeignKey("tenants.tenant_id"), primary_key=True),
        sa.Column("conflict_uuid", sa.Uuid(), primary_key=True),
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("event_uuid", sa.Uuid()),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_uuid", sa.Uuid()),
        sa.Column("field", sa.String(60)),
        sa.Column("local_value", sa.Text()),
        sa.Column("remote_value", sa.Text()),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolution", sa.String(30)),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_conflicts_tenant_received", "conflicts", ["tenant_id", "received_at"])
    op.create_table(
        "audit_log",
        sa.Column("id", BIGPK, primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.String(20)),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("detail", JSON),
    )
    op.create_index("ix_audit_tenant_at", "audit_log", ["tenant_id", "at"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION audit_log_append_only() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'audit_log is append-only'; END;
            $$ LANGUAGE plpgsql""")
        op.execute("CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_change ON audit_log")
        op.execute("DROP FUNCTION IF EXISTS audit_log_append_only()")
    for t in ("audit_log", "conflicts", "events", "sync_policy", "devices", "tenants"):
        op.drop_table(t)
