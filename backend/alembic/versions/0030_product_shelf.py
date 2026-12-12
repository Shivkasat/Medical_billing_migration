"""Store the product's rack or shelf location."""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("products", sa.Column("shelf_location", sa.String(80), nullable=True))


def downgrade():
    op.drop_column("products", "shelf_location")
