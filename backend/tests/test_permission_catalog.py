"""
Permission catalog audit tests: one authoritative catalog, idempotent seed, retired codes removed safely, and every
permission a route checks exists in the catalog.
"""
import re
from pathlib import Path

from app.models.tenant import (
    PERMISSION_CATALOG, RETIRED_PERMISSION_CODES, Permission, Role, RolePermission, catalog_codes,
)

APP = Path(__file__).resolve().parent.parent / "app"
_USED = re.compile(r"""(?:require_permission|has_permission)\(\s*["']([a-z_]+\.[a-z_]+)["']""")


def _used_codes() -> set[str]:
    found = set()
    for f in APP.rglob("*.py"):
        found |= set(_USED.findall(f.read_text(encoding="utf-8")))
    return found


def test_catalog_codes_are_unique_and_well_formed():
    codes = [f"{m.lower()}.{a}" for m, acts in PERMISSION_CATALOG.items() for a in acts]
    assert len(codes) == len(set(codes)) == len(catalog_codes())
    assert all(re.fullmatch(r"[a-z_]+\.[a-z_]+", c) for c in codes)


def test_every_checked_permission_exists_in_catalog():
    used = _used_codes()
    assert used, "scan found no permission checks - regex out of date"
    assert used <= catalog_codes(), sorted(used - catalog_codes())


def test_retired_codes_are_not_in_catalog_or_checked_anywhere():
    assert not set(RETIRED_PERMISSION_CODES) & catalog_codes()
    assert not set(RETIRED_PERMISSION_CODES) & _used_codes()


def test_seed_creates_exactly_the_catalog_and_is_repeatable(db):
    Permission.seed_defaults(db)
    Permission.seed_defaults(db)
    assert {p.code for p in db.query(Permission).all()} == catalog_codes()
    assert db.query(Permission).count() == len(catalog_codes())


def test_seed_retires_old_codes_but_keeps_valid_assignments(db, make_tenant):
    c, _ = make_tenant()
    Permission.seed_defaults(db)
    old = Permission(code="barcode.use", module="Barcode", label="Use")
    old2 = Permission(code="repair_module.view", module="Repair Module", label="View")
    db.add_all([old, old2])
    db.flush()
    role = Role(client_id=c.id, name="Legacy")
    db.add(role)
    db.flush()
    keep = db.query(Permission).filter_by(code="billing.view").one()
    db.add_all([RolePermission(role_id=role.id, permission_id=p.id) for p in (keep, old, old2)])
    db.commit()

    Permission.seed_defaults(db)
    Permission.seed_defaults(db)   # second run is a no-op

    db.expire_all()
    assert db.query(Permission).filter(Permission.code.in_(RETIRED_PERMISSION_CODES)).count() == 0
    assert sorted(rp.permission.code for rp in db.get(Role, role.id).permissions) == ["billing.view"]


NEW_MODULES = ("website.view", "website.edit", "website.orders_view", "website.orders_manage", "whatsapp.view", "whatsapp.edit")


def _codes_of(db, role_id):
    db.expire_all()
    return sorted(rp.permission.code for rp in db.get(Role, role_id).permissions)


def test_website_whatsapp_reminders_modules_are_listed_with_clear_names(db):
    Permission.seed_defaults(db)
    mods = {p.module for p in db.query(Permission).all()}
    assert {"Website", "WhatsApp", "Reminders"} <= mods and "Notifications" not in mods
    assert db.query(Permission).filter_by(code="notifications.send").one().label == "Send Reminders"


def test_seed_rewords_old_notification_rows_in_place(db):
    Permission.seed_defaults(db)
    row = db.query(Permission).filter_by(code="notifications.view").one()
    row.module, row.label = "Notifications", "View"
    db.commit()
    Permission.seed_defaults(db)
    db.expire_all()
    row = db.query(Permission).filter_by(code="notifications.view").one()
    assert (row.module, row.label) == ("Reminders", "View Reminders")


def test_new_codes_inherit_old_access_once(db, make_tenant):
    c, _ = make_tenant()
    Permission.seed_defaults(db)
    role = Role(client_id=c.id, name="Old")
    db.add(role)
    db.flush()
    for code in ("settings.view", "settings.edit", "billing.view"):
        db.add(RolePermission(role_id=role.id, permission_id=db.query(Permission).filter_by(code=code).one().id))
    # simulate an install seeded before website.* / whatsapp.* existed
    ids = [p.id for p in db.query(Permission).filter(Permission.code.in_(NEW_MODULES)).all()]
    db.query(RolePermission).filter(RolePermission.permission_id.in_(ids)).delete(synchronize_session=False)
    db.query(Permission).filter(Permission.id.in_(ids)).delete(synchronize_session=False)
    db.commit()

    Permission.seed_defaults(db)
    got = set(_codes_of(db, role.id))
    assert {"website.view", "website.edit", "website.orders_view", "whatsapp.view", "whatsapp.edit"} <= got
    assert "website.orders_manage" not in got   # the role never had billing.create

    # an owner un-ticking one later is respected: a second seed does not hand it back
    rp = next(r for r in db.get(Role, role.id).permissions if r.permission.code == "website.edit")
    db.delete(rp)
    db.commit()
    Permission.seed_defaults(db)
    assert "website.edit" not in _codes_of(db, role.id)
