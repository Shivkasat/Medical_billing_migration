"""Step 3g — scripts/seed.py and scripts/backfill_role_permissions.py."""
import pytest

from app.core.auth import verify_password
from app.models.platform import SubscriptionPlan, SuperAdmin
from app.models.tenant import Permission, Role, RolePermission
from scripts import backfill_role_permissions as backfill
from scripts import seed


def test_seed_plans_creates_four_plans_and_is_idempotent(db):
    assert seed.seed_plans(db) == (4, 0)
    assert seed.seed_plans(db) == (0, 4)
    names = {p.name for p in db.query(SubscriptionPlan).all()}
    assert names == {"Trial", "Starter", "Professional", "Enterprise"}
    trial = db.query(SubscriptionPlan).filter_by(name="Trial").one()
    assert (trial.price_monthly, trial.max_users, trial.max_products) == (0, 2, 50)


def test_seed_super_admin_hashes_password_and_validates_input(db):
    admin = seed.seed_super_admin(db, "  root ", "long-enough-pw")
    assert admin.username == "root"
    assert verify_password("long-enough-pw", db.query(SuperAdmin).one().password_hash)
    with pytest.raises(ValueError, match="at least 8"):
        seed.seed_super_admin(db, "x", "short")
    with pytest.raises(ValueError, match="empty"):
        seed.seed_super_admin(db, "   ", "long-enough-pw")


def _roles(db, client):
    return {r.name: r for r in db.query(Role).filter_by(client_id=client.id).all()}


def test_backfill_grants_all_permissions_only_to_empty_non_owner_roles(db, make_tenant):
    c, _ = make_tenant()
    roles = _roles(db, c)
    total = db.query(Permission).count()
    # Simulate a pre-enforcement shop: Manager/Cashier have nothing, Worker was configured by the owner.
    for name in ("Manager", "Cashier", "Worker"):
        db.query(RolePermission).filter_by(role_id=roles[name].id).delete()
    db.add(RolePermission(role_id=roles["Worker"].id, permission_id=db.query(Permission).first().id))
    db.commit()

    assert backfill.backfill(db, dry_run=True) == (2, 0)           # dry run writes nothing
    assert db.query(RolePermission).filter_by(role_id=roles["Manager"].id).count() == 0

    assert backfill.backfill(db) == (2, 2 * total)
    assert db.query(RolePermission).filter_by(role_id=roles["Manager"].id).count() == total
    assert db.query(RolePermission).filter_by(role_id=roles["Cashier"].id).count() == total
    assert db.query(RolePermission).filter_by(role_id=roles["Worker"].id).count() == 1   # untouched
    assert backfill.backfill(db) == (0, 0)                          # idempotent


def test_backfill_aborts_when_catalog_is_empty(db):
    with pytest.raises(RuntimeError, match="seed"):
        backfill.backfill(db)
