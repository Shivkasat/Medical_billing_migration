"""
Branch helpers (tenant -> branches). Backend is authoritative: every branch id that arrives from a client (header,
query, body) is resolved through `allowed_branches()` for the logged-in user, so a user can never reach a branch of
another tenant, or a branch they are not assigned to, by changing an id.

Rules
  * Owner: every branch of the shop.   Others: the branches assigned in `user_branches` (active ones only);
    a non-owner with no assignment can use only the shop's default branch (keeps single-branch shops unchanged).
  * Active branch of a request = header `X-Branch-Id` when sent (must be allowed AND active), else the user's first
    allowed active branch, default branch first.
  * Limit = `clients.max_branches` (Super Admin override) when set, else `subscription_plans.max_branches`.
    Only ACTIVE branches count; branches are never deleted (retention), only deactivated.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import DENIED, ClientContext, require_client
from app.database import get_db
from app.models.branch import Branch, UserBranch
from app.models.platform import Client

DEFAULT_NAME = "Main Store"
DEFAULT_CODE = "MAIN"
BRANCH_HEADER = "x-branch-id"
ALL = "all"   # header value: the OWNER looks at every branch together (reads only)


def branch_limit(client: Client) -> int:
    if client.max_branches is not None:
        return max(int(client.max_branches), 1)
    plan_max = getattr(client.plan, "max_branches", None) if client.plan else None
    return max(int(plan_max or 1), 1)


def active_branch_count(db: Session, client_id: int) -> int:
    return db.query(Branch).filter_by(client_id=client_id, status="active").count()


def ensure_default_branch(db: Session, client_id: int) -> Branch:
    """The shop's default branch; created (flush only, caller commits) for shops that predate migration 0014."""
    branch = db.query(Branch).filter_by(client_id=client_id, is_default=True).first()
    if branch:
        return branch
    first = db.query(Branch).filter_by(client_id=client_id).order_by(Branch.id.asc()).first()
    if first:
        first.is_default = True
        db.flush()
        return first
    try:
        with db.begin_nested():
            branch = Branch(client_id=client_id, name=DEFAULT_NAME, code=DEFAULT_CODE, status="active", is_default=True)
            db.add(branch)
            db.flush()
        return branch
    except IntegrityError:   # a parallel request created it first
        return db.query(Branch).filter_by(client_id=client_id, is_default=True).one()


def allowed_branches(db: Session, user, *, include_inactive: bool = False) -> list[Branch]:
    ensure_default_branch(db, user.client_id)
    q = db.query(Branch).filter(Branch.client_id == user.client_id)
    if not user.is_owner:
        assigned = [r[0] for r in db.query(UserBranch.branch_id).filter_by(user_id=user.id, client_id=user.client_id).all()]
        if assigned:
            q = q.filter(Branch.id.in_(assigned))
        else:
            q = q.filter(Branch.is_default.is_(True))
    if not include_inactive:
        q = q.filter(Branch.status == "active")
    return q.order_by(Branch.is_default.desc(), Branch.name.asc(), Branch.id.asc()).all()


def allowed_branch_ids(db: Session, user) -> set[int]:
    return {b.id for b in allowed_branches(db, user, include_inactive=True)}


def resolve_active_branch(db: Session, ctx: ClientContext, request: Request) -> Branch:
    """Branch a write should be recorded against. 403 (never 404) for an unknown / foreign / unassigned id."""
    raw = request.headers.get(BRANCH_HEADER)
    visible = allowed_branches(db, ctx.user, include_inactive=True)
    if raw is not None and raw.strip().lower() == ALL:
        raise HTTPException(status_code=400, detail="Choose a specific branch (not 'All branches') for this action.")
    if raw is not None and raw.strip() != "":
        try:
            wanted = int(raw)
        except ValueError:
            raise HTTPException(status_code=403, detail=DENIED)
        branch = next((b for b in visible if b.id == wanted), None)
        if branch is None:
            raise HTTPException(status_code=403, detail=DENIED)
        if branch.status != "active":
            raise HTTPException(status_code=403, detail="This branch is inactive.")
        return branch
    active = [b for b in visible if b.status == "active"]
    if not active:
        raise HTTPException(status_code=403, detail="You are not assigned to an active branch.")
    return active[0]


def branch_dict(b: Branch, *, user_count: int | None = None) -> dict:
    d = {
        "id": b.id, "name": b.name, "code": b.code, "address": b.address, "phone": b.phone,
        "status": b.status, "is_default": bool(b.is_default),
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }
    if user_count is not None:
        d["user_count"] = user_count
    return d


# ── FastAPI dependencies (D38) ────────────────────────────────────────────────

def active_branch(request: Request, ctx: ClientContext = Depends(require_client), db: Session = Depends(get_db)) -> Branch:
    """Branch a WRITE belongs to (header X-Branch-Id, must be allowed + active; else the user's first allowed branch)."""
    return resolve_active_branch(db, ctx, request)


class Scope:
    """
    Which branches a READ may cover (D39).
      ids None  -> every branch (only the OWNER, either with no header or with `X-Branch-Id: all`)
      ids tuple -> exactly those branches (the header's branch; or, for staff with no header, all their branches)
    A row with branch_id NULL (legacy) counts as the DEFAULT branch's.
    """

    def __init__(self, ids, default_id: int, explicit_all: bool = False):
        self.ids = None if ids is None else tuple(ids)
        self.default_id = default_id
        self.explicit_all = explicit_all

    @property
    def single(self) -> int | None:
        return self.ids[0] if self.ids is not None and len(self.ids) == 1 else None

    @property
    def write_id(self) -> int | None:
        """Branch a stock edit lands in: the chosen one; owner with no header = default (old behaviour); 'all' = none."""
        if self.single is not None:
            return self.single
        if self.ids is None:
            return None if self.explicit_all else self.default_id
        return self.ids[0] if self.ids else None

    def cond(self, column):
        if self.ids is None:
            return None
        c = column.in_(list(self.ids) or [0])
        return or_(c, column.is_(None)) if self.default_id in self.ids else c

    def apply(self, query, column):
        c = self.cond(column)
        return query if c is None else query.filter(c)


def branch_scope(request: Request, ctx: ClientContext = Depends(require_client), db: Session = Depends(get_db)) -> Scope:
    default_id = ensure_default_branch(db, ctx.user.client_id).id
    visible = {b.id for b in allowed_branches(db, ctx.user, include_inactive=True)}
    raw = (request.headers.get(BRANCH_HEADER) or "").strip()
    if raw == "":
        return Scope(None if ctx.user.is_owner else sorted(visible), default_id)
    if raw.lower() == ALL:
        if not ctx.user.is_owner:
            raise HTTPException(status_code=403, detail=DENIED)
        return Scope(None, default_id, explicit_all=True)
    try:
        wanted = int(raw)
    except ValueError:
        raise HTTPException(status_code=403, detail=DENIED)
    if wanted not in visible:
        raise HTTPException(status_code=403, detail=DENIED)
    return Scope((wanted,), default_id)


def optional_branch_id(scope: Scope = Depends(branch_scope)) -> int | None:
    """Kept for callers that only need one id: the chosen branch, else None (= no single branch)."""
    return scope.single


def can_access_branch(db: Session, ctx: ClientContext, branch_id: int | None) -> bool:
    """Owner: always. Others: only their branches (a record with no branch = legacy = allowed)."""
    if branch_id is None or ctx.user.is_owner:
        return True
    return branch_id in allowed_branch_ids(db, ctx.user)


def sees_every_branch(db: Session, ctx: ClientContext) -> bool:
    """True for the owner, and for staff assigned to ALL branches of the shop (always true in a single-branch shop)."""
    if ctx.user.is_owner:
        return True
    total = db.query(Branch.id).filter_by(client_id=ctx.user.client_id).count()
    return len(allowed_branch_ids(db, ctx.user)) >= max(total, 1)


def assert_branch_access(db: Session, ctx: ClientContext, branch_id: int | None) -> None:
    """403 when a non-owner touches a record of a branch they are not assigned to (NULL branch = legacy = allowed)."""
    if branch_id is None or ctx.user.is_owner:
        return
    if branch_id not in allowed_branch_ids(db, ctx.user):
        raise HTTPException(status_code=403, detail=DENIED)
