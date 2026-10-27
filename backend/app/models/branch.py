"""
Branches (physical locations) of ONE client/tenant.

A branch is NOT a tenant: every row carries the owning `client_id` (TenantMixin), so the existing tenant isolation
(core/tenancy.py) applies unchanged. Branch rows are never hard-deleted (retention): a branch is deactivated instead.

  branches       one row per location; unique code and unique name per client; exactly one `is_default` per client
                 (enforced in core/branches.py, not by a partial index, so it also works on SQLite).
  user_branches  which employees may work in which branch. The Owner always has every branch (no rows needed).
                 A non-owner with NO rows can use only the client's default branch (keeps single-branch shops unchanged).
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


class Branch(Base, TenantMixin):
    __tablename__ = "branches"

    id         = Column(Integer, primary_key=True)
    name       = Column(String(120), nullable=False)
    code       = Column(String(20), nullable=False)          # short UPPER code, e.g. "MAIN", "CIVIL"; never edited
    address    = Column(Text)
    phone      = Column(String(20))
    status     = Column(String(10), nullable=False, default="active")   # active | inactive
    is_default = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        UniqueConstraint("client_id", "code", name="uq_branch_code_per_client"),
        UniqueConstraint("client_id", "name", name="uq_branch_name_per_client"),
    )


class UserBranch(Base, TenantMixin):
    __tablename__ = "user_branches"

    id        = Column(Integer, primary_key=True)
    user_id   = Column(Integer, ForeignKey("tenant_users.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)

    __table_args__ = (
        UniqueConstraint("user_id", "branch_id", name="uq_user_branch"),
    )


class BranchStock(Base, TenantMixin):
    """
    Units of one product held by one branch (migration 0015). `products.stock_qty` stays the SHOP-WIDE total, so every
    old reader (dashboard, reports, storefront totals) keeps working; the invariant is
    sum(branch_stock.qty over the product) == products.stock_qty, maintained only through core/branch_stock.py.
    """
    __tablename__ = "branch_stock"

    id         = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id  = Column(Integer, ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)
    qty        = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("product_id", "branch_id", name="uq_branch_stock_product_branch"),
    )


class StockTransfer(Base, TenantMixin):
    """Audit row of one stock move between two branches of the same shop (units + batches move; the shop total does not)."""
    __tablename__ = "stock_transfers"

    id             = Column(Integer, primary_key=True)
    from_branch_id = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    to_branch_id   = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    product_id     = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    product_name   = Column(String(200), nullable=False)
    quantity       = Column(Integer, nullable=False)
    note           = Column(Text)
    created_by     = Column(String(120))
    created_at     = Column(DateTime(timezone=True), default=_now)
