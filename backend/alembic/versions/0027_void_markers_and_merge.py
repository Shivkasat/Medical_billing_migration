"""void markers on ledger documents + guided-merge table (S5d, R7, R4)

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-23

ADDITIVE ONLY: `voided_at`, `voided_by_device`, `void_reason` (all NULL = not voided) on sales, purchase_bills, expenses, purchase_returns, stock_transfers, and the table
`sync_merge` (one row per guided merge of a joining device). No existing row changes, so on a big table this is metadata-only on PostgreSQL 11+ (nullable columns, no default).
Downgrade drops them: a downgrade LOSES the void markers (voided documents would then look live again), so restore from the backup instead if any document was voided.
PostgreSQL 13+. Backup / dry-run / rollback plan: see 0026 and DECISIONS D16.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0027'
down_revision: Union[str, None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VOIDABLE = ("sales", "purchase_bills", "expenses", "purchase_returns", "stock_transfers")
NOW = sa.text("now()")


def upgrade() -> None:
    big = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    for t in VOIDABLE:
        op.add_column(t, sa.Column('voided_at', sa.DateTime(timezone=True), nullable=True))
        op.add_column(t, sa.Column('voided_by_device', sa.Uuid(), nullable=True))
        op.add_column(t, sa.Column('void_reason', sa.String(120), nullable=True))
    op.create_table('sync_merge',
        sa.Column('id', big, primary_key=True, autoincrement=True), sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('state', sa.String(16), nullable=False, server_default='reported'), sa.Column('report', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=NOW), sa.Column('approved_at', sa.DateTime(timezone=True)),
        sa.Column('approved_by', sa.String(60)), sa.Column('published_at', sa.DateTime(timezone=True)), sa.Column('backup_ref', sa.String(300)), sa.Column('note', sa.String(300)))
    op.create_index('ix_sync_merge_client_id', 'sync_merge', ['client_id'])


def downgrade() -> None:
    op.drop_index('ix_sync_merge_client_id', table_name='sync_merge')
    op.drop_table('sync_merge')
    for t in reversed(VOIDABLE):
        op.drop_column(t, 'void_reason')
        op.drop_column(t, 'voided_by_device')
        op.drop_column(t, 'voided_at')
