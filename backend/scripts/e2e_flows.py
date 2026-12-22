"""
Step 10c - end-to-end journeys through the HTTP API of the three portals.

The SAME flows run in two places:
  * tests/test_e2e_portals.py  - in-process (FastAPI TestClient, in-memory SQLite, CSRF switched ON);
  * scripts/e2e_live.py        - against a running server (uvicorn / Postgres) over real HTTP.

A "browser" is one cookie jar (like one real browser profile): a Super Admin, a shop owner and a Sales Executive
are three browsers. Every flow creates its own shops / executives with a unique tag, so flows never depend on
each other and a live run can be repeated. Flows only use public API routes - no direct DB access.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Optional

SA = "/api/superadmin"
SX = "/api/sales-exec"
UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
PASSWORD = "e2e-pass-123"


def expect(r, status, what):
    assert r.status_code == status, f"{what}: expected HTTP {status}, got {r.status_code}: {r.text[:300]}"
    return r


def expect_in(r, statuses, what):
    assert r.status_code in statuses, f"{what}: expected HTTP {statuses}, got {r.status_code}: {r.text[:300]}"
    return r


class Browser:
    """One cookie jar + the CSRF double-submit header the SPA sends (frontend/src/lib/api.ts)."""

    def __init__(self, client, wait_on_429: bool = False):
        self.c = client
        self.wait_on_429 = wait_on_429

    def _csrf(self) -> str:
        token = self.c.cookies.get("csrf_token")
        if not token:
            self.c.get("/healthz")
            token = self.c.cookies.get("csrf_token")
        assert token, ("no csrf_token cookie was stored. Over plain http:// a server started with APP_ENV=production sets "
                       "`Secure` cookies that this client drops - start the server with APP_ENV=development or use https (K37)")
        return token

    def request(self, method: str, path: str, json=None):
        for attempt in range(3):
            headers = {"X-CSRF-Token": self._csrf()} if method in UNSAFE else {}
            r = self.c.request(method, path, json=json, headers=headers, follow_redirects=False)
            if r.status_code == 429 and self.wait_on_429 and attempt < 2:
                time.sleep(61)          # login limit is 10 / minute / IP
                continue
            if (r.status_code == 400 and "security token" in r.text and str(self.c.base_url).startswith("http://")
                    and any(c.secure for c in self.c.cookies.jar if c.name == "csrf_token")):
                raise AssertionError("the server sets `Secure` cookies (APP_ENV=production) but this URL is plain http://, so the "
                                     "client never sends them back. Start the server with APP_ENV=development or use https (K37)")
            return r

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, json=None):
        return self.request("POST", path, json=json if json is not None else {})

    def put(self, path, json=None):
        return self.request("PUT", path, json=json if json is not None else {})

    def delete(self, path):
        return self.request("DELETE", path)


@dataclass
class World:
    new_client: Callable[[], object]          # -> a fresh httpx-style client (own cookie jar)
    admin_user: str
    admin_pass: str
    tag: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    wait_on_429: bool = False
    _plan_id: Optional[int] = None

    def browser(self) -> Browser:
        return Browser(self.new_client(), self.wait_on_429)

    def raw(self):
        return self.new_client()

    def name(self, label: str) -> str:
        return f"{label}-{self.tag}"


@dataclass
class Shop:
    id: int
    name: str
    owner: str
    password: str


# -- building blocks ---------------------------------------------------------------------------

def sa_login(w: World) -> Browser:
    sa = w.browser()
    r = sa.post(f"{SA}/login", json={"username": w.admin_user, "password": w.admin_pass})
    expect(r, 200, "Super Admin login")
    expect(sa.get(f"{SA}/me"), 200, "Super Admin /me after login (cookie stored? plain HTTP + APP_ENV=production = K37)")
    return sa


def plan_id(w: World, sa: Browser) -> int:
    if w._plan_id is None:
        r = expect(sa.get(f"{SA}/clients/new"), 200, "plans list")
        plans = r.json()["plans"]
        assert plans, "no subscription plan exists - run backend/scripts/seed.py first"
        w._plan_id = plans[0]["id"]
    return w._plan_id


def make_shop(w: World, sa: Browser, label: str, days: int = 30) -> Shop:
    name, user = w.name(label), w.name(label)
    r = sa.post(f"{SA}/clients", json={
        "shop_name": name, "owner_name": f"{label} Owner", "mobile": "9876543210", "plan_id": plan_id(w, sa),
        "subscription_expiry": (date.today() + timedelta(days=days)).isoformat(),
        "username": user, "password": PASSWORD,
    })
    expect(r, 200, f"Super Admin creates shop {name}")
    return Shop(id=r.json()["id"], name=name, owner=user, password=PASSWORD)


def owner_login(w: World, shop: Shop) -> Browser:
    b = w.browser()
    expect(b.post("/api/auth/login", json={"username": shop.owner, "password": shop.password}), 200, f"{shop.owner} login")
    return b


def make_exec(w: World, sa: Browser, label: str):
    user = w.name(label)
    r = sa.post(f"{SA}/sales-executives", json={"name": f"{label} Exec", "username": user, "password": PASSWORD,
                                                 "commission_percent": 10})
    expect(r, 200, f"Super Admin creates executive {user}")
    return r.json()["id"], user


def exec_login(w: World, user: str) -> Browser:
    x = w.browser()
    expect(x.post(f"{SX}/login", json={"username": user, "password": PASSWORD}), 200, f"{user} login")
    return x


def exec_make_shop(w: World, x: Browser, sa: Browser, label: str) -> Shop:
    name, user = w.name(label), w.name(label)
    r = x.post(f"{SX}/clients", json={
        "shop_name": name, "owner_name": f"{label} Owner", "mobile": "9876543210", "plan_id": plan_id(w, sa),
        "subscription_expiry": (date.today() + timedelta(days=15)).isoformat(),
        "username": user, "password": PASSWORD, "is_trial": True,
    })
    expect(r, 200, f"executive creates shop {name}")
    return Shop(id=r.json()["id"], name=name, owner=user, password=PASSWORD)


def add_product(b: Browser, name: str, stock: int = 10) -> int:
    r = expect(b.post("/api/products", json={"name": name, "selling_price": 50, "purchase_price": 30, "stock_qty": stock}),
               200, f"add product {name}")
    return r.json()["id"]


def product_stock(b: Browser, pid: int):
    r = expect(b.get(f"/api/products/{pid}"), 200, "read product")
    j = r.json()
    return (j.get("product") or j)["stock_qty"]


# -- the flows ---------------------------------------------------------------------------------

def flow_three_portals_onboarding(w: World):
    """Super Admin -> shop; Super Admin -> executive -> shop; both owners work in the client portal."""
    sa = sa_login(w)
    shop_a = make_shop(w, sa, "onb-a")
    _eid, exec_user = make_exec(w, sa, "onb-exec")
    x = exec_login(w, exec_user)
    expect(x.get(f"{SX}/me"), 200, "executive /me")
    shop_c = exec_make_shop(w, x, sa, "onb-c")
    assert shop_c.name in expect(x.get(f"{SX}/dashboard"), 200, "executive dashboard").text, "new shop missing on the executive dashboard"
    expect(x.get(f"{SX}/commission"), 200, "executive commission")

    for shop in (shop_a, shop_c):
        owner = owner_login(w, shop)
        me = expect(owner.get("/api/auth/me"), 200, f"{shop.name} /me").json()["user"]
        assert me["is_owner"] is True
        pid = add_product(owner, f"first-{shop.name}")
        assert product_stock(owner, pid) == 10

    listing = expect(sa.get(f"{SA}/clients?q={w.tag}"), 200, "Super Admin client search").text
    assert shop_a.name in listing and shop_c.name in listing
    assert expect(sa.get(f"{SA}/dashboard"), 200, "Super Admin dashboard").json()["stats"]["total_clients"] >= 2


def flow_tenant_isolation_and_portal_separation(w: World):
    """Shop B can not see / change / sell shop A's data; no portal cookie works on another portal."""
    sa = sa_login(w)
    a, b = make_shop(w, sa, "iso-a"), make_shop(w, sa, "iso-b")
    ba, bb = owner_login(w, a), owner_login(w, b)

    secret = w.name("a-only-product")
    pid = add_product(ba, secret)
    sup = expect(ba.post("/api/suppliers", json={"agency_name": w.name("a-only-supplier")}), 200, "A adds supplier").json()["id"]

    assert secret not in expect(bb.get("/api/products"), 200, "B lists products").text
    for method, url, body in (("get", f"/api/products/{pid}", None), ("put", f"/api/products/{pid}", {"name": "hacked", "selling_price": 1}),
                              ("delete", f"/api/products/{pid}", None), ("get", f"/api/suppliers/{sup}", None),
                              ("put", f"/api/suppliers/{sup}", {"agency_name": "hacked"})):
        r = getattr(bb, method)(url) if body is None else getattr(bb, method)(url, body)
        expect(r, 404, f"B {method.upper()} {url} (A's row)")
    # Flask quirk kept 1:1 (A-number in the docs): DELETE of an id that is not yours answers 200 but deletes nothing
    expect(bb.delete(f"/api/suppliers/{sup}"), 200, "B DELETE A's supplier is a silent no-op")
    r = bb.post("/api/sales", json={"items": [{"product_id": pid, "quantity": 1}]})
    assert r.status_code != 200, "B could sell A's product"
    assert product_stock(ba, pid) == 10, "A's stock changed after B's attempts"
    expect(ba.get(f"/api/suppliers/{sup}"), 200, "A's supplier still there (B's delete did nothing)")

    assert "iso-a Owner" not in expect(bb.get("/api/audit-logs"), 200, "B audit log").text, "A's audit rows leaked into B"
    assert secret not in expect(bb.get("/api/backup/export"), 410, "B incomplete backup export is retired").text, "A's product leaked into B's retired backup response"

    sx_user = make_exec(w, sa, "iso-exec")[1]
    x = exec_login(w, sx_user)
    portals = {"shop owner": ba, "super admin": sa, "sales executive": x}
    anon = w.browser()
    checks = {
        "shop owner": [f"{SA}/clients", f"{SA}/dashboard", f"{SX}/dashboard"],
        "super admin": ["/api/products", "/api/auth/me", f"{SX}/clients/new"],
        "sales executive": ["/api/products", "/api/auth/me", f"{SA}/clients"],
    }
    for who, urls in checks.items():
        for url in urls:
            expect(portals[who].get(url), 403, f"{who} cookie on {url}")
    for url in ("/api/products", "/api/auth/me", f"{SA}/dashboard", f"{SX}/dashboard"):
        expect_in(anon.get(url), (401, 403), f"not logged in on {url}")


def flow_expired_and_suspended_shop_is_read_only(w: World):
    """Expired subscription / suspended account: reads work, every write is refused; renew / activate lifts it."""
    sa = sa_login(w)
    other = owner_login(w, make_shop(w, sa, "ro-other"))
    expired = make_shop(w, sa, "ro-expired", days=-3)
    ob = owner_login(w, expired)
    expect(ob.get("/api/products"), 200, "expired shop can still read")
    r = ob.post("/api/products", json={"name": "x", "selling_price": 1, "purchase_price": 1, "stock_qty": 1})
    assert r.status_code == 403 and "Read-only" in r.text, f"expired shop write: {r.status_code} {r.text[:200]}"
    expect(ob.post("/api/sales", json={"items": []}), 403, "expired shop sale")
    add_product(other, "other-shop-still-writes")

    expect(sa.post(f"{SA}/clients/{expired.id}/extend-subscription", json={"days": 30}), 200, "Super Admin extends")
    pid = add_product(ob, "after-renewal")
    assert product_stock(ob, pid) == 10

    expect(sa.post(f"{SA}/clients/{expired.id}/suspend"), 200, "suspend")
    expect(ob.get(f"/api/products/{pid}"), 200, "suspended shop can still read")
    for method, url, body in (("post", "/api/products", {"name": "y", "selling_price": 1, "purchase_price": 1, "stock_qty": 1}),
                              ("put", f"/api/products/{pid}", {"name": "z", "selling_price": 1}), ("delete", f"/api/products/{pid}", None)):
        r = getattr(ob, method)(url) if body is None else getattr(ob, method)(url, body)
        assert r.status_code == 403 and "Read-only" in r.text, f"suspended {method} {url}: {r.status_code} {r.text[:200]}"
    add_product(other, "other-shop-still-writes-2")

    expect(sa.post(f"{SA}/clients/{expired.id}/activate"), 200, "activate")
    add_product(ob, "after-activate")


def flow_force_logout(w: World):
    """Super Admin 'Force Logout' ends that shop's sessions only; a new login works."""
    sa = sa_login(w)
    a, b = make_shop(w, sa, "fl-a"), make_shop(w, sa, "fl-b")
    ba, bb = owner_login(w, a), owner_login(w, b)
    expect(ba.get("/api/auth/me"), 200, "A before")
    time.sleep(1.1)       # the session must be older than the force-logout stamp (second-level timestamps)
    expect(sa.post(f"{SA}/clients/{a.id}/force-logout"), 200, "force logout A")
    expect(ba.get("/api/auth/me"), 403, "A after force-logout")
    expect(ba.get("/api/products"), 403, "A data after force-logout")
    expect(bb.get("/api/auth/me"), 200, "B is not affected")
    expect(sa.get(f"{SA}/me"), 200, "Super Admin is not affected")
    time.sleep(1.1)
    expect(ba.post("/api/auth/login", json={"username": a.owner, "password": a.password}), 200, "A logs in again")
    expect(ba.get("/api/auth/me"), 200, "A after new login")


def flow_support_mode_handoff(w: World):
    """Login-as: one-time link -> client portal in support mode -> logout gives a return token -> back in the Super Admin portal."""
    sa = sa_login(w)
    a = make_shop(w, sa, "sup-a")
    r = expect(sa.post(f"{SA}/clients/{a.id}/login-as"), 200, "login-as")
    url = r.json()["url"]
    assert url.startswith("/api/auth/support-handoff/")

    g = sa.get(url)
    assert g.status_code == 302 and g.headers["location"] == "/", f"handoff: {g.status_code} {g.headers.get('location')}"
    assert expect(sa.get("/api/auth/me"), 200, "support-mode /me").json()["user"]["is_owner"] is True
    expect(sa.get(f"{SA}/me"), 200, "Super Admin cookie is a separate cookie")
    add_product(sa, "added-in-support-mode")
    assert "user.login_support_mode" in expect(sa.get("/api/audit-logs"), 200, "audit log").text
    expect(w.browser().get(url), 403, "support link is single-use")

    out = expect(sa.get("/api/auth/logout"), 200, "support-mode logout").json()
    token = out["return_token"]
    assert token, "support-mode logout must return a return_token"
    expect(sa.get("/api/auth/me"), 403, "client session ended")

    fresh = w.browser()                                   # a browser with NO Super Admin cookie
    g = fresh.get(f"{SA}/support-return/{token}")
    assert g.status_code == 302 and g.headers["location"] == "/superadmin/dashboard", f"return: {g.status_code} {g.headers.get('location')}"
    expect(fresh.get(f"{SA}/me"), 200, "Super Admin session restored by the return token")
    expect(w.browser().get(f"{SA}/support-return/{token}"), 403, "return token is single-use")

    expect(sa.post(f"{SA}/clients/{a.id}/suspend"), 200, "suspend")                     # support mode obeys read-only too
    url2 = expect(sa.post(f"{SA}/clients/{a.id}/login-as"), 200, "login-as on a suspended shop").json()["url"]
    assert sa.get(url2).status_code == 302
    expect(sa.get("/api/products"), 200, "support mode can read a suspended shop")
    expect(sa.post("/api/products", json={"name": "q", "selling_price": 1, "purchase_price": 1, "stock_qty": 1}), 403, "support mode write on a suspended shop")
    expect(sa.post(f"{SA}/clients/{a.id}/activate"), 200, "activate")
    time.sleep(1.1)
    expect(sa.post(f"{SA}/clients/{a.id}/force-logout"), 200, "force logout")
    expect(sa.get("/api/auth/me"), 403, "force-logout also ends a support-mode session")


def flow_sales_executive_sees_only_own_clients(w: World):
    """Two executives: each reaches only the shops they created (IDOR guard); Super Admin sees both."""
    sa = sa_login(w)
    (_, u1), (_, u2) = make_exec(w, sa, "idor-1"), make_exec(w, sa, "idor-2")
    x1, x2 = exec_login(w, u1), exec_login(w, u2)
    s1, s2 = exec_make_shop(w, x1, sa, "idor-s1"), exec_make_shop(w, x2, sa, "idor-s2")

    expect(x1.get(f"{SX}/clients/{s1.id}"), 200, "executive 1 reads own shop")
    for what, r in (("read", x2.get(f"{SX}/clients/{s1.id}")), ("renew", x2.post(f"{SX}/clients/{s1.id}/renew", json={"days": 30})),
                    ("assign-trial", x2.post(f"{SX}/clients/{s1.id}/assign-trial", json={"days": 7}))):
        expect(r, 403, f"executive 2 {what} on executive 1's shop")
    dash = expect(x2.get(f"{SX}/dashboard"), 200, "executive 2 dashboard").text
    assert s2.name in dash and s1.name not in dash, "executive dashboards are not separated"
    expect(x1.get(f"{SX}/clients/999999999"), 404, "unknown id")

    both = expect(sa.get(f"{SA}/clients?q={w.tag}"), 200, "Super Admin sees all").text
    assert s1.name in both and s2.name in both


def flow_csrf_is_enforced_on_every_portal(w: World):
    """No X-CSRF-Token header = 400 on all three login routes; with the SPA's header the same call works."""
    sa = sa_login(w)
    shop = make_shop(w, sa, "csrf-a")
    _, xu = make_exec(w, sa, "csrf-exec")
    for url, body in (("/api/auth/login", {"username": shop.owner, "password": shop.password}),
                      (f"{SX}/login", {"username": xu, "password": PASSWORD}),
                      (f"{SA}/login", {"username": w.admin_user, "password": w.admin_pass})):
        raw = w.raw()
        raw.get("/healthz")
        r = raw.post(url, json=body)                      # httpx jar has the cookie, but no header is sent
        assert r.status_code == 400 and "security token" in r.text, f"{url} without CSRF header: {r.status_code} {r.text[:200]}"
        expect(Browser(raw).post(url, json=body), 200, f"{url} with CSRF header")


ALL_FLOWS = [
    flow_three_portals_onboarding,
    flow_tenant_isolation_and_portal_separation,
    flow_expired_and_suspended_shop_is_read_only,
    flow_force_logout,
    flow_support_mode_handoff,
    flow_sales_executive_sees_only_own_clients,
    flow_csrf_is_enforced_on_every_portal,
]
