"""branch-wise stock: branch_stock + stock_transfers, branch_id on batches / purchases / bills / returns / web orders

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-27

Additive except ONE constraint swap on product_batches (the same batch number may now exist in two branches):
    uq_batch_per_product (client_id, product_id, batch_no)  ->  uq_batch_per_product_branch (client_id, product_id, branch_id, batch_no)
which only LOOSENS uniqueness, so no existing row can violate it.

  * NEW branch_stock (one row per product per branch) and stock_transfers.
  * branch_id (NULL allowed, FK branches.id ON DELETE SET NULL) on product_batches, purchases, purchase_bills,
    purchase_returns, storefront_orders.
  * Backfill: batches, purchases, purchase bills and purchase returns -> the client's default branch; every product gets ONE
    branch_stock row at the default branch with qty = products.stock_qty. products.stock_qty itself is NOT changed, so the
    shop totals, bills and every report stay identical. Web orders keep NULL (= default branch).
Downgrade removes only what this revision added (branch_stock / transfer history is dropped; products.stock_qty stays correct).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0015'
down_revision: Union[str, None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BRANCH_TABLES = ('product_batches', 'purchases', 'purchase_bills', 'purchase_returns', 'storefront_orders')


def upgrade() -> None:
    op.create_table(
        'branch_stock',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('branch_id', sa.Integer(), nullable=False),
        sa.Column('qty', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('product_id', 'branch_id', name='uq_branch_stock_product_branch'),
    )
    with op.batch_alter_table('branch_stock', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_branch_stock_branch_id'), ['branch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_branch_stock_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_branch_stock_product_id'), ['product_id'], unique=False)

    op.create_table(
        'stock_transfers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('from_branch_id', sa.Integer(), nullable=True),
        sa.Column('to_branch_id', sa.Integer(), nullable=True),
        sa.Column('product_id', sa.Integer(), nullable=True),
        sa.Column('product_name', sa.String(length=200), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.String(length=120), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.ForeignKeyConstraint(['from_branch_id'], ['branches.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['to_branch_id'], ['branches.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('stock_transfers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_stock_transfers_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_transfers_from_branch_id'), ['from_branch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_transfers_to_branch_id'), ['to_branch_id'], unique=False)

    for table in _BRANCH_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
            batch_op.create_index(batch_op.f(f'ix_{table}_branch_id'), ['branch_id'], unique=False)
            batch_op.create_foreign_key(f'fk_{table}_branch_id_branches', 'branches', ['branch_id'], ['id'], ondelete='SET NULL')

    with op.batch_alter_table('product_batches', schema=None) as batch_op:
        batch_op.drop_constraint('uq_batch_per_product', type_='unique')
        batch_op.create_unique_constraint('uq_batch_per_product_branch', ['client_id', 'product_id', 'branch_id', 'batch_no'])

    # Backfill (default branch of each client; created in 0014 for every existing client).
    bind = op.get_bind()
    for table in ('product_batches', 'purchases', 'purchase_bills', 'purchase_returns'):
        bind.execute(sa.text(
            f"UPDATE {table} SET branch_id = ("
            f"SELECT b.id FROM branches b WHERE b.client_id = {table}.client_id AND b.is_default = :t)"
        ), {"t": True})
    bind.execute(sa.text(
        "INSERT INTO branch_stock (client_id, product_id, branch_id, qty) "
        "SELECT p.client_id, p.id, b.id, COALESCE(p.stock_qty, 0) FROM products p "
        "JOIN branches b ON b.client_id = p.client_id AND b.is_default = :t"
    ), {"t": True})


def downgrade() -> None:
    with op.batch_alter_table('product_batches', schema=None) as batch_op:
        batch_op.drop_constraint('uq_batch_per_product_branch', type_='unique')
        batch_op.create_unique_constraint('uq_batch_per_product', ['client_id', 'product_id', 'batch_no'])
    for table in reversed(_BRANCH_TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(f'fk_{table}_branch_id_branches', type_='foreignkey')
            batch_op.drop_index(batch_op.f(f'ix_{table}_branch_id'))
            batch_op.drop_column('branch_id')
    with op.batch_alter_table('stock_transfers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_stock_transfers_to_branch_id'))
        batch_op.drop_index(batch_op.f('ix_stock_transfers_from_branch_id'))
        batch_op.drop_index(batch_op.f('ix_stock_transfers_client_id'))
    op.drop_table('stock_transfers')
    with op.batch_alter_table('branch_stock', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_branch_stock_product_id'))
        batch_op.drop_index(batch_op.f('ix_branch_stock_client_id'))
        batch_op.drop_index(batch_op.f('ix_branch_stock_branch_id'))
    op.drop_table('branch_stock')
