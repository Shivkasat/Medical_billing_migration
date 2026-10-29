"""
Custom Website Manager models (migration 0020) - FRONTEND PACKAGES ONLY.

These tables hold uploaded frontend ZIP versions and their inspection reports. They hold NO business data (no products, prices,
stock, offers, customers or orders): all of that stays in the existing tables / APIs, and a custom frontend reads it through
/api/storefront/public/*.

  * `website_versions`  one row per upload attempt of a client. Accepted uploads are `validated`; refused ones are kept as
                        `rejected` (report only, no bytes) so the Super Admin can see why. Version numbers are per client.
  * `website_packages`  the original ZIP bytes of a validated version (stored in the DB like the storefront images, so it works
                        on hosts without a persistent disk). Kept apart from the version row so listing versions stays cheap.
  * `is_current`        the version the Super Admin SELECTED for this client. It is a record of intent only: nothing is
                        deployed or served (`deployment_status` is always 'not_deployed' until the deployment phase exists).
A failed upload never touches `is_current`.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


VERSION_STATUSES = ("validated", "rejected")
DEPLOYMENT_NOT_DEPLOYED = "not_deployed"


class WebsiteVersion(Base, TenantMixin):
    __tablename__ = "website_versions"

    id                = Column(Integer, primary_key=True)
    version_no        = Column(Integer, nullable=False)                       # 1, 2, 3 ... per client
    label             = Column(String(120))
    original_filename = Column(String(200), nullable=False)
    size_bytes        = Column(Integer, nullable=False, default=0)
    sha256            = Column(String(64), nullable=False)
    detected_type     = Column(String(24), nullable=False, default="unknown")  # built_static | static_site | react_vite_source | unknown
    status            = Column(String(12), nullable=False)                    # validated | rejected
    deployment_status = Column(String(16), nullable=False, default=DEPLOYMENT_NOT_DEPLOYED)
    is_current        = Column(Boolean, nullable=False, default=False)
    report            = Column(Text, nullable=False, default="{}")            # JSON: errors, warnings, counts, hints
    uploaded_by       = Column(String(120))
    created_at        = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("client_id", "version_no", name="uq_website_version_no"),)


class WebsitePackage(Base, TenantMixin):
    __tablename__ = "website_packages"

    id         = Column(Integer, primary_key=True)
    version_id = Column(Integer, ForeignKey("website_versions.id", ondelete="CASCADE"), nullable=False, unique=True)
    data       = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)
