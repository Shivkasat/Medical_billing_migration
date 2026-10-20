"""storefront_products.image_asset_id (product photos)

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-20

Additive only: ONE nullable column + FK on a table created in 0007. Nothing dropped, no data touched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0008'
down_revision: Union[str, None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('storefront_products', schema=None) as batch_op:
        batch_op.add_column(sa.Column('image_asset_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_storefront_products_image', 'storefront_assets', ['image_asset_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    with op.batch_alter_table('storefront_products', schema=None) as batch_op:
        batch_op.drop_constraint('fk_storefront_products_image', type_='foreignkey')
        batch_op.drop_column('image_asset_id')
