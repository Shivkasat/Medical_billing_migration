"""
Step 4a — client auth router (app/routers/auth.py).

Parity port of the Flask tests/test_auth.py (same scenarios, JSON API instead of form POST + redirect),
plus tests for the pieces Flask had no tests for: support-handoff, support-mode logout,
same-username-in-two-shops, audit rows, expired-tenant login/logout.

`probe` = the real app (all production middleware + routers) plus the throw-away /api/_t/* endpoints,
which give us a protected client endpoint (/api/_t/whoami) until the real ones arrive in Step 4b+.
"""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.session import _serializer
from app.models.platform import ReturnHandoff, SupportHandoff
from app.models.tenant import AuditLog

PW = "correct-horse-battery"   # make_tenant's default password


def _login(c, username="ownerA", password=PW):
    return c.post("/api/auth/login", json={"username": username, "password": password})


def _cookie_data(c):
    """Decode the signed client_session cookie (what is stored in the session)."""
    return _serializer("client_session").loads(c.cookies.get("client_session"))


def _handoff(db, client, owner, token="tok-123", age_seconds=0, admin_id=7, admin_username="root"):
    h = SupportHandoff(
        token=token, tenant_user_id=owner.id, client_id=client.id,
        acting_super_admin_id=admin_id, acting_super_admin_username=admin_username,
    )
    if age_seconds:
        h.created_at = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
    db.add(h)
    db.commit()
    return h


def _consume(c, token="tok-123"):
    return c.get(f"/api/auth/support-handoff/{token}", follow_redirects=False)


# ── login (parity with Flask tests/test_auth.py) ─────────────────────────────

def test_correct_credentials_log_in(probe, make_tenant):
    c, owner = make_tenant()
    r = _login(probe)
    assert r.status_code == 200 and r.json() == {"success": True}
    header = r.headers["set-cookie"].lower()
    assert "client_session=" in header and "httponly" in header
    # and the session really works on a protected endpoint
    who = probe.get("/api/_t/whoami")
    assert who.status_code == 200 and who.json()["client_id"] == c.id


def test_wrong_password_is_rejected(probe, make_tenant):
    make_tenant()
    r = _login(probe, password="not-the-real-password")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Access Denied"}
    assert "client_session" not in r.headers.get("set-cookie", "")


def test_unknown_username_is_rejected(probe, make_tenant):
    make_tenant()
    r = _login(probe, username="nobody-with-this-username", password="whatever")
    assert r.status_code == 403


def test_error_does_not_reveal_whether_username_exists(probe, make_tenant):
    make_tenant()
    wrong_password = _login(probe, password="wrong")
    unknown_user = _login(probe, username="totally-made-up-user", password="wrong")
    assert wrong_password.status_code == unknown_user.status_code == 403
    assert wrong_password.content == unknown_user.content


def test_inactive_employee_cannot_log_in(probe, db, make_tenant):
    _, owner = make_tenant()
    owner.status = "inactive"   # same trick as the Flask test: reuse the owner row as a deactivated account
    db.commit()
    assert _login(probe).status_code == 403


def test_logged_out_client_cannot_reach_protected_endpoints(probe):
    assert probe.get("/api/_t/whoami").status_code == 403


def test_logout_actually_ends_the_session(probe, make_tenant):
    make_tenant()
    _login(probe)
    assert probe.get("/api/_t/whoami").status_code == 200
    r = probe.get("/api/auth/logout")
    assert r.status_code == 200
    assert probe.get("/api/_t/whoami").status_code == 403


def test_client_login_cookie_does_not_grant_superadmin_or_sales_access(probe, make_tenant):
    make_tenant()
    _login(probe)
    assert probe.get("/api/superadmin/_t/whoami").status_code == 403
    assert probe.get("/api/sales-exec/_t/whoami").status_code == 403


# ── login (behaviours Flask had but never tested) ────────────────────────────

def test_same_username_in_two_shops_password_decides_which_shop(probe, make_tenant):
    a, _ = make_tenant("Shop A", "manager1", "password-for-shop-A")
    b, _ = make_tenant("Shop B", "manager1", "password-for-shop-B")
    assert _login(probe, "manager1", "password-for-shop-B").status_code == 200
    assert probe.get("/api/_t/whoami").json()["client_id"] == b.id
    assert _login(probe, "manager1", "password-for-shop-A").status_code == 200   # new login replaces the session
    assert probe.get("/api/_t/whoami").json()["client_id"] == a.id


def test_missing_or_empty_credentials_are_access_denied_not_validation_errors(probe, make_tenant):
    make_tenant()
    assert probe.post("/api/auth/login").status_code == 403                  # no body at all
    assert probe.post("/api/auth/login", json={}).status_code == 403
    assert probe.post("/api/auth/login", json={"username": "", "password": ""}).status_code == 403
    assert probe.post("/api/auth/login", json={"username": "ownerA"}).status_code == 403   # no password


def test_username_is_stripped_password_is_not(probe, make_tenant):
    make_tenant()
    assert _login(probe, username="  ownerA  ").status_code == 200
    probe.cookies.clear()
    assert _login(probe, password=PW + " ").status_code == 403


def test_login_writes_audit_row_and_last_login(probe, db, make_tenant):
    c, owner = make_tenant()
    assert owner.last_login_at is None
    _login(probe)
    row = db.query(AuditLog).filter_by(action="user.login").one()
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert row.ip_address
    db.refresh(owner)
    assert owner.last_login_at is not None


def test_failed_login_writes_no_audit_row(probe, db, make_tenant):
    make_tenant()
    _login(probe, password="wrong")
    assert db.query(AuditLog).filter_by(action="user.login").count() == 0


def test_normal_login_has_no_support_flags(probe, make_tenant):
    make_tenant()
    _login(probe)
    data = _cookie_data(probe)
    assert data["portal"] == "client" and "support_mode" not in data


def test_get_login_is_not_a_route_any_more_json_405(probe):
    # Flask rendered login.html on GET /login; the login page is now the SPA route /login (D10).
    r = probe.get("/api/auth/login")
    assert r.status_code == 405 and r.json()["success"] is False


def test_expired_tenant_can_still_log_in_read_and_log_out(probe, db, make_tenant):
    c, _ = make_tenant()
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert _login(probe).status_code == 200
    assert probe.get("/api/_t/whoami").status_code == 200                    # reads allowed
    assert probe.post("/api/_t/write").status_code == 403                    # writes blocked (read-only mode)
    assert probe.get("/api/auth/logout").status_code == 200                  # logout is a GET -> allowed


def test_login_is_rate_limited_10_per_minute(monkeypatch, probe_app):
    # The limiter is switched off in APP_ENV=testing; switch it on just for this test and use a unique IP.
    from app.core.ratelimit import limiter
    monkeypatch.setattr(limiter, "enabled", True)
    with TestClient(probe_app, client=("203.0.113.77", 50000)) as c:
        codes = [_login(c, "nobody", "x").status_code for _ in range(11)]
    assert codes[:10] == [403] * 10
    assert codes[10] == 429


# ── logout ───────────────────────────────────────────────────────────────────

def test_logout_requires_login(probe):
    assert probe.get("/api/auth/logout").status_code == 403   # Flask: before_request guard also covered /logout


def test_normal_logout_response_audit_and_no_return_token(probe, db, make_tenant):
    c, owner = make_tenant()
    _login(probe)
    r = probe.get("/api/auth/logout")
    assert r.json() == {"success": True, "return_token": None}
    row = db.query(AuditLog).filter_by(action="user.logout").one()
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert db.query(ReturnHandoff).count() == 0


# ── support handoff ──────────────────────────────────────────────────────────

def test_support_handoff_logs_in_and_redirects_to_app_root(probe, db, make_tenant):
    c, owner = make_tenant()
    h = _handoff(db, c, owner)
    r = _consume(probe)
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert "client_session=" in r.headers["set-cookie"].lower()

    who = probe.get("/api/_t/whoami")
    assert who.status_code == 200 and who.json()["client_id"] == c.id

    data = _cookie_data(probe)
    assert data["support_mode"] is True
    assert data["acting_super_admin_id"] == 7 and data["acting_super_admin_username"] == "root"

    db.refresh(h)
    assert h.used_at is not None
    row = db.query(AuditLog).filter_by(action="user.login_support_mode").one()
    assert row.client_id == c.id and row.user_id == owner.id
    assert row.user_label == "Super Admin 'root' (Support Mode)"
    assert row.details == "Entered via support handoff by super admin id=7"


def test_support_token_is_single_use(probe, db, make_tenant):
    c, owner = make_tenant()
    _handoff(db, c, owner)
    assert _consume(probe).status_code == 302
    probe.cookies.clear()
    r = _consume(probe)
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "This support link is invalid or has expired."}
    assert probe.get("/api/_t/whoami").status_code == 403


def test_expired_support_token_is_rejected(probe, db, make_tenant):
    c, owner = make_tenant()
    h = _handoff(db, c, owner, age_seconds=120)   # lifetime is 60 s
    r = _consume(probe)
    assert r.status_code == 403
    assert probe.get("/api/_t/whoami").status_code == 403
    db.refresh(h)
    assert h.used_at is None


def test_unknown_support_token_is_rejected(probe):
    assert _consume(probe, "does-not-exist").status_code == 403


def test_normal_login_after_support_mode_clears_the_support_flags(probe, db, make_tenant):
    c, owner = make_tenant()
    _handoff(db, c, owner)
    _consume(probe)
    assert _cookie_data(probe)["support_mode"] is True
    assert _login(probe).status_code == 200
    assert "support_mode" not in _cookie_data(probe)


def test_support_mode_logout_returns_a_return_token_and_tags_audit(probe, db, make_tenant):
    c, owner = make_tenant()
    _handoff(db, c, owner)
    _consume(probe)
    r = probe.get("/api/auth/logout")
    assert r.status_code == 200
    token = r.json()["return_token"]
    assert isinstance(token, str) and len(token) >= 32

    rh = db.query(ReturnHandoff).filter_by(token=token).one()
    assert rh.super_admin_id == 7 and rh.used_at is None
    row = db.query(AuditLog).filter_by(action="user.logout_support_mode").one()
    assert row.user_label == "Super Admin 'root' (Support Mode)"
    assert db.query(AuditLog).filter_by(action="user.logout").count() == 0
    assert probe.get("/api/_t/whoami").status_code == 403


# ── model helper used by the handoff expiry check ────────────────────────────

@pytest.mark.parametrize("model", [SupportHandoff, ReturnHandoff])
def test_handoff_expiry_handles_naive_and_aware_datetimes(model):
    now = datetime.now(timezone.utc)
    check = model.is_expired.fget
    for tz in (timezone.utc, None):   # None = naive, what SQLite returns
        def at(seconds_ago):
            t = now - timedelta(seconds=seconds_ago)
            return t if tz else t.replace(tzinfo=None)
        assert check(SimpleNamespace(created_at=at(5))) is False
        assert check(SimpleNamespace(created_at=at(120))) is True
