"""
First-time setup (port of the Flask seed.py). Run once after Postgres + backend/.env are ready:

    python -m scripts.seed

Creates any missing tables, seeds the permission catalog + the 4 default subscription plans, and
creates the first Super Admin (asks for username + password; skipped if one already exists).

Safe to run again: every step is idempotent. It never drops or alters existing tables, so it is fine
to run against the same database the old Flask app uses.
"""
from __future__ import annotations

import getpass
import sys

from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.auth import hash_password
from app.database import Base, SessionLocal, engine
from app.models.platform import SubscriptionPlan, SuperAdmin
from app.models.tenant import Permission

DEFAULT_PLANS = [
    dict(name="Trial",        price_monthly=0,    max_users=2,   max_products=50,
         max_bills_per_month=100,    cloud_backup=False, advanced_reports=False,
         barcode_module=True, multi_user=False),
    dict(name="Starter",      price_monthly=499,  max_users=3,   max_products=500,
         max_bills_per_month=1000,   cloud_backup=False, advanced_reports=False,
         barcode_module=True, multi_user=True),
    dict(name="Professional", price_monthly=999,  max_users=10,  max_products=5000,
         max_bills_per_month=10000,  cloud_backup=True,  advanced_reports=True,
         barcode_module=True, multi_user=True),
    dict(name="Enterprise",   price_monthly=2499, max_users=999, max_products=999999,
         max_bills_per_month=999999, cloud_backup=True,  advanced_reports=True,
         barcode_module=True, multi_user=True),
]

MIN_PASSWORD_LENGTH = 8


def seed_plans(db: Session) -> tuple[int, int]:
    """Returns (added, already_existed)."""
    added = 0
    for d in DEFAULT_PLANS:
        if not db.query(SubscriptionPlan).filter_by(name=d["name"]).first():
            db.add(SubscriptionPlan(**d))
            added += 1
    db.commit()
    return added, len(DEFAULT_PLANS) - added


def seed_super_admin(db: Session, username: str, password: str) -> SuperAdmin:
    username = (username or "").strip()
    if not username:
        raise ValueError("Username cannot be empty.")
    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    admin = SuperAdmin(username=username, password_hash=hash_password(password))
    db.add(admin)
    db.commit()
    return admin


def main() -> int:
    print("Creating / verifying database tables...")
    Base.metadata.create_all(engine)
    print("Tables OK.")

    with SessionLocal() as db:
        print("Seeding permission catalog...")
        Permission.seed_defaults(db)
        print("Permissions OK.")

        added, existed = seed_plans(db)
        print(f"Subscription plans: {added} added, {existed} already existed.")

        if db.query(SuperAdmin).count() > 0:
            print("Super Admin already exists — skipping creation.")
        else:
            print("\nNo Super Admin found. Let's create the first one.")
            username = input("Super Admin username: ").strip()
            password = getpass.getpass(f"Super Admin password (min {MIN_PASSWORD_LENGTH} chars): ")
            try:
                seed_super_admin(db, username, password)
            except ValueError as e:
                print(f"ERROR: {e}")
                return 1
            print(f"Super Admin '{username}' created.")

    print("\n✓ Done. Start the API with:\n  uvicorn app.main:app --reload --port 8000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
