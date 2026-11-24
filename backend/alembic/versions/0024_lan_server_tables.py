"""lan server: device_sessions (active sessions list / revoke) and idempotency_keys (safe retries of money writes)

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-15

Additive only: TWO new tables, nothing existing is altered, dropped or rewritten. Both stay EMPTY in cloud and single-PC mode (they are used only when
DEPLOY_MODE=lan_server); cloud code never reads or writes them. Downgrade drops them.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0024'
down_revision: Union[str, None] = '0023'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'device_sessions',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('tenant_user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('device_label', sa.String(length=120), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_reason', sa.String(length=40), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.ForeignKeyConstraint(['tenant_user_id'], ['tenant_users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_device_sessions_client_id', 'device_sessions', ['client_id'])
    op.create_index('ix_device_sessions_tenant_user_id', 'device_sessions', ['tenant_user_id'])
    op.create_table(
        'idempotency_keys',
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=128), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('state', sa.String(length=10), nullable=False),
        sa.Column('status_code', sa.Integer(), nullable=True),
        sa.Column('content_type', sa.String(length=80), nullable=True),
        sa.Column('response_body', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.PrimaryKeyConstraint('client_id', 'key'),
    )


def downgrade() -> None:
    op.drop_table('idempotency_keys')
    op.drop_index('ix_device_sessions_tenant_user_id', table_name='device_sessions')
    op.drop_index('ix_device_sessions_client_id', table_name='device_sessions')
    op.drop_table('device_sessions')
