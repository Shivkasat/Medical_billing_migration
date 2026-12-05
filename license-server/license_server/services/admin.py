"""Admin-side business logic (dashboard S7 will call it through /admin/v1). No Super Admin / Sales Exec code is reused (owner rule D6)."""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import errors as E
from ..clock import add_months, iso
from ..context import Context
from ..crypto_util import (check_password_policy, generate_licence_key, hash_licence_key, hash_password, key_hint, new_session_token, sha256_hex,
                           verify_password)
from ..models import AdminSession, AdminUser, Customer, Device, Licence, Tenant
from ..plans import DEFAULT_OFFLINE_GRACE_DAYS, PLANS
from . import audit, mfa as mfa_svc


class Principal:
    def __init__(self, user_id: uuid.UUID, username: str, role: str, session_id: uuid.UUID, mfa: bool = False):
        self.user_id, self.username, self.role, self.session_id, self.mfa = user_id, username, role, session_id, mfa

    @property
    def actor_id(self) -> str:
        return str(self.user_id)


# ---------------------------------------------------------------- auth
def login(ctx: Context, username: str, password: str, ip: str | None, otp: str | None = None) -> dict[str, Any]:
    """Lock-out counters are committed even when the login fails, so they survive the error."""
    now = ctx.clock.now()
    s = ctx.settings
    db = ctx.sessionmaker()
    try:
        user = db.execute(select(AdminUser).where(AdminUser.username == username.strip().lower()).with_for_update()).scalar_one_or_none()
        if user is None or not user.is_active:
            verify_password(None, password)
            raise E.LoginFailed()
        if user.locked_until and user.locked_until > now:
            raise E.AccountLocked(details={"locked_until": iso(user.locked_until)})
        if not verify_password(user.password_hash, password):
            user.failed_logins += 1
            if user.failed_logins >= s.admin_max_failed_logins:
                user.locked_until = now + timedelta(minutes=s.admin_lock_minutes)
                user.failed_logins = 0
                audit.write(db, now, actor_type="system", actor_id=str(user.id), action="admin.locked", entity_type="admin_user", entity_id=str(user.id), ip=ip)
            db.commit()
            raise E.LoginFailed()
        if user.mfa_enabled:
            secret = mfa_svc.decrypt(s.mfa_key, user.totp_secret_enc) if (s.mfa_key and user.totp_secret_enc) else None
            if secret is None:
                raise E.MfaNotConfigured()                      # key lost or changed: an owner must reset the user's two-step sign-in, nobody is let in without it
            if not otp:
                raise E.MfaRequired()
            step = mfa_svc.verify(secret, otp, now.timestamp(), user.mfa_last_step)
            if step is None:                                    # a wrong code counts like a wrong password (lock-out), and looks the same
                user.failed_logins += 1
                if user.failed_logins >= s.admin_max_failed_logins:
                    user.locked_until = now + timedelta(minutes=s.admin_lock_minutes)
                    user.failed_logins = 0
                    audit.write(db, now, actor_type="system", actor_id=str(user.id), action="admin.locked", entity_type="admin_user", entity_id=str(user.id), ip=ip)
                db.commit()
                raise E.LoginFailed()
            user.mfa_last_step = step
        user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
        token = new_session_token()
        expires = now + timedelta(hours=s.admin_session_hours)
        db.add(AdminSession(user_id=user.id, token_hash=sha256_hex(token), created_at=now, expires_at=expires, ip=ip))
        audit.write(db, now, actor_type="admin", actor_id=str(user.id), action="admin.login", entity_type="admin_user", entity_id=str(user.id), ip=ip)
        db.commit()
        return {"token": token, "expires_at": iso(expires), "role": user.role, "username": user.username, "mfa_enabled": user.mfa_enabled,
                "mfa_setup_required": bool(s.admin_require_mfa and not user.mfa_enabled)}
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def principal_from_token(db: Session, token: str, now: datetime) -> Principal | None:
    row = db.execute(select(AdminSession, AdminUser).join(AdminUser, AdminUser.id == AdminSession.user_id)
                     .where(AdminSession.token_hash == sha256_hex(token))).first()
    if row is None:
        return None
    sess, user = row
    if sess.revoked_at is not None or sess.expires_at <= now or not user.is_active:
        return None
    return Principal(user.id, user.username, user.role, sess.id, bool(user.mfa_enabled))


def logout(db: Session, p: Principal, now: datetime, ip: str | None) -> None:
    sess = db.get(AdminSession, p.session_id)
    if sess and sess.revoked_at is None:
        sess.revoked_at = now
    audit.write(db, now, actor_type="admin", actor_id=p.actor_id, action="admin.logout", entity_type="admin_user", entity_id=p.actor_id, ip=ip)


def create_admin_user(db: Session, now: datetime, username: str, password: str, role: str, actor: Principal | None, ip: str | None = None) -> AdminUser:
    problem = check_password_policy(password, username)
    if problem:
        raise E.InvalidRequest(problem)
    user = AdminUser(username=username.strip().lower(), password_hash=hash_password(password), role=role, is_active=True, failed_logins=0, created_at=now)
    try:
        with db.begin_nested():
            db.add(user)
    except IntegrityError:
        raise E.Conflict("That username already exists.") from None
    audit.write(db, now, actor_type="admin" if actor else "system", actor_id=actor.actor_id if actor else None, action="admin_user.create",
                entity_type="admin_user", entity_id=str(user.id), detail={"username": user.username, "role": role}, ip=ip)
    return user


def _active_owner_count(db: Session) -> int:
    return db.execute(select(func.count()).select_from(AdminUser).where(AdminUser.role == "owner", AdminUser.is_active.is_(True))).scalar_one()


def patch_admin_user(db: Session, now: datetime, user_id: uuid.UUID, body, actor: Principal, ip: str | None) -> AdminUser:
    user = db.execute(select(AdminUser).where(AdminUser.id == user_id).with_for_update()).scalar_one_or_none()
    if user is None:
        raise E.NotFound()
    losing_owner = user.role == "owner" and user.is_active and ((body.role and body.role != "owner") or body.is_active is False)
    if losing_owner and _active_owner_count(db) <= 1:
        raise E.Conflict("There must be at least one active owner.")
    changed = {}
    if body.role is not None and body.role != user.role:
        changed["role"] = body.role
        user.role = body.role
    if body.is_active is not None and body.is_active != user.is_active:
        changed["is_active"] = body.is_active
        user.is_active = body.is_active
        if not body.is_active:
            for s in db.execute(select(AdminSession).where(AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None))).scalars():
                s.revoked_at = now
    if body.password is not None:
        problem = check_password_policy(body.password, user.username)
        if problem:
            raise E.InvalidRequest(problem)
        user.password_hash = hash_password(body.password)
        user.failed_logins, user.locked_until = 0, None
        for s in db.execute(select(AdminSession).where(AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None))).scalars():
            s.revoked_at = now
        changed["password"] = "changed"
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="admin_user.update", entity_type="admin_user", entity_id=str(user.id),
                detail={k: v for k, v in changed.items() if k != "password"} | ({"password_changed": True} if "password" in changed else {}), ip=ip)
    return user


def change_own_password(db: Session, now: datetime, p: Principal, current: str, new: str, ip: str | None) -> None:
    user = db.get(AdminUser, p.user_id)
    if not verify_password(user.password_hash, current):
        raise E.LoginFailed("Current password is wrong.")
    problem = check_password_policy(new, user.username)
    if problem:
        raise E.InvalidRequest(problem)
    user.password_hash = hash_password(new)
    for s in db.execute(select(AdminSession).where(AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None), AdminSession.id != p.session_id)).scalars():
        s.revoked_at = now
    audit.write(db, now, actor_type="admin", actor_id=p.actor_id, action="admin.password_change", entity_type="admin_user", entity_id=p.actor_id, ip=ip)


# ---------------------------------------------------------------- customers, tenants
def create_customer(db: Session, now: datetime, body, actor: Principal, ip: str | None) -> Customer:
    c = Customer(name=body.name, email=body.email, phone=body.phone, notes=body.notes, created_at=now, updated_at=now)
    db.add(c)
    db.flush()
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="customer.create", entity_type="customer", entity_id=str(c.id), detail={"name": c.name}, ip=ip)
    return c


def patch_customer(db: Session, now: datetime, customer_id: uuid.UUID, body, actor: Principal, ip: str | None) -> Customer:
    c = db.get(Customer, customer_id)
    if c is None:
        raise E.NotFound()
    fields = body.model_dump(exclude_unset=True)
    for k, v in fields.items():
        setattr(c, k, v)
    c.updated_at = now
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="customer.update", entity_type="customer", entity_id=str(c.id), detail={"fields": sorted(fields)}, ip=ip)
    return c


def create_tenant(db: Session, now: datetime, body, actor: Principal, ip: str | None) -> Tenant:
    if db.get(Customer, body.customer_id) is None:
        raise E.NotFound("Customer not found.")
    for _ in range(5):
        store_id = body.store_id or "CL-" + secrets.token_hex(4).upper()   # same shape as the SaaS gen_client_code()
        t = Tenant(customer_id=body.customer_id, store_id=store_id, name=body.name, created_at=now)
        try:
            with db.begin_nested():
                db.add(t)
            break
        except IntegrityError:
            if body.store_id:
                raise E.Conflict("That store id is already used.") from None
    else:
        raise E.Conflict("Could not generate a free store id.")
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="tenant.create", entity_type="tenant", entity_id=str(t.id), detail={"store_id": t.store_id}, ip=ip)
    return t


# ---------------------------------------------------------------- licences
def _limits(body_max_users, body_max_branches, plan_defaults: dict[str, int]) -> dict[str, int]:
    out = {}
    mu = body_max_users if body_max_users is not None else plan_defaults.get("max_users")
    mb = body_max_branches if body_max_branches is not None else plan_defaults.get("max_branches")
    if mu is not None:
        out["max_users"] = mu
    if mb is not None:
        out["max_branches"] = mb
    return out


def create_licence(db: Session, now: datetime, body, actor: Principal, ip: str | None) -> tuple[Licence, str]:
    tenant = db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise E.NotFound("Tenant not found.")
    defaults = PLANS.get(body.plan)
    if defaults is None and (body.device_limit is None):
        raise E.InvalidRequest("Unknown plan: give device_limit (and limits) explicitly for a custom plan.")
    defaults = defaults or {}
    starts = body.starts_at or now
    if body.expires_at is not None:
        expires = body.expires_at
    else:
        expires = add_months(starts, 1 if body.term == "monthly" else 12)
    if expires <= starts:
        raise E.InvalidRequest("expires_at must be after starts_at.")
    key = generate_licence_key()
    lic = Licence(tenant_id=tenant.id, key_hash=hash_licence_key(key), key_hint=key_hint(key), plan=body.plan,
                  device_limit=body.device_limit or defaults["device_limit"], term=body.term, starts_at=starts, expires_at=expires,
                  status="active", offline_grace_days=body.offline_grace_days or DEFAULT_OFFLINE_GRACE_DAYS,
                  limits=_limits(body.max_users, body.max_branches, defaults), created_at=now, updated_at=now)
    db.add(lic)
    db.flush()
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="licence.create", entity_type="licence", entity_id=str(lic.id),
                detail={"tenant": tenant.store_id, "plan": lic.plan, "term": lic.term, "device_limit": lic.device_limit, "expires_at": iso(expires), "key_hint": lic.key_hint}, ip=ip)
    return lic, key   # the plaintext key is returned ONCE to the caller and never stored


def _get_licence(db: Session, licence_id: uuid.UUID, lock: bool = False) -> Licence:
    q = select(Licence).where(Licence.id == licence_id)
    lic = db.execute(q.with_for_update() if lock else q).scalar_one_or_none()
    if lic is None:
        raise E.NotFound("Licence not found.")
    return lic


def renew_licence(db: Session, now: datetime, licence_id: uuid.UUID, body, actor: Principal, ip: str | None) -> Licence:
    """Extension starts from the later of 'old expiry' and 'now': renewing early loses no paid time, renewing late gives no free time."""
    lic = _get_licence(db, licence_id, lock=True)
    if lic.status == "revoked":
        raise E.Conflict("A revoked licence cannot be renewed. Reinstate it first.")
    term = body.term or lic.term
    old = lic.expires_at
    if body.expires_at is not None:
        new = body.expires_at
        if new <= now:
            raise E.InvalidRequest("expires_at must be in the future.")
    else:
        base = max(old, now)
        new = add_months(base, 1 if term == "monthly" else 12)
    lic.expires_at, lic.term, lic.renewed_at, lic.updated_at = new, term, now, now
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="licence.renew", entity_type="licence", entity_id=str(lic.id),
                detail={"old_expires_at": iso(old), "new_expires_at": iso(new), "term": term}, ip=ip)
    return lic


def revoke_licence(db: Session, now: datetime, licence_id: uuid.UUID, reason: str, actor: Principal, ip: str | None) -> Licence:
    lic = _get_licence(db, licence_id, lock=True)
    if lic.status == "revoked":
        raise E.Conflict("Already revoked.")
    lic.status, lic.revoked_at, lic.revoked_reason, lic.updated_at = "revoked", now, reason, now
    from . import sync_push
    sync_push.enqueue_licence(db, now, lic, "revoked", "licence revoked")
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="licence.revoke", entity_type="licence", entity_id=str(lic.id), detail={"reason": reason}, ip=ip)
    return lic


def reinstate_licence(db: Session, now: datetime, licence_id: uuid.UUID, actor: Principal, ip: str | None) -> Licence:
    lic = _get_licence(db, licence_id, lock=True)
    if lic.status != "revoked":
        raise E.Conflict("Licence is not revoked.")
    lic.status, lic.revoked_at, lic.revoked_reason, lic.updated_at = "active", None, None, now
    from . import sync_push
    sync_push.enqueue_licence(db, now, lic, "active", "licence reinstated")
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="licence.reinstate", entity_type="licence", entity_id=str(lic.id), ip=ip)
    return lic


def patch_licence(db: Session, now: datetime, licence_id: uuid.UUID, body, actor: Principal, ip: str | None) -> Licence:
    lic = _get_licence(db, licence_id, lock=True)
    changes: dict[str, Any] = {}
    if body.device_limit is not None and body.device_limit != lic.device_limit:
        active = db.execute(select(func.count()).select_from(Device).where(Device.licence_id == lic.id, Device.status == "active")).scalar_one()
        if body.device_limit < active:
            raise E.Conflict(f"{active} devices are active: deactivate some before lowering the limit to {body.device_limit}.")
        changes["device_limit"] = [lic.device_limit, body.device_limit]
        lic.device_limit = body.device_limit
    if body.plan is not None and body.plan != lic.plan:
        changes["plan"] = [lic.plan, body.plan]
        lic.plan = body.plan
    if body.offline_grace_days is not None and body.offline_grace_days != lic.offline_grace_days:
        changes["offline_grace_days"] = [lic.offline_grace_days, body.offline_grace_days]
        lic.offline_grace_days = body.offline_grace_days
    limits = dict(lic.limits or {})
    for field in ("max_users", "max_branches"):
        v = getattr(body, field)
        if v is not None and limits.get(field) != v:
            changes[field] = [limits.get(field), v]
            limits[field] = v
    lic.limits = limits
    lic.updated_at = now
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="licence.update", entity_type="licence", entity_id=str(lic.id), detail={"changes": changes}, ip=ip)
    return lic


def admin_deactivate_device(db: Session, now: datetime, device_id: uuid.UUID, actor: Principal, ip: str | None) -> Device:
    dev = db.execute(select(Device).where(Device.id == device_id).with_for_update()).scalar_one_or_none()
    if dev is None:
        raise E.NotFound("Device not found.")
    if dev.status == "active":
        dev.status, dev.deactivated_at, dev.deactivated_by = "deactivated", now, "admin"
        from . import sync_push
        sync_push.enqueue(db, now, dev, "revoked", "deactivated by an administrator")
        from ..models import Activation
        db.add(Activation(licence_id=dev.licence_id, device_id=dev.id, at=now, action="deactivate", result="ok", ip=ip))
        audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="device.deactivate", entity_type="device", entity_id=str(dev.id), detail={"by": "admin", "licence_id": str(dev.licence_id)}, ip=ip)
    return dev


# ---------------------------------------------------------------- output shapes (never include a key hash, secret hash or key)
def licence_out(lic: Licence, tenant: Tenant | None = None, active_devices: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    state = "revoked" if lic.status == "revoked" else ("expired" if now and now >= lic.expires_at else ("not_started" if now and now < lic.starts_at else "active"))
    out = {
        "id": str(lic.id), "tenant_id": str(lic.tenant_id), "key_hint": lic.key_hint, "plan": lic.plan, "term": lic.term,
        "device_limit": lic.device_limit, "limits": lic.limits, "starts_at": iso(lic.starts_at), "expires_at": iso(lic.expires_at),
        "status": lic.status, "state": state, "offline_grace_days": lic.offline_grace_days,
        "revoked_at": iso(lic.revoked_at) if lic.revoked_at else None, "revoked_reason": lic.revoked_reason,
        "renewed_at": iso(lic.renewed_at) if lic.renewed_at else None, "created_at": iso(lic.created_at),
    }
    if tenant is not None:
        out["store_id"] = tenant.store_id
    if active_devices is not None:
        out["active_devices"] = active_devices
    return out


def device_out(d: Device) -> dict[str, Any]:
    return {
        "id": str(d.id), "licence_id": str(d.licence_id), "name": d.name, "status": d.status, "app_version": d.app_version,
        "first_seen_at": iso(d.first_seen_at), "last_seen_at": iso(d.last_seen_at),
        "deactivated_at": iso(d.deactivated_at) if d.deactivated_at else None, "deactivated_by": d.deactivated_by,
        "fingerprint_prefix": d.fingerprint_hash[:8],
    }


def customer_out(c: Customer) -> dict[str, Any]:
    return {"id": str(c.id), "name": c.name, "email": c.email, "phone": c.phone, "notes": c.notes, "created_at": iso(c.created_at)}


def tenant_out(t: Tenant) -> dict[str, Any]:
    return {"id": str(t.id), "customer_id": str(t.customer_id), "store_id": t.store_id, "name": t.name, "created_at": iso(t.created_at)}


def admin_user_out(u: AdminUser) -> dict[str, Any]:
    return {"id": str(u.id), "username": u.username, "role": u.role, "is_active": u.is_active, "last_login_at": iso(u.last_login_at) if u.last_login_at else None,
            "mfa_enabled": bool(u.mfa_enabled)}


# ---------------------------------------------------------------- two-step sign-in (S7)
def mfa_setup(ctx: Context, db: Session, p: Principal, ip: str | None) -> dict[str, Any]:
    """Make a NEW secret (not active yet) and show it once. Calling it again before enabling replaces the pending secret."""
    if not ctx.settings.mfa_key:
        raise E.MfaNotConfigured()
    user = db.get(AdminUser, p.user_id)
    if user.mfa_enabled:
        raise E.MfaState("Two-step sign-in is already on. Turn it off first to set it up again.")
    secret = mfa_svc.new_secret()
    user.totp_secret_enc, user.mfa_last_step = mfa_svc.encrypt(ctx.settings.mfa_key, secret), None
    audit.write(db, ctx.clock.now(), actor_type="admin", actor_id=p.actor_id, action="admin.mfa_setup", entity_type="admin_user", entity_id=p.actor_id, ip=ip)
    return {"secret": secret, "otpauth_uri": mfa_svc.otpauth_uri(secret, user.username),
            "notice": "Scan this in an authenticator app, then confirm with a code. The secret is not shown again."}


def mfa_enable(ctx: Context, db: Session, p: Principal, code: str, ip: str | None) -> None:
    user = db.get(AdminUser, p.user_id)
    if user.mfa_enabled or not user.totp_secret_enc or not ctx.settings.mfa_key:
        raise E.MfaState("Start the set-up first.")
    secret = mfa_svc.decrypt(ctx.settings.mfa_key, user.totp_secret_enc)
    step = mfa_svc.verify(secret, code, ctx.clock.now().timestamp(), None) if secret else None
    if step is None:
        raise E.InvalidRequest("That code is not right. Check the time on your phone and try the next code.")
    user.mfa_enabled, user.mfa_last_step = True, step
    now = ctx.clock.now()
    for s in db.execute(select(AdminSession).where(AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None), AdminSession.id != p.session_id)).scalars():
        s.revoked_at = now                                      # other sessions were opened without the second factor
    audit.write(db, now, actor_type="admin", actor_id=p.actor_id, action="admin.mfa_enable", entity_type="admin_user", entity_id=p.actor_id, ip=ip)


def mfa_disable(ctx: Context, db: Session, p: Principal, password: str, code: str, ip: str | None) -> None:
    user = db.get(AdminUser, p.user_id)
    if not user.mfa_enabled:
        raise E.MfaState("Two-step sign-in is not on.")
    secret = mfa_svc.decrypt(ctx.settings.mfa_key, user.totp_secret_enc) if (ctx.settings.mfa_key and user.totp_secret_enc) else None
    if not verify_password(user.password_hash, password) or secret is None or mfa_svc.verify(secret, code, ctx.clock.now().timestamp(), user.mfa_last_step) is None:
        raise E.LoginFailed("Password or code is wrong.")
    user.mfa_enabled, user.totp_secret_enc, user.mfa_last_step = False, None, None
    audit.write(db, ctx.clock.now(), actor_type="admin", actor_id=p.actor_id, action="admin.mfa_disable", entity_type="admin_user", entity_id=p.actor_id, ip=ip)


def mfa_reset(db: Session, now: datetime, user_id: uuid.UUID, actor: Principal, ip: str | None) -> AdminUser:
    """Owner only: the user lost the phone. Their sessions end; with LICENSE_ADMIN_REQUIRE_MFA they must set it up again at the next sign-in."""
    user = db.get(AdminUser, user_id)
    if user is None:
        raise E.NotFound()
    user.mfa_enabled, user.totp_secret_enc, user.mfa_last_step = False, None, None
    for s in db.execute(select(AdminSession).where(AdminSession.user_id == user.id, AdminSession.revoked_at.is_(None))).scalars():
        s.revoked_at = now
    audit.write(db, now, actor_type="admin", actor_id=actor.actor_id, action="admin.mfa_reset", entity_type="admin_user", entity_id=str(user.id), ip=ip)
    return user
