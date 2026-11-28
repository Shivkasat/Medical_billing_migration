"""tenant_pairing (S5e, R18): optional server-checked pairing code - a NEW table, nothing existing changes; PostgreSQL 13+ and SQLite

Revision ID: 0003
Revises: 0002

Plan: back up the sync database first (pg_dump -Fc). Upgrade creates one empty table (instant). Downgrade drops it (only the pairing hashes are lost; the owner sets
the code again). Rehearse on a copy of the real database before the real run.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_pairing",
        sa.Column("tenant_id", sa.String(20), sa.ForeignKey("tenants.tenant_id"), primary_key=True),
        sa.Column("salt", sa.String(32), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("tenant_pairing")
