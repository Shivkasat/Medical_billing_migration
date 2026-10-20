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
        Idempotent seed of the permission catalog.
        Uses a single bulk query instead of N per-permission queries.
        FastAPI port: takes the SQLAlchemy Session explicitly (no Flask-SQLAlchemy `db.session`).
        """
        catalog = {
            "Billing":        ["view", "create", "edit", "delete", "print", "whatsapp_invoice"],
            "Inventory":      ["view", "add", "edit", "delete"],
            "Purchase":       ["view", "create", "return"],
            "Supplier":       ["view", "create", "edit", "delete"],
            "Customer":       ["view", "create", "edit", "delete"],
            "Doctor":         ["view", "create", "edit", "delete"],
            "Reports":        ["daily", "monthly", "profit", "expense", "expiry"],
            "Settings":       ["view", "edit"],
            "Backup":         ["export", "import"],
            "User_Management":["view", "create", "edit", "delete"],
            "Repair_Module":  ["view", "create", "edit"],
            "Warranty_Module":["view", "create", "edit"],
            "Barcode":        ["use", "generate"],
            "GST":            ["edit"],
            "Discount":       ["apply"],
            "Price_Editing":  ["edit"],
            "Export":         ["use"],
            "Import":         ["use"],
            "Notifications":  ["view", "invoice_email", "send", "manage"],   # email invoices + payment reminders (own module: Billing labels stay as they were)
        }
        # Single query to fetch all existing codes — no per-row DB round-trips
        existing_codes = {code for (code,) in db.query(Permission.code).all()}

        new_perms = []
        for module, actions in catalog.items():
            for action in actions:
                code = f"{module.lower()}.{action}"
                if code not in existing_codes:
                    new_perms.append(Permission(
                        code=code,
                        module=module.replace("_", " "),
                        label=action.replace("_", " ").title(),
                    ))

        if new_perms:
            db.add_all(new_perms)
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
