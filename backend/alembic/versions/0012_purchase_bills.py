"""purchase_bills + purchase_payments (stockist ledger) and purchases.bill_id

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-23

Two new tables (the money side of a wholesaler bill, like sales / sale_payments) and ONE nullable column on purchases.
Nothing existing is changed or backfilled: every old purchase line keeps bill_id = NULL (= no header, outside the
stockist ledger, treated as paid). Downgrade drops the column first, then the two tables (no data is lost in `purchases`).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0012'
down_revision: Union[str, None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('purchase_bills',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('supplier_id', sa.Integer(), nullable=True),
    sa.Column('invoice_no', sa.String(length=60), nullable=True),
    sa.Column('bill_date', sa.Date(), nullable=True),
    sa.Column('total', sa.Float(), nullable=True),
    sa.Column('payment_mode', sa.String(length=20), nullable=True),
    sa.Column('amount_paid', sa.Float(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('client_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.ForeignKeyConstraint(['supplier_id'], ['suppliers.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('purchase_bills', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_purchase_bills_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_bills_supplier_id'), ['supplier_id'], unique=False)

    op.create_table('purchase_payments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('bill_id', sa.Integer(), nullable=False),
    sa.Column('amount', sa.Float(), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('client_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['bill_id'], ['purchase_bills.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('purchase_payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_purchase_payments_bill_id'), ['bill_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_purchase_payments_client_id'), ['client_id'], unique=False)

    with op.batch_alter_table('purchases', schema=None) as batch_op:
        batch_op.add_column(sa.Column('bill_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_purchases_bill_id'), ['bill_id'], unique=False)
        batch_op.create_foreign_key('fk_purchases_bill_id_purchase_bills', 'purchase_bills', ['bill_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    with op.batch_alter_table('purchases', schema=None) as batch_op:
        batch_op.drop_constraint('fk_purchases_bill_id_purchase_bills', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_purchases_bill_id'))
        batch_op.drop_column('bill_id')

    op.drop_table('purchase_payments')
    op.drop_table('purchase_bills')
