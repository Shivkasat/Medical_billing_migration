"""
Website builder / storefront models (migration 0007). Every table is tenant-scoped (client_id) except nothing: ALL are.

Design notes
  * Money = Numeric(12, 2) (Decimal), percentages = Numeric(5, 2). (Older billing tables use Float; new tables do not.)
  * StorefrontConfig keeps TWO JSON documents: `draft_settings` (what the owner edits / previews) and `published_settings`
    (a snapshot copied on Publish - what the public site and checkout actually use). Products and offers are live data.
  * Stock is NOT deducted by a website order. An order only RESERVES stock (its items count against availability while the
    order is placed / confirmed / ready). Stock is deducted when the owner converts the order into a normal bill
    (core/storefront_billing.py), through the existing FEFO draw-down. Rejecting / cancelling releases the reservation.
  * No payment tables or columns exist. Bill payment fields are only touched by the owner when converting to a bill.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint,
)

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


# Order statuses (see core/storefront_orders.py for the allowed transitions).
ORDER_STATUSES = ("placed", "confirmed", "ready", "completed", "rejected", "cancelled")
ACTIVE_ORDER_STATUSES = ("placed", "confirmed", "ready")   # these RESERVE stock


class StorefrontConfig(Base, TenantMixin):
    """One website per shop. `slug` is the subdomain label (shop1 -> shop1.<base domain>)."""
    __tablename__ = "storefront_configs"

    id                 = Column(Integer, primary_key=True)
    slug               = Column(String(40), nullable=False)
    status             = Column(String(20), nullable=False, default="draft")   # draft | published | unpublished
    draft_settings     = Column(Text, nullable=False, default="{}")             # JSON
    published_settings = Column(Text)                                           # JSON snapshot, NULL until first publish
    published_at       = Column(DateTime(timezone=True))
    created_at         = Column(DateTime(timezone=True), default=_now)
    updated_at         = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint("client_id", name="uq_storefront_one_per_client"),
        UniqueConstraint("slug", name="uq_storefront_slug"),
    )


class StorefrontDomain(Base, TenantMixin):
    """Every hostname that may resolve to a shop. Unknown hostnames never resolve. Only status='active' rows are served."""
    __tablename__ = "storefront_domains"

    id                 = Column(Integer, primary_key=True)
    hostname           = Column(String(253), nullable=False)
    kind               = Column(String(10), nullable=False, default="subdomain")   # subdomain | custom
    status             = Column(String(10), nullable=False, default="pending")     # pending | active | disabled
    verification_token = Column(String(64))
    created_at         = Column(DateTime(timezone=True), default=_now)
    verified_at        = Column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("hostname", name="uq_storefront_hostname"),)


class StorefrontAsset(Base, TenantMixin):
    """Logo / banner image bytes (png / jpeg / webp only, size-capped, magic-byte checked). Stored in the DB so it works on
    hosts without a persistent disk. Served only through endpoints that check the tenant."""
    __tablename__ = "storefront_assets"

    id           = Column(Integer, primary_key=True)
    kind         = Column(String(10), nullable=False)         # logo | banner | product
    content_type = Column(String(30), nullable=False)
    size_bytes   = Column(Integer, nullable=False)
    sha256       = Column(String(64), nullable=False)
    data         = Column(LargeBinary, nullable=False)
    created_at   = Column(DateTime(timezone=True), default=_now)


class StorefrontProduct(Base, TenantMixin):
    """Opt-in listing: a product is on the website ONLY if a row exists here with is_listed = true (pharmacy safety)."""
    __tablename__ = "storefront_products"

    id                    = Column(Integer, primary_key=True)
    product_id            = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    is_listed             = Column(Boolean, nullable=False, default=False)
    requires_prescription = Column(Boolean, nullable=False, default=False)
    image_asset_id        = Column(Integer, ForeignKey("storefront_assets.id", ondelete="SET NULL"), nullable=True)   # product photo (migration 0008)
    created_at            = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("client_id", "product_id", name="uq_storefront_product"),)


class StorefrontOffer(Base, TenantMixin):
    __tablename__ = "storefront_offers"

    id             = Column(Integer, primary_key=True)
    title          = Column(String(120), nullable=False)
    description    = Column(Text)
    discount_type  = Column(String(10), nullable=False)     # percent | amount (amount = Rs off PER UNIT)
    discount_value = Column(Numeric(10, 2), nullable=False)
    applies_to     = Column(String(12), nullable=False, default="all")   # all | products | categories
    product_ids    = Column(Text, nullable=False, default="[]")          # JSON list (validated against this shop on save)
    categories     = Column(Text, nullable=False, default="[]")          # JSON list of category names
    starts_on      = Column(Date)
    ends_on        = Column(Date)
    is_active      = Column(Boolean, nullable=False, default=True)
    created_at     = Column(DateTime(timezone=True), default=_now)
    updated_at     = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class StorefrontOrder(Base, TenantMixin):
    __tablename__ = "storefront_orders"

    id               = Column(Integer, primary_key=True)
    order_number     = Column(String(30), nullable=False)       # WEB-YYYYMMDD-NNNN, unique per shop
    idempotency_key  = Column(String(64), nullable=False)       # client-generated per checkout attempt; retries return the same order
    status           = Column(String(12), nullable=False, default="placed")
    fulfilment_type  = Column(String(10), nullable=False)       # delivery | pickup
    source           = Column(String(12), nullable=False, default="website")
    customer_name    = Column(String(120), nullable=False)
    customer_phone   = Column(String(20), nullable=False)
    delivery_address = Column(Text)
    delivery_pincode = Column(String(10))
    notes            = Column(Text)
    subtotal         = Column(Numeric(12, 2), nullable=False, default=0)    # before offers, tax-inclusive prices
    discount_total   = Column(Numeric(12, 2), nullable=False, default=0)
    delivery_fee     = Column(Numeric(12, 2), nullable=False, default=0)
    grand_total      = Column(Numeric(12, 2), nullable=False, default=0)
    tax_included     = Column(Numeric(12, 2), nullable=False, default=0)    # informational: GST contained in the prices
    has_rx_items     = Column(Boolean, nullable=False, default=False)
    rx_acknowledged  = Column(Boolean, nullable=False, default=False)
    rejection_reason = Column(String(300))
    sale_id          = Column(Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True)   # set when converted to a bill
    branch_id        = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # branch chosen on the website (migration 0015)
    created_at       = Column(DateTime(timezone=True), default=_now)
    updated_at       = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint("client_id", "order_number", name="uq_storefront_order_number"),
        UniqueConstraint("client_id", "idempotency_key", name="uq_storefront_order_idem"),
        Index("ix_storefront_orders_client_status", "client_id", "status"),
    )


class StorefrontOrderItem(Base, TenantMixin):
    __tablename__ = "storefront_order_items"

    id                    = Column(Integer, primary_key=True)
    order_id              = Column(Integer, ForeignKey("storefront_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id            = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    product_name          = Column(String(200), nullable=False)
    pack_size             = Column(String(40))
    quantity              = Column(Integer, nullable=False)
    unit_price            = Column(Numeric(12, 2), nullable=False)     # snapshot
    gst_percent           = Column(Numeric(5, 2), nullable=False, default=0)
    line_subtotal         = Column(Numeric(12, 2), nullable=False)
    discount_amount       = Column(Numeric(12, 2), nullable=False, default=0)
    line_total            = Column(Numeric(12, 2), nullable=False)
    offer_title           = Column(String(120))                        # snapshot of the offer that gave the discount
    requires_prescription = Column(Boolean, nullable=False, default=False)


class StorefrontOrderEvent(Base, TenantMixin):
    """Append-only history of an order (created, every status change, conversion to bill)."""
    __tablename__ = "storefront_order_events"

    id           = Column(Integer, primary_key=True)
    order_id     = Column(Integer, ForeignKey("storefront_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type   = Column(String(20), nullable=False)    # created | status | billed | note
    from_status  = Column(String(12))
    to_status    = Column(String(12))
    actor_type   = Column(String(10), nullable=False)    # customer | staff | system
    actor_label  = Column(String(120))
    note         = Column(String(300))
    created_at   = Column(DateTime(timezone=True), default=_now)
