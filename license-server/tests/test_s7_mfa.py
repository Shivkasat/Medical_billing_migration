"""S7: two-step sign-in (TOTP, standard library) for admin logins."""
import base64

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from license_server import config
from license_server.config import ConfigError, load_settings
from license_server.db import unit_of_work
from license_server.main import create_app
from license_server.models import AdminUser
from license_server.services import mfa

from .conftest import ADMIN_PASSWORD, Admin, code, make_settings

KEY = Fernet.generate_key().decode()
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


# ── the algorithm against the RFC 6238 test vectors (6-digit tail of the SHA-1 values) ──
@pytest.mark.parametrize("t,expected", [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037")])
def test_rfc6238_vectors(t, expected):
    assert mfa.code_at(RFC_SECRET, mfa.step_of(t)) == expected


def test_window_replay_and_shape():
    t = 1_000_000_000
    cur = mfa.step_of(t)
    c = mfa.code_at(RFC_SECRET, cur)
    assert mfa.verify(RFC_SECRET, c, t, None) == cur
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, cur - 1), t, None) == cur - 1          # one step of drift either way
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, cur + 1), t, None) == cur + 1
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, cur - 2), t, None) is None
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, cur + 2), t, None) is None
    assert mfa.verify(RFC_SECRET, c, t, cur) is None                                           # same step again: replay
    assert mfa.verify(RFC_SECRET, mfa.code_at(RFC_SECRET, cur - 1), t, cur) is None            # older step than the last one
    for bad in ("", "12345", "1234567", "abcdef", "12 34 5", None):
        assert mfa.verify(RFC_SECRET, bad, t, None) is None
    assert mfa.verify(RFC_SECRET, " " + c[:3] + " " + c[3:] + " ", t, None) == cur            # spaces as authenticator apps show them


def test_secret_encryption_roundtrip_and_wrong_key():
    s = mfa.new_secret()
    assert len(s) == 32 and mfa.decrypt(KEY, mfa.encrypt(KEY, s)) == s and mfa.decrypt(Fernet.generate_key().decode(), mfa.encrypt(KEY, s)) is None
    assert s not in mfa.encrypt(KEY, s) and mfa.decrypt(KEY, "garbage") is None
    assert "secret=" + s in mfa.otpauth_uri(s, "boss") and mfa.otpauth_uri(s, "a b").count(" ") == 0


# ── HTTP flow ────────────────────────────────────────────────────────────────
@pytest.fixture()
def mapp(tmp_path, signer, clock, engine):
    return create_app(make_settings(tmp_path, signer, LICENSE_MFA_KEY=KEY), signer=signer, clock=clock, engine=engine)


@pytest.fixture()
def mc(mapp):
    with TestClient(mapp) as c:
        yield c


def now_code(app, secret, offset=0):
    return mfa.code_at(secret, mfa.step_of(app.state.ctx.clock.now().timestamp()) + offset)


def enrol(a, app):
    s = a.post("/admin/v1/auth/mfa/setup").json()["secret"]
    assert a.post("/admin/v1/auth/mfa/enable", {"code": now_code(app, s)}).status_code == 200
    return s


def login(c, user="boss", password=ADMIN_PASSWORD, otp=None):
    body = {"username": user, "password": password}
    if otp is not None:
        body["otp"] = otp
    return c.post("/admin/v1/auth/login", json=body)


def test_setup_shows_the_secret_once_stores_it_encrypted_and_enable_needs_a_good_code(mc, mapp):
    a = Admin(mc, mapp)
    r = a.post("/admin/v1/auth/mfa/setup").json()
    assert r["otpauth_uri"].startswith("otpauth://totp/") and r["secret"] in r["otpauth_uri"]
    with unit_of_work(mapp.state.ctx.sessionmaker) as db:
        u = db.query(AdminUser).one()
        assert u.totp_secret_enc and r["secret"] not in u.totp_secret_enc and not u.mfa_enabled
        assert mfa.decrypt(KEY, u.totp_secret_enc) == r["secret"]
    assert a.post("/admin/v1/auth/mfa/enable", {"code": "000000"}).status_code == 422
    assert login(mc).status_code == 200                                                         # not enabled yet: password alone still works
    assert a.post("/admin/v1/auth/mfa/enable", {"code": now_code(mapp, r["secret"])}).status_code == 200
    assert "secret" not in a.get("/admin/v1/auth/me").text and a.get("/admin/v1/auth/me").json()["mfa_enabled"] is True
    assert "secret" not in a.get("/admin/v1/admin-users").text
    assert a.post("/admin/v1/auth/mfa/setup").status_code == 409                                # cannot restart while on


def test_login_needs_the_code_once_enabled(mc, mapp, clock):
    a = Admin(mc, mapp)
    s = enrol(a, mapp)
    r = login(mc)
    assert r.status_code == 401 and code(r) == "mfa_required"
    clock.advance(seconds=31)                                                                    # next step: the enrolment code cannot be reused
    good = now_code(mapp, s)
    ok = login(mc, otp=good)
    assert ok.status_code == 200 and ok.json()["mfa_enabled"] is True and "token" in ok.json()
    again = login(mc, otp=good)                                                                  # replay of the same code
    assert again.status_code == 401 and code(again) == "login_failed"


def test_wrong_code_and_wrong_password_look_the_same_and_lock_the_account(mc, mapp, clock):
    a = Admin(mc, mapp)
    s = enrol(a, mapp)
    clock.advance(seconds=31)
    assert login(mc, otp="000000").json() == login(mc, password="wrong-wrong-wrong", otp="000000").json()
    for _ in range(3):
        assert login(mc, otp="111111").status_code == 401
    r = login(mc, otp=now_code(mapp, s))                                                         # 5 failures: locked even with the right code
    assert r.status_code == 423 and code(r) == "account_locked"
    clock.advance(minutes=16)
    assert login(mc, otp=now_code(mapp, s)).status_code == 200


def test_mfa_required_is_only_said_after_the_password_was_right(mc, mapp):
    a = Admin(mc, mapp)
    enrol(a, mapp)
    assert code(login(mc, password="wrong-wrong-wrong")) == "login_failed"
    assert code(login(mc, user="nobody")) == "login_failed"


def test_enabling_ends_the_other_sessions(mc, mapp):
    a = Admin(mc, mapp)
    other = login(mc).json()["token"]
    enrol(a, mapp)
    assert mc.get("/admin/v1/auth/me", headers={"Authorization": f"Bearer {other}"}).status_code == 401
    assert a.get("/admin/v1/auth/me").status_code == 200


def test_disable_needs_password_and_a_fresh_code(mc, mapp, clock):
    a = Admin(mc, mapp)
    s = enrol(a, mapp)
    clock.advance(seconds=31)
    assert a.post("/admin/v1/auth/mfa/disable", {"password": "wrong-wrong-wrong", "code": now_code(mapp, s)}).status_code == 401
    assert a.post("/admin/v1/auth/mfa/disable", {"password": ADMIN_PASSWORD, "code": "000000"}).status_code == 401
    assert a.post("/admin/v1/auth/mfa/disable", {"password": ADMIN_PASSWORD, "code": now_code(mapp, s)}).status_code == 200
    assert login(mc).status_code == 200
    with unit_of_work(mapp.state.ctx.sessionmaker) as db:
        u = db.query(AdminUser).one()
        assert u.totp_secret_enc is None and not u.mfa_enabled


def test_owner_can_reset_a_lost_phone_support_cannot(mc, mapp):
    o = Admin(mc, mapp)
    su = Admin(mc, mapp, role="support", username="su")
    enrol(su, mapp)
    uid = next(u["id"] for u in o.get("/admin/v1/admin-users").json()["items"] if u["username"] == "su")
    assert su.post(f"/admin/v1/admin-users/{uid}/reset-mfa").status_code == 403
    assert o.post(f"/admin/v1/admin-users/{uid}/reset-mfa").json()["mfa_enabled"] is False
    assert su.get("/admin/v1/auth/me").status_code == 401                                        # its sessions ended
    assert login(mc, user="su").status_code == 200
    assert o.post("/admin/v1/admin-users/00000000-0000-0000-0000-000000000000/reset-mfa").status_code == 404


def test_mfa_actions_are_audited_without_any_secret(mc, mapp, clock):
    a = Admin(mc, mapp)
    s = enrol(a, mapp)
    actions = [i["action"] for i in a.get("/admin/v1/audit-log").json()["items"]]
    assert "admin.mfa_setup" in actions and "admin.mfa_enable" in actions
    assert s not in a.get("/admin/v1/audit-log").text


def test_without_a_server_key_setup_is_refused_clearly(client, admin):
    r = admin.post("/admin/v1/auth/mfa/setup")
    assert r.status_code == 503 and code(r) == "mfa_not_configured"
    assert admin.get("/admin/v1/auth/me").json()["mfa_available"] is False


def test_a_user_whose_key_was_lost_is_not_let_in_without_the_code(mc, mapp, tmp_path, signer, clock, engine):
    a = Admin(mc, mapp)
    enrol(a, mapp)
    app2 = create_app(make_settings(tmp_path, signer, LICENSE_MFA_KEY=Fernet.generate_key().decode()), signer=signer, clock=clock, engine=engine)
    with TestClient(app2) as c2:
        r = login(c2, otp="123456")
        assert r.status_code == 503 and code(r) == "mfa_not_configured"
    app3 = create_app(make_settings(tmp_path, signer), signer=signer, clock=clock, engine=engine)      # no key at all
    with TestClient(app3) as c3:
        assert login(c3, otp="123456").status_code == 503


# ── LICENSE_ADMIN_REQUIRE_MFA ────────────────────────────────────────────────
@pytest.fixture()
def rapp(tmp_path, signer, clock, engine):
    return create_app(make_settings(tmp_path, signer, LICENSE_MFA_KEY=KEY, LICENSE_ADMIN_REQUIRE_MFA="1"), signer=signer, clock=clock, engine=engine)


def test_required_mfa_blocks_everything_but_set_up(rapp):
    with TestClient(rapp) as c:
        a = Admin(c, rapp)
        assert login(c).json()["mfa_setup_required"] is True
        for path in ("/admin/v1/summary", "/admin/v1/customers", "/admin/v1/licences", "/admin/v1/fleet/devices", "/admin/v1/releases", "/admin/v1/audit-log"):
            r = a.get(path)
            assert r.status_code == 403 and code(r) == "mfa_setup_required", path
        assert a.post("/admin/v1/customers", {"name": "x"}).status_code == 403
        assert a.get("/admin/v1/auth/me").json()["mfa_required"] is True
        s = enrol(a, rapp)
        assert a.get("/admin/v1/summary").status_code == 200
        assert a.post("/admin/v1/auth/mfa/disable", {"password": ADMIN_PASSWORD, "code": "000000"}).status_code == 403   # cannot be switched off


def test_required_mfa_needs_a_key_and_a_valid_key():
    base = {"LICENSE_ENV": "test", "LICENSE_DATABASE_URL": "sqlite://", "LICENSE_KEY_ID": "k"}
    with pytest.raises(ConfigError, match="LICENSE_MFA_KEY"):
        load_settings(base | {"LICENSE_ADMIN_REQUIRE_MFA": "1"})
    with pytest.raises(ConfigError, match="Fernet"):
        load_settings(base | {"LICENSE_MFA_KEY": "short"})
    assert load_settings(base | {"LICENSE_MFA_KEY": KEY}).mfa_key == KEY
    assert KEY not in repr(load_settings(base | {"LICENSE_MFA_KEY": KEY})) and KEY not in str(load_settings(base | {"LICENSE_MFA_KEY": KEY}).safe_dict())
