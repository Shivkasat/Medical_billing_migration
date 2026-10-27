"""
Client role management + permission grid as JSON — Step 5b (Flask `app/client/employees.py` sec 7 + 8, L173-L295 in
billing_app_full).

Flask had HTML-form pages (`/roles`, `/roles/new`, `/roles/<id>/rename`, `/roles/<id>/delete`, `/roles/<id>/permissions`),
so the contract below is NEW (**D26**); the rules, the order of checks and the message texts are Flask's.

    GET    /api/roles                       user_management.view    list (+ employee count per role)
    POST   /api/roles                       user_management.create  create (starts with NO permissions)
    PUT    /api/roles/{id}                  user_management.edit    rename           (Flask POST .../rename)
    DELETE /api/roles/{id}                  user_management.delete  delete
    GET    /api/roles/{id}/permissions      user_management.edit    the checkbox grid (Flask GET .../permissions)
    PUT    /api/roles/{id}/permissions      user_management.edit    save the grid     (Flask POST .../permissions)

Shapes (success always has "success": true):
    role     = {id, name, is_system, user_count, created_at}
    list     -> {"roles": [role, ...]}        system (Owner) role first, then by name
    create   -> {"id": <new id>, "message": "Role '<name>' created. Now set its permissions."}
    rename   -> {"message": "Role renamed."}
    delete   -> {"message": "Role '<name>' deleted."}
    grid     -> {"role": {"id", "name"},
                 "modules": [{"module": "Billing", "permissions": [{"code": "billing.view", "label": "View", "checked": true}]}]}
                 modules / permissions ordered by (module, label) like Flask; the catalog is global, `checked` is per role.
    save     <- body {"permission_codes": ["billing.view", ...]}   -> {"message": "Permissions updated for '<name>'."}

Errors (`{"success": false, "error": ...}`), D26:
    400 "Role name is required." / "Role name is too long (max 80 characters)." / "permission_codes must be a list of permission codes."
    403 system role      "The Owner role cannot be renamed." / "The Owner role cannot be deleted." /
                         "The Owner role always has every permission and cannot be edited."  (grid GET and PUT)
    404 "Role not found."  (unknown id or another shop's id)
    409 "A role named '<name>' already exists." / "Cannot delete '<name>' — <n> employee(s) still hold it. Reassign them to another role first."

Kept from Flask: names are unique per shop and case-sensitive (UNIQUE(client_id, name)); a new role has no permissions;
Save is a true replace (unchecked = removed, checked = added); unknown codes in the list are silently ignored; deleting a role
cascades its `role_permissions`; audit rows (`role.create|rename|delete|permissions_updated`) are written before the commit.

Differences from Flask (D26): `permission_codes` must be present and a list of strings (an HTML form with nothing ticked sends
no key, JSON must say `[]` — a body without the key is a 400, so `{}` can never wipe a role by accident); over-long names are a
400, not a Postgres DataError 500; a rename / create race on the UNIQUE constraint is a 409, not a 500.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.tenant import Permission, Role, RolePermission, TenantUser, catalog_codes

router = APIRouter(prefix="/api/roles", tags=["roles"])

ROLE_NAME_MAX = 80   # roles.name String(80)


def _role(r: Role, user_count: int) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "is_system": bool(r.is_system),
        "user_count": user_count,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _as_dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _name(data: dict) -> str:
    """Flask `(request.form.get("name") or "").strip()` + the JSON-only type / length checks."""
    v = data.get("name")
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise HTTPException(status_code=400, detail="Name must be text.")
    v = v.strip()
    if not v:
        raise HTTPException(status_code=400, detail="Role name is required.")
    if len(v) > ROLE_NAME_MAX:
        raise HTTPException(status_code=400, detail=f"Role name is too long (max {ROLE_NAME_MAX} characters).")
    return v


def _get_or_404(t: TenantScope, rid: int) -> Role:
    r = t.query(Role).filter_by(id=rid).first()
    if not r:
        raise HTTPException(status_code=404, detail="Role not found.")
    return r


def _exists(name: str) -> HTTPException:
    return HTTPException(status_code=409, detail=f"A role named '{name}' already exists.")


@router.get("")
def list_roles(
    ctx: ClientContext = Depends(require_permission("user_management.view")),
    t: TenantScope = Depends(get_tenant),
):
    roles = t.query(Role).order_by(Role.is_system.desc(), Role.name).all()
    counts = dict(
        t.query(TenantUser).with_entities(TenantUser.role_id, func.count(TenantUser.id)).group_by(TenantUser.role_id).all()
    )
    return {"success": True, "roles": [_role(r, counts.get(r.id, 0)) for r in roles]}


@router.post("")
def create_role(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("user_management.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    name = _name(_as_dict(data))
    if t.query(Role).filter_by(name=name).first():
        raise _exists(name)

    role = t.create(Role, name=name, is_system=False)
    try:
        db.flush()   # the UNIQUE(client_id, name) violation of a lost race surfaces here (or at the commit)
        log_tenant_action(db, ctx, request, "role.create", f"Created role '{name}'")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _exists(name)
    return {"success": True, "id": role.id, "message": f"Role '{name}' created. Now set its permissions."}


@router.put("/{rid:int}")
def rename_role(
    rid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("user_management.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    role = _get_or_404(t, rid)
    if role.is_system:
        raise HTTPException(status_code=403, detail="The Owner role cannot be renamed.")
    new_name = _name(_as_dict(data))
    if t.query(Role).filter(Role.name == new_name, Role.id != role.id).first():
        raise _exists(new_name)

    old_name = role.name
    role.name = new_name
    log_tenant_action(db, ctx, request, "role.rename", f"'{old_name}' -> '{new_name}'")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _exists(new_name)
    return {"success": True, "message": "Role renamed."}


@router.delete("/{rid:int}")
def delete_role(
    rid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("user_management.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    role = _get_or_404(t, rid)
    if role.is_system:
        raise HTTPException(status_code=403, detail="The Owner role cannot be deleted.")
    n = len(role.users)
    if n:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete '{role.name}' — {n} employee(s) still hold it. Reassign them to another role first.",
        )

    name = role.name
    log_tenant_action(db, ctx, request, "role.delete", f"Deleted role '{name}'")
    db.delete(role)   # Role.permissions is cascade="all, delete-orphan" -> its role_permissions rows go too
    db.commit()
    return {"success": True, "message": f"Role '{name}' deleted."}


# ── Permission grid (Flask sec 8) ────────────────────────────────────────────

_SYSTEM_GRID = "The Owner role always has every permission and cannot be edited."


@router.get("/{rid:int}/permissions")
def get_role_permissions(
    rid: int,
    ctx: ClientContext = Depends(require_permission("user_management.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    role = _get_or_404(t, rid)
    if role.is_system:
        raise HTTPException(status_code=403, detail=_SYSTEM_GRID)

    checked = {rp.permission.code for rp in role.permissions}
    modules: list[dict] = []
    # Only supported permissions are shown (a stale row from an older release can never appear in the editor).
    supported = Permission.code.in_(catalog_codes())
    for p in db.query(Permission).filter(supported).order_by(Permission.module, Permission.label).all():
        if not modules or modules[-1]["module"] != p.module:
            modules.append({"module": p.module, "permissions": []})
        modules[-1]["permissions"].append({"code": p.code, "label": p.label, "checked": p.code in checked})
    return {"success": True, "role": {"id": role.id, "name": role.name}, "modules": modules}


@router.put("/{rid:int}/permissions")
def save_role_permissions(
    rid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("user_management.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    role = _get_or_404(t, rid)
    if role.is_system:
        raise HTTPException(status_code=403, detail=_SYSTEM_GRID)

    codes = _as_dict(data).get("permission_codes")
    if not isinstance(codes, list) or not all(isinstance(c, str) for c in codes):
        raise HTTPException(status_code=400, detail="permission_codes must be a list of permission codes.")
    wanted = set(codes)

    existing = {rp.permission.code: rp for rp in role.permissions}
    catalog = {p.code: p for p in db.query(Permission).filter(Permission.code.in_(catalog_codes())).all()}

    for code, rp in list(existing.items()):
        if code not in wanted:
            db.delete(rp)
    for code in wanted:
        if code not in existing and code in catalog:   # unknown / retired codes are ignored, like Flask
            db.add(RolePermission(role_id=role.id, permission_id=catalog[code].id))

    log_tenant_action(db, ctx, request, "role.permissions_updated", f"Updated permissions for role '{role.name}'")
    db.commit()
    return {"success": True, "message": f"Permissions updated for '{role.name}'."}
