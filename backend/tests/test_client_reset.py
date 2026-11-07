"""
Super Admin "Reset Client Data" (2026-11-06): POST /api/superadmin/clients/{id}/reset-data  (core/client_reset.py).

Kept: client row, plan / expiry / status, owner login (same password), payments, default branch, Owner + default staff roles.
Removed: everything else of that shop. Other shops are never touched.
STATUS WHEN WRITTEN: NOT RUN in the assistant sandbox (you run tests on your machine):
    pytest tests/test_client_reset.py
In-memory SQLite only (no FK enforcement), so Postgres-specific behaviour is UNVERIFIED.
"""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.auth import verify_password
from app.database import Base
from app.main import app
from app.core.client_reset import KEEP_TABLES
from app.models.branch import Branch, UserBranch
from app.models.business import Customer, Expense, Product, Sale, ShopSetting, Supplier
from app.models.platform import Client, Payment, PlatformAuditLog
from app.models.storefront import StorefrontConfig
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser
from app.core.auth import hash_password
from tests.test_superadmin import BASE, _admin, _client_with_owner, _err, _login, _plan, _pay

OWNER_PW = "owner-pass-1"


@pytest.fixture()
def root(db, seeded):
    return _admin(db)


@pytest.fixture()
def logged(client, root):
    assert _login(client).status_code == 200
    return client


@pytest.fixture()
def pro(db, seeded):
    return _plan(db)


def _fill(db, c):
    """Give the shop some data of every common kind."""
    cid = c.id
    owner = db.query(TenantUser).filter_by(client_id=cid, is_owner=True).one()
    cashier_role = db.query(Role).filter_by(client_id=cid, name="Cashier").one()
    custom = Role(client_id=cid, name="Night Staff")
    db.add(custom)
    db.flush()
    db.add(RolePermission(role_id=custom.id, permission_id=db.query(Permission).first().id))
    emp = TenantUser(client_id=cid, name="Emp", username="emp1", password_hash=hash_password("x-pass-1"),
                     role_id=cashier_role.id, is_owner=False, status="active")
    db.add(emp)
    extra = Branch(client_id=cid, name="Civil Lines", code="CIVIL", status="active", is_default=False)
    db.add(extra)
    db.flush()
    db.add(UserBranch(client_id=cid, user_id=emp.id, branch_id=extra.id))
    db.add(Product(client_id=cid, name="Paracetamol"))
    db.add(Supplier(client_id=cid, agency_name="Agency"))
    db.add(Customer(client_id=cid, name="Cust", mobile="9000000009"))
    db.add(Expense(client_id=cid, category="Rent", amount=100, expense_date=date.today()))
    db.add(ShopSetting(client_id=cid, key="invoice_prefix", value="X"))
    db.add(AuditLog(client_id=cid, user_id=emp.id, user_label="Emp", action="x"))
    db.add(StorefrontConfig(client_id=cid, slug="reset-test-shop"))
    db.commit()
    return owner


def _counts(db, cid):
    db.expire_all()
    out = {}
    for t in Base.metadata.sorted_tables:
        if "client_id" in t.c:
            out[t.name] = db.execute(select(func.count()).select_from(t).where(t.c.client_id == cid)).scalar()
    return out


def _owner_login(c, username="owner1"):
    return c.post("/api/auth/login", json={"username": username, "password": OWNER_PW})


def test_reset_needs_super_admin(client, db, pro):
    c = _client_with_owner(db, pro)
    assert client.post(f"{BASE}/clients/{c.id}/reset-data", json={"confirm_code": c.client_code}).status_code == 403


def test_reset_unknown_client_is_404(logged):
    assert logged.post(f"{BASE}/clients/99999/reset-data", json={"confirm_code": "CL-X"}).status_code == 404


@pytest.mark.parametrize("body", [{}, {"confirm_code": ""}, {"confirm_code": "wrong"}, {"confirm_code": 5}])
def test_wrong_confirmation_changes_nothing(logged, db, pro, body):
    c = _client_with_owner(db, pro)
    _fill(db, c)
    before = _counts(db, c.id)
    r = logged.post(f"{BASE}/clients/{c.id}/reset-data", json=body)
    assert r.status_code == 400, r.text
    assert _counts(db, c.id) == before
    assert not db.query(PlatformAuditLog).filter_by(action="client.reset_data").all()


def test_reset_keeps_client_owner_payments_and_clears_the_rest(logged, db, pro):
    c = _client_with_owner(db, pro)
    _pay(db, c, pro, 500.0)
    _fill(db, c)
    other = _client_with_owner(db, pro, shop="Other Shop", username="owner2")
    _fill(db, other)
    other_before = _counts(db, other.id)
    plan_id, expiry, code = c.plan_id, c.subscription_expiry, c.client_code

    r = logged.post(f"{BASE}/clients/{c.id}/reset-data", json={"confirm_code": code.lower()})   # case-insensitive
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True and data["total_removed"] > 0
    assert data["removed"]["products"] == 1 and data["removed"]["tenant_users"] == 1
    assert "owner1" in data["message"]

    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.plan_id, c.subscription_expiry, c.client_code, c.status) == (plan_id, expiry, code, "active")
    assert c.force_logout_after is not None
    assert db.query(Payment).filter_by(client_id=c.id).count() == 1

    owner = db.query(TenantUser).filter_by(client_id=c.id).one()          # ONLY the owner is left
    assert owner.is_owner and verify_password(OWNER_PW, owner.password_hash)

    roles = {r.name: r for r in db.query(Role).filter_by(client_id=c.id)}
    assert set(roles) == {"Owner", "Manager", "Cashier", "Worker"}        # custom role gone, defaults back
    n_perm = db.query(Permission).count()
    for name in ("Manager", "Cashier", "Worker"):
        assert db.query(RolePermission).filter_by(role_id=roles[name].id).count() == n_perm

    branches = db.query(Branch).filter_by(client_id=c.id).all()
    assert [(b.code, b.is_default) for b in branches] == [("MAIN", True)]

    assert _counts(db, other.id) == other_before                          # other shop untouched

    log = db.query(PlatformAuditLog).filter_by(action="client.reset_data").one()
    assert log.target_client_id == c.id and "products 1" in log.details


def test_nothing_with_a_client_id_survives_except_the_allowed_rows(logged, db, pro):
    """Guards future tables: a new tenant table is wiped automatically unless it is listed in KEEP_TABLES."""
    c = _client_with_owner(db, pro)
    _pay(db, c, pro, 500.0)
    _fill(db, c)
    assert logged.post(f"{BASE}/clients/{c.id}/reset-data", json={"confirm_code": c.client_code}).status_code == 200
    allowed = {"tenant_users": 1, "roles": 4, "branches": 1}
    for table, n in _counts(db, c.id).items():
        if table in KEEP_TABLES:
            continue
        assert n == allowed.get(table, 0), f"{table} still has {n} rows"


def test_owner_can_log_in_again_but_old_session_is_dead(logged, db, pro):
    c = _client_with_owner(db, pro, password=OWNER_PW)
    _fill(db, c)
    with TestClient(app) as shop:
        assert _owner_login(shop).status_code == 200
        assert shop.get("/api/auth/me").status_code == 200
        assert logged.post(f"{BASE}/clients/{c.id}/reset-data", json={"confirm_code": c.client_code}).status_code == 200
        _err(shop.get("/api/auth/me"), 403, "Access Denied")
        assert _owner_login(shop).status_code == 200
        assert shop.get("/api/auth/me").status_code == 200


def test_client_without_owner_is_409_and_untouched(logged, db, pro):
    c = _client_with_owner(db, pro)
    _fill(db, c)
    db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).update({"is_owner": False})
    db.commit()
    before = _counts(db, c.id)
    r = logged.post(f"{BASE}/clients/{c.id}/reset-data", json={"confirm_code": c.client_code})
    assert r.status_code == 409, r.text
    assert _counts(db, c.id) == before


def test_second_reset_is_harmless(logged, db, pro):
    c = _client_with_owner(db, pro)
    _fill(db, c)
    for _ in range(2):
        assert logged.post(f"{BASE}/clients/{c.id}/reset-data", json={"confirm_code": c.client_code}).status_code == 200
    assert db.query(TenantUser).filter_by(client_id=c.id).count() == 1
    assert db.query(Role).filter_by(client_id=c.id).count() == 4
