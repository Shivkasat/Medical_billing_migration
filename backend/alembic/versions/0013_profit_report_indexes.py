"""indexes for the date-filtered Profit report: sales(client_id, sale_date) and sale_items(sale_id)

Revision ID: 0013
Revises: 0012
Create Date: 2026-10-26

Two plain indexes, nothing else: no column, no data change, no backfill. Safe on a live database (the tables are small
next to the time a shop waits for a report today); downgrade drops exactly these two indexes.
"""
from typing import Sequence, Union

from alembic import op


revision: str = '0013'
down_revision: Union[str, None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.create_index('ix_sales_client_id_sale_date', ['client_id', 'sale_date'], unique=False)
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_sale_items_sale_id'), ['sale_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sale_items_sale_id'))
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.drop_index('ix_sales_client_id_sale_date')
