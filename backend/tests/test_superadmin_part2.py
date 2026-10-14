"""
Step 6b-2 — Super Admin portal JSON, part 2 (app/routers/superadmin.py, bottom half; Flask app/superadmin/routes.py L361+).

Sales-executive CRUD, login-as-client + return token (D18), force-logout, broadcasts, audit logs.
Flask had HTML forms + flash + redirect, so the JSON contract is new (D29); the rules / order of checks / audit rows /
message texts are Flask's. Tests marked [D29] cover a deliberate difference, [1:1] pin a Flask quirk kept on purpose
(flagged in the tracker as K35 / A70-A77 for the owner's call).

The suite runs on in-memory SQLite (like every other test file); nothing here touches Postgres.
STATUS WHEN WRITTEN: NOT RUN anywhere (the assistant sandbox had no pytest / fastapi and no network). Run it yourself:
    pytest tests/test_superadmin_part2.py
"""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import csrf
from app.core.auth import verify_password
from app.main import app
from app.models.platform import Broadcast, Client, PlatformAuditLog, ReturnHandoff, SalesExecutive, SupportHandoff
from app.models.tenant import TenantUser
from tests.test_superadmin import (   # helpers only (underscore names are not collected as tests)
    BASE, _admin, _audit, _client, _client_with_owner, _err, _exec, _login, _plan,
)

SALES = "/api/sales-exec"


# ── fixtures / helpers ────────────────────────────────────────────────────────

@pytest.fixture()
def root(db, seeded):
    return _admin(db)


@pytest.fixture()
def logged(client, root):
    assert _login(client).status_code == 200
    return client


@pytest.fixture()
def pro(db, seeded):
    return _plan(db)


def _new(**over):
    body = {"name": "Nina New", "username": "nina", "password": "nina-pass-1", "email": "nina@example.com",
            "mobile": "9000000001", "commission_percent": 7.5}
    body.update(over)
    return body


def _execs(db):
    db.expire_all()
    return db.query(SalesExecutive).order_by(SalesExecutive.id).all()


def _exec_by(db, username):
    db.expire_all()
    return db.query(SalesExecutive).filter_by(username=username).one()


def _broadcasts(db):
    db.expire_all()
    return db.query(Broadcast).order_by(Broadcast.id).all()


def _sales_login(c, username="sam", password="sales-pass-1"):
    return c.post(f"{SALES}/login", json={"username": username, "password": password})


def _return_handoff(db, admin_id, token="ret-tok-1", age_seconds=0):
    h = ReturnHandoff(token=token, super_admin_id=admin_id)
    if age_seconds:
        h.created_at = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
    db.add(h)
    db.commit()
    return h


def _consume_return(c, token="ret-tok-1"):
    return c.get(f"{BASE}/support-return/{token}", follow_redirects=False)


# ── auth: every new route needs a live super admin session ───────────────────

_GET2 = ["/sales-executives", "/sales-executives/1", "/broadcasts", "/logs"]
_WRITE2 = [("post", "/sales-executives"), ("put", "/sales-executives/1"), ("post", "/sales-executives/1/deactivate"),
           ("post", "/sales-executives/1/activate"), ("post", "/clients/1/login-as"),
           ("post", "/clients/1/force-logout"), ("post", "/broadcasts"), ("post", "/clients/999999/login-as"),
           ("post", "/sales-executives/999999/deactivate")]


@pytest.mark.parametrize("path", _GET2)
def test_every_new_get_route_needs_a_super_admin_session(client, root, path):
    _err(client.get(f"{BASE}{path}"), 403, "Access Denied")


@pytest.mark.parametrize("method,path", _WRITE2)
def test_every_new_write_route_needs_a_super_admin_session(client, root, method, path):
    # auth is decided before the id (404) and before the body, so a logged-out caller learns nothing about ids
    _err(getattr(client, method)(f"{BASE}{path}", json={}), 403, "Access Denied")


@pytest.mark.parametrize("method,path", [
    ("post", "/logs"), ("put", "/broadcasts"), ("delete", "/broadcasts"), ("delete", "/sales-executives/1"),
    ("post", "/sales-executives/1"), ("get", "/sales-executives/1/deactivate"),
    ("get", "/sales-executives/1/activate"), ("get", "/clients/1/login-as"), ("get", "/clients/1/force-logout"),
    ("post", "/support-return/abc"), ("put", "/sales-executives"), ("patch", "/sales-executives/1"),
])
def test_new_routes_wrong_methods_are_405(logged, method, path):
    assert getattr(logged, method)(f"{BASE}{path}").status_code == 405


@pytest.mark.parametrize("path", ["/sales-executives/abc", "/sales-executives/0", "/sales-executives/-1",
                                  "/sales-executives/1.5", "/sales-executives/99999999999999"])
def test_bad_or_unknown_sales_exec_ids_are_404(logged, path):
    assert logged.get(f"{BASE}{path}").status_code == 404


def test_sales_exec_cookie_does_not_open_the_new_routes(client, db, root):
    _exec(db)
    assert _sales_login(client).status_code == 200
    _err(client.get(f"{BASE}/sales-executives"), 403, "Access Denied")
    _err(client.post(f"{BASE}/broadcasts", json={"title": "t", "message": "m"}), 403, "Access Denied")


def test_client_cookie_does_not_open_the_new_routes(client, db, pro, root):
    _client_with_owner(db, pro)
    assert client.post("/api/auth/login", json={"username": "owner1", "password": "owner-pass-1"}).status_code == 200
    _err(client.get(f"{BASE}/logs"), 403, "Access Denied")
    _err(client.post(f"{BASE}/clients/1/force-logout"), 403, "Access Denied")


def test_csrf_protects_the_new_super_admin_writes(monkeypatch, probe, root):
    monkeypatch.setattr(csrf, "settings", replace(settings, csrf_enabled=True))
    probe.get("/healthz")
    for method, path in [("post", "/sales-executives"), ("put", "/sales-executives/1"),
                         ("post", "/sales-executives/1/deactivate"), ("post", "/sales-executives/1/activate"),
                         ("post", "/clients/1/login-as"), ("post", "/clients/1/force-logout"),
                         ("post", "/broadcasts")]:
        r = getattr(probe, method)(f"{BASE}{path}", json={})
        assert r.status_code == 400 and "refresh the page" in r.json()["error"], (method, path)


def test_the_return_link_is_a_get_so_csrf_does_not_apply(monkeypatch, probe, root):
    monkeypatch.setattr(csrf, "settings", replace(settings, csrf_enabled=True))
    r = probe.get(f"{BASE}/support-return/nope", follow_redirects=False)
    _err(r, 403, "This session link is invalid or has expired. Please log in again.")


# ── sales executives: list ────────────────────────────────────────────────────

def test_list_is_empty_at_first(logged):
    r = logged.get(f"{BASE}/sales-executives")
    assert r.status_code == 200
    assert r.json() == {"success": True, "q": "", "executives": []}


def test_list_row_has_exactly_these_keys_and_never_the_password_hash(logged, db):
    e = _exec(db)
    r = logged.get(f"{BASE}/sales-executives")
    row = r.json()["executives"][0]
    assert set(row) == {"id", "name", "username", "email", "mobile", "commission_percent", "is_active",
                        "created_at", "last_login_at"}
    assert row["id"] == e.id and row["username"] == "sam" and row["name"] == "Sam Seller"
    assert row["commission_percent"] == 10.0 and row["is_active"] is True and row["last_login_at"] is None
    assert "password" not in r.text and "$2b$" not in r.text


def test_list_is_newest_first_with_an_id_tie_break(logged, db):   # [D29] Flask had only created_at DESC
    now = datetime.now(timezone.utc)
    a = _exec(db, "old", name="Old")
    b = _exec(db, "tie1", name="Tie One")
    c = _exec(db, "tie2", name="Tie Two")
    d = _exec(db, "new", name="New")
    a.created_at = now - timedelta(days=5)
    b.created_at = c.created_at = now - timedelta(days=1)
    d.created_at = now
    db.commit()
    names = [row["username"] for row in logged.get(f"{BASE}/sales-executives").json()["executives"]]
    assert names == ["new", "tie2", "tie1", "old"]


def test_list_lists_inactive_ones_too(logged, db):
    _exec(db, "on")
    _exec(db, "off", active=False)
    rows = logged.get(f"{BASE}/sales-executives").json()["executives"]
    assert {r["username"]: r["is_active"] for r in rows} == {"on": True, "off": False}


def test_list_search_matches_name_or_username_case_insensitively(logged, db):
    _exec(db, "alpha", name="Zed Zulu")
    _exec(db, "beta", name="Bob Alpha-Fan")
    _exec(db, "gamma", name="Gina")
    assert {r["username"] for r in logged.get(f"{BASE}/sales-executives", params={"q": "ALPHA"}).json()["executives"]} \
        == {"alpha", "beta"}
    assert {r["username"] for r in logged.get(f"{BASE}/sales-executives", params={"q": "gin"}).json()["executives"]} \
        == {"gamma"}


def test_list_search_is_stripped_and_echoed(logged, db):
    _exec(db, "alpha")
    r = logged.get(f"{BASE}/sales-executives", params={"q": "  alp  "})
    assert r.json()["q"] == "alp" and len(r.json()["executives"]) == 1


def test_list_search_ignores_other_columns(logged, db):
    e = _exec(db, "alpha")
    e.mobile = "9998887776"
    e.email = "findme@example.com"
    db.commit()
    assert logged.get(f"{BASE}/sales-executives", params={"q": "9998887776"}).json()["executives"] == []
    assert logged.get(f"{BASE}/sales-executives", params={"q": "findme"}).json()["executives"] == []


def test_list_search_percent_is_a_like_wildcard_1to1(logged, db):   # [1:1] Flask built f"%{q}%" the same way
    _exec(db, "alpha")
    _exec(db, "beta")
    assert len(logged.get(f"{BASE}/sales-executives", params={"q": "%"}).json()["executives"]) == 2


# ── sales executives: create ──────────────────────────────────────────────────

def test_create_ok(logged, db):
    r = logged.post(f"{BASE}/sales-executives", json=_new())
    assert r.status_code == 200, r.text
    data = r.json()
    e = _exec_by(db, "nina")
    assert data["success"] is True and data["id"] == e.id
    assert data["message"] == "Sales Executive 'nina' created."
    assert data["executive"] == {
        "id": e.id, "name": "Nina New", "username": "nina", "email": "nina@example.com", "mobile": "9000000001",
        "commission_percent": 7.5, "is_active": True, "created_at": data["executive"]["created_at"],
        "last_login_at": None}
    assert data["executive"]["created_at"]
    assert e.is_active is True and e.commission_percent == 7.5
    assert verify_password("nina-pass-1", e.password_hash) and e.password_hash != "nina-pass-1"
    assert "password" not in r.text and "$2b$" not in r.text


def test_create_writes_the_audit_row_before_the_commit_and_it_persists(logged, db, root):   # D20-style: Flask did too
    logged.post(f"{BASE}/sales-executives", json=_new())
    rows = _audit(db, "sales_exec.create")
    assert len(rows) == 1
    row = rows[0]
    assert row.actor_type == "super_admin" and row.actor_id == root.id and row.actor_label == "root"
    assert row.target_client_id is None
    assert row.details == "Created sales executive 'nina'"
    assert row.ip_address == "testclient"


def test_created_executive_can_log_into_the_sales_portal(logged):
    assert logged.post(f"{BASE}/sales-executives", json=_new()).status_code == 200
    assert _sales_login(logged, "nina", "nina-pass-1").status_code == 200
    assert _sales_login(logged, "nina", "wrong").status_code == 403


def test_create_minimal_body_uses_flask_defaults(logged, db):
    r = logged.post(f"{BASE}/sales-executives", json={"name": "N", "username": "n", "password": "pw"})
    assert r.status_code == 200, r.text
    e = _exec_by(db, "n")
    assert e.email is None and e.mobile is None and e.commission_percent == 0.0 and e.is_active is True


def test_create_strips_name_username_email_mobile(logged, db):
    r = logged.post(f"{BASE}/sales-executives",
                    json=_new(name="  Nina  ", username="  nina  ", email="  n@x.com ", mobile=" 900 "))
    assert r.status_code == 200
    e = _exec_by(db, "nina")
    assert (e.name, e.username, e.email, e.mobile) == ("Nina", "nina", "n@x.com", "900")


def test_create_blank_email_and_mobile_are_stored_as_null(logged, db):
    logged.post(f"{BASE}/sales-executives", json=_new(email="   ", mobile=""))
    e = _exec_by(db, "nina")
    assert e.email is None and e.mobile is None


def test_create_hashes_the_raw_password_without_stripping_it_1to1(logged, db):   # [1:1] Flask: hash_password(form["password"])
    logged.post(f"{BASE}/sales-executives", json=_new(password="  spaced pw  "))
    e = _exec_by(db, "nina")
    assert verify_password("  spaced pw  ", e.password_hash)
    assert not verify_password("spaced pw", e.password_hash)


@pytest.mark.parametrize("key,message", [
    ("name", "Full name is required."), ("username", "Username is required."), ("password", "Password is required."),
])
@pytest.mark.parametrize("how", ["missing", "null", "blank", "spaces"])
def test_create_requires_name_username_password(logged, db, key, message, how):   # [D29] HTML `required` no longer guards
    body = _new()
    if how == "missing":
        del body[key]
    else:
        body[key] = {"null": None, "blank": "", "spaces": "   "}[how]
    _err(logged.post(f"{BASE}/sales-executives", json=body), 400, message)
    assert _execs(db) == [] and _audit(db) == []


@pytest.mark.parametrize("key,message", [
    ("name", "Name must be text."), ("username", "Username must be text."), ("password", "Password must be text."),
    ("email", "Email must be text."), ("mobile", "Mobile must be text."),
])
@pytest.mark.parametrize("value", [5, ["x"], {"a": 1}, True])
def test_create_non_string_text_is_a_400(logged, db, key, message, value):   # [D29] Flask: AttributeError 500
    _err(logged.post(f"{BASE}/sales-executives", json=_new(**{key: value})), 400, message)
    assert _execs(db) == []


@pytest.mark.parametrize("key,limit,label", [
    ("name", 120, "Full name"), ("username", 80, "Username"), ("email", 255, "Email"), ("mobile", 20, "Mobile"),
])
def test_create_text_longer_than_its_column_is_a_400(logged, db, key, limit, label):   # [D29] Flask: Postgres 500
    _err(logged.post(f"{BASE}/sales-executives", json=_new(**{key: "x" * (limit + 1)})), 400,
         f"{label} is too long (max {limit} characters).")
    assert _execs(db) == []


@pytest.mark.parametrize("key,limit", [("name", 120), ("username", 80), ("email", 255), ("mobile", 20)])
def test_create_text_exactly_at_the_column_limit_is_fine(logged, db, key, limit):
    assert logged.post(f"{BASE}/sales-executives", json=_new(**{key: "x" * limit})).status_code == 200


def test_create_duplicate_username_is_a_409_and_writes_nothing(logged, db):
    _exec(db, "nina")
    _err(logged.post(f"{BASE}/sales-executives", json=_new()), 409, "That username is already taken.")
    assert len(_execs(db)) == 1 and _audit(db) == []


def test_create_duplicate_check_happens_after_the_username_is_stripped(logged, db):
    _exec(db, "nina")
    _err(logged.post(f"{BASE}/sales-executives", json=_new(username="  nina ")), 409, "That username is already taken.")


def test_create_username_match_is_case_sensitive_1to1(logged, db):   # [1:1] Flask: filter_by(username=...)
    _exec(db, "nina")
    assert logged.post(f"{BASE}/sales-executives", json=_new(username="Nina")).status_code == 200
    assert len(_execs(db)) == 2


def test_create_username_race_is_a_409_not_a_500(logged, db, monkeypatch):   # [D29] the unique index decides
    real_flush = Session.flush

    def flush_that_collides(self, *args, **kwargs):
        if any(isinstance(o, SalesExecutive) for o in self.new):
            raise IntegrityError("INSERT INTO sales_executives ...", {}, Exception("UNIQUE constraint failed"))
        return real_flush(self, *args, **kwargs)

    monkeypatch.setattr(Session, "flush", flush_that_collides)
    _err(logged.post(f"{BASE}/sales-executives", json=_new()), 409, "That username is already taken.")
    monkeypatch.undo()
    assert _execs(db) == [] and _audit(db) == []


@pytest.mark.parametrize("raw,expected", [
    (None, 0.0), ("", 0.0), (0, 0.0), ("0", 0.0), ("12.5", 12.5), (7, 7.0), (" 3 ", 3.0), ("1e1", 10.0),
    ("abc", 0.0), ("5,5", 0.0), (True, 0.0), ([1], 0.0),
])
def test_create_commission_follows_flasks_float_or_zero(logged, db, raw, expected):
    body = _new()
    body["commission_percent"] = raw
    assert logged.post(f"{BASE}/sales-executives", json=body).status_code == 200
    assert _exec_by(db, "nina").commission_percent == expected


def test_create_commission_missing_key_is_zero(logged, db):
    body = _new()
    del body["commission_percent"]
    logged.post(f"{BASE}/sales-executives", json=body)
    assert _exec_by(db, "nina").commission_percent == 0.0


def test_create_negative_commission_is_accepted_1to1(logged, db):   # [1:1] HTML min=0 was client-side only (A70)
    assert logged.post(f"{BASE}/sales-executives", json=_new(commission_percent=-5)).status_code == 200
    assert _exec_by(db, "nina").commission_percent == -5.0


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "Infinity", "1e999"])
def test_create_non_finite_commission_is_a_400(logged, db, raw):   # [D29] Flask stored it; the JSON answer could not be built
    _err(logged.post(f"{BASE}/sales-executives", json=_new(commission_percent=raw)), 400,
         "Commission % must be a finite number.")
    assert _execs(db) == [] and _audit(db) == []


@pytest.mark.parametrize("kwargs", [{}, {"json": []}, {"json": "text"}, {"json": 5}, {"content": "not json"}])
def test_create_garbage_body_is_the_required_name_error(logged, db, kwargs):
    _err(logged.post(f"{BASE}/sales-executives", **kwargs), 400, "Full name is required.")


def test_create_checks_name_before_username_before_password(logged):   # the order Flask read the form keys
    _err(logged.post(f"{BASE}/sales-executives", json={}), 400, "Full name is required.")
    _err(logged.post(f"{BASE}/sales-executives", json={"name": "N"}), 400, "Username is required.")
    _err(logged.post(f"{BASE}/sales-executives", json={"name": "N", "username": "u"}), 400, "Password is required.")


def test_create_ignores_is_active_and_other_unknown_fields(logged, db):
    r = logged.post(f"{BASE}/sales-executives", json=_new(is_active=False, id=999, password_hash="x", role="admin"))
    assert r.status_code == 200
    e = _exec_by(db, "nina")
    assert e.is_active is True and e.id != 999 and verify_password("nina-pass-1", e.password_hash)


def test_new_executive_shows_up_in_the_client_form_until_deactivated(logged, db, pro):
    nid = logged.post(f"{BASE}/sales-executives", json=_new()).json()["id"]
    assert nid in [e["id"] for e in logged.get(f"{BASE}/clients/new").json()["sales_executives"]]
    logged.post(f"{BASE}/sales-executives/{nid}/deactivate")
    assert nid not in [e["id"] for e in logged.get(f"{BASE}/clients/new").json()["sales_executives"]]


# ── sales executives: detail ──────────────────────────────────────────────────

def test_detail_returns_the_executive(logged, db):
    e = _exec(db)
    r = logged.get(f"{BASE}/sales-executives/{e.id}")
    assert r.status_code == 200
    assert r.json()["success"] is True and r.json()["executive"]["id"] == e.id
    assert r.json()["executive"]["username"] == "sam" and "password" not in r.text


def test_detail_unknown_id_is_404(logged):
    _err(logged.get(f"{BASE}/sales-executives/12345"), 404, "Sales executive not found.")


# ── sales executives: edit ────────────────────────────────────────────────────

def _edit(c, exec_id, **over):
    body = {"name": "Sam Renamed", "email": "sam@new.com", "mobile": "9111111111", "commission_percent": 12.5}
    body.update(over)
    return c.put(f"{BASE}/sales-executives/{exec_id}", json=body)


def test_edit_ok(logged, db):
    e = _exec(db)
    old_hash = e.password_hash
    r = _edit(logged, e.id)
    assert r.status_code == 200, r.text
    assert r.json()["success"] is True and r.json()["message"] == "Sales Executive updated."
    assert r.json()["executive"]["name"] == "Sam Renamed" and r.json()["executive"]["commission_percent"] == 12.5
    e = _exec_by(db, "sam")
    assert (e.name, e.email, e.mobile, e.commission_percent) == ("Sam Renamed", "sam@new.com", "9111111111", 12.5)
    assert e.password_hash == old_hash and e.is_active is True


def test_edit_writes_the_audit_row(logged, db, root):
    e = _exec(db)
    _edit(logged, e.id)
    rows = _audit(db, "sales_exec.edit")
    assert len(rows) == 1
    assert rows[0].details == "Edited sales executive 'sam'" and rows[0].target_client_id is None
    assert rows[0].actor_id == root.id and rows[0].actor_label == "root"


def test_edit_never_changes_the_username_or_active_flag(logged, db):
    e = _exec(db)
    _edit(logged, e.id, username="hacked", is_active=False, id=77)
    e = _exec_by(db, "sam")
    assert e.is_active is True and e.id != 77


def test_edit_is_a_full_replace_for_email_mobile_and_commission_1to1(logged, db):   # [1:1] A71
    e = _exec(db)
    e.email, e.mobile = "keep@x.com", "123"
    db.commit()
    r = logged.put(f"{BASE}/sales-executives/{e.id}", json={"name": "Only Name"})
    assert r.status_code == 200
    e = _exec_by(db, "sam")
    assert e.email is None and e.mobile is None and e.commission_percent == 0.0 and e.name == "Only Name"


def test_edit_blank_email_and_mobile_become_null(logged, db):
    e = _exec(db)
    _edit(logged, e.id, email="  ", mobile="")
    e = _exec_by(db, "sam")
    assert e.email is None and e.mobile is None


def test_edit_strips_name_email_mobile(logged, db):
    e = _exec(db)
    _edit(logged, e.id, name="  Trim Me  ", email=" a@b.c ", mobile=" 55 ")
    e = _exec_by(db, "sam")
    assert (e.name, e.email, e.mobile) == ("Trim Me", "a@b.c", "55")


@pytest.mark.parametrize("raw", ["abc", "5,5", True, [1], {"a": 1}])
def test_edit_unreadable_commission_leaves_the_old_value_1to1(logged, db, raw):   # [1:1] Flask: `except ValueError: pass`
    e = _exec(db)
    r = _edit(logged, e.id, commission_percent=raw)
    assert r.status_code == 200
    assert _exec_by(db, "sam").commission_percent == 10.0


@pytest.mark.parametrize("raw,expected", [("", 0.0), (None, 0.0), (0, 0.0), ("3.5", 3.5), (4, 4.0), (-2, -2.0)])
def test_edit_readable_commission_replaces_it(logged, db, raw, expected):
    e = _exec(db)
    _edit(logged, e.id, commission_percent=raw)
    assert _exec_by(db, "sam").commission_percent == expected


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e999"])
def test_edit_non_finite_commission_is_a_400_and_changes_nothing(logged, db, raw):   # [D29]
    e = _exec(db)
    _err(_edit(logged, e.id, commission_percent=raw, name="Changed"), 400, "Commission % must be a finite number.")
    e = _exec_by(db, "sam")
    assert e.name == "Sam Seller" and e.commission_percent == 10.0 and _audit(db) == []


def test_edit_new_password_is_stripped_and_replaces_the_old_one(logged, db):
    e = _exec(db)
    _edit(logged, e.id, password="  fresh-pass  ")
    e = _exec_by(db, "sam")
    assert verify_password("fresh-pass", e.password_hash) and not verify_password("sales-pass-1", e.password_hash)
    assert _sales_login(logged, "sam", "fresh-pass").status_code == 200
    assert _sales_login(logged, "sam", "sales-pass-1").status_code == 403


@pytest.mark.parametrize("pw", [None, "", "   "])
def test_edit_blank_password_keeps_the_current_one(logged, db, pw):
    e = _exec(db)
    _edit(logged, e.id, password=pw)
    assert verify_password("sales-pass-1", _exec_by(db, "sam").password_hash)


def test_edit_password_has_no_minimum_length_1to1(logged, db):   # [1:1] A72 — client reset-password needs 4, this never did
    e = _exec(db)
    _edit(logged, e.id, password="a")
    assert verify_password("a", _exec_by(db, "sam").password_hash)


def test_edit_name_is_required(logged, db):   # [D29]
    e = _exec(db)
    for bad in (None, "", "   "):
        _err(_edit(logged, e.id, name=bad), 400, "Full name is required.")
    assert _exec_by(db, "sam").name == "Sam Seller" and _audit(db) == []


@pytest.mark.parametrize("key,value,message", [
    ("name", 5, "Name must be text."), ("email", 5, "Email must be text."), ("mobile", ["1"], "Mobile must be text."),
    ("password", 123, "Password must be text."),
    ("name", "x" * 121, "Full name is too long (max 120 characters)."),
    ("email", "x" * 256, "Email is too long (max 255 characters)."),
    ("mobile", "x" * 21, "Mobile is too long (max 20 characters)."),
])
def test_edit_bad_text_is_a_400_and_changes_nothing(logged, db, key, value, message):   # [D29]
    e = _exec(db)
    _err(_edit(logged, e.id, **{key: value}), 400, message)
    e = _exec_by(db, "sam")
    assert e.name == "Sam Seller" and e.email is None and _audit(db) == []


def test_edit_unknown_id_is_a_404_before_the_body_is_looked_at(logged, db):
    _err(logged.put(f"{BASE}/sales-executives/4242", json={"name": ""}), 404, "Sales executive not found.")


def test_edit_keeps_an_inactive_executive_inactive(logged, db):
    e = _exec(db, active=False)
    _edit(logged, e.id)
    assert _exec_by(db, "sam").is_active is False


def test_edit_touches_only_that_executive(logged, db):
    a, b = _exec(db, "a", name="A"), _exec(db, "b", name="B")
    _edit(logged, a.id)
    assert _exec_by(db, "b").name == "B" and _exec_by(db, "b").commission_percent == 10.0


# ── sales executives: deactivate / activate ───────────────────────────────────

def test_deactivate_ok(logged, db, root):
    e = _exec(db)
    r = logged.post(f"{BASE}/sales-executives/{e.id}/deactivate")
    assert r.status_code == 200
    assert r.json()["success"] is True
    assert r.json()["message"] == "'sam' deactivated — they can no longer log in."
    assert r.json()["executive"]["is_active"] is False
    assert _exec_by(db, "sam").is_active is False
    rows = _audit(db, "sales_exec.deactivate")
    assert len(rows) == 1 and rows[0].details == "Deactivated 'sam'" and rows[0].actor_id == root.id
    assert rows[0].target_client_id is None


def test_activate_ok(logged, db, root):
    e = _exec(db, active=False)
    r = logged.post(f"{BASE}/sales-executives/{e.id}/activate")
    assert r.status_code == 200
    assert r.json()["message"] == "'sam' reactivated." and r.json()["executive"]["is_active"] is True
    assert _exec_by(db, "sam").is_active is True
    rows = _audit(db, "sales_exec.activate")
    assert len(rows) == 1 and rows[0].details == "Reactivated 'sam'"


def test_a_deactivated_executive_cannot_log_in_and_an_active_session_dies_on_the_next_request(logged, db):
    e = _exec(db)
    assert _sales_login(logged).status_code == 200
    assert logged.get(f"{SALES}/me").status_code == 200
    assert logged.post(f"{BASE}/sales-executives/{e.id}/deactivate").status_code == 200
    _err(logged.get(f"{SALES}/me"), 403, "Access Denied")        # require_sales_exec re-checks is_active every time
    _err(_sales_login(logged), 403, "Access Denied")
    assert logged.post(f"{BASE}/sales-executives/{e.id}/activate").status_code == 200
    assert _sales_login(logged).status_code == 200


def test_deactivate_and_activate_are_idempotent_and_still_log_1to1(logged, db):   # [1:1] A73
    e = _exec(db)
    assert logged.post(f"{BASE}/sales-executives/{e.id}/deactivate").status_code == 200
    assert logged.post(f"{BASE}/sales-executives/{e.id}/deactivate").status_code == 200
    assert logged.post(f"{BASE}/sales-executives/{e.id}/activate").status_code == 200
    assert logged.post(f"{BASE}/sales-executives/{e.id}/activate").status_code == 200
    assert len(_audit(db, "sales_exec.deactivate")) == 2 and len(_audit(db, "sales_exec.activate")) == 2


@pytest.mark.parametrize("action", ["deactivate", "activate"])
def test_toggle_unknown_id_is_404_and_writes_nothing(logged, db, action):
    _err(logged.post(f"{BASE}/sales-executives/9999/{action}"), 404, "Sales executive not found.")
    assert _audit(db) == []


def test_toggle_touches_only_that_executive(logged, db):
    a, b = _exec(db, "a", name="A"), _exec(db, "b", name="B")
    logged.post(f"{BASE}/sales-executives/{a.id}/deactivate")
    assert _exec_by(db, "a").is_active is False and _exec_by(db, "b").is_active is True


def test_toggle_does_not_touch_the_executives_clients(logged, db, pro):
    e = _exec(db)
    c = _client(db, pro, exec_id=e.id)
    logged.post(f"{BASE}/sales-executives/{e.id}/deactivate")
    db.expire_all()
    assert db.get(Client, c.id).sales_executive_id == e.id and db.get(Client, c.id).status == "active"


# ── login as client (support mode) ────────────────────────────────────────────

def test_login_as_ok(logged, db, pro, root):
    c = _client_with_owner(db, pro)
    r = logged.post(f"{BASE}/clients/{c.id}/login-as")
    assert r.status_code == 200, r.text
    data = r.json()
    owner = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one()
    token = data["token"]
    assert data["success"] is True and isinstance(token, str) and len(token) >= 32
    assert data["url"] == f"/api/auth/support-handoff/{token}"
    assert data["expires_in"] == 60
    assert data["owner"] == {"id": owner.id, "name": owner.name, "username": "owner1"}
    assert data["message"] == "Entering support mode as owner1 (Owned Shop)."

    db.expire_all()
    h = db.query(SupportHandoff).filter_by(token=token).one()
    assert (h.tenant_user_id, h.client_id, h.acting_super_admin_id, h.acting_super_admin_username) \
        == (owner.id, c.id, root.id, "root")
    assert h.used_at is None


def test_login_as_writes_the_audit_row(logged, db, pro, root):
    c = _client_with_owner(db, pro)
    logged.post(f"{BASE}/clients/{c.id}/login-as")
    rows = _audit(db, "client.login_as")
    assert len(rows) == 1
    assert rows[0].target_client_id == c.id and rows[0].actor_id == root.id and rows[0].actor_label == "root"
    assert rows[0].details == "Super Admin 'root' entered support mode as owner1 (Owned Shop)"


def test_login_as_end_to_end_lands_in_the_client_portal_in_support_mode(logged, db, pro):
    c = _client_with_owner(db, pro)
    url = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["url"]
    r = logged.get(url, follow_redirects=False)           # what the SPA does: navigate the browser to `url`
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert "client_session=" in r.headers["set-cookie"].lower()
    me = logged.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["user"]["name"] == "Olive Owner" and me.json()["user"]["is_owner"] is True
    assert logged.get(f"{BASE}/me").status_code == 200    # the super admin cookie is a separate cookie (D1)


def test_login_as_token_is_single_use(logged, db, pro):
    c = _client_with_owner(db, pro)
    url = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["url"]
    assert logged.get(url, follow_redirects=False).status_code == 302
    with TestClient(app) as other:
        _err(other.get(url, follow_redirects=False), 403, "This support link is invalid or has expired.")


def test_login_as_twice_gives_two_different_tokens(logged, db, pro):
    c = _client_with_owner(db, pro)
    t1 = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["token"]
    t2 = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["token"]
    assert t1 != t2 and db.query(SupportHandoff).count() == 2


def test_login_as_uses_that_shops_owner_not_another_shops(logged, db, pro):
    a = _client_with_owner(db, pro, shop="Shop A", username="ownerA")
    b = _client_with_owner(db, pro, shop="Shop B", username="ownerB")
    r = logged.post(f"{BASE}/clients/{b.id}/login-as")
    assert r.json()["owner"]["username"] == "ownerB"
    db.expire_all()
    h = db.query(SupportHandoff).filter_by(token=r.json()["token"]).one()
    assert h.client_id == b.id and h.client_id != a.id


def test_login_as_without_an_owner_is_a_404_and_writes_nothing(logged, db, pro):
    c = _client(db, pro)          # no TenantUser at all
    _err(logged.post(f"{BASE}/clients/{c.id}/login-as"), 404, "No owner account found for this client.")
    assert db.query(SupportHandoff).count() == 0 and _audit(db) == []


def test_login_as_unknown_client_is_404(logged):
    _err(logged.post(f"{BASE}/clients/9999/login-as"), 404, "Client not found.")


def test_login_as_works_for_a_suspended_or_expired_shop_1to1(logged, db, pro):   # [1:1] A74 — the client portal is then read-only
    c = _client_with_owner(db, pro)
    c.status = "suspended"
    db.commit()
    assert logged.post(f"{BASE}/clients/{c.id}/login-as").status_code == 200
    c.status = "active"
    c.subscription_expiry = date.today() - timedelta(days=3)
    db.commit()
    assert logged.post(f"{BASE}/clients/{c.id}/login-as").status_code == 200


def test_login_as_does_not_check_the_owners_status_1to1(logged, db, pro):   # [1:1] A74 — require_client rejects it afterwards
    c = _client_with_owner(db, pro)
    owner = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one()
    owner.status = "inactive"
    db.commit()
    url = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["url"]
    assert logged.get(url, follow_redirects=False).status_code == 302
    _err(logged.get("/api/auth/me"), 403, "Access Denied")


# ── the return trip: client logout -> return_token -> /support-return/{token} ─

def test_return_link_round_trip(logged, db, pro, root):
    c = _client_with_owner(db, pro)
    url = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["url"]
    logged.get(url, follow_redirects=False)                       # now in support mode in the client portal
    out = logged.get("/api/auth/logout")                          # D18: the logout hands back a return token
    assert out.status_code == 200 and isinstance(out.json()["return_token"], str)
    token = out.json()["return_token"]
    with TestClient(app) as fresh:                                # a browser with no super admin cookie at all
        r = fresh.get(f"{BASE}/support-return/{token}", follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/superadmin/dashboard"
        header = r.headers["set-cookie"].lower()
        assert "sa_session=" in header and "httponly" in header
        assert fresh.cookies.get("client_session") is None and fresh.cookies.get("sales_session") is None
        me = fresh.get(f"{BASE}/me")
        assert me.status_code == 200 and me.json()["user"]["id"] == root.id
        _err(fresh.get(f"{BASE}/support-return/{token}", follow_redirects=False), 403,
             "This session link is invalid or has expired. Please log in again.")


def test_return_link_marks_the_token_used_and_writes_no_audit_row(client, db, root):
    h = _return_handoff(db, root.id)
    r = _consume_return(client)
    assert r.status_code == 302
    db.refresh(h)
    assert h.used_at is not None
    assert _audit(db) == []                                       # 1:1: Flask logged nothing here either


def test_return_link_replaces_an_existing_session(client, db, root):
    _admin(db, "other", email="o@example.com")
    assert _login(client, "other").status_code == 200
    _return_handoff(db, root.id)
    assert _consume_return(client).status_code == 302
    assert client.get(f"{BASE}/me").json()["user"]["username"] == "root"   # start_superadmin_session cleared the old one


def test_return_link_unknown_token(client):
    _err(_consume_return(client, "nope"), 403, "This session link is invalid or has expired. Please log in again.")
    assert client.cookies.get("sa_session") is None


def test_return_link_used_token(client, db, root):
    h = _return_handoff(db, root.id)
    h.used_at = datetime.now(timezone.utc)
    db.commit()
    _err(_consume_return(client), 403, "This session link is invalid or has expired. Please log in again.")
    assert client.cookies.get("sa_session") is None


def test_return_link_expired_token(client, db, root):
    h = _return_handoff(db, root.id, age_seconds=120)             # lifetime is 60 s
    _err(_consume_return(client), 403, "This session link is invalid or has expired. Please log in again.")
    db.refresh(h)
    assert h.used_at is None and client.cookies.get("sa_session") is None


def test_return_link_inactive_admin_is_refused_and_the_token_is_not_burnt(client, db, root):
    h = _return_handoff(db, root.id)
    root.is_active = False
    db.commit()
    _err(_consume_return(client), 403, "This session link is invalid or has expired. Please log in again.")
    db.refresh(h)
    assert h.used_at is None


def test_return_link_for_a_deleted_admin_is_refused(client, db, root):
    _return_handoff(db, root.id)
    db.delete(root)
    db.commit()
    _err(_consume_return(client), 403, "This session link is invalid or has expired. Please log in again.")


def test_return_link_needs_no_super_admin_session(client, db, root):
    _return_handoff(db, root.id)
    assert client.cookies.get("sa_session") is None
    assert _consume_return(client).status_code == 302


def test_a_return_token_opens_the_super_admin_portal_only(client, db, root):
    _return_handoff(db, root.id)
    _consume_return(client)
    _err(client.get("/api/auth/me"), 403, "Access Denied")
    _err(client.get(f"{SALES}/me"), 403, "Access Denied")


# ── force logout ──────────────────────────────────────────────────────────────

def _owner_login(c, username="owner1", password="owner-pass-1"):
    return c.post("/api/auth/login", json={"username": username, "password": password})


def test_force_logout_ok(logged, db, pro, root):
    c = _client_with_owner(db, pro)
    assert c.force_logout_after is None
    r = logged.post(f"{BASE}/clients/{c.id}/force-logout")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True
    assert data["message"] == "All active sessions for Owned Shop will be logged out."
    assert data["force_logout_after"] and data["client"]["id"] == c.id
    db.expire_all()
    assert db.get(Client, c.id).force_logout_after is not None
    rows = _audit(db, "client.force_logout")
    assert len(rows) == 1 and rows[0].target_client_id == c.id and rows[0].actor_id == root.id
    assert rows[0].details == "Forced logout for all users of Owned Shop"


def test_force_logout_kills_the_shops_existing_sessions_but_not_a_new_login(logged, db, pro):
    c = _client_with_owner(db, pro)
    with TestClient(app) as shop:
        assert _owner_login(shop).status_code == 200
        assert shop.get("/api/auth/me").status_code == 200
        assert logged.post(f"{BASE}/clients/{c.id}/force-logout").status_code == 200
        _err(shop.get("/api/auth/me"), 403, "Access Denied")
        assert _owner_login(shop).status_code == 200          # logging in again is fine
        assert shop.get("/api/auth/me").status_code == 200


def test_force_logout_leaves_other_shops_alone(logged, db, pro):
    a = _client_with_owner(db, pro, shop="Shop A", username="ownerA")
    _client_with_owner(db, pro, shop="Shop B", username="ownerB")
    with TestClient(app) as shop_b:
        assert _owner_login(shop_b, "ownerB").status_code == 200
        logged.post(f"{BASE}/clients/{a.id}/force-logout")
        assert shop_b.get("/api/auth/me").status_code == 200
    db.expire_all()
    b = db.query(Client).filter_by(shop_name="Shop B").one()
    assert b.force_logout_after is None


def test_force_logout_does_not_log_out_the_super_admin(logged, db, pro):
    c = _client_with_owner(db, pro)
    logged.post(f"{BASE}/clients/{c.id}/force-logout")
    assert logged.get(f"{BASE}/me").status_code == 200


def test_force_logout_also_ends_a_support_mode_session_for_that_shop_1to1(logged, db, pro):   # [1:1] A75
    c = _client_with_owner(db, pro)
    url = logged.post(f"{BASE}/clients/{c.id}/login-as").json()["url"]
    logged.get(url, follow_redirects=False)
    assert logged.get("/api/auth/me").status_code == 200
    logged.post(f"{BASE}/clients/{c.id}/force-logout")
    _err(logged.get("/api/auth/me"), 403, "Access Denied")


def test_force_logout_works_on_a_suspended_shop_and_changes_nothing_else(logged, db, pro):
    c = _client_with_owner(db, pro)
    c.status = "suspended"
    db.commit()
    assert logged.post(f"{BASE}/clients/{c.id}/force-logout").status_code == 200
    db.expire_all()
    fresh = db.get(Client, c.id)
    assert fresh.status == "suspended" and fresh.shop_name == "Owned Shop" and fresh.plan_id == pro.id


def test_force_logout_unknown_client_is_404_and_writes_nothing(logged, db):
    _err(logged.post(f"{BASE}/clients/9999/force-logout"), 404, "Client not found.")
    assert _audit(db) == []


def test_force_logout_can_be_repeated(logged, db, pro):
    c = _client_with_owner(db, pro)
    assert logged.post(f"{BASE}/clients/{c.id}/force-logout").status_code == 200
    assert logged.post(f"{BASE}/clients/{c.id}/force-logout").status_code == 200
    assert len(_audit(db, "client.force_logout")) == 2


# ── broadcasts ────────────────────────────────────────────────────────────────

def _bc(c, **over):
    body = {"title": "Maintenance", "message": "Down at 2 AM.", "audience": "all"}
    body.update(over)
    return c.post(f"{BASE}/broadcasts", json=body)


def test_broadcast_list_is_empty_at_first(logged):
    r = logged.get(f"{BASE}/broadcasts")
    assert r.status_code == 200
    assert r.json() == {"success": True, "broadcasts": [], "clients": []}


def test_broadcast_list_returns_clients_by_shop_name_for_the_picker(logged, db, pro):
    b = _client(db, pro, shop="Bravo")
    a = _client(db, pro, shop="Alpha")
    rows = logged.get(f"{BASE}/broadcasts").json()["clients"]
    assert [r["shop_name"] for r in rows] == ["Alpha", "Bravo"]
    assert set(rows[0]) == {"id", "shop_name", "client_code"} and rows[0]["id"] == a.id and rows[1]["id"] == b.id
    assert rows[0]["client_code"] == a.client_code


def test_broadcast_list_is_newest_first_and_capped_at_50(logged, db, root):
    now = datetime.now(timezone.utc)
    for i in range(51):
        b = Broadcast(title=f"T{i}", message="m", created_by_id=root.id)
        b.created_at = now - timedelta(minutes=100 - i)
        db.add(b)
    db.commit()
    items = logged.get(f"{BASE}/broadcasts").json()["broadcasts"]
    assert len(items) == 50
    assert items[0]["title"] == "T50" and items[-1]["title"] == "T1"      # T0 (the oldest) fell off


def test_broadcast_list_row_shape(logged, db, root):
    db.add(Broadcast(title="Hi", message="There", audience="trial", created_by_id=root.id))
    db.commit()
    row = logged.get(f"{BASE}/broadcasts").json()["broadcasts"][0]
    assert set(row) == {"id", "title", "message", "audience", "target_client_id", "created_by_id", "created_at",
                        "expires_at"}
    assert (row["title"], row["message"], row["audience"], row["target_client_id"], row["expires_at"]) \
        == ("Hi", "There", "trial", None, None)


def test_broadcast_list_id_tie_break(logged, db, root):   # [D29]
    t = datetime.now(timezone.utc)
    for title in ("first", "second", "third"):
        b = Broadcast(title=title, message="m", created_by_id=root.id)
        b.created_at = t
        db.add(b)
        db.flush()
    db.commit()
    assert [b["title"] for b in logged.get(f"{BASE}/broadcasts").json()["broadcasts"]] == ["third", "second", "first"]


def test_broadcast_create_ok(logged, db, root):
    r = _bc(logged, title="  Maintenance  ", message="  Down at 2 AM.  ")
    assert r.status_code == 200, r.text
    rows = _broadcasts(db)
    assert len(rows) == 1
    b = rows[0]
    assert (b.title, b.message, b.audience, b.target_client_id, b.created_by_id, b.expires_at) \
        == ("Maintenance", "Down at 2 AM.", "all", None, root.id, None)
    assert r.json()["success"] is True and r.json()["id"] == b.id and r.json()["message"] == "Broadcast sent."
    assert r.json()["broadcast"]["title"] == "Maintenance" and r.json()["broadcast"]["audience"] == "all"


def test_broadcast_create_writes_the_audit_row(logged, db, root):
    _bc(logged)
    rows = _audit(db, "broadcast.create")
    assert len(rows) == 1
    assert rows[0].details == "Broadcast 'Maintenance' to audience=all" and rows[0].target_client_id is None
    assert rows[0].actor_id == root.id and rows[0].actor_label == "root"


@pytest.mark.parametrize("audience", ["all", "trial", "active"])
def test_broadcast_audiences_without_a_target(logged, db, audience):
    assert _bc(logged, audience=audience).status_code == 200
    assert _broadcasts(db)[0].audience == audience


@pytest.mark.parametrize("key_present", [True, False])
def test_broadcast_audience_defaults_to_all(logged, db, key_present):
    body = {"title": "T", "message": "M"}
    if key_present:
        body["audience"] = None
    assert logged.post(f"{BASE}/broadcasts", json=body).status_code == 200
    assert _broadcasts(db)[0].audience == "all"


@pytest.mark.parametrize("target", [None, 999, "abc", "", 0, True, 2**40])
@pytest.mark.parametrize("audience", ["all", "trial", "active"])
def test_broadcast_target_is_ignored_unless_the_audience_is_specific(logged, db, pro, audience, target):
    _client(db, pro)
    assert _bc(logged, audience=audience, target_client_id=target).status_code == 200
    assert _broadcasts(db)[0].target_client_id is None


@pytest.mark.parametrize("as_text", [False, True])
def test_broadcast_specific_stores_the_target_and_audits_it(logged, db, pro, as_text):
    c = _client(db, pro)
    r = _bc(logged, audience="specific", target_client_id=str(c.id) if as_text else c.id)
    assert r.status_code == 200, r.text
    b = _broadcasts(db)[0]
    assert b.audience == "specific" and b.target_client_id == c.id
    assert r.json()["broadcast"]["target_client_id"] == c.id
    assert _audit(db, "broadcast.create")[0].target_client_id == c.id
    assert _audit(db, "broadcast.create")[0].details == "Broadcast 'Maintenance' to audience=specific"


@pytest.mark.parametrize("target", [None, "", "   "])
def test_broadcast_specific_without_a_target_is_a_400(logged, db, target):   # [D29] Flask silently stored NULL
    body = {"title": "T", "message": "M", "audience": "specific"}
    if target is not None:
        body["target_client_id"] = target
    _err(logged.post(f"{BASE}/broadcasts", json=body), 400, "Select a client for this broadcast.")
    assert _broadcasts(db) == [] and _audit(db) == []


@pytest.mark.parametrize("target", ["abc", "-1", "1.5", 0, -3, 1.5, True, [1], {"a": 1}, 99999, "99999", 2**40])
def test_broadcast_specific_with_a_bad_or_unknown_client_is_a_400(logged, db, pro, target):   # [D29] Flask: 500
    _client(db, pro)
    _err(_bc(logged, audience="specific", target_client_id=target), 400, "Invalid client selected.")
    assert _broadcasts(db) == [] and _audit(db) == []


@pytest.mark.parametrize("audience", ["", "ALL", "everyone", "all ", " all", "specific2", "trial,active"])
def test_broadcast_unknown_audience_is_a_400(logged, db, audience):   # [D29] Flask stored any string
    _err(_bc(logged, audience=audience), 400, "Select a valid audience.")
    assert _broadcasts(db) == []


@pytest.mark.parametrize("audience", [5, ["all"], {"a": 1}, True])
def test_broadcast_non_string_audience_is_a_400(logged, db, audience):
    _err(_bc(logged, audience=audience), 400, "Audience must be text.")


@pytest.mark.parametrize("key,message", [("title", "Title is required."), ("message", "Message is required.")])
@pytest.mark.parametrize("how", ["missing", "null", "blank", "spaces"])
def test_broadcast_requires_title_and_message(logged, db, key, message, how):   # [D29]
    body = {"title": "T", "message": "M", "audience": "all"}
    if how == "missing":
        del body[key]
    else:
        body[key] = {"null": None, "blank": "", "spaces": "  "}[how]
    _err(logged.post(f"{BASE}/broadcasts", json=body), 400, message)
    assert _broadcasts(db) == [] and _audit(db) == []


@pytest.mark.parametrize("key,message", [("title", "Title must be text."), ("message", "Message must be text.")])
def test_broadcast_non_string_title_or_message_is_a_400(logged, key, message):
    _err(_bc(logged, **{key: 5}), 400, message)


def test_broadcast_title_limit_is_200_and_message_has_none(logged, db):
    _err(_bc(logged, title="x" * 201), 400, "Title is too long (max 200 characters).")
    assert _bc(logged, title="x" * 200, message="m" * 20000).status_code == 200
    assert len(_broadcasts(db)[0].message) == 20000


def test_broadcast_checks_title_then_message_then_audience(logged):   # the order Flask read the form
    _err(logged.post(f"{BASE}/broadcasts", json={"audience": "bogus"}), 400, "Title is required.")
    _err(logged.post(f"{BASE}/broadcasts", json={"title": "T", "audience": "bogus"}), 400, "Message is required.")
    _err(logged.post(f"{BASE}/broadcasts", json={"title": "T", "message": "M", "audience": "bogus"}), 400,
         "Select a valid audience.")


@pytest.mark.parametrize("kwargs", [{}, {"json": []}, {"json": "x"}, {"content": "nope"}])
def test_broadcast_garbage_body_is_the_required_title_error(logged, kwargs):
    _err(logged.post(f"{BASE}/broadcasts", **kwargs), 400, "Title is required.")


def test_broadcast_shows_up_in_the_list_straight_away(logged):
    _bc(logged, title="One")
    _bc(logged, title="Two")
    assert [b["title"] for b in logged.get(f"{BASE}/broadcasts").json()["broadcasts"]] == ["Two", "One"]


def test_broadcasts_are_only_stored_never_shown_to_clients_1to1(logged, db, pro):   # [1:1] K35
    c = _client_with_owner(db, pro)
    _bc(logged, audience="specific", target_client_id=c.id)
    with TestClient(app) as shop:
        assert _owner_login(shop).status_code == 200
        for path in ("/api/auth/me", "/api/settings", "/api/dashboard"):
            assert "Maintenance" not in shop.get(path).text


# ── audit logs ────────────────────────────────────────────────────────────────

def _seed_logs(db, n, same_time=False):
    base = datetime.now(timezone.utc) - timedelta(hours=1)
    for i in range(n):
        row = PlatformAuditLog(actor_type="super_admin", actor_id=1, actor_label="root", action=f"a{i}",
                               details=f"d{i}")
        row.created_at = base if same_time else base + timedelta(seconds=i)
        db.add(row)
    db.commit()


def test_logs_empty(logged):
    r = logged.get(f"{BASE}/logs")
    assert r.status_code == 200
    assert r.json() == {"success": True, "logs": [], "page": 1, "per_page": 50, "total": 0, "has_next": False,
                        "has_prev": False}


def test_logs_row_shape_and_content(logged, db, pro, root):
    c = _client(db, pro)
    assert logged.post(f"{BASE}/clients/{c.id}/suspend").status_code == 200
    r = logged.get(f"{BASE}/logs")
    row = r.json()["logs"][0]
    assert set(row) == {"id", "created_at", "actor_type", "actor_id", "actor_label", "action", "target_client_id",
                        "details", "ip_address"}
    assert row["actor_type"] == "super_admin" and row["actor_id"] == root.id and row["actor_label"] == "root"
    assert row["action"] == "client.suspend" and row["target_client_id"] == c.id
    assert row["details"] == "Suspended Shop One" and row["ip_address"] == "testclient" and row["created_at"]
    assert r.json()["total"] == 1


def test_logs_show_the_new_6b2_actions_too(logged, db, pro):
    c = _client_with_owner(db, pro)
    nid = logged.post(f"{BASE}/sales-executives", json=_new()).json()["id"]
    logged.post(f"{BASE}/sales-executives/{nid}/deactivate")
    logged.post(f"{BASE}/clients/{c.id}/login-as")
    logged.post(f"{BASE}/clients/{c.id}/force-logout")
    _bc(logged)
    actions = [row["action"] for row in logged.get(f"{BASE}/logs").json()["logs"]]
    assert actions == ["broadcast.create", "client.force_logout", "client.login_as", "sales_exec.deactivate",
                       "sales_exec.create", "client.create"]     # client.create = the provisioning row of _client_with_owner


def test_logs_newest_first_and_paged_by_50(logged, db):
    _seed_logs(db, 120)
    p1 = logged.get(f"{BASE}/logs").json()
    assert (p1["page"], p1["total"], p1["has_next"], p1["has_prev"], p1["per_page"]) == (1, 120, True, False, 50)
    assert len(p1["logs"]) == 50 and p1["logs"][0]["action"] == "a119" and p1["logs"][-1]["action"] == "a70"
    p2 = logged.get(f"{BASE}/logs", params={"page": 2}).json()
    assert (p2["page"], p2["has_next"], p2["has_prev"]) == (2, True, True)
    assert p2["logs"][0]["action"] == "a69" and p2["logs"][-1]["action"] == "a20" and len(p2["logs"]) == 50
    p3 = logged.get(f"{BASE}/logs", params={"page": 3}).json()
    assert (p3["page"], p3["has_next"], p3["has_prev"]) == (3, False, True)
    assert len(p3["logs"]) == 20 and p3["logs"][0]["action"] == "a19" and p3["logs"][-1]["action"] == "a0"


@pytest.mark.parametrize("n,has_next", [(50, False), (51, True)])
def test_logs_has_next_boundary(logged, db, n, has_next):
    _seed_logs(db, n)
    assert logged.get(f"{BASE}/logs").json()["has_next"] is has_next


def test_logs_page_past_the_end_is_empty(logged, db):
    _seed_logs(db, 5)
    r = logged.get(f"{BASE}/logs", params={"page": 9}).json()
    assert r["logs"] == [] and r["page"] == 9 and r["has_next"] is False and r["has_prev"] is True and r["total"] == 5


def test_logs_huge_page_is_an_empty_page_not_a_database_error(logged, db):
    _seed_logs(db, 3)
    for page in (10**9 + 1, 10**12, 10**30):
        r = logged.get(f"{BASE}/logs", params={"page": page})
        assert r.status_code == 200, r.text
        assert r.json()["logs"] == [] and r.json()["has_next"] is False and r.json()["total"] == 3


@pytest.mark.parametrize("raw", ["0", "-1", "-50"])
def test_logs_page_below_one_is_page_one(logged, db, raw):
    _seed_logs(db, 3)
    r = logged.get(f"{BASE}/logs", params={"page": raw}).json()
    assert r["page"] == 1 and len(r["logs"]) == 3 and r["has_prev"] is False


@pytest.mark.parametrize("raw", ["abc", "", "1.5", " ", "1e3", "two"])
def test_logs_unreadable_page_is_a_400(logged, raw):   # [D29] Flask: ValueError -> 500
    _err(logged.get(f"{BASE}/logs", params={"page": raw}), 400, "Invalid page number.")


def test_logs_page_is_read_like_python_int(logged, db):
    _seed_logs(db, 120)
    assert logged.get(f"{BASE}/logs", params={"page": " 2 "}).json()["page"] == 2
    assert logged.get(f"{BASE}/logs", params={"page": "+3"}).json()["page"] == 3


def test_logs_first_page_param_wins_like_flasks_args_get(logged, db):
    _seed_logs(db, 120)
    r = logged.get(f"{BASE}/logs?page=2&page=abc")
    assert r.status_code == 200 and r.json()["page"] == 2


def test_logs_equal_timestamps_are_ordered_by_id_desc(logged, db):   # [D29]
    _seed_logs(db, 5, same_time=True)
    assert [row["action"] for row in logged.get(f"{BASE}/logs").json()["logs"]] == ["a4", "a3", "a2", "a1", "a0"]


def test_logs_include_rows_of_other_actor_types_and_no_target(logged, db):
    db.add(PlatformAuditLog(actor_type="sales_exec", actor_id=3, actor_label=None, action="x.y"))
    db.commit()
    row = logged.get(f"{BASE}/logs").json()["logs"][0]
    assert row["actor_type"] == "sales_exec" and row["actor_label"] is None and row["target_client_id"] is None
    assert row["details"] is None and row["ip_address"] is None
