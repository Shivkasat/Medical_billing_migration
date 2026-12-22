"""
TENANT-SCOPED models — every table belongs to exactly one Client via client_id.
All queries against these MUST be filtered by the logged-in user's client_id.
See app/core/tenancy.py for the enforcement helper.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Session, declared_attr, relationship

from app.database import Base


def _now():
    return datetime.now(timezone.utc)


class TenantMixin:
    """Mix into any model that must be tenant-isolated."""
    @declared_attr
    def client_id(cls):
        return Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)


# ── Permission catalog (single source of truth) ───────────────────────────────
# Code = module.lower() + "." + action. Only capabilities that the backend actually enforces (or, for billing.print,
# that the UI gates) belong here. Audited against routers/ + frontend/src (see PERMISSION_AUDIT.md).
PERMISSION_CATALOG: dict[str, list[str]] = {
    "Billing":        ["view", "create", "edit", "delete", "print", "whatsapp_invoice"],
    "Inventory":      ["view", "add", "edit", "delete"],
    "Purchase":       ["view", "create", "return"],
    "Supplier":       ["view", "create", "edit", "delete"],
    "Customer":       ["view", "create", "edit", "delete"],
    "Doctor":         ["view", "create", "edit", "delete"],
    "Expense":        ["view", "create", "edit", "delete"],   # shop expenses (rent, salary...) that feed Net Profit; new in migration 0023
    "Reports":        ["daily", "monthly", "profit", "expiry"],
    "Settings":       ["view", "edit"],
    "User_Management": ["view", "create", "edit", "delete"],
    "Export":         ["use"],
    "Notifications":  ["view", "invoice_email", "send", "manage"],   # email invoices + payment reminders (shown as "Reminders")
    "Website":        ["view", "edit", "orders_view", "orders_manage"],   # storefront builder + online orders
    "WhatsApp":       ["view", "edit"],                                    # WhatsApp enquiry bot connection (Config > WhatsApp)
}

# Role-editor wording. Codes never change; only the module card title / checkbox text shown to the owner.
MODULE_DISPLAY: dict[str, str] = {"Notifications": "Reminders"}
LABEL_OVERRIDES: dict[str, str] = {
    "notifications.view": "View Reminders",
    "notifications.invoice_email": "Email Invoices",
    "notifications.send": "Send Reminders",
    "notifications.manage": "Manage Reminder Settings & Automation",
    "website.view": "View Website Settings",
    "website.edit": "Edit Website",
    "website.orders_view": "View Online Orders",
    "website.orders_manage": "Manage Online Orders",
    "whatsapp.view": "View WhatsApp Settings",
    "whatsapp.edit": "Edit WhatsApp Settings",
}
# When one of these codes is created for the first time, every role that holds the old code gets it too, so nobody
# loses access that the old code gave them (website / WhatsApp used to be settings.*, online orders used billing.*).
COPY_GRANTS_FROM: dict[str, str] = {
    "website.view": "settings.view",
    "website.edit": "settings.edit",
    "website.orders_view": "billing.view",
    "website.orders_manage": "billing.create",
    "whatsapp.view": "settings.view",
    "whatsapp.edit": "settings.edit",
}


def _display(module: str, code: str, action: str) -> tuple[str, str]:
    return (MODULE_DISPLAY.get(module, module.replace("_", " ")),
            LABEL_OVERRIDES.get(code, action.replace("_", " ").title()))

# Seeded by older releases (mobile-shop era) but never checked by any route, page or test, and with no matching feature
# (repair / warranty modules do not exist; GST, discount, price and barcode are plain fields / shared lookups covered by
# billing.* and inventory.*; the old `reports.expense` had no feature behind it (shop expenses now exist as module 5 with their own expense.* codes, migration 0023); the incomplete JSON backup routes now return 410).
# seed_defaults() and migration 0016 delete these rows (and any role_permissions pointing at them).
RETIRED_PERMISSION_CODES: tuple[str, ...] = (
    "backup.export", "backup.import",  # incomplete JSON backup retired; desktop recovery is owner-only
    "reports.expense",
    "repair_module.view", "repair_module.create", "repair_module.edit",
    "warranty_module.view", "warranty_module.create", "warranty_module.edit",
    "barcode.use", "barcode.generate",
    "gst.edit", "discount.apply", "price_editing.edit",
    "import.use",
)


def catalog_codes() -> set[str]:
    """Every permission code the application supports."""
    return {f"{m.lower()}.{a}" for m, actions in PERMISSION_CATALOG.items() for a in actions}


# ── Dynamic RBAC ────────────────────────────────────────────────────────────

class Role(Base, TenantMixin):
    """
    A role belongs to a specific client, so "Senior Cashier" at Shop A is a
    totally separate row from "Senior Cashier" at Shop B.
    """
    __tablename__ = "roles"

    id         = Column(Integer, primary_key=True)
    name       = Column(String(80), nullable=False)
    is_system  = Column(Boolean, default=False)   # True for built-in Owner role
    created_at = Column(DateTime(timezone=True), default=_now)

    __table_args__ = (
        UniqueConstraint("client_id", "name", name="uq_role_per_client"),
    )

    permissions = relationship(
        "RolePermission", back_populates="role", cascade="all, delete-orphan",
        lazy="joined",          # eager-load permissions so has_permission() is O(1) queries
    )
    users = relationship("TenantUser", back_populates="role")


class Permission(Base):
    """
    Global catalog of permissions (not tenant-scoped). New permissions can be
    added here by the platform without touching application code that checks
    them, because all checks go through current_user.has_permission(code).
    """
    __tablename__ = "permissions"

    id     = Column(Integer, primary_key=True)
    code   = Column(String(100), unique=True, nullable=False)   # "billing.delete"
    module = Column(String(50), nullable=False)                 # "Billing"
    label  = Column(String(120), nullable=False)                # "Delete Bill"

    @staticmethod
    def seed_defaults(db: Session):
        """
        Idempotent sync of the permission catalog (PERMISSION_CATALOG):
          * inserts codes that are missing (one bulk query, no per-row round-trips);
          * re-words module / label of the codes listed in LABEL_OVERRIDES (code never changes);
          * when a code is created for the first time and COPY_GRANTS_FROM names an old code, copies the old code's role
            assignments to it once, so nobody loses access (website.* / whatsapp.* used to be settings.*);
          * deletes RETIRED_PERMISSION_CODES together with their role_permissions rows (they are enforced nowhere, so no
            access changes); every other row and every other role assignment is left untouched.
        FastAPI port: takes the SQLAlchemy Session explicitly (no Flask-SQLAlchemy `db.session`).
        """
        existing = {p.code: p for p in db.query(Permission).all()}

        new_perms = []
        changed = False
        for module, actions in PERMISSION_CATALOG.items():
            for action in actions:
                code = f"{module.lower()}.{action}"
                shown_module, shown_label = _display(module, code, action)
                row = existing.get(code)
                if row is None:
                    new_perms.append(Permission(code=code, module=shown_module, label=shown_label))
                elif code in LABEL_OVERRIDES and (row.module, row.label) != (shown_module, shown_label):
                    row.module, row.label = shown_module, shown_label   # re-word only the codes we manage
                    changed = True
        if new_perms:
            db.add_all(new_perms)
            db.flush()
            for p in new_perms:   # keep existing access when a code is split out of settings.* / billing.*
                src = existing.get(COPY_GRANTS_FROM.get(p.code, ""))
                if src is None:
                    continue
                role_ids = [rid for (rid,) in db.query(RolePermission.role_id).filter(RolePermission.permission_id == src.id).all()]
                db.add_all(RolePermission(role_id=rid, permission_id=p.id) for rid in role_ids)

        retired_ids = [pid for (pid,) in db.query(Permission.id).filter(Permission.code.in_(RETIRED_PERMISSION_CODES)).all()]
        if retired_ids:
            db.query(RolePermission).filter(RolePermission.permission_id.in_(retired_ids)).delete(synchronize_session=False)
            db.query(Permission).filter(Permission.id.in_(retired_ids)).delete(synchronize_session=False)

        if new_perms or retired_ids or changed:
            db.commit()


class RolePermission(Base):
    """Join table — the actual checked checkboxes for a role."""
    __tablename__ = "role_permissions"

    id            = Column(Integer, primary_key=True)
    role_id       = Column(Integer, ForeignKey("roles.id"), nullable=False)
    permission_id = Column(Integer, ForeignKey("permissions.id"), nullable=False)

    role       = relationship("Role", back_populates="permissions")
    permission = relationship("Permission", lazy="joined")   # eager-load permission row

    __table_args__ = (
        UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),
    )


# ── Tenant users ─────────────────────────────────────────────────────────────

class TenantUser(Base, TenantMixin):
    """Every human who logs into the Client Portal (owner or employee)."""
    __tablename__ = "tenant_users"

    id            = Column(Integer, primary_key=True)
    name          = Column(String(120), nullable=False)
    mobile        = Column(String(20), nullable=True)
    username      = Column(String(80), nullable=False)
    password_hash = Column(String(255), nullable=False)

    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    role    = relationship("Role", back_populates="users")

    is_owner   = Column(Boolean, default=False, nullable=False)
    status     = Column(String(20), default="active")   # active | inactive
    notes      = Column(Text, nullable=True)

    created_at    = Column(DateTime(timezone=True), default=_now)
    last_login_at = Column(DateTime(timezone=True), nullable=True)

    client = relationship("Client", back_populates="users")

    __table_args__ = (
        # Usernames only need to be unique within a client, not globally.
        UniqueConstraint("client_id", "username", name="uq_username_per_client"),
    )

    def has_permission(self, code: str) -> bool:
        """
        O(1) check — Role.permissions is eager-loaded (lazy='joined') so this
        iterates an already-fetched list; no extra DB queries.
        """
        if self.is_owner:
            return True
        return any(rp.permission.code == code for rp in self.role.permissions)

    @property
    def permission_codes(self) -> set:
        """Convenience set of all permission codes for this user."""
        if self.is_owner:
            return {"*"}
        return {rp.permission.code for rp in self.role.permissions}


class AuditLog(Base, TenantMixin):
    """Tenant-level audit trail — scoped per shop, not global."""
    __tablename__ = "tenant_audit_logs"

    id         = Column(Integer, primary_key=True)
    user_id    = Column(Integer, ForeignKey("tenant_users.id"), nullable=True)
    user_label = Column(String(120), nullable=True)
    action     = Column(String(100), nullable=False)
    details    = Column(Text, nullable=True)
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now)
    branch_id  = Column(Integer, ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)   # migration 0016; the branch the action was done in
