"""
Step 6a — Sales Executive portal JSON (app/routers/sales_exec.py; Flask app/sales/routes.py, 284 lines).

Flask had HTML forms + flash + redirect, so the JSON contract is new (D27); the rules / order of checks / audit rows /
message texts are Flask's. Tests marked [D27] cover a deliberate difference, [1:1] pin a Flask quirk kept on purpose
(flagged in the tracker as K33 / A53-A59 for the owner's call), [IDOR] the "never touch another executive's client" guard.

The suite runs on in-memory SQLite (like every other test file); nothing here touches Postgres.
"""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import csrf
from app.core.auth import hash_password, verify_password
from app.core.provisioning import create_client_with_owner
from app.core.session import _serializer
from app.models.platform import Client, Payment, PlatformAuditLog, SalesExecutive, SubscriptionPlan
from app.models.tenant import Permission, Role, RolePermission, TenantUser

BASE = "/api/sales-exec"
PW = "sales-pass-123"


# ── helpers ───────────────────────────────────────────────────────────────────

def _exec(db, username="sam", password=PW, pct=10.0, active=True, name="Sam Seller"):
    e = SalesExecutive(name=name, username=username, password_hash=hash_password(password),
                       commission_percent=pct, is_active=active)
    db.add(e)
    db.commit()
    return e


def _login(c, username="sam", password=PW):
    return c.post(f"{BASE}/login", json={"username": username, "password": password})


def _client(db, plan, exec_id, shop="Shop One", expiry=None, status="active", is_trial=False, mobile="9990001111", **kw):
    c = Client(
        shop_name=shop, owner_name="Own Er", mobile=mobile, plan_id=plan.id,
        subscription_expiry=expiry or date.today() + timedelta(days=30), status=status, is_trial=is_trial,
        sales_executive_id=exec_id, created_by_type="sales_executive", **kw,
    )
    db.add(c)
    db.commit()
    return c


def _client_with_owner(db, plan, exec_id, shop="Owned Shop", username="owner1", mobile="9990001111"):
    c = create_client_with_owner(
        db, shop_name=shop, owner_name="Olive Owner", mobile=mobile, email=None, address=None, gst_number=None,
        plan_id=plan.id, subscription_expiry=date.today() + timedelta(days=30), username=username,
        password="owner-pass-1", sales_executive_id=exec_id, created_by_type="sales_executive", created_by_id=exec_id,
    )
    return c


def _pay(db, client, plan, amount, pdate, created_at=None, status="paid"):
    p = Payment(client_id=client.id, payment_date=pdate, renewal_date=pdate + timedelta(days=30), amount=amount,
                plan_id=plan.id, status=status, recorded_by_type="sales_executive", recorded_by_id=client.sales_executive_id)
    if created_at is not None:
        p.created_at = created_at
    db.add(p)
    db.commit()
    return p


def _snapshot(db, client_id):
    db.expire_all()
    c = db.get(Client, client_id)
    return (c.shop_name, c.owner_name, c.mobile, c.email, c.address, c.gst_number, c.plan_id, c.is_trial, c.status,
            c.subscription_expiry, c.sales_executive_id)


def _audit(db, action=None):
    db.expire_all()
    q = db.query(PlatformAuditLog)
    if action:
        q = q.filter_by(action=action)
    return q.all()


def _err(r, status, message):
    assert r.status_code == status, r.text
    assert r.json() == {"success": False, "error": message}


@pytest.fixture()
def trial_plan(db, seeded):
    p = SubscriptionPlan(name="Trial", price_monthly=0.0, max_users=2, max_products=50, max_bills_per_month=50)
    db.add(p)
    db.commit()
    return p


@pytest.fixture()
def sam(db, seeded):
    return _exec(db)


@pytest.fixture()
def other(db, seeded):
    return _exec(db, username="olga", name="Olga Other", pct=20.0)


@pytest.fixture()
def logged(client, sam):
    assert _login(client).status_code == 200
    return client


# ── login / logout / me ───────────────────────────────────────────────────────

def test_login_ok_sets_httponly_sales_cookie_only(client, sam):
    r = _login(client)
    assert r.status_code == 200 and r.json() == {"success": True}
    header = " ".join(r.headers.get_list("set-cookie")).lower()
    assert "sales_session=" in header and "httponly" in header
    assert client.cookies.get("client_session") is None and client.cookies.get("sa_session") is None


@pytest.mark.parametrize("body", [
    {"username": "sam", "password": "wrong"},
    {"username": "ghost", "password": PW},
    {"username": "SAM", "password": PW},          # [1:1] usernames are case-sensitive
    {"username": "sam", "password": PW + " "},    # the password is never stripped
    {"username": "sam"},
    {"password": PW},
    {},
    {"username": "", "password": ""},
    {"username": None, "password": None},
])
def test_bad_credentials_are_a_plain_403_access_denied(client, sam, body):
    _err(client.post(f"{BASE}/login", json=body), 403, "Access Denied")
    assert client.cookies.get("sales_session") is None


def test_login_without_a_body_is_403_not_400(client, sam):
    _err(client.post(f"{BASE}/login"), 403, "Access Denied")


def test_login_username_is_stripped(client, sam):
    assert _login(client, "  sam  ").status_code == 200


def test_inactive_executive_cannot_log_in(client, db):
    _exec(db, username="dormant", active=False)
    _err(_login(client, "dormant"), 403, "Access Denied")


def test_login_writes_no_audit_row_and_no_last_login_at(client, db, sam):
    """[1:1] Flask's sales login did neither (the column exists but is never written)."""
    _login(client)
    db.expire_all()
    assert db.get(SalesExecutive, sam.id).last_login_at is None
    assert _audit(db) == []


def test_get_login_is_405(client, sam):
    assert client.get(f"{BASE}/login").status_code == 405   # Flask GET /login page = SPA route /sales/login (D10)


def test_login_is_rate_limited_10_per_minute(monkeypatch, probe_app, sam):
    from app.core.ratelimit import limiter
    monkeypatch.setattr(limiter, "enabled", True)
    with TestClient(probe_app, client=("203.0.113.88", 50000)) as c:
        codes = [_login(c, "nobody", "x").status_code for _ in range(11)]
    assert codes[:10] == [403] * 10 and codes[10] == 429


def test_logout_ends_the_session(logged):
    assert logged.get(f"{BASE}/dashboard").status_code == 200
    r = logged.get(f"{BASE}/logout")
    assert r.status_code == 200 and r.json() == {"success": True}
    _err(logged.get(f"{BASE}/dashboard"), 403, "Access Denied")


def test_logout_requires_login_and_is_get_only(client, logged):
    assert logged.post(f"{BASE}/logout").status_code == 405
    fresh = TestClient(client.app)
    _err(fresh.get(f"{BASE}/logout"), 403, "Access Denied")


def test_me_shape(logged, sam):
    r = logged.get(f"{BASE}/me")
    assert r.json() == {"success": True, "user": {"id": sam.id, "name": "Sam Seller", "username": "sam", "commission_percent": 10.0}}


def test_me_null_commission_counts_as_zero(logged, db, sam):
    sam.commission_percent = None
    db.commit()
    assert logged.get(f"{BASE}/me").json()["user"]["commission_percent"] == 0.0


@pytest.mark.parametrize("path", ["/me", "/dashboard", "/commission", "/clients/new", "/clients/1", "/logout"])
def test_every_get_route_needs_a_sales_session(client, sam, path):
    _err(client.get(f"{BASE}{path}"), 403, "Access Denied")


def test_every_write_route_needs_a_sales_session(client, sam):
    for method, path in [("post", "/clients"), ("put", "/clients/1"), ("post", "/clients/1/assign-trial"),
                         ("post", "/clients/1/send-credentials"), ("post", "/clients/1/renew")]:
        _err(getattr(client, method)(f"{BASE}{path}", json={}), 403, "Access Denied")


# ── session isolation ─────────────────────────────────────────────────────────

def test_sales_cookie_does_not_open_the_client_portal(logged):
    _err(logged.get("/api/auth/me"), 403, "Access Denied")


def test_client_cookie_does_not_open_the_sales_portal(client, db, make_tenant, sam):
    make_tenant()
    assert client.post("/api/auth/login", json={"username": "ownerA", "password": "correct-horse-battery"}).status_code == 200
    _err(client.get(f"{BASE}/dashboard"), 403, "Access Denied")


def test_sales_cookie_value_copied_into_the_client_cookie_is_rejected(logged):
    logged.cookies.set("client_session", logged.cookies.get("sales_session"))
    _err(logged.get("/api/auth/me"), 403, "Access Denied")   # signed with a per-cookie salt (D1)


def _rewrite_cookie(c, **changes):
    data = _serializer("sales_session").loads(c.cookies.get("sales_session"))
    data.update(changes)
    c.cookies.set("sales_session", _serializer("sales_session").dumps(data))


def test_idle_timeout_30_minutes(logged):
    _rewrite_cookie(logged, last_active=(datetime.now(timezone.utc) - timedelta(minutes=31)).isoformat())
    _err(logged.get(f"{BASE}/dashboard"), 403, "Access Denied")


def test_absolute_timeout_8_hours(logged):
    _rewrite_cookie(logged, login_at=(datetime.now(timezone.utc) - timedelta(hours=9)).isoformat())
    _err(logged.get(f"{BASE}/dashboard"), 403, "Access Denied")


def test_deactivated_executive_is_locked_out_mid_session(logged, db, sam):
    assert logged.get(f"{BASE}/dashboard").status_code == 200
    sam.is_active = False
    db.commit()
    _err(logged.get(f"{BASE}/dashboard"), 403, "Access Denied")


def test_csrf_protects_the_sales_portal_too(monkeypatch, probe, sam):
    monkeypatch.setattr(csrf, "settings", replace(settings, csrf_enabled=True))
    probe.get("/healthz")
    r = probe.post(f"{BASE}/login", json={"username": "sam", "password": PW})
    assert r.status_code == 400 and "refresh the page" in r.json()["error"]
    assert probe.put(f"{BASE}/clients/1", json={}).status_code == 400
    ok = probe.post(f"{BASE}/login", json={"username": "sam", "password": PW},
                    headers={"X-CSRF-Token": probe.cookies.get("csrf_token")})
    assert ok.status_code == 200


@pytest.mark.parametrize("method,path", [
    ("post", "/dashboard"), ("post", "/commission"), ("get", "/clients/1/renew"), ("get", "/clients/1/assign-trial"),
    ("get", "/clients/1/send-credentials"), ("delete", "/clients/1"), ("patch", "/clients/1"), ("put", "/clients"),
])
def test_wrong_methods_are_405(logged, method, path):
    assert getattr(logged, method)(f"{BASE}{path}").status_code == 405


# ── dashboard ─────────────────────────────────────────────────────────────────

def test_dashboard_lists_only_own_clients_in_id_order(logged, db, sam, other, seeded):
    a = _client(db, seeded, sam.id, shop="A Shop")
    _client(db, seeded, other.id, shop="Other's Shop")
    _client(db, seeded, None, shop="Unassigned Shop")
    b = _client(db, seeded, sam.id, shop="B Shop", status="suspended", is_trial=True,
                expiry=date.today() - timedelta(days=3))
    r = logged.get(f"{BASE}/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert [c["id"] for c in body["clients"]] == [a.id, b.id]
    row = body["clients"][1]
    assert row == {
        "id": b.id, "client_code": b.client_code, "shop_name": "B Shop", "plan_id": seeded.id, "plan_name": "Test Plan",
        "status": "suspended", "is_trial": True, "subscription_expiry": (date.today() - timedelta(days=3)).isoformat(),
        "days_until_expiry": -3, "is_expired": True,
    }
    assert body["clients"][0]["is_expired"] is False and body["clients"][0]["days_until_expiry"] == 30


def test_dashboard_commission_total_sums_every_payment_of_own_clients(logged, db, sam, other, seeded):
    a = _client(db, seeded, sam.id)
    b = _client(db, seeded, sam.id, shop="B")
    o = _client(db, seeded, other.id, shop="O")
    _pay(db, a, seeded, 100.0, date.today())
    _pay(db, a, seeded, 250.0, date.today() - timedelta(days=40))
    _pay(db, b, seeded, 50.0, date.today(), status="pending")       # [1:1] any status counts
    _pay(db, o, seeded, 9999.0, date.today())                       # another executive's client: never counted
    body = logged.get(f"{BASE}/dashboard").json()
    assert body["commission_percent"] == 10.0
    assert body["commission_total"] == 40.0   # (100 + 250 + 50) * 10%


def test_dashboard_with_no_clients(logged):
    body = logged.get(f"{BASE}/dashboard").json()
    assert body == {"success": True, "commission_percent": 10.0, "commission_total": 0.0, "clients": []}


def test_dashboard_null_commission_percent_is_zero_not_500(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id)
    _pay(db, c, seeded, 500.0, date.today())
    sam.commission_percent = None
    db.commit()
    body = logged.get(f"{BASE}/dashboard").json()
    assert body["commission_total"] == 0.0 and body["commission_percent"] == 0.0   # [D27] Flask: TypeError 500


# ── new client: form + create ─────────────────────────────────────────────────

def test_new_client_form_lists_active_plans_only(logged, db, seeded, trial_plan):
    db.add(SubscriptionPlan(name="Retired", price_monthly=5, is_active=False))
    db.commit()
    r = logged.get(f"{BASE}/clients/new")   # must not be swallowed by /clients/{id}
    assert r.status_code == 200
    plans = r.json()["plans"]
    assert [p["name"] for p in plans] == ["Test Plan", "Trial"]
    assert set(plans[0]) == {"id", "name", "price_monthly", "max_users", "max_products", "max_bills_per_month"}
    assert plans[0]["price_monthly"] == 100


def _body(plan, **kw):
    base = {
        "shop_name": "  New Shop  ", "owner_name": " Olive Owner ", "mobile": " 9876543210 ", "email": " o@x.in ",
        "address": " 1 Main St ", "gst_number": "27ABCDE1234F1Z5", "plan_id": plan.id,
        "subscription_expiry": "2030-01-31", "username": " olive ", "password": "pw-olive-123", "is_trial": True,
    }
    base.update(kw)
    return base


def test_create_client_end_to_end(logged, db, sam, seeded):
    r = logged.post(f"{BASE}/clients", json=_body(seeded))
    assert r.status_code == 200
    body = r.json()
    db.expire_all()
    c = db.get(Client, body["id"])
    assert body["client_code"] == c.client_code
    assert body["message"] == f"Client 'New Shop' created. Code: {c.client_code}"
    assert (c.shop_name, c.owner_name, c.mobile, c.email) == ("New Shop", "Olive Owner", "9876543210", "o@x.in")
    assert (c.address, c.gst_number) == (" 1 Main St ", "27ABCDE1234F1Z5")          # stored raw, like Flask
    assert (c.plan_id, c.subscription_expiry, c.is_trial, c.status) == (seeded.id, date(2030, 1, 31), True, "active")
    assert (c.sales_executive_id, c.created_by_type) == (sam.id, "sales_executive")
    owner = db.query(TenantUser).filter_by(client_id=c.id).one()
    assert (owner.username, owner.name, owner.mobile, owner.is_owner, owner.status) == ("olive", "Olive Owner", "9876543210", True, "active")
    assert verify_password("pw-olive-123", owner.password_hash)
    roles = {r_.name: r_ for r_ in db.query(Role).filter_by(client_id=c.id)}
    assert set(roles) == {"Owner", "Manager", "Cashier", "Worker"} and roles["Owner"].is_system
    assert owner.role_id == roles["Owner"].id
    n_perms = db.query(Permission).count()
    assert n_perms > 0 and all(db.query(RolePermission).filter_by(role_id=r_.id).count() == n_perms for r_ in roles.values())
    log = db.query(PlatformAuditLog).filter_by(action="client.create").one()
    assert (log.actor_type, log.actor_id, log.target_client_id) == ("sales_executive", sam.id, c.id)
    assert log.details == "Created client 'New Shop' on plan 'Test Plan'."


def test_created_owner_can_log_into_the_client_portal_and_client_shows_on_dashboard(logged, seeded):
    cid = logged.post(f"{BASE}/clients", json=_body(seeded)).json()["id"]
    assert logged.get(f"{BASE}/dashboard").json()["clients"][0]["id"] == cid
    assert logged.post("/api/auth/login", json={"username": "olive", "password": "pw-olive-123"}).status_code == 200
    assert logged.get("/api/auth/me").json()["user"]["is_owner"] is True


def test_assignment_is_never_taken_from_the_body(logged, db, sam, other, seeded):
    r = logged.post(f"{BASE}/clients", json=_body(seeded, sales_executive_id=other.id, created_by_type="super_admin",
                                                  status="suspended", client_code="CL-HACKED"))
    db.expire_all()
    c = db.get(Client, r.json()["id"])
    assert (c.sales_executive_id, c.created_by_type, c.status) == (sam.id, "sales_executive", "active")
    assert c.client_code != "CL-HACKED"


@pytest.mark.parametrize("key,message", [
    ("shop_name", "Shop name is required."), ("owner_name", "Owner name is required."), ("mobile", "Mobile is required."),
    ("plan_id", "Plan is required."), ("subscription_expiry", "Subscription expiry is required."),
    ("username", "Username is required."), ("password", "Password is required."),
])
@pytest.mark.parametrize("how", ["missing", "blank", "null"])
def test_create_requires_every_mandatory_field(logged, db, seeded, key, message, how):   # [D27] HTML `required` no longer guards
    body = _body(seeded)
    if how == "missing":
        del body[key]
    else:
        body[key] = "   " if how == "blank" and key != "plan_id" else ("" if how == "blank" else None)
    _err(logged.post(f"{BASE}/clients", json=body), 400, message)
    assert db.query(Client).count() == 0


def test_create_checks_in_flask_form_order(logged, seeded):
    _err(logged.post(f"{BASE}/clients", json={}), 400, "Shop name is required.")
    _err(logged.post(f"{BASE}/clients", json={"shop_name": "S"}), 400, "Owner name is required.")
    _err(logged.post(f"{BASE}/clients", json={"shop_name": "S", "owner_name": "O"}), 400, "Mobile is required.")


@pytest.mark.parametrize("raw", [[1, 2], "nope", None])
def test_create_non_object_or_empty_body_is_the_blank_form(logged, raw):
    _err(logged.post(f"{BASE}/clients", json=raw), 400, "Shop name is required.")


@pytest.mark.parametrize("plan_id", ["abc", 999999, 0, -1, True, 2**40, 1.5, [1], "1.5", "-3"])
def test_create_bad_plan_id(logged, db, seeded, plan_id):
    _err(logged.post(f"{BASE}/clients", json=_body(seeded, plan_id=plan_id)), 400, "Invalid subscription plan.")
    assert db.query(Client).count() == 0


def test_create_plan_id_as_numeric_string_is_accepted(logged, seeded):
    assert logged.post(f"{BASE}/clients", json=_body(seeded, plan_id=f"  {seeded.id} ")).status_code == 200


@pytest.mark.parametrize("value", ["31/01/2030", "2030-13-45", "tomorrow", "2030-1-5x"])
def test_create_bad_expiry_date(logged, seeded, value):
    _err(logged.post(f"{BASE}/clients", json=_body(seeded, subscription_expiry=value)), 400,
         "Invalid subscription expiry date (use YYYY-MM-DD).")


def test_create_expiry_must_be_text(logged, seeded):
    _err(logged.post(f"{BASE}/clients", json=_body(seeded, subscription_expiry=20300131)), 400, "Subscription expiry must be text.")


def test_create_checks_the_plan_before_the_expiry(logged, seeded):
    _err(logged.post(f"{BASE}/clients", json=_body(seeded, plan_id=999, subscription_expiry="bad")), 400, "Invalid subscription plan.")


def test_create_accepts_a_past_expiry_and_an_inactive_plan(logged, db, seeded):
    """[1:1] only the form's <select> hid inactive plans and the date input had no min — the POST never checked."""
    gone = SubscriptionPlan(name="Retired", price_monthly=5, is_active=False)
    db.add(gone)
    db.commit()
    assert logged.post(f"{BASE}/clients", json=_body(seeded, plan_id=gone.id, subscription_expiry="2001-01-01")).status_code == 200


@pytest.mark.parametrize("key,limit", [("shop_name", 200), ("owner_name", 120), ("mobile", 20), ("email", 255), ("gst_number", 30), ("username", 80)])
def test_create_over_long_text_is_400_not_a_postgres_500(logged, db, seeded, key, limit):   # [D27]
    ok = logged.post(f"{BASE}/clients", json=_body(seeded, **{key: "x" * limit}))
    assert ok.status_code == 200
    bad = logged.post(f"{BASE}/clients", json=_body(seeded, **{key: "y" * (limit + 1)}))
    assert bad.status_code == 400 and "too long" in bad.json()["error"] and f"max {limit}" in bad.json()["error"]


@pytest.mark.parametrize("key,message", [
    ("shop_name", "Shop name must be text."), ("owner_name", "Owner name must be text."), ("mobile", "Mobile must be text."),
    ("email", "Email must be text."), ("address", "Address must be text."), ("gst_number", "Gst number must be text."),
    ("username", "Username must be text."), ("password", "Password must be text."),
])
def test_create_non_string_text_is_400(logged, seeded, key, message):   # [D27] Flask: AttributeError 500
    _err(logged.post(f"{BASE}/clients", json=_body(seeded, **{key: 12345})), 400, message)


@pytest.mark.parametrize("value,expected", [
    (True, True), ("on", True), ("true", True), ("TRUE", True), ("1", True), ("yes", True), (1, True),
    (False, False), ("false", False), ("", False), (None, False), (0, False), ("off", False), ([], False),
])
def test_create_is_trial_flag(logged, db, seeded, value, expected):
    cid = logged.post(f"{BASE}/clients", json=_body(seeded, is_trial=value)).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).is_trial is expected


def test_create_without_is_trial_is_not_trial(logged, db, seeded):
    body = _body(seeded)
    del body["is_trial"]
    cid = logged.post(f"{BASE}/clients", json=body).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).is_trial is False


def test_create_optional_fields_when_omitted(logged, db, seeded):
    cid = logged.post(f"{BASE}/clients", json={
        "shop_name": "Min", "owner_name": "Own", "mobile": "1", "plan_id": seeded.id,
        "subscription_expiry": "2030-01-01", "username": "u1", "password": "p1",
    }).json()["id"]
    db.expire_all()
    c = db.get(Client, cid)
    assert (c.email, c.address, c.gst_number) == (None, None, None)   # create stores NULL; edit stores "" (Flask quirk)


def test_create_blank_email_becomes_null(logged, db, seeded):
    cid = logged.post(f"{BASE}/clients", json=_body(seeded, email="   ")).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).email is None


def test_create_password_is_hashed_raw_not_stripped(logged, db, seeded):
    cid = logged.post(f"{BASE}/clients", json=_body(seeded, password=" pw with spaces ")).json()["id"]
    owner = db.query(TenantUser).filter_by(client_id=cid).one()
    assert verify_password(" pw with spaces ", owner.password_hash) and not verify_password("pw with spaces", owner.password_hash)


def test_create_whitespace_only_password_is_400(logged, seeded):
    _err(logged.post(f"{BASE}/clients", json=_body(seeded, password="   ")), 400, "Password is required.")


def test_create_same_owner_username_in_two_shops_is_fine(logged, db, seeded):
    """Usernames are unique PER shop (uq_username_per_client) — two shops may both have 'olive'."""
    assert logged.post(f"{BASE}/clients", json=_body(seeded)).status_code == 200
    assert logged.post(f"{BASE}/clients", json=_body(seeded, shop_name="Second")).status_code == 200
    assert db.query(TenantUser).filter_by(username="olive").count() == 2


# ── client detail ─────────────────────────────────────────────────────────────

def test_detail_shape_payments_and_commission(logged, db, sam, seeded, trial_plan):
    c = _client(db, seeded, sam.id, shop="Detail Shop", email="d@x.in", address="Addr", gst_number="GST1",
                expiry=date.today() + timedelta(days=5))
    older = _pay(db, c, trial_plan, 40.0, date.today() - timedelta(days=60), created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    newer = _pay(db, c, seeded, 100.0, date.today(), created_at=datetime(2026, 6, 1, tzinfo=timezone.utc))
    r = logged.get(f"{BASE}/clients/{c.id}")
    assert r.status_code == 200
    body = r.json()
    cl = body["client"]
    assert set(cl) == {"id", "client_code", "shop_name", "plan_id", "plan_name", "status", "is_trial", "subscription_expiry",
                       "days_until_expiry", "is_expired", "owner_name", "mobile", "email", "address", "gst_number", "created_at"}
    assert (cl["shop_name"], cl["owner_name"], cl["mobile"], cl["email"], cl["address"], cl["gst_number"]) == \
           ("Detail Shop", "Own Er", "9990001111", "d@x.in", "Addr", "GST1")
    assert (cl["days_until_expiry"], cl["is_expired"], cl["plan_name"]) == (5, False, "Test Plan")
    assert [p["id"] for p in body["payments"]] == [newer.id, older.id]            # newest created_at first
    assert body["payments"][0] == {
        "id": newer.id, "payment_date": date.today().isoformat(), "renewal_date": (date.today() + timedelta(days=30)).isoformat(),
        "amount": 100.0, "plan_id": seeded.id, "plan_name": "Test Plan", "status": "paid",
        "created_at": body["payments"][0]["created_at"],
    }
    assert body["payments"][1]["plan_name"] == "Trial"                              # the PAYMENT's plan
    assert body["commission_earned"] == 14.0                                         # (100 + 40) * 10%


def test_detail_without_payments(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id)
    body = logged.get(f"{BASE}/clients/{c.id}").json()
    assert body["payments"] == [] and body["commission_earned"] == 0.0


def test_detail_expired_client(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id, expiry=date.today() - timedelta(days=2))
    cl = logged.get(f"{BASE}/clients/{c.id}").json()["client"]
    assert (cl["days_until_expiry"], cl["is_expired"]) == (-2, True)


# ── [IDOR] the own-client guard, on EVERY client-id route ─────────────────────

EDIT = {"shop_name": "HACKED", "owner_name": "HACKED", "mobile": "0", "email": "h@x", "address": "h", "gst_number": "h"}
ID_ROUTES = [
    ("get", "", None), ("put", "", EDIT), ("post", "/assign-trial", {"days": 5}),
    ("post", "/send-credentials", None), ("post", "/renew", {"days": 30}),
]


@pytest.mark.parametrize("method,suffix,body", ID_ROUTES)
def test_idor_another_executives_client_is_403_and_untouched(logged, db, sam, other, seeded, trial_plan, method, suffix, body):
    victim = _client_with_owner(db, seeded, other.id, shop="Olga's Shop")
    before = _snapshot(db, victim.id)
    r = getattr(logged, method)(f"{BASE}/clients/{victim.id}{suffix}", **({"json": body} if body is not None else {}))
    _err(r, 403, "Access Denied")
    assert _snapshot(db, victim.id) == before
    assert db.query(Payment).count() == 0
    assert [a.action for a in _audit(db)] == ["client.create"]    # only the provisioning row — no sales-executive action leaked


@pytest.mark.parametrize("method,suffix,body", ID_ROUTES)
def test_idor_unassigned_client_is_403_too(logged, db, seeded, method, suffix, body):
    orphan = _client(db, seeded, None, shop="Super Admin's Own")
    before = _snapshot(db, orphan.id)
    r = getattr(logged, method)(f"{BASE}/clients/{orphan.id}{suffix}", **({"json": body} if body is not None else {}))
    _err(r, 403, "Access Denied")
    assert _snapshot(db, orphan.id) == before and db.query(Payment).count() == 0 and _audit(db) == []


@pytest.mark.parametrize("method,suffix,body", ID_ROUTES)
def test_idor_unknown_id_is_404(logged, method, suffix, body):
    r = getattr(logged, method)(f"{BASE}/clients/987654{suffix}", **({"json": body} if body is not None else {}))
    _err(r, 404, "Client not found.")


@pytest.mark.parametrize("method,suffix,body", ID_ROUTES)
def test_non_numeric_id_is_a_plain_404(logged, method, suffix, body):
    r = getattr(logged, method)(f"{BASE}/clients/abc{suffix}", **({"json": body} if body is not None else {}))
    _err(r, 404, "Not Found")


def test_idor_guard_runs_before_body_validation(logged, db, other, seeded):
    victim = _client(db, seeded, other.id)
    _err(logged.put(f"{BASE}/clients/{victim.id}", json={}), 403, "Access Denied")           # not 400
    _err(logged.post(f"{BASE}/clients/{victim.id}/renew", json={"days": -5}), 403, "Access Denied")


def test_idor_huge_id_is_404_not_a_db_error(logged):
    _err(logged.get(f"{BASE}/clients/99999999999999999999"), 404, "Client not found.")


def test_two_executives_each_see_only_their_own(client, db, sam, other, seeded):
    mine = _client(db, seeded, sam.id, shop="Mine")
    theirs = _client(db, seeded, other.id, shop="Theirs")
    assert _login(client).status_code == 200
    assert client.get(f"{BASE}/clients/{mine.id}").status_code == 200
    assert client.get(f"{BASE}/clients/{theirs.id}").status_code == 403
    client.get(f"{BASE}/logout")
    assert _login(client, "olga").status_code == 200
    assert client.get(f"{BASE}/clients/{theirs.id}").status_code == 200
    assert client.get(f"{BASE}/clients/{mine.id}").status_code == 403


def test_reassigned_client_is_immediately_off_limits(logged, db, sam, other, seeded):
    c = _client(db, seeded, sam.id)
    assert logged.get(f"{BASE}/clients/{c.id}").status_code == 200
    c.sales_executive_id = other.id
    db.commit()
    assert logged.get(f"{BASE}/clients/{c.id}").status_code == 403


# ── edit ──────────────────────────────────────────────────────────────────────

def test_edit_updates_contact_fields_stripped_and_audits(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id, shop="Old Name", email="old@x.in", address="old", gst_number="OLD")
    r = logged.put(f"{BASE}/clients/{c.id}", json={
        "shop_name": "  New Name ", "owner_name": " New Own ", "mobile": " 111 ", "email": " n@x.in ",
        "address": " New Addr ", "gst_number": " NEWGST ",
    })
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["message"] == "Client details updated."
    assert body["client"]["shop_name"] == "New Name" and body["client"]["id"] == c.id
    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.shop_name, c.owner_name, c.mobile, c.email, c.address, c.gst_number) == \
           ("New Name", "New Own", "111", "n@x.in", "New Addr", "NEWGST")
    log = db.query(PlatformAuditLog).filter_by(action="client.edit").one()
    assert (log.actor_type, log.actor_id, log.actor_label, log.target_client_id) == ("sales_executive", sam.id, "sam", c.id)
    assert log.details == "Edited details for New Name" and log.ip_address == "testclient"


def test_edit_never_touches_plan_status_expiry_or_assignment(logged, db, sam, other, seeded, trial_plan):
    exp = date.today() + timedelta(days=9)
    c = _client(db, seeded, sam.id, status="suspended", is_trial=True, expiry=exp)
    code = c.client_code
    r = logged.put(f"{BASE}/clients/{c.id}", json={
        **EDIT, "plan_id": trial_plan.id, "status": "active", "subscription_expiry": "2099-01-01",
        "sales_executive_id": other.id, "is_trial": False, "client_code": "CL-X",
    })
    assert r.status_code == 200
    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.plan_id, c.status, c.subscription_expiry, c.is_trial, c.sales_executive_id, c.client_code) == \
           (seeded.id, "suspended", exp, True, sam.id, code)


def test_edit_is_a_full_replace(logged, db, sam, seeded):
    """[1:1] Flask's edit overwrote email / address / gst with blanks when the form omitted them (email -> NULL, others "")."""
    c = _client(db, seeded, sam.id, email="keep@x.in", address="keep", gst_number="KEEP")
    assert logged.put(f"{BASE}/clients/{c.id}", json={"shop_name": "S", "owner_name": "O", "mobile": "1"}).status_code == 200
    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.email, c.address, c.gst_number) == (None, "", "")


def test_edit_does_not_touch_the_owner_login(logged, db, sam, seeded):
    c = _client_with_owner(db, seeded, sam.id)
    owner_before = db.query(TenantUser).filter_by(client_id=c.id).one()
    snap = (owner_before.name, owner_before.mobile, owner_before.username, owner_before.password_hash)
    assert logged.put(f"{BASE}/clients/{c.id}", json={**EDIT, "username": "x", "password": "y"}).status_code == 200
    db.expire_all()
    o = db.query(TenantUser).filter_by(client_id=c.id).one()
    assert (o.name, o.mobile, o.username, o.password_hash) == snap


@pytest.mark.parametrize("key,message", [
    ("shop_name", "Shop name is required."), ("owner_name", "Owner name is required."), ("mobile", "Mobile is required."),
])
@pytest.mark.parametrize("how", ["missing", "blank"])
def test_edit_required_fields(logged, db, sam, seeded, key, message, how):   # [D27]
    c = _client(db, seeded, sam.id)
    before = _snapshot(db, c.id)
    body = dict(EDIT)
    if how == "missing":
        del body[key]
    else:
        body[key] = "   "
    _err(logged.put(f"{BASE}/clients/{c.id}", json=body), 400, message)
    assert _snapshot(db, c.id) == before and _audit(db) == []


def test_edit_empty_body_is_400(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id)
    _err(logged.put(f"{BASE}/clients/{c.id}", json=None), 400, "Shop name is required.")


@pytest.mark.parametrize("key,limit", [("shop_name", 200), ("owner_name", 120), ("mobile", 20), ("email", 255), ("gst_number", 30)])
def test_edit_over_long_text_is_400(logged, db, sam, seeded, key, limit):
    c = _client(db, seeded, sam.id)
    before = _snapshot(db, c.id)
    r = logged.put(f"{BASE}/clients/{c.id}", json={**EDIT, key: "z" * (limit + 1)})
    assert r.status_code == 400 and f"max {limit}" in r.json()["error"]
    assert _snapshot(db, c.id) == before
    assert logged.put(f"{BASE}/clients/{c.id}", json={**EDIT, key: "z" * limit}).status_code == 200


@pytest.mark.parametrize("key", ["shop_name", "owner_name", "mobile", "email", "address", "gst_number"])
def test_edit_non_string_is_400(logged, db, sam, seeded, key):
    c = _client(db, seeded, sam.id)
    r = logged.put(f"{BASE}/clients/{c.id}", json={**EDIT, key: 5})
    assert r.status_code == 400 and r.json()["error"].endswith("must be text.")


# ── assign trial ──────────────────────────────────────────────────────────────

def test_assign_trial_default_14_days(logged, db, sam, seeded, trial_plan):
    c = _client(db, seeded, sam.id, shop="Trial Me", expiry=date.today() + timedelta(days=200))
    r = logged.post(f"{BASE}/clients/{c.id}/assign-trial")
    assert r.status_code == 200
    body = r.json()
    assert body["message"] == "Trial Me moved to a 14-day Trial." and body["days"] == 14
    assert body["client"]["plan_name"] == "Trial" and body["client"]["is_trial"] is True
    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.plan_id, c.is_trial, c.subscription_expiry, c.status) == (trial_plan.id, True, date.today() + timedelta(days=14), "active")
    log = db.query(PlatformAuditLog).filter_by(action="client.assign_trial").one()
    assert (log.actor_type, log.actor_id, log.target_client_id) == ("sales_executive", sam.id, c.id)
    assert log.details == "Assigned 14-day trial to Trial Me"
    assert db.query(Payment).count() == 0     # a trial records no payment


@pytest.mark.parametrize("raw,days", [
    (30, 30), ("30", 30), ("  7 ", 7), ("abc", 14), ("", 14), (None, 14), (3.7, 14), (True, 14), ([1], 14),
    (0, 0), ("0", 0), (-5, -5), ("-5", -5),
])
def test_assign_trial_days_follow_flask_form_semantics(logged, db, sam, seeded, trial_plan, raw, days):
    c = _client(db, seeded, sam.id)
    r = logged.post(f"{BASE}/clients/{c.id}/assign-trial", json={"days": raw})
    assert r.status_code == 200 and r.json()["days"] == days
    db.expire_all()
    assert db.get(Client, c.id).subscription_expiry == date.today() + timedelta(days=days)   # [1:1] 0 / negative accepted


def test_assign_trial_missing_key_and_garbage_body_use_the_default(logged, db, sam, seeded, trial_plan):
    c = _client(db, seeded, sam.id)
    assert logged.post(f"{BASE}/clients/{c.id}/assign-trial", json={}).json()["days"] == 14
    assert logged.post(f"{BASE}/clients/{c.id}/assign-trial", json=[1, 2]).json()["days"] == 14
    assert logged.post(f"{BASE}/clients/{c.id}/assign-trial", content=b"not json").json()["days"] == 14


@pytest.mark.parametrize("days", [10**10, -(10**10), 999999999])
def test_assign_trial_date_overflow_is_400(logged, db, sam, seeded, trial_plan, days):   # [D27] Flask: OverflowError 500
    c = _client(db, seeded, sam.id)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/assign-trial", json={"days": days}), 400, "Enter a valid number of days.")
    assert _snapshot(db, c.id) == before and _audit(db) == []


def test_assign_trial_without_a_trial_plan_is_409_and_changes_nothing(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/assign-trial"), 409, "No Trial plan is configured. Contact Super Admin.")
    assert _snapshot(db, c.id) == before and _audit(db) == []


def test_trial_plan_is_looked_up_by_exact_name(logged, db, sam, seeded):
    db.add(SubscriptionPlan(name="trial", price_monthly=0))
    db.commit()
    c = _client(db, seeded, sam.id)
    assert logged.post(f"{BASE}/clients/{c.id}/assign-trial").status_code == 409


def test_assign_trial_does_not_check_plan_is_active(logged, db, sam, seeded):
    p = SubscriptionPlan(name="Trial", price_monthly=0, is_active=False)
    db.add(p)
    db.commit()
    c = _client(db, seeded, sam.id)
    assert logged.post(f"{BASE}/clients/{c.id}/assign-trial").status_code == 200


def test_assign_trial_reactivates_a_suspended_shop(logged, db, sam, seeded, trial_plan):
    """[1:1] A58 — Flask sets status='active' unconditionally, so an executive can lift a Super Admin suspension this way."""
    c = _client(db, seeded, sam.id, status="suspended")
    assert logged.post(f"{BASE}/clients/{c.id}/assign-trial").status_code == 200
    db.expire_all()
    assert db.get(Client, c.id).status == "active"


# ── send credentials ──────────────────────────────────────────────────────────

LOGIN_TEXT = (
    "Welcome to {shop}'s account on Mobile Shop Manager!\n"
    "Login here: {url}\n"
    "Username: {user}\n"
    "(Password was set at signup — use 'Forgot password' or contact support to reset.)"
)


def test_send_credentials_message_link_and_audit(logged, db, sam, seeded):
    c = _client_with_owner(db, seeded, sam.id, shop="Ram's Pharma", username="ram", mobile="+91 98765 43210")
    r = logged.post(f"{BASE}/clients/{c.id}/send-credentials")
    assert r.status_code == 200
    body = r.json()
    msg = LOGIN_TEXT.format(shop="Ram's Pharma", url="http://testserver/login", user="ram")
    assert body["credential_message"] == msg
    assert body["whatsapp_url"] == "https://wa.me/919876543210?text=" + quote(msg, safe="/")
    assert body["client"] == {"id": c.id, "shop_name": "Ram's Pharma", "mobile": "+91 98765 43210"}
    assert body["owner"]["username"] == "ram" and body["owner"]["name"] == "Olive Owner"
    assert "owner-pass-1" not in r.text and "password_hash" not in r.text            # the password is never in the message
    log = db.query(PlatformAuditLog).filter_by(action="client.send_credentials").one()
    assert (log.actor_type, log.actor_id, log.target_client_id) == ("sales_executive", sam.id, c.id)
    assert log.details == "Prepared credential message for Ram's Pharma"


def test_send_credentials_login_link_uses_the_request_host(logged, db, sam, seeded):
    c = _client_with_owner(db, seeded, sam.id)
    r = logged.post(f"{BASE}/clients/{c.id}/send-credentials", headers={"host": "billing.example.com"})
    assert "Login here: http://billing.example.com/login\n" in r.json()["credential_message"]


def test_send_credentials_picks_the_owner_not_an_employee(logged, db, sam, seeded):
    c = _client_with_owner(db, seeded, sam.id, username="theowner")
    role = db.query(Role).filter_by(client_id=c.id, name="Cashier").one()
    db.add(TenantUser(client_id=c.id, name="Emp", username="emp", password_hash=hash_password("x"), role_id=role.id))
    db.commit()
    assert "Username: theowner\n" in logged.post(f"{BASE}/clients/{c.id}/send-credentials").json()["credential_message"]


def test_send_credentials_without_an_owner_is_404_and_writes_no_audit(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/send-credentials"), 404, "No owner account found for this client.")
    assert _audit(db) == []


def test_send_credentials_does_not_check_owner_status(logged, db, sam, seeded):
    c = _client_with_owner(db, seeded, sam.id)
    owner = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one()
    owner.status = "inactive"
    db.commit()
    assert logged.post(f"{BASE}/clients/{c.id}/send-credentials").status_code == 200   # [1:1]


# ── renew ─────────────────────────────────────────────────────────────────────

def test_renew_extends_from_a_future_expiry_and_records_one_payment(logged, db, sam, seeded):
    exp = date.today() + timedelta(days=10)
    c = _client(db, seeded, sam.id, shop="Renew Me", expiry=exp)
    r = logged.post(f"{BASE}/clients/{c.id}/renew")           # default 30 days
    assert r.status_code == 200
    new = exp + timedelta(days=30)
    body = r.json()
    assert body["message"] == f"Subscription renewed. New expiry: {new.isoformat()}." and body["days"] == 30
    assert body["client"]["subscription_expiry"] == new.isoformat()
    p = db.query(Payment).one()
    assert (p.client_id, p.payment_date, p.renewal_date, p.amount, p.plan_id, p.status) == \
           (c.id, date.today(), new, 100.0, seeded.id, "paid")
    assert (p.recorded_by_type, p.recorded_by_id) == ("sales_executive", sam.id)
    assert body["payment"]["id"] == p.id and body["payment"]["amount"] == 100.0 and body["payment"]["renewal_date"] == new.isoformat()
    log = db.query(PlatformAuditLog).filter_by(action="client.renew").one()
    assert (log.actor_type, log.actor_id, log.target_client_id) == ("sales_executive", sam.id, c.id)
    assert log.details == "Renewed Renew Me for 30 days"


def test_renew_an_already_expired_client_counts_from_today(logged, db, sam, seeded):
    c = _client(db, seeded, sam.id, expiry=date.today() - timedelta(days=100))
    assert logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": 45}).status_code == 200
    db.expire_all()
    assert db.get(Client, c.id).subscription_expiry == date.today() + timedelta(days=45)


@pytest.mark.parametrize("status,after", [("expired", "active"), ("suspended", "suspended"), ("active", "active")])
def test_renew_only_flips_expired_back_to_active(logged, db, sam, seeded, status, after):
    c = _client(db, seeded, sam.id, status=status)
    assert logged.post(f"{BASE}/clients/{c.id}/renew").status_code == 200
    db.expire_all()
    assert db.get(Client, c.id).status == after


@pytest.mark.parametrize("raw,days", [(45, 45), ("45", 45), (" 7 ", 7), ("abc", 30), ("", 30), (None, 30), (2.5, 30), (True, 30), ([3], 30)])
def test_renew_days_follow_flask_form_semantics(logged, db, sam, seeded, raw, days):
    c = _client(db, seeded, sam.id, expiry=date.today() + timedelta(days=1))
    r = logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": raw})
    assert r.status_code == 200 and r.json()["days"] == days
    db.expire_all()
    assert db.get(Client, c.id).subscription_expiry == date.today() + timedelta(days=1 + days)


@pytest.mark.parametrize("raw", [0, "0", -1, "-30"])
def test_renew_rejects_zero_and_negative_days(logged, db, sam, seeded, raw):
    c = _client(db, seeded, sam.id)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": raw}), 400, "Enter a valid number of days.")
    assert _snapshot(db, c.id) == before and db.query(Payment).count() == 0 and _audit(db) == []


def test_renew_date_overflow_is_400(logged, db, sam, seeded):   # [D27] Flask: OverflowError 500
    c = _client(db, seeded, sam.id)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": 10**10}), 400, "Enter a valid number of days.")
    _err(logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": 999999999}), 400, "Enter a valid number of days.")
    assert _snapshot(db, c.id) == before and db.query(Payment).count() == 0


def test_renew_records_one_monthly_price_whatever_the_days(logged, db, sam, seeded):
    """[1:1] A55 — a 365-day renewal is still ONE `plan.price_monthly` payment (and so one month of commission)."""
    c = _client(db, seeded, sam.id)
    assert logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": 365}).status_code == 200
    assert db.query(Payment).one().amount == 100.0


def test_renew_never_changes_the_plan_or_trial_flag(logged, db, sam, seeded, trial_plan):
    c = _client(db, trial_plan, sam.id, is_trial=True)
    assert logged.post(f"{BASE}/clients/{c.id}/renew", json={"days": 30, "plan_id": seeded.id, "is_trial": False}).status_code == 200
    db.expire_all()
    c2 = db.get(Client, c.id)
    assert (c2.plan_id, c2.is_trial) == (trial_plan.id, True)          # [1:1] is_trial is never cleared by a renewal
    assert db.query(Payment).one().amount == 0.0 and db.query(Payment).one().plan_id == trial_plan.id


def test_renewing_twice_stacks_the_expiry_and_makes_two_payments(logged, db, sam, seeded):
    """[1:1] A56 — nothing verifies that money was received: every call creates a 'paid' Payment (= commission)."""
    exp = date.today() + timedelta(days=3)
    c = _client(db, seeded, sam.id, expiry=exp)
    logged.post(f"{BASE}/clients/{c.id}/renew")
    logged.post(f"{BASE}/clients/{c.id}/renew")
    db.expire_all()
    assert db.get(Client, c.id).subscription_expiry == exp + timedelta(days=60)
    assert db.query(Payment).count() == 2
    assert logged.get(f"{BASE}/dashboard").json()["commission_total"] == 20.0


# ── commission ────────────────────────────────────────────────────────────────

def test_commission_rows_sorted_by_date_desc_with_stable_ties(logged, db, sam, other, seeded, trial_plan):
    d = date.today()
    a = _client(db, seeded, sam.id, shop="Alpha")
    b = _client(db, seeded, sam.id, shop="Beta")
    o = _client(db, seeded, other.id, shop="Not mine")
    p_a_old = _pay(db, a, seeded, 100.0, d - timedelta(days=10))
    p_a_new = _pay(db, a, trial_plan, 200.0, d - timedelta(days=5))
    p_b_tie = _pay(db, b, seeded, 50.0, d - timedelta(days=5))
    p_b_oldest = _pay(db, b, seeded, 10.0, d - timedelta(days=20))
    _pay(db, o, seeded, 9999.0, d)
    r = logged.get(f"{BASE}/commission")
    assert r.status_code == 200
    body = r.json()
    assert [row["payment_id"] for row in body["rows"]] == [p_a_new.id, p_b_tie.id, p_a_old.id, p_b_oldest.id]
    assert body["rows"][0] == {
        "payment_id": p_a_new.id, "payment_date": (d - timedelta(days=5)).isoformat(), "client_id": a.id,
        "shop_name": "Alpha", "plan_name": "Trial", "amount": 200.0, "earned": 20.0,
    }
    assert body["commission_percent"] == 10.0 and body["total"] == 36.0     # 20 + 5 + 10 + 1


@pytest.mark.parametrize("pct,amount,earned", [(10.0, 99.99, 10.0), (7.5, 200.0, 15.0), (10.0, 100.0, 10.0), (12.5, 8.0, 1.0), (0.0, 500.0, 0.0)])
def test_commission_earned_is_rounded_to_2_decimals(logged, db, sam, seeded, pct, amount, earned):
    sam.commission_percent = pct
    c = _client(db, seeded, sam.id)
    _pay(db, c, seeded, amount, date.today())
    db.commit()
    assert logged.get(f"{BASE}/commission").json()["rows"][0]["earned"] == earned


def test_commission_total_is_the_sum_of_rounded_rows_but_dashboard_rounds_the_raw_sum(logged, db, sam, seeded):
    """[1:1] A57 — three 0.04 payments at 10%: rows are 0.00 each (total 0.0) while the dashboard's raw sum 0.012 shows 0.01."""
    c = _client(db, seeded, sam.id)
    for _ in range(3):
        _pay(db, c, seeded, 0.04, date.today())
    assert logged.get(f"{BASE}/commission").json()["total"] == 0.0
    assert logged.get(f"{BASE}/dashboard").json()["commission_total"] == 0.01


def test_commission_empty(logged):
    assert logged.get(f"{BASE}/commission").json() == {"success": True, "commission_percent": 10.0, "total": 0.0, "rows": []}


def test_commission_null_percent_is_zero(logged, db, sam, seeded):
    sam.commission_percent = None
    c = _client(db, seeded, sam.id)
    _pay(db, c, seeded, 100.0, date.today())
    db.commit()
    body = logged.get(f"{BASE}/commission").json()
    assert body["total"] == 0.0 and body["rows"][0]["earned"] == 0.0


# ── whole flow ────────────────────────────────────────────────────────────────

def test_full_sales_flow(client, db, sam, seeded, trial_plan):
    assert _login(client).status_code == 200
    assert client.get(f"{BASE}/me").json()["user"]["username"] == "sam"
    plans = client.get(f"{BASE}/clients/new").json()["plans"]
    cid = client.post(f"{BASE}/clients", json=_body(seeded, plan_id=plans[0]["id"], is_trial=False)).json()["id"]
    assert client.get(f"{BASE}/clients/{cid}").json()["client"]["shop_name"] == "New Shop"
    assert client.put(f"{BASE}/clients/{cid}", json={**EDIT, "shop_name": "Renamed"}).status_code == 200
    assert "Username: olive" in client.post(f"{BASE}/clients/{cid}/send-credentials").json()["credential_message"]
    assert client.post(f"{BASE}/clients/{cid}/renew", json={"days": 30}).status_code == 200
    assert client.post(f"{BASE}/clients/{cid}/assign-trial", json={"days": 7}).status_code == 200
    dash = client.get(f"{BASE}/dashboard").json()
    assert dash["commission_total"] == 10.0 and dash["clients"][0]["plan_name"] == "Trial" and dash["clients"][0]["shop_name"] == "Renamed"
    assert client.get(f"{BASE}/commission").json()["total"] == 10.0
    assert [a.action for a in _audit(db)] == ["client.create", "client.edit", "client.send_credentials", "client.renew", "client.assign_trial"]
    assert client.get(f"{BASE}/logout").status_code == 200
    assert client.get(f"{BASE}/dashboard").status_code == 403
