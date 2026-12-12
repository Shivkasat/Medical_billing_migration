"""Keep line-wise GST and HSN snapshots for new sales and credit notes."""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sales", sa.Column("gst_by_item", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("sale_items", sa.Column("taxable_amount", sa.Float(), nullable=True))
    op.add_column("sale_items", sa.Column("tax_amount", sa.Float(), nullable=True))
    op.add_column("sale_items", sa.Column("hsn_code", sa.String(20), nullable=True))
    op.add_column("sale_items", sa.Column("refund_of_item_uuid", sa.Uuid(), nullable=True))
    op.create_index("ix_sale_items_refund_of_item_uuid", "sale_items", ["refund_of_item_uuid"])


def downgrade():
    op.drop_index("ix_sale_items_refund_of_item_uuid", table_name="sale_items")
    for column in ("refund_of_item_uuid", "hsn_code", "tax_amount", "taxable_amount"):
        op.drop_column("sale_items", column)
    op.drop_column("sales", "gst_by_item")
