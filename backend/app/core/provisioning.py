"""
Shared "Create Client" logic (port of app/core/provisioning.py), used by BOTH the Super Admin and
the Sales Executive portals so the two can never drift apart.

On success this creates, in ONE transaction:
  - Client row (unique client_code)
  - 4 default Roles: Owner, Manager, Cashier, Worker
  - EVERY permission for ALL four roles (so enforcement of @permission_required doesn't lock staff
    out on day one; the Owner then restricts roles in the permissions UI)
  - the Owner TenantUser (is_owner=True)
  - the default Branch "Main Store" (code MAIN)
  - a PlatformAuditLog row "client.create"
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.core.auth import hash_password
from app.models.branch import Branch
from app.models.platform import Client, PlatformAuditLog, SubscriptionPlan
from app.models.tenant import Permission, Role, RolePermission, TenantUser

DEFAULT_ROLE_NAMES = ["Owner", "Manager", "Cashier", "Worker"]


class ProvisioningError(Exception):
    pass


def _as_date(value) -> date:
    # Flask passed the raw form string straight to the Date column; accept date or ISO string here.
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise ProvisioningError("Invalid subscription expiry date (use YYYY-MM-DD).")


def create_client_with_owner(
    db: Session,
    *,
    shop_name, owner_name, mobile, email, address, gst_number,
    plan_id, subscription_expiry, username, password,
    is_trial=False, sales_executive_id=None,
    created_by_type="super_admin", created_by_id=None,
) -> Client:
    plan = db.get(SubscriptionPlan, plan_id)
    if not plan:
        raise ProvisioningError("Invalid subscription plan.")
    expiry = _as_date(subscription_expiry)

    client = Client(
        shop_name=shop_name.strip(),
        owner_name=owner_name.strip(),
        mobile=mobile.strip(),
        email=(email or "").strip() or None,
        address=address,
        gst_number=gst_number,
        plan_id=plan.id,
        subscription_expiry=expiry,
        is_trial=is_trial,
        status="active",
        sales_executive_id=sales_executive_id,
        created_by_type=created_by_type,
    )
    db.add(client)
    db.flush()   # get client.id without committing yet

    # Every client starts with one default branch (D37); more branches are added by the owner within the limit.
    db.add(Branch(client_id=client.id, name="Main Store", code="MAIN", status="active", is_default=True))

    roles_by_name: dict[str, Role] = {}
    for role_name in DEFAULT_ROLE_NAMES:
        role = Role(client_id=client.id, name=role_name, is_system=(role_name == "Owner"))
        db.add(role)
        db.flush()
        roles_by_name[role_name] = role

    all_perms = db.query(Permission).all()
    for role in roles_by_name.values():
        for perm in all_perms:
            db.add(RolePermission(role_id=role.id, permission_id=perm.id))

    db.add(TenantUser(
        client_id=client.id,
        name=owner_name.strip(),
        mobile=mobile.strip(),
        username=username.strip(),
        password_hash=hash_password(password),
        role_id=roles_by_name["Owner"].id,
        is_owner=True,
        status="active",
    ))

    db.add(PlatformAuditLog(
        actor_type=created_by_type,
        actor_id=created_by_id or 0,
        action="client.create",
        target_client_id=client.id,
        details=f"Created client '{shop_name}' on plan '{plan.name}'.",
    ))

    db.commit()
    return client


def default_trial_expiry(days: int = 14) -> date:
    return date.today() + timedelta(days=days)
