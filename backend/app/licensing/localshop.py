"""Database side of the licence (S3b): tenant mapping, first-install shop, mirror of the licence into clients / subscription_plans.

* A desktop database holds ONE shop (the singleton `clients` row). Its `client_code` must equal the licence `tenant_id` (ADR D8).
* First install (no clients row): the shop is created with client_code = tenant_id from the signed token, plus the 4 default roles,
  all permissions, the Owner user and the default branch MAIN, in ONE transaction. This copies the shape of core/provisioning.py
  (cloud function left untouched) without the Super Admin audit row and plan lookup that need a Super Admin.
* `apply_licence` mirrors expiry and limits into the local rows so the existing checks (user limit, branch limit, is_expired) follow the licence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from app.core.auth import hash_password
from app.core.provisioning import DEFAULT_ROLE_NAMES
from app.models.branch import Branch
from app.models.platform import Client, SubscriptionPlan
from app.models.tenant import Permission, Role, RolePermission, TenantUser

DESKTOP_PLAN_NAME = "Medverse Desktop"
_BIG = 1_000_000


class ShopInputError(ValueError):
    pass


@dataclass
class ShopInput:
    shop_name: str
    owner_name: str
    mobile: str
    username: str
    password: str
    email: str | None = None
    address: str | None = None
    gst_number: str | None = None

    def validate(self) -> None:
        for label, value, lo in (("Shop name", self.shop_name, 2), ("Owner name", self.owner_name, 2), ("Mobile", self.mobile, 6),
                                 ("Username", self.username, 3)):
            if not (value or "").strip() or len(value.strip()) < lo:
                raise ShopInputError(f"{label} is required.")
        if len(self.shop_name.strip()) > 200 or len(self.owner_name.strip()) > 120 or len(self.mobile.strip()) > 20:
            raise ShopInputError("A shop detail is too long.")
        if not re.match(r"^[A-Za-z0-9_.@-]{3,60}$", self.username.strip()):
            raise ShopInputError("Username may use letters, digits and . _ - @ only.")
        if len(self.password or "") < 8:
            raise ShopInputError("Password must have at least 8 characters.")


def local_client(db: Session) -> Client | None:
    return db.query(Client).order_by(Client.id).first()


def local_tenant_id(factory: sessionmaker) -> str | None:
    with factory() as db:
        c = local_client(db)
        return c.client_code if c else None


def _plan(db: Session) -> SubscriptionPlan:
    plan = db.query(SubscriptionPlan).filter_by(name=DESKTOP_PLAN_NAME).first()
    if plan is None:
        plan = SubscriptionPlan(name=DESKTOP_PLAN_NAME, price_monthly=0.0, max_users=1, max_products=_BIG, max_bills_per_month=_BIG,
                                cloud_backup=False, advanced_reports=True, barcode_module=True, multi_user=True, is_active=True, max_branches=1)
        db.add(plan)
        db.flush()
    return plan


def _apply_limits(plan: SubscriptionPlan, payload: dict) -> None:
    limits = payload.get("limits") or {}
    for field, attr in (("max_users", "max_users"), ("max_branches", "max_branches")):
        value = limits.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            setattr(plan, attr, value)


def _expiry(payload: dict):
    return datetime.strptime(payload["expires_at"], "%Y-%m-%dT%H:%M:%SZ").date()


def provision_first_install(db: Session, payload: dict, shop: ShopInput) -> Client:
    """Create the one local shop for a first activation. Caller has checked that no clients row exists."""
    shop.validate()
    Permission.seed_defaults(db)
    plan = _plan(db)
    _apply_limits(plan, payload)
    client = Client(client_code=payload["tenant_id"], shop_name=shop.shop_name.strip(), owner_name=shop.owner_name.strip(),
                    mobile=shop.mobile.strip(), email=(shop.email or "").strip() or None, address=shop.address, gst_number=shop.gst_number,
                    plan_id=plan.id, subscription_expiry=_expiry(payload), is_trial=False, status="active", created_by_type="desktop")
    db.add(client)
    db.flush()
    db.add(Branch(client_id=client.id, name="Main Store", code="MAIN", status="active", is_default=True))
    roles = {}
    for name in DEFAULT_ROLE_NAMES:
        role = Role(client_id=client.id, name=name, is_system=(name == "Owner"))
        db.add(role)
        db.flush()
        roles[name] = role
    perms = db.query(Permission).all()
    for role in roles.values():
        for perm in perms:
            db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.add(TenantUser(client_id=client.id, name=shop.owner_name.strip(), mobile=shop.mobile.strip(), username=shop.username.strip(),
                      password_hash=hash_password(shop.password), role_id=roles["Owner"].id, is_owner=True, status="active"))
    db.commit()
    return client


def apply_licence(db: Session, payload: dict) -> None:
    """Mirror expiry + limits of a verified token into the local shop (no-op when there is no local shop yet)."""
    client = local_client(db)
    if client is None or client.client_code != payload.get("tenant_id"):
        return
    plan = _plan(db)
    _apply_limits(plan, payload)
    client.plan_id = plan.id
    client.subscription_expiry = _expiry(payload)
    client.is_trial = False
    db.commit()
