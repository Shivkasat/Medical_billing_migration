"""Category master list (Config -> Categories). Medicines still keep their category as text (products.category, unchanged);
this table gives the shop ONE list to pick from (searchable dropdown on the medicine form) and holds the category picture used by
the website (Website -> Categories). Migration 0010."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint, true

from app.database import Base
from app.models.tenant import TenantMixin


class ProductCategory(Base, TenantMixin):
    __tablename__ = "product_categories"

    id             = Column(Integer, primary_key=True)
    name           = Column(String(120), nullable=False)
    image_asset_id = Column(Integer, ForeignKey("storefront_assets.id", ondelete="SET NULL"), nullable=True)
    show_on_website = Column(Boolean, nullable=False, default=True, server_default=true())   # false = hidden from the website menu / tiles / shelves (migration 0011)
    created_at     = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    __table_args__ = (UniqueConstraint("client_id", "name", name="uq_product_category_name"),)   # case-insensitive check is done in code
