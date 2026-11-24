"""sync_notifications: queue of device status changes to push to the sync server (S5c)

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

BIGPK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table('sync_notifications',
    sa.Column('id', BIGPK, autoincrement=True, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('store_id', sa.String(length=20), nullable=False),
    sa.Column('licence_device_id', sa.Uuid(), nullable=False),
    sa.Column('new_status', sa.String(length=10), nullable=False),
    sa.Column('reason', sa.String(length=200), nullable=True),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_error', sa.String(length=100), nullable=True),
    sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_sync_notifications_pending', 'sync_notifications', ['status', 'next_attempt_at'])


def downgrade() -> None:
    op.drop_index('ix_sync_notifications_pending', table_name='sync_notifications')
    op.drop_table('sync_notifications')
