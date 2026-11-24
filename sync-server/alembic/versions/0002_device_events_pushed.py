"""devices.events_pushed (S5d: restore detection) - additive, nullable-safe, PostgreSQL 13+ and SQLite

Revision ID: 0002
Revises: 0001

Plan: back up the sync database first (pg_dump -Fc). Upgrade adds one column with a server default (instant on PostgreSQL 11+) and fills it from the log.
Downgrade drops the column (nothing else depends on it; it is rebuilt by the upgrade). Rehearse on a copy of the real database before the real run.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("devices", sa.Column("events_pushed", sa.BigInteger(), nullable=False, server_default="0"))
    op.execute("UPDATE devices SET events_pushed = (SELECT count(*) FROM events e WHERE e.tenant_id = devices.tenant_id AND e.device_id = devices.device_id)")


def downgrade() -> None:
    with op.batch_alter_table("devices") as b:
        b.drop_column("events_pushed")
