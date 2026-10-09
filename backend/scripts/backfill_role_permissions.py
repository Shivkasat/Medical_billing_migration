"""
One-time backfill (port of scripts/backfill_role_permissions.py): grant every permission to any
existing NON-Owner role that currently has ZERO permissions.

Why: permission checks are enforced on the business endpoints. Roles created before enforcement
existed (Manager / Cashier / Worker) have no permission rows, so their staff would suddenly get 403
on things they could always do. Roles an owner has already configured (even partially) are left
exactly as they are. Idempotent — a second run does nothing.

Run from backend/:

    python -m scripts.backfill_role_permissions --dry-run     # show what would change
    python -m scripts.backfill_role_permissions               # apply
"""
from __future__ import annotations

import sys

from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.database import SessionLocal
from app.models.tenant import Permission, Role, RolePermission


def find_candidate_roles(db: Session) -> list[Role]:
    return (
        db.query(Role)
        .filter(Role.name != "Owner")
        .filter(~Role.permissions.any())   # roles with zero RolePermission rows
        .all()
    )


def backfill(db: Session, dry_run: bool = False) -> tuple[int, int]:
    """Returns (roles_touched, permission_rows_added). With dry_run nothing is written."""
    all_perms = db.query(Permission).all()
    if not all_perms:
        raise RuntimeError("No permissions found in catalog — run `python -m scripts.seed` first.")

    roles = find_candidate_roles(db)
    if dry_run or not roles:
        return len(roles), 0

    count = 0
    for role in roles:
        for perm in all_perms:
            db.add(RolePermission(role_id=role.id, permission_id=perm.id))
            count += 1
    db.commit()
    return len(roles), count


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    with SessionLocal() as db:
        try:
            roles = find_candidate_roles(db) if db.query(Permission).count() else []
            if not roles:
                if not db.query(Permission).count():
                    print("No permissions found in catalog — run `python -m scripts.seed` first. Aborting.")
                    return 1
                print("Nothing to do — no non-Owner roles with zero permissions found.")
                return 0
            print(f"Found {len(roles)} role(s) with zero permissions:")
            for r in roles:
                print(f"  - client_id={r.client_id}  role='{r.name}'  role_id={r.id}")
            if dry_run:
                print("\nDry run — no changes committed. Re-run without --dry-run to apply.")
                return 0
            touched, added = backfill(db)
            print(f"\nDone. Granted {added} permission rows across {touched} role(s).")
            return 0
        except RuntimeError as e:
            print(e)
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
