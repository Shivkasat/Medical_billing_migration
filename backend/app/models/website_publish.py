"""
Custom Website Manager, release 1 (migration 0021): processed static sites + the PUBLISH state. Additive - the phase-1 tables
(website_versions / website_packages) are not altered.

  * `website_builds`        one row per version: processing status (queued -> building -> ready | failed | build_unavailable).
                            Processing runs in the worker process (core/website_build.py), never inside a web request.
  * `website_files`         the servable files of a READY version, one row per file (bytes in the DB, like the storefront images:
                            works on SQLite / Postgres, needs no persistent disk, visible to web and worker alike). Immutable.
  * `website_publications`  THE live pointer: at most one row per client. Publish / rollback / unpublish change only this row, in one
                            transaction, so a switch is atomic. It is separate from `website_versions.is_current` (= "selected").
  * `website_publish_events` append-only audit trail of every publish / rollback / unpublish / verify.
The built-in Website Builder storefront is the fallback whenever a host has no usable publication.
"""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


BUILD_STATUSES = ("queued", "building", "ready", "failed", "build_unavailable")


class WebsiteBuild(Base, TenantMixin):
    __tablename__ = "website_builds"

    id              = Column(Integer, primary_key=True)
    version_id      = Column(Integer, ForeignKey("website_versions.id", ondelete="CASCADE"), nullable=False, unique=True)
    status          = Column(String(20), nullable=False, default="queued")
    attempts        = Column(Integer, nullable=False, default=0)
    error           = Column(Text)
    queued_at       = Column(DateTime(timezone=True), default=_now)
    claimed_at      = Column(DateTime(timezone=True))
    finished_at     = Column(DateTime(timezone=True))
    file_count      = Column(Integer, nullable=False, default=0)
    total_bytes     = Column(Integer, nullable=False, default=0)
    manifest_sha256 = Column(String(64))
    requested_by    = Column(String(120))
    log             = Column(Text)                       # tail of the install / build output (migration 0022); capped, never holds secrets
    env_sha256      = Column(String(64))                 # fingerprint of the VITE_* variables this build was made with (migration 0022)


class WebsiteBuildEnv(Base, TenantMixin):
    """Per-client VITE_* build variables (migration 0022). PUBLIC once built - see core/website_env.py."""
    __tablename__ = "website_build_env"

    id         = Column(Integer, primary_key=True)
    name       = Column(String(64), nullable=False)
    value      = Column(String(500), nullable=False, default="")
    updated_by = Column(String(120))
    updated_at = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (UniqueConstraint("client_id", "name", name="uq_website_build_env_name"),)


class WebsiteFile(Base, TenantMixin):
    __tablename__ = "website_files"

    id           = Column(Integer, primary_key=True)
    version_id   = Column(Integer, ForeignKey("website_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    path         = Column(String(400), nullable=False)             # relative, no leading slash, e.g. "_next/static/chunks/a.js"
    content_type = Column(String(80), nullable=False)
    size_bytes   = Column(Integer, nullable=False)
    sha256       = Column(String(64), nullable=False)
    inline_hashes = Column(Text)                                   # JSON {"script": [...], "style": [...]} CSP hashes for an HTML file
    data         = Column(LargeBinary, nullable=False)

    __table_args__ = (UniqueConstraint("version_id", "path", name="uq_website_file_path"),)


class WebsitePublication(Base, TenantMixin):
    __tablename__ = "website_publications"

    id                  = Column(Integer, primary_key=True)
    version_id          = Column(Integer, ForeignKey("website_versions.id", ondelete="RESTRICT"), nullable=False)
    revision            = Column(Integer, nullable=False, default=1)
    published_by        = Column(String(120))
    published_at        = Column(DateTime(timezone=True), default=_now)
    verified_at         = Column(DateTime(timezone=True))
    verified_version_id = Column(Integer)

    __table_args__ = (UniqueConstraint("client_id", name="uq_website_publication_client"),)


class WebsitePublishEvent(Base, TenantMixin):
    """Append-only. No FK to versions on purpose: the history survives a deleted version (version numbers are snapshotted)."""
    __tablename__ = "website_publish_events"

    id              = Column(Integer, primary_key=True)
    action          = Column(String(20), nullable=False)   # publish | rollback | unpublish | verify | verify_failed
    from_version_id = Column(Integer)
    to_version_id   = Column(Integer)
    from_version_no = Column(Integer)
    to_version_no   = Column(Integer)
    actor           = Column(String(120))
    ip_address      = Column(String(64))
    reason          = Column(String(300))
    detail          = Column(String(900))
    created_at      = Column(DateTime(timezone=True), default=_now)
