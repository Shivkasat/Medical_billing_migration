"""
Super Admin "Reset Client Data" (2026-11-06) - wipe everything a shop has entered and leave it as a brand-new client.

KEPT (the shop can log in and carry on straight away):
  * the `clients` row itself: shop details, plan, subscription expiry, trial flag, status, sales executive, branch limit
  * the Owner login(s) (`tenant_users.is_owner = true`) with the same username + password
  * the Owner role (+ its permissions) and the Manager / Cashier / Worker roles (permissions set back to ALL, exactly like
    core/provisioning.py creates them)
  * the default branch (code MAIN); a new "Main Store" is created if the client somehow has none
  * platform-side history that is not the shop's own data: `payments` (subscription payments) and the `platform_audit_logs`
    / `broadcasts` rows that merely point at the client

REMOVED: every other row of every table that has a `client_id` column - sales, bills, products, batches, purchases,
suppliers, customers, doctors, expenses, drafts, settings, other employees + their branch assignments, custom roles, extra
branches, tenant audit log, reminders / notifications, WhatsApp connection + messages, the whole storefront (config, domains,
orders, assets...), uploaded websites (versions, builds, files, publication) and open support-login tokens.

The table list is NOT hard-coded: it is read from `Base.metadata`, so a table added in a later migration is wiped too unless it
is added to KEEP_TABLES on purpose (tests/test_client_reset.py checks this). Everything runs inside the caller's transaction,
children before parents (reverse `sorted_tables`), so a failure leaves the shop untouched.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import and_, delete, select
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.provisioning import DEFAULT_ROLE_NAMES
from app.database import Base
from app.models.branch import Branch
from app.models.platform import Client
from app.models.tenant import Permission, Role, RolePermission, TenantUser

# Tables that have a client_id column but are the PLATFORM's record about the client, not the shop's data.
KEEP_TABLES = frozenset({"payments"})

# Default roles besides the Owner role (which belongs to the owner login and is always kept).
_OTHER_DEFAULT_ROLES = tuple(n for n in DEFAULT_ROLE_NAMES if n != "Owner")


class ResetError(Exception):
    """The reset cannot run (nothing was changed)."""


@dataclass
class ResetResult:
    removed: dict[str, int] = field(default_factory=dict)   # table -> rows deleted (only tables where something was deleted)
    owner_usernames: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(self.removed.values())

    def summary(self, limit: int = 12) -> str:
        """Short text for the audit log: the biggest tables first."""
        top = sorted(self.removed.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
        text = ", ".join(f"{t} {n}" for t, n in top)
        more = len(self.removed) - len(top)
        return f"{self.total} rows removed" + (f" ({text}{f', +{more} more tables' if more > 0 else ''})" if text else "")


def reset_client_data(db: Session, client: Client) -> ResetResult:
    """Delete the shop's data (see the module docstring). Flushes only - the CALLER commits (or rolls back)."""
    cid = client.id

    owners = db.execute(
        select(TenantUser.username, TenantUser.role_id).where(TenantUser.client_id == cid, TenantUser.is_owner.is_(True))
    ).all()
    if not owners:
        raise ResetError("This client has no owner login, so nobody could log in after a reset. Nothing was changed.")
    keep_role_ids = sorted({role_id for _, role_id in owners})

    keep_branch_id = db.execute(
        select(Branch.id).where(Branch.client_id == cid, Branch.is_default.is_(True)).order_by(Branch.id).limit(1)
    ).scalar()

    role_perm = RolePermission.__table__
    result = ResetResult(owner_usernames=[u for u, _ in owners])

    # Children first: reversed sorted_tables puts a table before every table it references.
    for table in reversed(Base.metadata.sorted_tables):
        if "client_id" not in table.c or table.name in KEEP_TABLES:
            continue
        cond = table.c.client_id == cid
        if table.name == "tenant_users":
            cond = and_(cond, table.c.is_owner.is_(False))
        elif table.name == "roles":
            # custom roles go; the owner's role and the default Manager / Cashier / Worker roles stay (permissions re-set below)
            cond = and_(cond, table.c.id.not_in(keep_role_ids), table.c.name.not_in(_OTHER_DEFAULT_ROLES))
            db.execute(delete(role_perm).where(role_perm.c.role_id.in_(select(table.c.id).where(cond))))
        elif table.name == "branches" and keep_branch_id is not None:
            cond = and_(cond, table.c.id != keep_branch_id)
        n = db.execute(delete(table).where(cond)).rowcount or 0
        if n:
            result.removed[table.name] = n

    # Branch: a client always has exactly one default branch.
    if keep_branch_id is None:
        db.add(Branch(client_id=cid, name="Main Store", code="MAIN", status="active", is_default=True))

    # Roles: back to the provisioning state - the three default staff roles exist and hold EVERY permission.
    perm_ids = [pid for (pid,) in db.execute(select(Permission.id)).all()]
    existing = {name: rid for rid, name in db.execute(select(Role.id, Role.name).where(Role.client_id == cid)).all()}
    for name in _OTHER_DEFAULT_ROLES:
        if name in existing:
            db.execute(delete(role_perm).where(role_perm.c.role_id == existing[name]))
        else:
            role = Role(client_id=cid, name=name, is_system=False)
            db.add(role)
            db.flush()
            existing[name] = role.id
        for pid in perm_ids:
            db.add(RolePermission(role_id=existing[name], permission_id=pid))

    # Every session of this shop (the owner's included) must log in again: the data they were looking at is gone.
    client.force_logout_after = datetime.now(timezone.utc)
    db.flush()
    return result
