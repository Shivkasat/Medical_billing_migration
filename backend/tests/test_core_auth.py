"""Step 3a — password hashing + session guards (core/auth.py, core/session.py)."""
from datetime import datetime, timedelta, timezone

from app.core import auth
from app.core.session import (
    COOKIE_CLIENT, COOKIE_SALES, COOKIE_SUPERADMIN, SessionData, cookie_name_for_path,
)

# Produced by the OLD app's Flask-Bcrypt for the password below — proves existing users can still log in.
FLASK_BCRYPT_HASH = "$2b$12$xaoqFHxMdiGR1DVwmiPK..p4pjBMxvH20zONoIbyCFZbEseFe5K5q"
FLASK_BCRYPT_PASSWORD = "correct-horse-battery"


def test_new_hash_roundtrip():
    h = auth.hash_password("s3cret-pass")
    assert h.startswith("$2b$12$")
    assert auth.verify_password("s3cret-pass", h)
    assert not auth.verify_password("wrong", h)


def test_old_flask_bcrypt_hash_still_verifies():
    assert auth.verify_password(FLASK_BCRYPT_PASSWORD, FLASK_BCRYPT_HASH)
    assert not auth.verify_password("nope", FLASK_BCRYPT_HASH)


def test_empty_or_garbage_hash_is_just_false():
    assert auth.verify_password("x", "") is False
    assert auth.verify_password("x", "not-a-bcrypt-hash") is False


def test_password_longer_than_72_bytes_does_not_crash():
    long_pw = "x" * 100
    h = auth.hash_password(long_pw)
    assert auth.verify_password(long_pw, h)


def test_cookie_name_follows_api_prefix():
    assert cookie_name_for_path("/api/superadmin/clients") == COOKIE_SUPERADMIN
    assert cookie_name_for_path("/api/superadmin") == COOKIE_SUPERADMIN
    assert cookie_name_for_path("/api/sales-exec/dashboard") == COOKIE_SALES
    assert cookie_name_for_path("/api/products") == COOKIE_CLIENT
    assert cookie_name_for_path("/api/sales") == COOKIE_CLIENT          # client billing, NOT sales-exec
    assert cookie_name_for_path("/api/superadmin-evil") == COOKIE_CLIENT  # prefix must match a whole segment


def _session(portal="client", last_active_min_ago=0, login_min_ago=0):
    now = datetime.now(timezone.utc)
    s = SessionData()
    s["portal"] = portal
    s["last_active"] = (now - timedelta(minutes=last_active_min_ago)).isoformat()
    s["login_at"] = (now - timedelta(minutes=login_min_ago)).isoformat()
    return s


def test_fresh_session_belongs_to_its_portal_only():
    assert auth.session_belongs_to(_session("client"), "client")
    assert not auth.session_belongs_to(_session("client"), "superadmin")
    assert not auth.session_belongs_to(SessionData(), "client")


def test_idle_timeout_is_30_minutes():
    assert auth.session_belongs_to(_session(last_active_min_ago=29), "client")
    s = _session(last_active_min_ago=31)
    assert not auth.session_belongs_to(s, "client")
    assert not s  # an expired session is wiped


def test_absolute_timeout_is_8_hours_even_if_recently_active():
    assert auth.session_belongs_to(_session(last_active_min_ago=1, login_min_ago=60 * 7), "client")
    assert not auth.session_belongs_to(_session(last_active_min_ago=1, login_min_ago=60 * 9), "client")


def test_session_missing_timestamps_is_expired():
    s = SessionData({"portal": "client"})
    assert not auth.session_belongs_to(s, "client")


def test_start_sessions_set_portal_ids_and_timestamps():
    s = SessionData({"stale": 1})
    auth.start_client_session(s, 7, 3)
    assert s["portal"] == "client" and s["tenant_user_id"] == 7 and s["client_id"] == 3
    assert "stale" not in s and s["login_at"] and s["last_active"]
    auth.start_superadmin_session(s, 1)
    assert s["portal"] == "superadmin" and "tenant_user_id" not in s
    auth.start_sales_session(s, 2)
    assert s["portal"] == "sales" and s["sales_exec_id"] == 2
