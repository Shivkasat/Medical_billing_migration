"""Steps 3c / 3d / 3e — tenancy.py, audit.py, provisioning.py."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.core.audit import log_tenant_action
from app.core.deps import ClientContext
from app.core.provisioning import ProvisioningError, create_client_with_owner
from app.core.session import SessionData
from app.core.tenancy import TenancyError, TenantScope, create_for_tenant, scoped
from app.models.business import Product
from app.models.platform import PlatformAuditLog
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser


# ── tenancy ──────────────────────────────────────────────────────────────────

def test_scoped_only_returns_own_tenants_rows(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    create_for_tenant(db, a.id, Product, name="A-only")
    create_for_tenant(db, b.id, Product, name="B-only")
    db.commit()
    assert [p.name for p in scoped(db, a.id, Product).all()] == ["A-only"]
    assert [p.name for p in scoped(db, b.id, Product).all()] == ["B-only"]
    assert scoped(db, a.id, Product).filter_by(name="B-only").first() is None


def test_create_for_tenant_stamps_client_id(db, make_tenant):
    a, _ = make_tenant()
    p = TenantScope(db, a.id).create(Product, name="X")
    db.commit()
    assert p.client_id == a.id


def test_scoped_refuses_non_tenant_model_and_missing_tenant(db):
    from app.models.platform import SubscriptionPlan
    with pytest.raises(TenancyError):
        scoped(db, 1, SubscriptionPlan)
    with pytest.raises(TenancyError):
        scoped(db, None, Product)
    with pytest.raises(TenancyError):
        create_for_tenant(db, None, Product, name="x")


def test_get_tenant_dependency_isolates_two_shops_over_http(probe, make_tenant):
    a, owner_a = make_tenant("Shop A", "ownerA")
    b, owner_b = make_tenant("Shop B", "ownerB")
    probe.post("/api/_t/login", json={"user_id": owner_a.id, "client_id": a.id})
    probe.post("/api/_t/products", json={"name": "Only-in-A"})
    probe.cookies.clear()
    probe.post("/api/_t/login", json={"user_id": owner_b.id, "client_id": b.id})
    assert probe.get("/api/_t/products").json()["names"] == []


# ── audit ────────────────────────────────────────────────────────────────────

def _ctx(owner, client, **session_items):
    return ClientContext(user=owner, client=client, session=SessionData(session_items))


def _req(ip="10.1.2.3"):
    return SimpleNamespace(client=SimpleNamespace(host=ip))


def test_log_tenant_action_writes_row_with_ip(db, make_tenant):
    c, owner = make_tenant()
    log_tenant_action(db, _ctx(owner, c), _req(), "product.delete", "Deleted 'X'")
    db.commit()
    row = db.query(AuditLog).one()
    assert (row.client_id, row.user_id, row.action, row.details, row.ip_address) == \
           (c.id, owner.id, "product.delete", "Deleted 'X'", "10.1.2.3")
    assert row.user_label == owner.name


def test_support_mode_actions_are_labelled_with_the_real_super_admin(db, make_tenant):
    c, owner = make_tenant()
    ctx = _ctx(owner, c, support_mode=True, acting_super_admin_username="root")
    log_tenant_action(db, ctx, _req(), "settings.edit")
    db.commit()
    assert db.query(AuditLog).one().user_label == f"{owner.name} (via Support Mode — Super Admin 'root')"


# ── provisioning ─────────────────────────────────────────────────────────────

def test_provisioning_creates_roles_permissions_owner_and_audit(db, make_tenant):
    c, owner = make_tenant()
    roles = db.query(Role).filter_by(client_id=c.id).order_by(Role.id).all()
    assert [r.name for r in roles] == ["Owner", "Manager", "Cashier", "Worker"]
    assert [r.is_system for r in roles] == [True, False, False, False]
    total_perms = db.query(Permission).count()
    assert total_perms > 0
    for r in roles:
        assert db.query(RolePermission).filter_by(role_id=r.id).count() == total_perms
    assert owner.is_owner and owner.status == "active" and owner.role_id == roles[0].id
    assert owner.password_hash.startswith("$2b$")
    assert c.client_code.startswith("CL-") and c.status == "active"
    log = db.query(PlatformAuditLog).filter_by(action="client.create").one()
    assert log.target_client_id == c.id


def test_provisioning_rejects_unknown_plan(db, seeded):
    with pytest.raises(ProvisioningError, match="Invalid subscription plan"):
        create_client_with_owner(
            db, shop_name="X", owner_name="O", mobile="1", email=None, address=None, gst_number=None,
            plan_id=9999, subscription_expiry=date.today(), username="u", password="pw-12345678")


def test_provisioning_accepts_iso_string_expiry_and_rejects_garbage(db, seeded):
    kw = dict(shop_name="X", owner_name="O", mobile="1", email="", address=None, gst_number=None,
              plan_id=seeded.id, username="u", password="pw-12345678")
    exp = date.today() + timedelta(days=30)
    c = create_client_with_owner(db, subscription_expiry=exp.isoformat(), **kw)
    assert c.subscription_expiry == exp and c.email is None
    with pytest.raises(ProvisioningError, match="Invalid subscription expiry"):
        create_client_with_owner(db, subscription_expiry="31/12/2026", **dict(kw, username="u2"))


def test_same_username_allowed_in_two_shops(db, make_tenant):
    make_tenant("Shop A", "manager1")
    make_tenant("Shop B", "manager1")
    assert db.query(TenantUser).filter_by(username="manager1").count() == 2
