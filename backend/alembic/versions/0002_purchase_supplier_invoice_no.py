"""purchases.supplier_invoice_no (wholesaler's own bill number)

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-17

Hand-written (no alembic in the assistant sandbox): ONE nullable column, no index, no data change.
Must stay identical to Purchase.supplier_invoice_no in app/models/business.py (tests/test_migrations.py drift check).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('purchases', schema=None) as batch_op:
        batch_op.add_column(sa.Column('supplier_invoice_no', sa.String(length=60), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('purchases', schema=None) as batch_op:
        batch_op.drop_column('supplier_invoice_no')
