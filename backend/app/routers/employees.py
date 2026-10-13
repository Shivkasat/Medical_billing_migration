"""
Client employee management as JSON — Step 5a (Flask `app/client/employees.py` sec 6, L47-L170 in billing_app_full).

Flask had HTML-form pages (`/employees`, `/employees/new`, `/employees/<id>/edit`, `/employees/<id>/toggle-status`,
`/employees/<id>/delete`) that answered with flash messages + redirects, so there was no JSON to keep 1:1. The contract
below is NEW (**D26**); the rules, the order of checks and the message texts are Flask's.

    GET    /api/employees                    user_management.view    list + plan seat usage
    GET    /api/employees/{id}               user_management.view    one (Flask: the edit form's GET)       [new]
    POST   /api/employees                    user_management.create  create
    PUT    /api/employees/{id}               user_management.edit    edit (username never changes)
    POST   /api/employees/{id}/toggle-status user_management.edit    active <-> inactive
    DELETE /api/employees/{id}               user_management.delete  delete

Shapes (success always has "success": true):
    employee = {id, name, username, mobile, role_id, role_name, is_owner, status, notes, created_at, last_login_at}
               (`password_hash` is never sent)
    list     -> {"employees": [employee, ...] owner first then by name, "limit": {"used": N, "max": M}}
                 `used` counts ALL users of the shop incl. the Owner and inactive ones (Flask `_plan_user_limit_ok`).
    get      -> {"employee": employee}
    create   -> {"id": <new id>, "message": "Employee '<name>' created."}
    update   -> {"message": "Employee updated."}
    toggle   -> {"status": "active"|"inactive", "message": "<name> is now <status>."}
    delete   -> {"message": "Employee '<name>' deleted."}

Errors (`{"success": false, "error": ...}`), D26:
    400 validation       "Name is required." / "Username is required." / "Password is required." / "Select a valid role." /
                         "Invalid status." / "<Field> is too long (max N characters)." / "<Field> must be text."
    403 plan seat limit  "Your '<plan>' plan allows up to <max> users. Upgrade your plan to add more."
    403 Owner guard      "The Owner account cannot be edited here." / "...status cannot be changed." / "...cannot be deleted."
    404 unknown id       "Employee not found."  (also another shop's id — scoped query)
    409 duplicate        "That username is already taken in your shop."

Kept from Flask: check order on create = plan limit -> username taken -> role; the role may be ANY role of the shop
(including the system Owner role — K31, tell me if you want that blocked); the Owner row can't be edited / toggled / deleted;
username is case-sensitive and can't be changed; create does NOT strip the password, edit does (Flask quirk, K31);
audit rows (`employee.create|edit|status_change|delete`) are written before the commit (Flask already did that here).

Differences from Flask (D26, all because HTML `required` / `<select>` no longer guard the input):
  * name / username / password must be non-blank on create (name on edit); status must be active|inactive; text over the
    column size (name 120, mobile 20, username 80) = 400 instead of a Postgres DataError 500.
  * PUT without `status` keeps the current status (Flask's `form.get("status", "active")` would silently re-activate).
  * A username race (two creates at once) = 409 from the UNIQUE constraint instead of a 500.
  * DELETE detaches the employee's audit rows (`tenant_audit_logs.user_id` -> NULL, `user_label` stays) and removes their
    support-handoff tokens first. Flask's plain delete violates those two FKs on Postgres once the employee has any audit
    row (K32); with D20 every audited action now leaves such a row.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.auth import hash_password
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Role, TenantUser

router = APIRouter(prefix="/api/employees", tags=["employees"])

STATUSES = ("active", "inactive")
_LIMITS = {"name": 120, "mobile": 20, "username": 80}   # String(n) columns of tenant_users


def _emp(e: TenantUser, role_name: str | None = None) -> dict:
    return {
        "id": e.id,
        "name": e.name,
        "username": e.username,
        "mobile": e.mobile,
        "role_id": e.role_id,
        "role_name": role_name if role_name is not None else (e.role.name if e.role else None),
        "is_owner": bool(e.is_owner),
        "status": e.status,
        "notes": e.notes,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "last_login_at": e.last_login_at.isoformat() if e.last_login_at else None,
    }


def _as_dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _text(data: dict, key: str, *, strip: bool = True) -> str:
    """`(form.get(key) or "").strip()` — a missing / null field is "", a non-string value is a 400 (JSON-only case)."""
    v = data.get(key)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ').capitalize()} must be text.")
    return v.strip() if strip else v


def _check_len(label: str, value: str, key: str) -> None:
    if len(value) > _LIMITS[key]:
        raise HTTPException(status_code=400, detail=f"{label} is too long (max {_LIMITS[key]} characters).")


def _role_or_400(t: TenantScope, raw: Any) -> Role:
    """Flask `scoped(Role).filter_by(id=request.form.get("role_id")).first()` — any role of THIS shop, else 'Select a valid role.'"""
    rid = None
    if isinstance(raw, int) and not isinstance(raw, bool):
        rid = raw
    elif isinstance(raw, str) and raw.strip().isdigit():
        rid = int(raw.strip())
    role = t.query(Role).filter_by(id=rid).first() if rid is not None else None
    if not role:
        raise HTTPException(status_code=400, detail="Select a valid role.")
    return role


def _get_or_404(t: TenantScope, eid: int) -> TenantUser:
    e = t.query(TenantUser).filter_by(id=eid).first()
    if not e:
        raise HTTPException(status_code=404, detail="Employee not found.")
    return e


@router.get("")
def list_employees(
    ctx: ClientContext = Depends(require_permission("user_management.view")),
    t: TenantScope = Depends(get_tenant),
):
    rows = t.query(TenantUser).order_by(TenantUser.is_owner.desc(), TenantUser.name).all()
    role_names = {r.id: r.name for r in t.query(Role).all()}
    return {
        "success": True,
        "employees": [_emp(e, role_names.get(e.role_id)) for e in rows],
        "limit": {"used": len(rows), "max": ctx.client.plan.max_users},
    }


@router.get("/{eid:int}")
def get_employee(
    eid: int,
    ctx: ClientContext = Depends(require_permission("user_management.view")),
    t: TenantScope = Depends(get_tenant),
):
    return {"success": True, "employee": _emp(_get_or_404(t, eid))}


@router.post("")
def create_employee(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("user_management.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)
    plan = ctx.client.plan
    # Flask _plan_user_limit_ok: ALL tenant users (owner + inactive included) must be below plan.max_users.
    if t.query(TenantUser).count() >= plan.max_users:
        raise HTTPException(
            status_code=403,
            detail=f"Your '{plan.name}' plan allows up to {plan.max_users} users. Upgrade your plan to add more.",
        )

    name = _text(data, "name")
    username = _text(data, "username")
    password = _text(data, "password", strip=False)   # Flask create hashes the raw value
    mobile = _text(data, "mobile")
    notes = _text(data, "notes")
    if not name:
        raise HTTPException(status_code=400, detail="Name is required.")
    if not username:
        raise HTTPException(status_code=400, detail="Username is required.")
    if not password.strip():
        raise HTTPException(status_code=400, detail="Password is required.")
    _check_len("Name", name, "name")
    _check_len("Username", username, "username")
    _check_len("Mobile", mobile, "mobile")

    if t.query(TenantUser).filter_by(username=username).first():
        raise HTTPException(status_code=409, detail="That username is already taken in your shop.")
    role = _role_or_400(t, data.get("role_id"))

    employee = t.create(
        TenantUser,
        name=name, mobile=mobile, username=username, password_hash=hash_password(password),
        role_id=role.id, is_owner=False, status="active", notes=notes,
    )
    try:
        db.flush()   # the UNIQUE(client_id, username) violation of a lost race surfaces here (or at the commit)
        log_tenant_action(db, ctx, request, "employee.create", f"Created employee '{employee.name}' ({username}), role={role.name}")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="That username is already taken in your shop.")
    return {"success": True, "id": employee.id, "message": f"Employee '{name}' created."}


@router.put("/{eid:int}")
def update_employee(
    eid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("user_management.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)
    employee = _get_or_404(t, eid)
    if employee.is_owner:
        raise HTTPException(status_code=403, detail="The Owner account cannot be edited here.")

    role = _role_or_400(t, data.get("role_id"))
    name = _text(data, "name")
    mobile = _text(data, "mobile")
    notes = _text(data, "notes")
    new_password = _text(data, "password")   # Flask edit strips the new password (create doesn't)
    if not name:
        raise HTTPException(status_code=400, detail="Name is required.")
    _check_len("Name", name, "name")
    _check_len("Mobile", mobile, "mobile")
    status = data.get("status")
    if status is None:
        status = employee.status   # D26: omitted = unchanged
    elif status not in STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status.")

    employee.name = name
    employee.mobile = mobile
    employee.role_id = role.id
    employee.notes = notes
    employee.status = status
    if new_password:
        employee.password_hash = hash_password(new_password)

    log_tenant_action(db, ctx, request, "employee.edit", f"Edited employee '{employee.name}' ({employee.username})")
    db.commit()
    return {"success": True, "message": "Employee updated."}


@router.post("/{eid:int}/toggle-status")
def toggle_employee_status(
    eid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("user_management.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    employee = _get_or_404(t, eid)
    if employee.is_owner:
        raise HTTPException(status_code=403, detail="The Owner account's status cannot be changed.")

    employee.status = "inactive" if employee.status == "active" else "active"
    log_tenant_action(db, ctx, request, "employee.status_change", f"{employee.name} -> {employee.status}")
    db.commit()
    return {"success": True, "status": employee.status, "message": f"{employee.name} is now {employee.status}."}


@router.delete("/{eid:int}")
def delete_employee(
    eid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("user_management.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    employee = _get_or_404(t, eid)
    if employee.is_owner:
        raise HTTPException(status_code=403, detail="The Owner account cannot be deleted.")

    name = employee.name
    log_tenant_action(db, ctx, request, "employee.delete", f"Deleted employee '{name}' ({employee.username})")
    # D26 / K32: these two FKs would block the delete on Postgres. The audit trail keeps `user_label`.
    db.query(AuditLog).filter(AuditLog.client_id == ctx.client.id, AuditLog.user_id == employee.id).update(
        {AuditLog.user_id: None}, synchronize_session=False
    )
    db.query(SupportHandoff).filter(SupportHandoff.tenant_user_id == employee.id).delete(synchronize_session=False)
    db.delete(employee)
    db.commit()
    return {"success": True, "message": f"Employee '{name}' deleted."}
