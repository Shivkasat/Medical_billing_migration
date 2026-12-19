"""Rebuildable integrity projection; existing events are lazily backfilled per tenant."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    def tenant():
        return sa.Column("tenant_id", sa.String(20), sa.ForeignKey("tenants.tenant_id", ondelete="CASCADE"), primary_key=True)
    op.create_table("integrity_cursors", tenant(), sa.Column("seq", sa.BigInteger(), nullable=False))
    op.create_table("integrity_entities", tenant(), sa.Column("entity_type", sa.String(40), primary_key=True),
                    sa.Column("entity_uuid", sa.Uuid(), primary_key=True), sa.Column("active", sa.Boolean(), nullable=False))
    op.create_table("integrity_movements", tenant(), sa.Column("movement_uuid", sa.String(64), primary_key=True),
                    sa.Column("product_uuid", sa.String(64)), sa.Column("qty", sa.BigInteger(), nullable=False))
    op.create_index("ix_integrity_product", "integrity_movements", ["tenant_id", "product_uuid"])


def downgrade():
    op.drop_table("integrity_movements")
    op.drop_table("integrity_entities")
    op.drop_table("integrity_cursors")
