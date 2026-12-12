"""Add optional strip size and snapshot it on the invoice line."""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("products", sa.Column("tablets_per_strip", sa.Integer(), nullable=True))
    op.add_column("sale_items", sa.Column("tablets_per_strip", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("sale_items", "tablets_per_strip")
    op.drop_column("products", "tablets_per_strip")
