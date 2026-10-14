"""
Step 6b-1 — Super Admin portal JSON, part 1 (app/routers/superadmin.py; Flask app/superadmin/routes.py L55-L360).

Flask had HTML forms + flash + redirect, so the JSON contract is new (D28); the rules / order of checks / audit rows /
message texts are Flask's. Tests marked [D28] cover a deliberate difference, [1:1] pin a Flask quirk kept on purpose
(flagged in the tracker as K34 / A61-A68 for the owner's call), [K34] the client-delete foreign-key finding.

The suite runs on in-memory SQLite (like every other test file); nothing here touches Postgres.
STATUS WHEN WRITTEN: NOT RUN anywhere (the assistant sandbox had no pytest / fastapi and no network). Run it yourself.
"""
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import csrf
from app.core.auth import hash_password, verify_password
from app.core.provisioning import create_client_with_owner
from app.database import engine
from app.models.business import Product, Sale
from app.models.platform import Client, Payment, PlatformAuditLog, SalesExecutive, SubscriptionPlan, SuperAdmin
from app.models.tenant import Role, TenantUser

BASE = "/api/superadmin"
PW = "root-pass-123"


# ── helpers ───────────────────────────────────────────────────────────────────

def _admin(db, username="root", password=PW, active=True, email="root@example.com"):
    a = SuperAdmin(username=username, password_hash=hash_password(password), is_active=active, email=email)
    db.add(a)
    db.commit()
    return a


def _login(c, username="root", password=PW):
    return c.post(f"{BASE}/login", json={"username": username, "password": password})


def _plan(db, name="Pro", price=500.0, active=True):
    p = SubscriptionPlan(name=name, price_monthly=price, max_users=5, max_products=100, max_bills_per_month=100,
                         is_active=active)
    db.add(p)
    db.commit()
    return p


def _exec(db, username="sam", name="Sam Seller", active=True):
    e = SalesExecutive(name=name, username=username, password_hash=hash_password("sales-pass-1"),
                       commission_percent=10.0, is_active=active)
    db.add(e)
    db.commit()
    return e


def _client(db, plan, shop="Shop One", expiry=None, status="active", is_trial=False, mobile="9990001111",
            exec_id=None, created_at=None, **kw):
    c = Client(shop_name=shop, owner_name="Own Er", mobile=mobile, plan_id=plan.id,
               subscription_expiry=expiry or date.today() + timedelta(days=30), status=status, is_trial=is_trial,
               sales_executive_id=exec_id, **kw)
    if created_at is not None:
        c.created_at = created_at
    db.add(c)
    db.commit()
    return c


def _client_with_owner(db, plan, shop="Owned Shop", username="owner1", password="owner-pass-1", is_trial=False,
                       expiry=None):
    return create_client_with_owner(
        db, shop_name=shop, owner_name="Olive Owner", mobile="9990001111", email=None, address=None, gst_number=None,
        plan_id=plan.id, subscription_expiry=expiry or date.today() + timedelta(days=30), username=username,
        password=password, is_trial=is_trial, created_by_type="super_admin", created_by_id=1,
    )


def _pay(db, client, plan, amount, created_at=None):
    p = Payment(client_id=client.id, payment_date=date.today(), renewal_date=date.today() + timedelta(days=30),
                amount=amount, plan_id=plan.id, status="paid", recorded_by_type="super_admin", recorded_by_id=1)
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


def _payments(db, client_id):
    db.expire_all()
    return db.query(Payment).filter_by(client_id=client_id).order_by(Payment.id).all()


def _err(r, status, message):
    assert r.status_code == status, r.text
    assert r.json() == {"success": False, "error": message}


def _new_body(plan, **over):
    body = {
        "shop_name": "Green Pharmacy", "owner_name": "Gita Green", "mobile": "9876543210", "email": "g@example.com",
        "address": "1 Main Road", "gst_number": "27ABCDE1234F1Z5", "plan_id": plan.id,
        "subscription_expiry": (date.today() + timedelta(days=30)).isoformat(),
        "username": "gita", "password": "gita-pass-1",
    }
    body.update(over)
    return body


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


@pytest.fixture()
def trial_plan(db, seeded):
    return _plan(db, name="Trial", price=0.0)


# ── login / logout / me ───────────────────────────────────────────────────────

def test_login_ok_sets_httponly_sa_cookie_only(client, root):
    r = _login(client)
    assert r.status_code == 200 and r.json() == {"success": True}
    header = " ".join(r.headers.get_list("set-cookie")).lower()
    assert "sa_session=" in header and "httponly" in header
    assert client.cookies.get("client_session") is None and client.cookies.get("sales_session") is None


@pytest.mark.parametrize("username,password", [("root", "wrong"), ("nobody", PW), ("root", ""), ("", PW), ("", "")])
def test_login_failures_are_one_identical_403(client, root, username, password):
    _err(_login(client, username, password), 403, "Access Denied")
    assert client.cookies.get("sa_session") is None


def test_login_inactive_admin_is_the_same_403(client, db, root):
    root.is_active = False
    db.commit()
    _err(_login(client), 403, "Access Denied")


@pytest.mark.parametrize("kwargs", [{}, {"json": {}}, {"json": {"username": None, "password": None}}])
def test_login_missing_or_garbage_body_is_403_not_400(client, root, kwargs):
    _err(client.post(f"{BASE}/login", **kwargs), 403, "Access Denied")


def test_login_username_is_stripped(client, root):
    assert _login(client, "  root  ").status_code == 200


def test_login_writes_no_audit_row_and_no_last_login(client, db, root):
    assert _login(client).status_code == 200
    db.expire_all()
    assert db.get(SuperAdmin, root.id).last_login_at is None   # 1:1: Flask never set it
    assert _audit(db) == []


def test_get_login_is_405(client, root):
    assert client.get(f"{BASE}/login").status_code == 405   # Flask GET /login page = SPA route /superadmin/login (D10)


def test_login_is_rate_limited_10_per_minute(monkeypatch, probe_app, root):
    from app.core.ratelimit import limiter
    monkeypatch.setattr(limiter, "enabled", True)
    with TestClient(probe_app, client=("203.0.113.77", 50000)) as c:
        codes = [_login(c, "nobody", "x").status_code for _ in range(11)]
    assert codes[:10] == [403] * 10 and codes[10] == 429


def test_logout_ends_the_session(logged):
    assert logged.get(f"{BASE}/dashboard").status_code == 200
    r = logged.get(f"{BASE}/logout")
    assert r.status_code == 200 and r.json() == {"success": True}
    _err(logged.get(f"{BASE}/dashboard"), 403, "Access Denied")


def test_logout_without_a_session_is_403(client, root):
    _err(client.get(f"{BASE}/logout"), 403, "Access Denied")   # Flask: @superadmin_required


def test_me_returns_the_admin(logged, root):
    r = logged.get(f"{BASE}/me")
    assert r.status_code == 200
    assert r.json() == {"success": True, "user": {"id": root.id, "username": "root", "email": "root@example.com"}}


def test_deactivated_admin_session_dies_on_the_next_request(logged, db, root):
    assert logged.get(f"{BASE}/me").status_code == 200
    root.is_active = False
    db.commit()
    _err(logged.get(f"{BASE}/me"), 403, "Access Denied")


def test_deleted_admin_session_dies_on_the_next_request(logged, db, root):
    db.delete(root)
    db.commit()
    _err(logged.get(f"{BASE}/me"), 403, "Access Denied")


_GET_PATHS = ["/me", "/dashboard", "/clients", "/clients/new", "/clients/1", "/logout"]
_POST_PATHS = [("post", "/clients"), ("put", "/clients/1"), ("post", "/clients/1/reset-password"),
               ("post", "/clients/1/change-plan"), ("post", "/clients/1/extend-subscription"),
               ("post", "/clients/1/convert-trial"), ("post", "/clients/1/delete"), ("post", "/clients/1/suspend"),
               ("post", "/clients/1/activate"), ("post", "/clients/999999/suspend")]


@pytest.mark.parametrize("path", _GET_PATHS)
def test_every_get_route_needs_a_super_admin_session(client, root, path):
    _err(client.get(f"{BASE}{path}"), 403, "Access Denied")


@pytest.mark.parametrize("method,path", _POST_PATHS)
def test_every_write_route_needs_a_super_admin_session(client, root, method, path):
    # auth is decided before the id (404) and before the body: a logged-out caller learns nothing about ids
    _err(getattr(client, method)(f"{BASE}{path}", json={}), 403, "Access Denied")


@pytest.mark.parametrize("method,path", [
    ("post", "/dashboard"), ("post", "/me"), ("get", "/clients/1/suspend"), ("get", "/clients/1/delete"),
    ("get", "/clients/1/reset-password"), ("delete", "/clients/1"), ("patch", "/clients/1"), ("put", "/clients"),
    ("post", "/clients/1"),
])
def test_wrong_methods_are_405(logged, method, path):
    assert getattr(logged, method)(f"{BASE}{path}").status_code == 405


@pytest.mark.parametrize("path", ["/clients/abc", "/clients/0", "/clients/-1", "/clients/1.5", "/clients/99999999999999"])
def test_bad_or_unknown_client_ids_are_404(logged, path):
    assert logged.get(f"{BASE}{path}").status_code == 404


# ── session isolation ─────────────────────────────────────────────────────────

def test_super_admin_cookie_does_not_open_the_client_portal(logged):
    _err(logged.get("/api/auth/me"), 403, "Access Denied")


def test_super_admin_cookie_does_not_open_the_sales_portal(logged):
    _err(logged.get("/api/sales-exec/dashboard"), 403, "Access Denied")


def test_client_cookie_does_not_open_the_super_admin_portal(client, db, make_tenant, root):
    make_tenant()
    assert client.post("/api/auth/login",
                       json={"username": "ownerA", "password": "correct-horse-battery"}).status_code == 200
    _err(client.get(f"{BASE}/me"), 403, "Access Denied")


def test_sales_cookie_does_not_open_the_super_admin_portal(client, db, root):
    _exec(db)
    assert client.post("/api/sales-exec/login", json={"username": "sam", "password": "sales-pass-1"}).status_code == 200
    _err(client.get(f"{BASE}/me"), 403, "Access Denied")


def test_super_admin_cookie_value_copied_into_the_client_cookie_is_rejected(logged):
    logged.cookies.set("client_session", logged.cookies.get("sa_session"))
    _err(logged.get("/api/auth/me"), 403, "Access Denied")   # signed with a per-cookie salt (D1)


def test_csrf_protects_the_super_admin_portal_too(monkeypatch, probe, root):
    monkeypatch.setattr(csrf, "settings", replace(settings, csrf_enabled=True))
    probe.get("/healthz")
    r = probe.post(f"{BASE}/login", json={"username": "root", "password": PW})
    assert r.status_code == 400 and "refresh the page" in r.json()["error"]
    assert probe.put(f"{BASE}/clients/1", json={}).status_code == 400
    assert probe.post(f"{BASE}/clients/1/delete").status_code == 400
    ok = probe.post(f"{BASE}/login", json={"username": "root", "password": PW},
                    headers={"X-CSRF-Token": probe.cookies.get("csrf_token")})
    assert ok.status_code == 200


# ── dashboard ─────────────────────────────────────────────────────────────────

def test_dashboard_counts(logged, db, seeded):
    today = date.today()
    _client(db, seeded, shop="A", expiry=today + timedelta(days=30))                       # active
    _client(db, seeded, shop="B", status="suspended")                                       # suspended
    _client(db, seeded, shop="C", is_trial=True, expiry=today + timedelta(days=5))          # active + trial
    _client(db, seeded, shop="D", expiry=today - timedelta(days=3))                         # active, expired by date
    _client(db, seeded, shop="E", status="expired", expiry=today - timedelta(days=10))      # status expired, by date too
    r = logged.get(f"{BASE}/dashboard")
    assert r.status_code == 200
    s = r.json()["stats"]
    assert r.json()["success"] is True
    assert (s["total_clients"], s["active_clients"], s["suspended_clients"], s["trial_clients"],
            s["expired_clients"]) == (5, 3, 1, 1, 2)
    assert (s["total_users"], s["total_products"], s["total_bills"]) == (0, 0, 0)
    assert s["today_sales"] == 0 and s["monthly_revenue"] == 0


def test_dashboard_has_exactly_the_flask_stat_keys(logged):
    assert set(logged.get(f"{BASE}/dashboard").json()["stats"]) == {
        "total_clients", "active_clients", "suspended_clients", "trial_clients", "expired_clients", "total_users",
        "total_products", "total_bills", "today_sales", "monthly_revenue"}


def test_dashboard_totals_are_cross_tenant(logged, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    for c, n in ((a, 2), (b, 1)):
        for i in range(n):
            db.add(Product(client_id=c.id, name=f"P{c.id}-{i}"))
    today = date.today()
    month_start = today.replace(day=1)
    last_month = month_start - timedelta(days=1)
    sales = [  # (client, invoice, date, total)
        (a, "A1", today, 100.5), (a, "A2", today, 49.5), (b, "B1", month_start, 200.0), (b, "B2", last_month, 1000.0),
    ]
    for c, inv, d, total in sales:
        db.add(Sale(client_id=c.id, invoice_no=inv, sale_date=datetime.combine(d, time(12, 0)), grand_total=total))
    db.commit()
    expected_today = sum(t for _, _, d, t in sales if d == today)
    expected_month = sum(t for _, _, d, t in sales if d >= month_start)

    s = logged.get(f"{BASE}/dashboard").json()["stats"]
    assert s["total_clients"] == 2 and s["total_users"] == 2   # one Owner per shop
    assert s["total_products"] == 3 and s["total_bills"] == 4
    assert s["today_sales"] == pytest.approx(expected_today)
    assert s["monthly_revenue"] == pytest.approx(expected_month)
    assert s["monthly_revenue"] < 1000   # last month's sale is excluded


# ── client list ───────────────────────────────────────────────────────────────

def test_client_list_row_shape(logged, db, pro):
    c = _client(db, pro, shop="Row Shop", is_trial=True, expiry=date.today() + timedelta(days=7))
    r = logged.get(f"{BASE}/clients")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["q"] == ""
    assert body["clients"] == [{
        "id": c.id, "client_code": c.client_code, "shop_name": "Row Shop", "owner_name": "Own Er",
        "mobile": "9990001111", "plan_id": pro.id, "plan_name": "Pro", "status": "active", "is_trial": True,
        "subscription_expiry": (date.today() + timedelta(days=7)).isoformat(), "days_until_expiry": 7,
        "is_expired": False,
    }]


def test_client_list_empty(logged):
    assert logged.get(f"{BASE}/clients").json()["clients"] == []


def test_client_list_is_newest_first_with_id_tiebreak(logged, db, pro):   # [D28]
    t = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    old = _client(db, pro, shop="Old", created_at=t - timedelta(days=5))
    tie1 = _client(db, pro, shop="Tie 1", created_at=t)
    tie2 = _client(db, pro, shop="Tie 2", created_at=t)
    new = _client(db, pro, shop="New", created_at=t + timedelta(days=5))
    ids = [c["id"] for c in logged.get(f"{BASE}/clients").json()["clients"]]
    assert ids == [new.id, tie2.id, tie1.id, old.id]


def test_client_list_shows_every_status(logged, db, pro):
    for i, st in enumerate(("active", "suspended", "expired")):
        _client(db, pro, shop=f"S{i}", status=st)
    assert {c["status"] for c in logged.get(f"{BASE}/clients").json()["clients"]} == {"active", "suspended", "expired"}


@pytest.mark.parametrize("q", ["green", "GREEN", "  green  ", "Gita", "98765", "CODEPART"])
def test_client_list_search_matches_shop_owner_mobile_and_code(logged, db, pro, q):
    hit = _client(db, pro, shop="Green Pharmacy", mobile="9876543210")
    hit.owner_name = "Gita Singh"
    hit.client_code = "CL-CODEPART"
    _client(db, pro, shop="Blue Store", mobile="1112223334")
    db.commit()
    rows = logged.get(f"{BASE}/clients", params={"q": q}).json()["clients"]
    assert [c["id"] for c in rows] == [hit.id]


def test_client_list_search_no_match_and_q_is_echoed_stripped(logged, db, pro):
    _client(db, pro)
    body = logged.get(f"{BASE}/clients", params={"q": "  zzz  "}).json()
    assert body["clients"] == [] and body["q"] == "zzz"


def test_client_list_percent_in_q_is_a_like_wildcard(logged, db, pro):   # [1:1] A61 — Flask did not escape it
    _client(db, pro, shop="One")
    _client(db, pro, shop="Two")
    assert len(logged.get(f"{BASE}/clients", params={"q": "%"}).json()["clients"]) == 2


# ── clients/new (form data) ───────────────────────────────────────────────────

def test_new_client_form_lists_active_plans_and_active_executives(logged, db, seeded, pro):
    _plan(db, name="Retired", active=False)
    _exec(db, username="zed", name="Zed")
    _exec(db, username="amy", name="Amy")
    _exec(db, username="off", name="Off Duty", active=False)
    r = logged.get(f"{BASE}/clients/new")
    assert r.status_code == 200
    body = r.json()
    assert [p["name"] for p in body["plans"]] == ["Test Plan", "Pro"]
    assert set(body["plans"][0]) == {"id", "name", "price_monthly", "max_users", "max_products", "max_bills_per_month"}
    assert [e["name"] for e in body["sales_executives"]] == ["Amy", "Zed"]
    assert set(body["sales_executives"][0]) == {"id", "name", "username"}


# ── create client ─────────────────────────────────────────────────────────────

def test_create_client_ok_provisions_everything(logged, db, root, pro):
    r = logged.post(f"{BASE}/clients", json=_new_body(pro))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] is True
    assert body["message"] == f"Client 'Green Pharmacy' created. Code: {body['client_code']}"
    assert body["client"]["id"] == body["id"] and body["client"]["plan_name"] == "Pro"

    db.expire_all()
    c = db.get(Client, body["id"])
    assert (c.shop_name, c.owner_name, c.mobile, c.email, c.address, c.gst_number) == (
        "Green Pharmacy", "Gita Green", "9876543210", "g@example.com", "1 Main Road", "27ABCDE1234F1Z5")
    assert c.status == "active" and c.is_trial is False and c.created_by_type == "super_admin"
    assert c.sales_executive_id is None
    owner = db.query(TenantUser).filter_by(client_id=c.id).one()
    assert owner.is_owner and owner.username == "gita" and owner.status == "active"
    assert verify_password("gita-pass-1", owner.password_hash)
    assert {r_.name for r_ in db.query(Role).filter_by(client_id=c.id)} == {"Owner", "Manager", "Cashier", "Worker"}
    [log] = _audit(db, "client.create")
    assert (log.actor_type, log.actor_id, log.target_client_id) == ("super_admin", root.id, c.id)


def test_create_client_owner_can_log_in_to_the_client_portal(logged, client, pro):
    assert logged.post(f"{BASE}/clients", json=_new_body(pro)).status_code == 200
    logged.get(f"{BASE}/logout")
    r = client.post("/api/auth/login", json={"username": "gita", "password": "gita-pass-1"})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("value", [True, "on", "true", "TRUE", "1", "yes", 1, 2])
def test_create_client_is_trial_truthy_values(logged, db, pro, value):   # [D28]
    cid = logged.post(f"{BASE}/clients", json=_new_body(pro, is_trial=value)).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).is_trial is True


@pytest.mark.parametrize("value", [False, "off", "false", "0", "no", "", 0, None, [], "banana"])
def test_create_client_is_trial_falsy_values(logged, db, pro, value):
    cid = logged.post(f"{BASE}/clients", json=_new_body(pro, is_trial=value)).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).is_trial is False


def test_create_client_optional_fields_may_be_missing(logged, db, pro):
    body = _new_body(pro)
    for k in ("email", "address", "gst_number"):
        del body[k]
    cid = logged.post(f"{BASE}/clients", json=body).json()["id"]
    db.expire_all()
    c = db.get(Client, cid)
    assert (c.email, c.address, c.gst_number) == (None, None, None)


def test_create_client_blank_email_is_null(logged, db, pro):
    cid = logged.post(f"{BASE}/clients", json=_new_body(pro, email="   ")).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).email is None


def test_create_client_strips_names_but_keeps_the_password_raw(logged, db, pro):
    body = _new_body(pro, shop_name="  Padded  ", owner_name="  Pad Ded ", username="  padme  ", password="  secret ")
    cid = logged.post(f"{BASE}/clients", json=body).json()["id"]
    db.expire_all()
    c = db.get(Client, cid)
    assert (c.shop_name, c.owner_name) == ("Padded", "Pad Ded")
    owner = db.query(TenantUser).filter_by(client_id=cid).one()
    assert owner.username == "padme"
    assert verify_password("  secret ", owner.password_hash) and not verify_password("secret", owner.password_hash)


@pytest.mark.parametrize("raw", ["sam", "str"])
def test_create_client_with_a_sales_executive(logged, db, pro, raw):
    e = _exec(db)
    value = e.id if raw == "sam" else str(e.id)
    cid = logged.post(f"{BASE}/clients", json=_new_body(pro, sales_executive_id=value)).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).sales_executive_id == e.id
    assert logged.get(f"{BASE}/clients/{cid}").json()["client"]["sales_executive_name"] == "Sam Seller"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_create_client_blank_sales_executive_means_none(logged, db, pro, value):
    cid = logged.post(f"{BASE}/clients", json=_new_body(pro, sales_executive_id=value)).json()["id"]
    db.expire_all()
    assert db.get(Client, cid).sales_executive_id is None


@pytest.mark.parametrize("value", [99999, "99999", 0, "0", "abc", True, -3, 1.5, [1], 10**12])
def test_create_client_bad_sales_executive_is_400_and_creates_nothing(logged, db, pro, value):   # [D28]
    _err(logged.post(f"{BASE}/clients", json=_new_body(pro, sales_executive_id=value)), 400, "Invalid sales executive.")
    assert db.query(Client).count() == 0


def test_create_client_accepts_an_inactive_sales_executive(logged, db, pro):   # [1:1] A62
    e = _exec(db, active=False)
    assert logged.post(f"{BASE}/clients", json=_new_body(pro, sales_executive_id=e.id)).status_code == 200


def test_create_client_accepts_an_inactive_plan(logged, db, seeded):   # [1:1] A62 — only the form's <select> hid it
    retired = _plan(db, name="Retired", active=False)
    assert logged.post(f"{BASE}/clients", json=_new_body(retired)).status_code == 200


def test_create_client_accepts_a_past_expiry(logged, db, pro):   # [1:1] A62
    body = _new_body(pro, subscription_expiry=(date.today() - timedelta(days=10)).isoformat())
    cid = logged.post(f"{BASE}/clients", json=body).json()["id"]
    assert logged.get(f"{BASE}/clients/{cid}").json()["client"]["is_expired"] is True


def test_create_client_plan_id_as_digit_string(logged, pro):
    assert logged.post(f"{BASE}/clients", json=_new_body(pro, plan_id=f" {pro.id} ")).status_code == 200


@pytest.mark.parametrize("key,message", [
    ("shop_name", "Shop name is required."), ("owner_name", "Owner name is required."),
    ("mobile", "Mobile is required."), ("plan_id", "Plan is required."),
    ("subscription_expiry", "Subscription expiry is required."), ("username", "Username is required."),
    ("password", "Password is required."),
])
@pytest.mark.parametrize("how", ["missing", "null", "blank"])
def test_create_client_required_fields(logged, db, pro, key, message, how):   # [D28]
    body = _new_body(pro)
    if how == "missing":
        del body[key]
    else:
        body[key] = None if how == "null" else "   "
    _err(logged.post(f"{BASE}/clients", json=body), 400, message)
    assert db.query(Client).count() == 0


def test_create_client_empty_or_garbage_body_is_400(logged):
    _err(logged.post(f"{BASE}/clients"), 400, "Shop name is required.")
    _err(logged.post(f"{BASE}/clients", content=b"garbage"), 400, "Shop name is required.")
    _err(logged.post(f"{BASE}/clients", json=[1, 2]), 400, "Shop name is required.")


@pytest.mark.parametrize("value", [0, -1, 99999, "abc", True, 1.5, 10**12])
def test_create_client_unknown_plan(logged, db, pro, value):
    _err(logged.post(f"{BASE}/clients", json=_new_body(pro, plan_id=value)), 400, "Invalid subscription plan.")
    assert db.query(Client).count() == 0


@pytest.mark.parametrize("value", ["14/10/2026", "tomorrow", "2026-13-01", "2026-02-30"])
def test_create_client_bad_expiry_date(logged, db, pro, value):
    _err(logged.post(f"{BASE}/clients", json=_new_body(pro, subscription_expiry=value)), 400,
         "Invalid subscription expiry date (use YYYY-MM-DD).")
    assert db.query(Client).count() == 0 and db.query(TenantUser).count() == 0


@pytest.mark.parametrize("key,label,limit", [
    ("shop_name", "Shop name", 200), ("owner_name", "Owner name", 120), ("mobile", "Mobile", 20),
    ("email", "Email", 255), ("gst_number", "Gst number", 30), ("username", "Username", 80),
])
def test_create_client_too_long_text(logged, db, pro, key, label, limit):   # [D28]
    _err(logged.post(f"{BASE}/clients", json=_new_body(pro, **{key: "x" * (limit + 1)})), 400,
         f"{label} is too long (max {limit} characters).")
    assert db.query(Client).count() == 0
    assert logged.post(f"{BASE}/clients", json=_new_body(pro, **{key: "x" * limit})).status_code == 200


@pytest.mark.parametrize("key,label", [("shop_name", "Shop name"), ("owner_name", "Owner name"), ("mobile", "Mobile"),
                                       ("email", "Email"), ("address", "Address"), ("username", "Username"),
                                       ("password", "Password"), ("subscription_expiry", "Subscription expiry")])
def test_create_client_non_string_text_is_400(logged, db, pro, key, label):   # [D28]
    _err(logged.post(f"{BASE}/clients", json=_new_body(pro, **{key: 12345})), 400, f"{label} must be text.")
    assert db.query(Client).count() == 0


def test_create_client_two_shops_can_share_a_owner_username(logged, db, pro):
    assert logged.post(f"{BASE}/clients", json=_new_body(pro)).status_code == 200
    assert logged.post(f"{BASE}/clients", json=_new_body(pro)).status_code == 200   # uq_username_per_client is per shop
    assert db.query(Client).count() == 2


def test_create_client_ignores_a_body_supplied_status_and_creator(logged, db, pro):
    cid = logged.post(f"{BASE}/clients", json=_new_body(pro, status="suspended", created_by_type="sales_executive",
                                                        client_code="HACKED")).json()["id"]
    db.expire_all()
    c = db.get(Client, cid)
    assert c.status == "active" and c.created_by_type == "super_admin" and c.client_code != "HACKED"


# ── client detail ─────────────────────────────────────────────────────────────

def test_client_detail_shape(logged, db, seeded, pro):
    e = _exec(db)
    c = _client(db, pro, shop="Detail Shop", exec_id=e.id, email="d@example.com", address="Addr", gst_number="GST1")
    r = logged.get(f"{BASE}/clients/{c.id}")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["payments"] == []
    assert body["client"] == {
        "id": c.id, "client_code": c.client_code, "shop_name": "Detail Shop", "owner_name": "Own Er",
        "mobile": "9990001111", "plan_id": pro.id, "plan_name": "Pro", "status": "active", "is_trial": False,
        "subscription_expiry": c.subscription_expiry.isoformat(), "days_until_expiry": 30, "is_expired": False,
        "email": "d@example.com", "address": "Addr", "gst_number": "GST1", "sales_executive_id": e.id,
        "sales_executive_name": "Sam Seller", "created_by_type": "super_admin",
        "created_at": body["client"]["created_at"],
    }
    assert body["client"]["created_at"]
    assert [p["name"] for p in body["plans"]] == ["Test Plan", "Pro"]


def test_client_detail_without_an_executive(logged, db, pro):
    c = _client(db, pro)
    cl = logged.get(f"{BASE}/clients/{c.id}").json()["client"]
    assert cl["sales_executive_id"] is None and cl["sales_executive_name"] is None


def test_client_detail_plans_exclude_inactive(logged, db, seeded, pro):
    _plan(db, name="Retired", active=False)
    c = _client(db, pro)
    assert "Retired" not in [p["name"] for p in logged.get(f"{BASE}/clients/{c.id}").json()["plans"]]


def test_client_detail_payments_newest_first(logged, db, pro):
    c = _client(db, pro)
    t = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)
    p_old = _pay(db, c, pro, 100, created_at=t)
    p_tie1 = _pay(db, c, pro, 200, created_at=t + timedelta(days=1))
    p_tie2 = _pay(db, c, pro, 300, created_at=t + timedelta(days=1))
    p_new = _pay(db, c, pro, 400, created_at=t + timedelta(days=2))
    rows = logged.get(f"{BASE}/clients/{c.id}").json()["payments"]
    assert [p["id"] for p in rows] == [p_new.id, p_tie2.id, p_tie1.id, p_old.id]
    assert rows[0] == {
        "id": p_new.id, "payment_date": date.today().isoformat(),
        "renewal_date": (date.today() + timedelta(days=30)).isoformat(), "amount": 400, "plan_id": pro.id,
        "plan_name": "Pro", "status": "paid", "recorded_by_type": "super_admin", "recorded_by_id": 1,
        "created_at": rows[0]["created_at"],
    }


def test_client_detail_only_that_clients_payments(logged, db, pro):
    a, b = _client(db, pro, shop="A"), _client(db, pro, shop="B")
    _pay(db, a, pro, 111)
    _pay(db, b, pro, 222)
    assert [p["amount"] for p in logged.get(f"{BASE}/clients/{a.id}").json()["payments"]] == [111]


def test_client_detail_unknown_id_is_404_with_the_message(logged):
    _err(logged.get(f"{BASE}/clients/424242"), 404, "Client not found.")


def test_client_detail_marks_expired_clients(logged, db, pro):
    c = _client(db, pro, expiry=date.today() - timedelta(days=2))
    cl = logged.get(f"{BASE}/clients/{c.id}").json()["client"]
    assert cl["is_expired"] is True and cl["days_until_expiry"] == -2


# ── edit client ───────────────────────────────────────────────────────────────

def _edit_body(**over):
    body = {"shop_name": "New Name", "owner_name": "New Owner", "mobile": "8887776665", "email": "n@example.com",
            "address": "New Addr", "gst_number": "NEWGST"}
    body.update(over)
    return body


def test_edit_client_ok_updates_only_the_contact_fields(logged, db, root, pro, seeded):
    e = _exec(db)
    c = _client(db, pro, shop="Old Name", is_trial=True, status="suspended", exec_id=e.id,
                expiry=date.today() + timedelta(days=9))
    before = _snapshot(db, c.id)
    r = logged.put(f"{BASE}/clients/{c.id}", json=_edit_body())
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "Client details updated." and r.json()["success"] is True
    assert r.json()["client"]["shop_name"] == "New Name"
    after = _snapshot(db, c.id)
    assert after[:6] == ("New Name", "New Owner", "8887776665", "n@example.com", "New Addr", "NEWGST")
    assert after[6:] == before[6:]   # plan / trial / status / expiry / executive untouched
    [log] = _audit(db, "client.edit")
    assert (log.actor_type, log.actor_id, log.actor_label, log.target_client_id) == ("super_admin", root.id, "root", c.id)
    assert log.details == "Edited details for New Name"


def test_edit_client_ignores_plan_status_and_expiry_in_the_body(logged, db, pro, seeded):
    c = _client(db, pro)
    before = _snapshot(db, c.id)
    body = _edit_body(plan_id=seeded.id, status="suspended", subscription_expiry="2000-01-01", is_trial=True,
                      sales_executive_id=1, client_code="X")
    assert logged.put(f"{BASE}/clients/{c.id}", json=body).status_code == 200
    assert _snapshot(db, c.id)[6:] == before[6:]


def test_edit_client_is_a_full_replace(logged, db, pro):   # [1:1] A63
    c = _client(db, pro, email="old@example.com", address="Old Addr", gst_number="OLDGST")
    body = {"shop_name": "S", "owner_name": "O", "mobile": "1"}
    assert logged.put(f"{BASE}/clients/{c.id}", json=body).status_code == 200
    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.email, c.address, c.gst_number) == (None, "", "")


def test_edit_client_strips_text_and_blank_email_is_null(logged, db, pro):
    c = _client(db, pro)
    body = _edit_body(shop_name="  Padded  ", email="   ", address="  A  ", gst_number="  G  ")
    assert logged.put(f"{BASE}/clients/{c.id}", json=body).status_code == 200
    db.expire_all()
    c = db.get(Client, c.id)
    assert (c.shop_name, c.email, c.address, c.gst_number) == ("Padded", None, "A", "G")


@pytest.mark.parametrize("key,message", [("shop_name", "Shop name is required."),
                                         ("owner_name", "Owner name is required."), ("mobile", "Mobile is required.")])
@pytest.mark.parametrize("how", ["missing", "null", "blank"])
def test_edit_client_required_fields_and_nothing_changes(logged, db, pro, key, message, how):   # [D28]
    c = _client(db, pro)
    before = _snapshot(db, c.id)
    body = _edit_body()
    if how == "missing":
        del body[key]
    else:
        body[key] = None if how == "null" else "  "
    _err(logged.put(f"{BASE}/clients/{c.id}", json=body), 400, message)
    assert _snapshot(db, c.id) == before and _audit(db) == []


@pytest.mark.parametrize("key,label,limit", [
    ("shop_name", "Shop name", 200), ("owner_name", "Owner name", 120), ("mobile", "Mobile", 20),
    ("email", "Email", 255), ("gst_number", "Gst number", 30),
])
def test_edit_client_too_long_text(logged, db, pro, key, label, limit):   # [D28]
    c = _client(db, pro)
    before = _snapshot(db, c.id)
    _err(logged.put(f"{BASE}/clients/{c.id}", json=_edit_body(**{key: "x" * (limit + 1)})), 400,
         f"{label} is too long (max {limit} characters).")
    assert _snapshot(db, c.id) == before
    assert logged.put(f"{BASE}/clients/{c.id}", json=_edit_body(**{key: "x" * limit})).status_code == 200


@pytest.mark.parametrize("key,label", [("shop_name", "Shop name"), ("mobile", "Mobile"), ("email", "Email"),
                                       ("address", "Address")])
def test_edit_client_non_string_text_is_400(logged, db, pro, key, label):   # [D28]
    c = _client(db, pro)
    _err(logged.put(f"{BASE}/clients/{c.id}", json=_edit_body(**{key: 5})), 400, f"{label} must be text.")


def test_edit_client_unknown_id_is_404_before_the_body_is_checked(logged):
    _err(logged.put(f"{BASE}/clients/424242", json={}), 404, "Client not found.")


# ── reset password ────────────────────────────────────────────────────────────

def test_reset_password_ok_changes_only_the_owner(logged, db, root, pro):
    c = _client_with_owner(db, pro)
    other = _client_with_owner(db, pro, shop="Other", username="owner1", password="other-pass-1")
    role = db.query(Role).filter_by(client_id=c.id, name="Cashier").one()
    emp = TenantUser(client_id=c.id, name="Emp", username="emp", password_hash=hash_password("emp-pass-1"),
                     role_id=role.id, is_owner=False, status="active")
    db.add(emp)
    db.commit()

    r = logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": "brand-new-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["message"] == "Password reset for Owned Shop's owner account (owner1)."
    assert body["owner"] == {"id": body["owner"]["id"], "name": "Olive Owner", "username": "owner1"}
    assert "brand-new-1" not in r.text and "$2b$" not in r.text
    db.expire_all()
    owner = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one()
    assert verify_password("brand-new-1", owner.password_hash) and not verify_password("owner-pass-1", owner.password_hash)
    assert verify_password("emp-pass-1", db.get(TenantUser, emp.id).password_hash)
    other_owner = db.query(TenantUser).filter_by(client_id=other.id, is_owner=True).one()
    assert verify_password("other-pass-1", other_owner.password_hash)
    [log] = _audit(db, "client.reset_password")
    assert (log.actor_id, log.target_client_id, log.details) == (root.id, c.id, "Reset owner password for Owned Shop")
    assert "brand-new-1" not in (log.details or "")


def test_reset_password_the_owner_can_log_in_with_the_new_password(logged, client, db, pro):
    c = _client_with_owner(db, pro, username="shopowner")
    assert logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": "fresh-pw"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "shopowner", "password": "fresh-pw"}).status_code == 200


def test_reset_password_is_stripped(logged, db, pro):
    c = _client_with_owner(db, pro)
    assert logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": "  abcd  "}).status_code == 200
    db.expire_all()
    owner = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one()
    assert verify_password("abcd", owner.password_hash)


def test_reset_password_exactly_four_characters_is_enough(logged, db, pro):
    c = _client_with_owner(db, pro)
    assert logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": "abcd"}).status_code == 200


@pytest.mark.parametrize("body", [{"new_password": "abc"}, {"new_password": "   "}, {"new_password": ""},
                                  {"new_password": None}, {}, {"new_password": " ab "}])
def test_reset_password_too_short_or_missing(logged, db, pro, body):
    c = _client_with_owner(db, pro)
    hash_before = db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one().password_hash
    _err(logged.post(f"{BASE}/clients/{c.id}/reset-password", json=body), 400,
         "New password must be at least 4 characters.")
    db.expire_all()
    assert db.query(TenantUser).filter_by(client_id=c.id, is_owner=True).one().password_hash == hash_before
    assert [a.action for a in _audit(db)] == ["client.create"]   # only the provisioning row, no reset row


def test_reset_password_non_string_is_400(logged, db, pro):   # [D28]
    c = _client_with_owner(db, pro)
    _err(logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": 123456}), 400,
         "New password must be text.")


def test_reset_password_without_an_owner_is_404(logged, db, pro):
    c = _client(db, pro)   # raw client: no users
    _err(logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": "abcd1234"}), 404,
         "No owner account found for this client.")


def test_reset_password_checks_the_length_before_looking_for_the_owner(logged, db, pro):
    c = _client(db, pro)   # raw client: no users
    _err(logged.post(f"{BASE}/clients/{c.id}/reset-password", json={"new_password": "abc"}), 400,
         "New password must be at least 4 characters.")


def test_reset_password_unknown_client_is_404_first(logged):
    _err(logged.post(f"{BASE}/clients/424242/reset-password", json={"new_password": "x"}), 404, "Client not found.")


# ── change plan ───────────────────────────────────────────────────────────────

def test_change_plan_ok_keeps_trial_status_expiry_and_records_no_payment(logged, db, root, seeded, pro):
    c = _client(db, seeded, is_trial=True, status="suspended", expiry=date.today() + timedelta(days=3))
    before = _snapshot(db, c.id)
    r = logged.post(f"{BASE}/clients/{c.id}/change-plan", json={"plan_id": pro.id})
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "Plan changed from Test Plan to Pro."
    assert r.json()["client"]["plan_id"] == pro.id and r.json()["client"]["plan_name"] == "Pro"
    after = _snapshot(db, c.id)
    assert after[6] == pro.id and after[:6] == before[:6] and after[7:] == before[7:]
    assert _payments(db, c.id) == []
    [log] = _audit(db, "client.change_plan")
    assert (log.actor_id, log.target_client_id, log.details) == (root.id, c.id, f"{c.shop_name}: Test Plan -> Pro")


def test_change_plan_accepts_a_digit_string(logged, db, seeded, pro):
    c = _client(db, seeded)
    assert logged.post(f"{BASE}/clients/{c.id}/change-plan", json={"plan_id": str(pro.id)}).status_code == 200
    assert _snapshot(db, c.id)[6] == pro.id


def test_change_plan_to_the_same_plan_still_logs(logged, db, seeded):   # [1:1] A64
    c = _client(db, seeded)
    r = logged.post(f"{BASE}/clients/{c.id}/change-plan", json={"plan_id": seeded.id})
    assert r.status_code == 200 and r.json()["message"] == "Plan changed from Test Plan to Test Plan."
    assert len(_audit(db, "client.change_plan")) == 1


def test_change_plan_accepts_inactive_and_trial_plans(logged, db, seeded, trial_plan):   # [1:1] A64
    retired = _plan(db, name="Retired", active=False)
    c = _client(db, seeded)
    assert logged.post(f"{BASE}/clients/{c.id}/change-plan", json={"plan_id": retired.id}).status_code == 200
    assert logged.post(f"{BASE}/clients/{c.id}/change-plan", json={"plan_id": trial_plan.id}).status_code == 200


@pytest.mark.parametrize("value", [None, "", "abc", 0, -1, 99999, True, 1.5, [1], 10**12])
def test_change_plan_invalid_plan(logged, db, seeded, value):
    c = _client(db, seeded)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/change-plan", json={"plan_id": value}), 400, "Invalid plan selected.")
    assert _snapshot(db, c.id) == before and _audit(db) == []


def test_change_plan_missing_body_is_the_same_400(logged, db, seeded):
    c = _client(db, seeded)
    _err(logged.post(f"{BASE}/clients/{c.id}/change-plan"), 400, "Invalid plan selected.")


def test_change_plan_unknown_client_is_404_first(logged):
    _err(logged.post(f"{BASE}/clients/424242/change-plan", json={"plan_id": 1}), 404, "Client not found.")


# ── extend subscription ───────────────────────────────────────────────────────

def test_extend_from_a_future_expiry(logged, db, root, pro):
    c = _client(db, pro, expiry=date.today() + timedelta(days=10), is_trial=True)
    r = logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": 30})
    assert r.status_code == 200, r.text
    new_expiry = date.today() + timedelta(days=40)
    body = r.json()
    assert body["message"] == f"Subscription extended to {new_expiry}." and body["days"] == 30
    assert body["client"]["subscription_expiry"] == new_expiry.isoformat()
    db.expire_all()
    assert db.get(Client, c.id).subscription_expiry == new_expiry
    assert db.get(Client, c.id).is_trial is True   # [1:1] extend never clears the trial flag
    [p] = _payments(db, c.id)
    assert (p.amount, p.plan_id, p.status, p.payment_date, p.renewal_date) == (
        500.0, pro.id, "paid", date.today(), new_expiry)
    assert (p.recorded_by_type, p.recorded_by_id) == ("super_admin", root.id)
    assert body["payment"]["id"] == p.id and body["payment"]["amount"] == 500.0
    [log] = _audit(db, "client.extend_subscription")
    assert log.details == f"{c.shop_name}: extended 30 days, new expiry {new_expiry}"
    assert (log.actor_id, log.target_client_id) == (root.id, c.id)


def test_extend_an_already_expired_client_counts_from_today(logged, db, pro):
    c = _client(db, pro, expiry=date.today() - timedelta(days=100))
    assert logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": 5}).status_code == 200
    assert _snapshot(db, c.id)[9] == date.today() + timedelta(days=5)


def test_extend_reactivates_an_expired_status_but_not_a_suspended_one(logged, db, pro):
    expired = _client(db, pro, shop="E", status="expired", expiry=date.today() - timedelta(days=4))
    suspended = _client(db, pro, shop="S", status="suspended")
    logged.post(f"{BASE}/clients/{expired.id}/extend-subscription", json={"days": 10})
    logged.post(f"{BASE}/clients/{suspended.id}/extend-subscription", json={"days": 10})
    assert _snapshot(db, expired.id)[8] == "active"
    assert _snapshot(db, suspended.id)[8] == "suspended"


def test_extend_amount_is_always_one_monthly_price_whatever_the_days(logged, db, pro):   # [1:1] A65
    c = _client(db, pro)
    logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": 1})
    logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": 365})
    assert [p.amount for p in _payments(db, c.id)] == [500.0, 500.0]


@pytest.mark.parametrize("value", ["10", 10, " 10 "])
def test_extend_days_as_text_or_number(logged, db, pro, value):
    c = _client(db, pro, expiry=date.today())
    assert logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": value}).status_code == 200
    assert _snapshot(db, c.id)[9] == date.today() + timedelta(days=10)


@pytest.mark.parametrize("value", [0, "0", -5, "-5", "abc", "3.7", 3.7, "", None, True, [5], {"a": 1}])
def test_extend_invalid_days(logged, db, pro, value):
    c = _client(db, pro)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": value}), 400,
         "Enter a valid number of days to extend.")
    assert _snapshot(db, c.id) == before and _payments(db, c.id) == [] and _audit(db) == []


def test_extend_missing_days_is_400(logged, db, pro):
    c = _client(db, pro)
    _err(logged.post(f"{BASE}/clients/{c.id}/extend-subscription"), 400, "Enter a valid number of days to extend.")


@pytest.mark.parametrize("days", [10**9, 3_000_000])
def test_extend_overflowing_days_is_400_not_500(logged, db, pro, days):   # [D28]
    c = _client(db, pro)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/extend-subscription", json={"days": days}), 400,
         "Enter a valid number of days to extend.")
    assert _snapshot(db, c.id) == before and _payments(db, c.id) == []


def test_extend_unknown_client_is_404_first(logged):
    _err(logged.post(f"{BASE}/clients/424242/extend-subscription", json={"days": 5}), 404, "Client not found.")


# ── convert trial ─────────────────────────────────────────────────────────────

def test_convert_trial_ok(logged, db, root, trial_plan, pro):
    c = _client(db, trial_plan, is_trial=True, expiry=date.today() + timedelta(days=4))
    r = logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id, "days": 60})
    assert r.status_code == 200, r.text
    new_expiry = date.today() + timedelta(days=64)
    body = r.json()
    assert body["message"] == f"{c.shop_name} converted from Trial to Pro." and body["days"] == 60
    assert body["client"]["is_trial"] is False and body["client"]["plan_name"] == "Pro"
    db.expire_all()
    cl = db.get(Client, c.id)
    assert (cl.is_trial, cl.plan_id, cl.subscription_expiry, cl.status) == (False, pro.id, new_expiry, "active")
    [p] = _payments(db, c.id)
    assert (p.amount, p.plan_id, p.status, p.renewal_date) == (500.0, pro.id, "paid", new_expiry)
    assert (p.recorded_by_type, p.recorded_by_id) == ("super_admin", root.id)
    [log] = _audit(db, "client.convert_trial")
    assert (log.actor_id, log.target_client_id, log.details) == (root.id, c.id, f"{c.shop_name}: trial -> Pro")


def test_convert_trial_default_days_is_30(logged, db, trial_plan, pro):
    c = _client(db, trial_plan, is_trial=True, expiry=date.today())
    assert logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id}).json()["days"] == 30
    assert _snapshot(db, c.id)[9] == date.today() + timedelta(days=30)


@pytest.mark.parametrize("value", ["abc", "3.7", 3.7, "", None, True])
def test_convert_trial_unreadable_days_fall_back_to_30(logged, db, trial_plan, pro, value):
    c = _client(db, trial_plan, is_trial=True, expiry=date.today())
    r = logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id, "days": value})
    assert r.status_code == 200 and r.json()["days"] == 30


@pytest.mark.parametrize("value,expected", [(0, 0), ("0", 0), (-5, -5)])
def test_convert_trial_accepts_zero_and_negative_days(logged, db, trial_plan, pro, value, expected):   # [1:1] A66
    c = _client(db, trial_plan, is_trial=True, expiry=date.today() + timedelta(days=10))
    r = logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id, "days": value})
    assert r.status_code == 200 and r.json()["days"] == expected
    assert _snapshot(db, c.id)[9] == date.today() + timedelta(days=10 + expected)
    assert [p.amount for p in _payments(db, c.id)] == [500.0]   # a full monthly payment even for 0 / negative days


def test_convert_trial_counts_from_today_when_the_trial_already_ended(logged, db, trial_plan, pro):
    c = _client(db, trial_plan, is_trial=True, expiry=date.today() - timedelta(days=20), status="expired")
    assert logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id, "days": 30}).status_code == 200
    snap = _snapshot(db, c.id)
    assert snap[9] == date.today() + timedelta(days=30) and snap[8] == "active"


def test_convert_trial_reactivates_a_suspended_shop(logged, db, trial_plan, pro):   # [1:1] A66
    c = _client(db, trial_plan, is_trial=True, status="suspended")
    assert logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id}).status_code == 200
    assert _snapshot(db, c.id)[8] == "active"


def test_convert_trial_accepts_the_trial_plan_itself(logged, db, trial_plan):   # [1:1] A66 — only the <select> hid it
    c = _client(db, trial_plan, is_trial=True)
    assert logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": trial_plan.id}).status_code == 200
    assert _snapshot(db, c.id)[7] is False
    assert _payments(db, c.id)[0].amount == 0.0


def test_convert_trial_not_on_a_trial_is_400_even_without_a_plan(logged, db, pro):
    c = _client(db, pro, is_trial=False)
    _err(logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={}), 400, "This client is not on a trial.")
    _err(logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id}), 400,
         "This client is not on a trial.")
    assert _payments(db, c.id) == [] and _audit(db) == []


@pytest.mark.parametrize("value", [None, "", "abc", 0, 99999, True, 2.5])
def test_convert_trial_invalid_plan(logged, db, trial_plan, value):
    c = _client(db, trial_plan, is_trial=True)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": value}), 400,
         "Select a paid plan to convert to.")
    assert _snapshot(db, c.id) == before and _payments(db, c.id) == []


@pytest.mark.parametrize("days", [10**9, 3_000_000])
def test_convert_trial_overflowing_days_is_400_not_500(logged, db, trial_plan, pro, days):   # [D28]
    c = _client(db, trial_plan, is_trial=True)
    before = _snapshot(db, c.id)
    _err(logged.post(f"{BASE}/clients/{c.id}/convert-trial", json={"plan_id": pro.id, "days": days}), 400,
         "Enter a valid number of days.")
    assert _snapshot(db, c.id) == before and _payments(db, c.id) == []


def test_convert_trial_unknown_client_is_404_first(logged):
    _err(logged.post(f"{BASE}/clients/424242/convert-trial", json={}), 404, "Client not found.")


# ── suspend / activate ────────────────────────────────────────────────────────

def test_suspend_then_activate(logged, db, root, pro):
    c = _client(db, pro, shop="Toggle Shop")
    r = logged.post(f"{BASE}/clients/{c.id}/suspend")
    assert r.status_code == 200 and r.json()["message"] == "Toggle Shop suspended."
    assert r.json()["client"]["status"] == "suspended" and _snapshot(db, c.id)[8] == "suspended"
    r = logged.post(f"{BASE}/clients/{c.id}/activate")
    assert r.status_code == 200 and r.json()["message"] == "Toggle Shop activated."
    assert r.json()["client"]["status"] == "active" and _snapshot(db, c.id)[8] == "active"
    [s] = _audit(db, "client.suspend")
    [a] = _audit(db, "client.activate")
    assert (s.actor_id, s.target_client_id, s.details) == (root.id, c.id, "Suspended Toggle Shop")
    assert (a.actor_id, a.target_client_id, a.details) == (root.id, c.id, "Activated Toggle Shop")


def test_suspend_is_idempotent_and_logs_every_time(logged, db, pro):
    c = _client(db, pro)
    assert logged.post(f"{BASE}/clients/{c.id}/suspend").status_code == 200
    assert logged.post(f"{BASE}/clients/{c.id}/suspend").status_code == 200
    assert len(_audit(db, "client.suspend")) == 2


def test_activate_does_not_look_at_the_expiry_date(logged, db, pro):   # [1:1] A67
    c = _client(db, pro, status="suspended", expiry=date.today() - timedelta(days=30))
    r = logged.post(f"{BASE}/clients/{c.id}/activate")
    assert r.status_code == 200
    assert r.json()["client"]["status"] == "active" and r.json()["client"]["is_expired"] is True


def test_suspend_touches_only_status(logged, db, pro):
    c = _client(db, pro, is_trial=True)
    before = _snapshot(db, c.id)
    logged.post(f"{BASE}/clients/{c.id}/suspend")
    after = _snapshot(db, c.id)
    assert after[:8] == before[:8] and after[9:] == before[9:] and after[8] == "suspended"


def test_suspend_and_activate_unknown_client_are_404(logged):
    _err(logged.post(f"{BASE}/clients/424242/suspend"), 404, "Client not found.")
    _err(logged.post(f"{BASE}/clients/424242/activate"), 404, "Client not found.")


# ── delete ────────────────────────────────────────────────────────────────────

def _fk(on: bool) -> None:
    """SQLite ignores foreign keys unless asked (the tests' StaticPool engine keeps ONE connection)."""
    with engine.connect() as conn:
        conn.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if on else 'OFF'}")
        conn.commit()


def test_delete_client_without_fk_enforcement_removes_the_client_and_its_users(logged, db, root, pro):
    c = _client_with_owner(db, pro, shop="Doomed Shop")
    cid = c.id
    r = logged.post(f"{BASE}/clients/{cid}/delete")
    assert r.status_code == 200, r.text
    assert r.json() == {"success": True, "message": "Doomed Shop deleted permanently."}
    db.expire_all()
    assert db.get(Client, cid) is None
    assert db.query(TenantUser).filter_by(client_id=cid).count() == 0   # the one cascade Flask has
    [log] = _audit(db, "client.delete")
    assert (log.actor_id, log.target_client_id, log.details) == (root.id, cid, "Deleted Doomed Shop")
    assert logged.get(f"{BASE}/clients/{cid}").status_code == 404


def test_delete_client_leaves_other_clients_alone(logged, db, pro):
    a = _client_with_owner(db, pro, shop="A", username="oa")
    b = _client_with_owner(db, pro, shop="B", username="ob")
    assert logged.post(f"{BASE}/clients/{a.id}/delete").status_code == 200
    db.expire_all()
    assert db.get(Client, b.id) is not None and db.query(TenantUser).filter_by(client_id=b.id).count() == 1


def test_delete_client_k34_with_fk_enforcement_is_409_and_nothing_is_lost(logged, db, pro):   # [K34]
    c = _client_with_owner(db, pro, shop="Protected Shop")
    cid = c.id
    users_before = db.query(TenantUser).filter_by(client_id=cid).count()
    audit_before = len(_audit(db))
    _fk(True)
    try:
        r = logged.post(f"{BASE}/clients/{cid}/delete")
    finally:
        _fk(False)
    assert r.status_code == 409, r.text
    assert r.json() == {
        "success": False,
        "error": "Protected Shop could not be deleted: it still has data that depends on it. Suspend it instead.",
    }
    db.expire_all()
    assert db.get(Client, cid) is not None
    assert db.query(TenantUser).filter_by(client_id=cid).count() == users_before
    assert _audit(db, "client.delete") == [] and len(_audit(db)) == audit_before   # the audit row was rolled back too


def test_delete_client_unknown_id_is_404(logged):
    _err(logged.post(f"{BASE}/clients/424242/delete"), 404, "Client not found.")


# ── cross-cutting ─────────────────────────────────────────────────────────────

def test_every_success_answer_has_success_true(logged, db, seeded, trial_plan, pro):
    c = _client_with_owner(db, pro, is_trial=True)
    calls = [
        ("get", "/me", None), ("get", "/dashboard", None), ("get", "/clients", None), ("get", "/clients/new", None),
        ("get", f"/clients/{c.id}", None), ("put", f"/clients/{c.id}", _edit_body()),
        ("post", f"/clients/{c.id}/reset-password", {"new_password": "abcd"}),
        ("post", f"/clients/{c.id}/change-plan", {"plan_id": pro.id}),
        ("post", f"/clients/{c.id}/extend-subscription", {"days": 5}),
        ("post", f"/clients/{c.id}/convert-trial", {"plan_id": pro.id}),
        ("post", f"/clients/{c.id}/suspend", None), ("post", f"/clients/{c.id}/activate", None),
        ("post", "/clients", _new_body(pro)),
    ]
    for method, path, body in calls:
        r = getattr(logged, method)(f"{BASE}{path}", **({"json": body} if body is not None else {}))
        assert r.status_code == 200 and r.json()["success"] is True, (method, path, r.text)


def test_client_endpoints_never_expose_password_hashes(logged, db, pro):
    c = _client_with_owner(db, pro)
    for path in (f"/clients/{c.id}", "/clients", "/me"):
        text = logged.get(f"{BASE}{path}").text
        assert "$2b$" not in text and "password_hash" not in text
