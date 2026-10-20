"""storefront (website builder): configs, domains, assets, product listing, offers, orders, order items, order events

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-20

Hand-written: EIGHT new tables, create_table only - no existing table or row is touched, nothing is dropped.
Must stay identical to app/models/storefront.py (tests/test_migrations.py drift check).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0007'
down_revision: Union[str, None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _client():
    return sa.Column('client_id', sa.Integer(), nullable=False)


def upgrade() -> None:
    op.create_table('storefront_configs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('draft_settings', sa.Text(), nullable=False),
    sa.Column('published_settings', sa.Text(), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_id', name='uq_storefront_one_per_client'),
    sa.UniqueConstraint('slug', name='uq_storefront_slug')
    )
    with op.batch_alter_table('storefront_configs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_configs_client_id'), ['client_id'], unique=False)

    op.create_table('storefront_domains',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('hostname', sa.String(length=253), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('verification_token', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('hostname', name='uq_storefront_hostname')
    )
    with op.batch_alter_table('storefront_domains', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_domains_client_id'), ['client_id'], unique=False)

    op.create_table('storefront_assets',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('content_type', sa.String(length=30), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('data', sa.LargeBinary(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storefront_assets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_assets_client_id'), ['client_id'], unique=False)

    op.create_table('storefront_products',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=False),
    sa.Column('is_listed', sa.Boolean(), nullable=False),
    sa.Column('requires_prescription', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_id', 'product_id', name='uq_storefront_product')
    )
    with op.batch_alter_table('storefront_products', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_products_client_id'), ['client_id'], unique=False)

    op.create_table('storefront_offers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('discount_type', sa.String(length=10), nullable=False),
    sa.Column('discount_value', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('applies_to', sa.String(length=12), nullable=False),
    sa.Column('product_ids', sa.Text(), nullable=False),
    sa.Column('categories', sa.Text(), nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=True),
    sa.Column('ends_on', sa.Date(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storefront_offers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_offers_client_id'), ['client_id'], unique=False)

    op.create_table('storefront_orders',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_number', sa.String(length=30), nullable=False),
    sa.Column('idempotency_key', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('fulfilment_type', sa.String(length=10), nullable=False),
    sa.Column('source', sa.String(length=12), nullable=False),
    sa.Column('customer_name', sa.String(length=120), nullable=False),
    sa.Column('customer_phone', sa.String(length=20), nullable=False),
    sa.Column('delivery_address', sa.Text(), nullable=True),
    sa.Column('delivery_pincode', sa.String(length=10), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('subtotal', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('discount_total', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('delivery_fee', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('grand_total', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('tax_included', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('has_rx_items', sa.Boolean(), nullable=False),
    sa.Column('rx_acknowledged', sa.Boolean(), nullable=False),
    sa.Column('rejection_reason', sa.String(length=300), nullable=True),
    sa.Column('sale_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.ForeignKeyConstraint(['sale_id'], ['sales.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_id', 'idempotency_key', name='uq_storefront_order_idem'),
    sa.UniqueConstraint('client_id', 'order_number', name='uq_storefront_order_number')
    )
    with op.batch_alter_table('storefront_orders', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_orders_client_id'), ['client_id'], unique=False)
        batch_op.create_index('ix_storefront_orders_client_status', ['client_id', 'status'], unique=False)

    op.create_table('storefront_order_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=True),
    sa.Column('product_name', sa.String(length=200), nullable=False),
    sa.Column('pack_size', sa.String(length=40), nullable=True),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('gst_percent', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('line_subtotal', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('discount_amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('line_total', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('offer_title', sa.String(length=120), nullable=True),
    sa.Column('requires_prescription', sa.Boolean(), nullable=False),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['storefront_orders.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storefront_order_items', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_order_items_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storefront_order_items_order_id'), ['order_id'], unique=False)

    op.create_table('storefront_order_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('order_id', sa.Integer(), nullable=False),
    sa.Column('event_type', sa.String(length=20), nullable=False),
    sa.Column('from_status', sa.String(length=12), nullable=True),
    sa.Column('to_status', sa.String(length=12), nullable=True),
    sa.Column('actor_type', sa.String(length=10), nullable=False),
    sa.Column('actor_label', sa.String(length=120), nullable=True),
    sa.Column('note', sa.String(length=300), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    _client(),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.ForeignKeyConstraint(['order_id'], ['storefront_orders.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('storefront_order_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_storefront_order_events_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_storefront_order_events_order_id'), ['order_id'], unique=False)


def downgrade() -> None:
    for table in ('storefront_order_events', 'storefront_order_items', 'storefront_orders', 'storefront_offers',
                  'storefront_products', 'storefront_assets', 'storefront_domains', 'storefront_configs'):
        op.drop_table(table)   # indexes go with the table
