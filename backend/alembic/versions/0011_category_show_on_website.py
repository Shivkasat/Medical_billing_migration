"""product_categories.show_on_website (hide a category from the website)

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-22

One boolean column, existing rows become TRUE (= visible, same as before). Nothing dropped.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0011'
down_revision: Union[str, None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('product_categories', schema=None) as batch_op:
        batch_op.add_column(sa.Column('show_on_website', sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('product_categories', schema=None) as batch_op:
        batch_op.drop_column('show_on_website')
