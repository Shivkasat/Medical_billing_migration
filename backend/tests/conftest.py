"""
Test setup.

IMPORTANT: the environment is forced to an in-memory SQLite DB *before* the app is
imported, so these tests can never touch your real Postgres database — whatever
your backend/.env says.
"""
import os

os.environ["APP_ENV"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SENTRY_DSN"] = ""
# Website Manager: production .env turns these ON; the tests assume the shipped defaults (off) and switch them on explicitly where needed.
os.environ["WEBSITE_SERVING_ENABLED"] = "false"
os.environ["WEBSITE_BUILD_RUNNER"] = "off"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.models  # noqa: E402,F401  (registers every model on Base.metadata)
from app.core.provisioning import create_client_with_owner, default_trial_expiry  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app, create_app  # noqa: E402
from app.models.platform import SubscriptionPlan  # noqa: E402
from app.models.tenant import Permission, TenantUser  # noqa: E402

from tests._probe import probe_router  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_schema():
    """Every test starts on an empty schema (same isolation as the old per-test Flask DB)."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture()
def seeded(db):
    """Permission catalog + one plan — what seed.py provides in a real install."""
    Permission.seed_defaults(db)
    plan = SubscriptionPlan(
        name="Test Plan", price_monthly=100, max_users=10, max_products=500,
        max_bills_per_month=1000, cloud_backup=True, advanced_reports=True,
        barcode_module=True, multi_user=True,
    )
    db.add(plan)
    db.commit()
    return plan


@pytest.fixture()
def make_tenant(db, seeded):
    """Provision a shop + Owner the same way production does (core/provisioning.py)."""

    def _make(shop_name="Shop A", username="ownerA", password="correct-horse-battery"):
        c = create_client_with_owner(
            db, shop_name=shop_name, owner_name=f"{shop_name} Owner", mobile="9990000000",
            email=None, address=None, gst_number=None, plan_id=seeded.id,
            subscription_expiry=default_trial_expiry(), username=username, password=password,
            is_trial=True, created_by_type="super_admin", created_by_id=1,
        )
        owner = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).first()
        return c, owner

    return _make


@pytest.fixture()
def probe_app():
    """A fresh app (same middleware as production) plus throw-away /api/_t probe endpoints."""
    a = create_app()
    a.include_router(probe_router)
    return a


@pytest.fixture()
def probe(probe_app):
    with TestClient(probe_app) as c:
        yield c
