"""sync preparation (S5a): sync_uuid, device_id, row_version, updated_at, outbox / inbox / conflicts / log / state / tombstones, inventory ledger

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-16

ADDITIVE ONLY. Nothing existing is renamed, dropped or rewritten except: every row of the 18 synced tables gets a random `sync_uuid` (one UPDATE per table, in this
transaction), then the column becomes NOT NULL with a unique index per shop. New columns of the master tables use constant / stable defaults (metadata only on PostgreSQL 11+).
`inventory_movements` is filled with the opening balance (counters vs ledger, `app.core.ledger.reconcile_opening`). The cloud product keeps the ledger switched OFF
(it only reads the new columns' defaults), so on a cloud database this migration is schema + backfill, no behaviour change.
Cost on a big database (backfill = one UPDATE per synced table, one index per table): measured in the S5a report (scripts/lan_load/migration_volume.py).
Downgrade drops everything this migration added (PostgreSQL).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0025'
down_revision: Union[str, None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LEDGER = ("stock_transfers", "expenses", "purchase_bills", "purchase_payments", "purchase_returns", "purchases", "sale_items", "sale_payments", "sales")
MASTER = ("branches", "customers", "doctors", "manufacturers", "product_batches", "products", "suppliers", "product_categories", "customer_contacts")
SYNC = LEDGER + MASTER
NEEDS_UPDATED_AT = tuple(t for t in MASTER if t != "customer_contacts")
NOW = sa.text("now()")


def _has_col(insp, table, col):
    return any(c["name"] == col for c in insp.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    pg = bind.dialect.name == "postgresql"
    now_default = NOW if pg else sa.text("CURRENT_TIMESTAMP")
    insp = sa.inspect(bind)
    big = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    ts = lambda name, **kw: sa.Column(name, sa.DateTime(timezone=True), **kw)

    # ── new tables ──
    op.create_table('device_info',
        sa.Column('id', sa.Integer(), primary_key=True), sa.Column('device_id', sa.Uuid(), nullable=False), sa.Column('device_code', sa.String(8)),
        sa.Column('label', sa.String(120)), ts('created_at', nullable=False, server_default=now_default), sa.UniqueConstraint('device_id'))
    op.create_table('sync_outbox',
        sa.Column('id', big, primary_key=True, autoincrement=True), sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('event_uuid', sa.Uuid(), nullable=False), sa.Column('device_id', sa.Uuid()), sa.Column('event_type', sa.String(60), nullable=False),
        sa.Column('entity_type', sa.String(40)), sa.Column('entity_uuid', sa.Uuid()), sa.Column('payload', sa.Text(), nullable=False),
        ts('created_at', nullable=False, server_default=now_default), ts('pushed_at'), sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_error', sa.String(300)), sa.UniqueConstraint('event_uuid'))
    op.create_index('ix_sync_outbox_client_id', 'sync_outbox', ['client_id'])
    op.create_table('sync_inbox',
        sa.Column('id', big, primary_key=True, autoincrement=True), sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('event_uuid', sa.Uuid(), nullable=False), sa.Column('source_device_id', sa.Uuid()), sa.Column('event_type', sa.String(60), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False), ts('received_at', nullable=False, server_default=now_default), ts('applied_at'),
        sa.Column('status', sa.String(12), nullable=False, server_default='received'), sa.Column('error', sa.String(300)), sa.UniqueConstraint('event_uuid'))
    op.create_index('ix_sync_inbox_client_id', 'sync_inbox', ['client_id'])
    op.create_table('sync_conflicts',
        sa.Column('id', big, primary_key=True, autoincrement=True), sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('entity_type', sa.String(40), nullable=False), sa.Column('entity_uuid', sa.Uuid()), sa.Column('field', sa.String(60)),
        sa.Column('local_value', sa.Text()), sa.Column('remote_value', sa.Text()), ts('detected_at', nullable=False, server_default=now_default), ts('resolved_at'),
        sa.Column('resolution', sa.String(30)))
    op.create_index('ix_sync_conflicts_client_id', 'sync_conflicts', ['client_id'])
    op.create_table('sync_log',
        sa.Column('id', big, primary_key=True, autoincrement=True), ts('ts', nullable=False, server_default=now_default),
        sa.Column('level', sa.String(10), nullable=False, server_default='info'), sa.Column('event', sa.String(60), nullable=False), sa.Column('detail', sa.Text()))
    op.create_table('sync_state',
        sa.Column('key', sa.String(60), primary_key=True), sa.Column('value', sa.Text()), ts('updated_at', nullable=False, server_default=now_default))
    op.create_table('tombstones',
        sa.Column('id', big, primary_key=True, autoincrement=True), sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False),
        sa.Column('entity_type', sa.String(40), nullable=False), sa.Column('entity_uuid', sa.Uuid(), nullable=False), ts('deleted_at', nullable=False, server_default=now_default),
        sa.Column('device_id', sa.Uuid()), sa.Column('reason', sa.String(40)))
    op.create_index('ix_tombstones_client_id', 'tombstones', ['client_id'])
    op.create_table('inventory_movements',
        sa.Column('id', big, primary_key=True, autoincrement=True), sa.Column('movement_uuid', sa.Uuid(), nullable=False),
        sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False), sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer()), sa.Column('branch_id', sa.Integer()), sa.Column('qty_delta', sa.Integer(), nullable=False),
        sa.Column('reason', sa.String(20), nullable=False), sa.Column('source_type', sa.String(30)), sa.Column('source_uuid', sa.Uuid()), sa.Column('device_id', sa.Uuid()),
        ts('created_at', nullable=False, server_default=now_default), sa.Column('note', sa.String(120)),
        sa.UniqueConstraint('movement_uuid'),
        sa.CheckConstraint('qty_delta <> 0', name='ck_inventory_movements_nonzero'),
        sa.CheckConstraint("reason IN ('sale','purchase','refund','purchase_return','adjustment','transfer','opening')", name='ck_inventory_movements_reason'))
    op.create_index('ix_inventory_movements_product', 'inventory_movements', ['client_id', 'product_id'])
    op.create_index('ix_inventory_movements_batch', 'inventory_movements', ['batch_id'])
    op.create_index('ix_inventory_movements_branch', 'inventory_movements', ['client_id', 'product_id', 'branch_id'])
    op.create_index('ix_inventory_movements_source', 'inventory_movements', ['source_uuid'])

    # ── new columns on existing tables ──
    for t in SYNC:
        op.add_column(t, sa.Column('sync_uuid', sa.Uuid(), nullable=True))
    for t in LEDGER:
        op.add_column(t, sa.Column('device_id', sa.Uuid(), nullable=True))
    for t in MASTER:
        if t in NEEDS_UPDATED_AT:
            op.add_column(t, sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=now_default))
        op.add_column(t, sa.Column('row_version', sa.Integer(), nullable=False, server_default='1'))

    # ── backfill sync_uuid, then NOT NULL + unique per shop ──
    for t in SYNC:
        if pg:
            op.execute(sa.text(f'UPDATE "{t}" SET sync_uuid = gen_random_uuid() WHERE sync_uuid IS NULL'))
        else:
            import uuid
            for (rid,) in bind.execute(sa.text(f'SELECT id FROM "{t}" WHERE sync_uuid IS NULL')).fetchall():
                bind.execute(sa.text(f'UPDATE "{t}" SET sync_uuid = :u WHERE id = :i'), {"u": uuid.uuid4().hex, "i": rid})
        if pg:
            op.alter_column(t, 'sync_uuid', nullable=False, server_default=sa.text("gen_random_uuid()"))
        else:
            with op.batch_alter_table(t) as batch:
                batch.alter_column('sync_uuid', existing_type=sa.Uuid(), nullable=False)
        op.create_index(f'uq_{t}_sync_uuid', t, ['client_id', 'sync_uuid'], unique=True)

    # ── opening balance: the ledger starts equal to the counters ──
    from app.core.ledger import reconcile_opening
    reconcile_opening(bind)


def downgrade() -> None:
    for t in SYNC:
        op.drop_index(f'uq_{t}_sync_uuid', table_name=t)
        op.drop_column(t, 'sync_uuid')
    for t in LEDGER:
        op.drop_column(t, 'device_id')
    for t in MASTER:
        op.drop_column(t, 'row_version')
        if t in NEEDS_UPDATED_AT:
            op.drop_column(t, 'updated_at')
    for ix, tb in (('ix_inventory_movements_source', 'inventory_movements'), ('ix_inventory_movements_branch', 'inventory_movements'),
                   ('ix_inventory_movements_batch', 'inventory_movements'), ('ix_inventory_movements_product', 'inventory_movements'),
                   ('ix_tombstones_client_id', 'tombstones'), ('ix_sync_conflicts_client_id', 'sync_conflicts'),
                   ('ix_sync_inbox_client_id', 'sync_inbox'), ('ix_sync_outbox_client_id', 'sync_outbox')):
        op.drop_index(ix, table_name=tb)
    for tb in ('inventory_movements', 'tombstones', 'sync_state', 'sync_log', 'sync_conflicts', 'sync_inbox', 'sync_outbox', 'device_info'):
        op.drop_table(tb)
