"""
LOCAL end-to-end check of the Custom Website Manager (release 1). Needs no domain and never touches your real database.

    cd backend
    python scripts/local_custom_site_e2e.py --zip path/to/storefront-out.zip [--frontend-dist ../frontend/dist] [--browser]

It creates a THROW-AWAY SQLite database in a temp folder, runs `alembic upgrade head` on it, seeds a Super Admin and three shops, starts a
real uvicorn server + the real worker process, and then drives everything over real HTTP with real CSRF cookies. Shop hosts are
`shopN.lvh.me:<port>` (sent as the Host header; `--browser` makes Chromium resolve *.lvh.me to 127.0.0.1).

Flow checked: upload ZIP -> validate -> process (worker) -> publish -> the right tenant's site is served -> /api, /healthz and CSRF still
work on that host -> verify -> second version -> rollback -> unpublish -> built-in storefront again; plus tenant isolation and a spoofed
X-Forwarded-Host. A step that fails is printed as FAIL and the exit code is 1. This proves the LOCAL serving path only: DNS, TLS and
the production reverse proxy are NOT exercised.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parent.parent
PW_OWNER = "correct-horse-battery"
PW_ADMIN = "root-pass-123"

SEED = r"""
import json
from datetime import date, timedelta
from app.core.auth import hash_password
from app.core.provisioning import create_client_with_owner, default_trial_expiry
from app.database import SessionLocal
from app.models.business import Product, ProductBatch
from app.models.platform import SubscriptionPlan, SuperAdmin
from app.models.tenant import Permission

out = {}
with SessionLocal() as db:
    Permission.seed_defaults(db)
    plan = SubscriptionPlan(name="E2E", price_monthly=1, max_users=5, max_products=100, max_bills_per_month=100)
    db.add(plan); db.flush()
    db.add(SuperAdmin(username="root", password_hash=hash_password("%(admin)s"), is_active=True, email="root@example.com"))
    for n in (1, 2, 3):
        c = create_client_with_owner(db, shop_name=f"E2E Shop {n}", owner_name=f"Owner {n}", mobile=f"99900000{n}0", email=None, address=None,
                                     gst_number=None, plan_id=plan.id, subscription_expiry=default_trial_expiry(), username=f"own_shop{n}",
                                     password="%(owner)s", is_trial=True, created_by_type="super_admin", created_by_id=1)
        p = Product(client_id=c.id, name=f"Dolo 650 shop{n}", brand="Micro", category="Fever", pack_size="15 tab", selling_price=30.0,
                    purchase_price=20.0, stock_qty=10, gst_percent=12, low_stock_threshold=3)
        db.add(p); db.flush()
        db.add(ProductBatch(client_id=c.id, product_id=p.id, batch_no="B1", expiry_date=date.today() + timedelta(days=300), qty_received=10,
                            qty_remaining=10, purchase_price=20.0))
        out[f"shop{n}"] = {"client_id": c.id, "product_id": p.id}
    db.commit()
print("SEED_JSON=" + json.dumps(out))
""" % {"admin": PW_ADMIN, "owner": PW_OWNER}


class Recorder:
    def __init__(self):
        self.rows = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append((name, bool(ok), detail))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail and not ok else ""))
        return bool(ok)

    @property
    def failed(self):
        return [r for r in self.rows if not r[1]]


class Sess:
    """One browser-like visitor: its own cookie jar, a fixed Host header, CSRF double-submit handled like the SPA does."""

    def __init__(self, base: str, host: str):
        self.c = httpx.Client(base_url=base, headers={"Host": host}, follow_redirects=False, timeout=20, trust_env=False)

    def csrf(self):
        tok = self.c.cookies.get("csrf_token")
        if not tok:
            self.c.get("/healthz")
            tok = self.c.cookies.get("csrf_token")
        return tok

    def req(self, method, path, *, csrf=True, **kw):
        if method in ("POST", "PUT", "PATCH", "DELETE") and csrf:
            kw.setdefault("headers", {})["X-CSRF-Token"] = self.csrf() or ""
        return self.c.request(method, path, **kw)

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, **kw):
        return self.req("POST", path, **kw)


def make_variant(src_zip: bytes, title_suffix: str) -> bytes:
    """Same site, but a different <title> in every HTML file - a visibly different version for the rollback test."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(src_zip)) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info)
            if info.filename.endswith(".html"):
                data = data.replace(b"<title>ShivBilling Pharmacy</title>", f"<title>ShivBilling Pharmacy {title_suffix}</title>".encode())
            elif info.filename.endswith("layout.tsx"):      # source ZIP (Next.js): the title lives in the metadata
                data = data.replace(b'title: "ShivBilling Pharmacy",', f'title: "ShivBilling Pharmacy {title_suffix}",'.encode())
            zout.writestr(info.filename, data)
    return out.getvalue()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def title_of(html: str) -> str:
    m = re.search(r"<title>(.*?)</title>", html, re.S)
    return m.group(1) if m else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True, help="the uploadable static export (contents of Next.js out/)")
    ap.add_argument("--source", action="store_true", help="--zip is a Next.js / Vite SOURCE project: the worker builds it (WEBSITE_BUILD_RUNNER=local)")
    ap.add_argument("--frontend-dist", default=str(BACKEND.parent / "frontend" / "dist"), help="built-in React build (the fallback)")
    ap.add_argument("--browser", action="store_true", help="also load the site in Chromium (needs: pip install playwright && playwright install chromium)")
    ap.add_argument("--shots", default="", help="folder for browser screenshots")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    raw = Path(args.zip).read_bytes()
    zip_v1, zip_v2 = raw, make_variant(raw, "V2")
    zip_shop2 = make_variant(raw, "SHOP-TWO")
    tmp = Path(tempfile.mkdtemp(prefix="custom_site_e2e_"))
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "SECRET_KEY", "APP_ENV", "FLASK_ENV", "REDIS_URL")}
    env.update(APP_ENV="development", SECRET_KEY=secrets.token_hex(16), DATABASE_URL=f"sqlite:///{(tmp / 'e2e.db').as_posix()}", SENTRY_DSN="",
               STOREFRONT_BASE_DOMAIN="lvh.me", WEBSITE_SERVING_ENABLED="true", WEBSITE_VERIFY_BASE_URL=base, WEBSITE_HOST_CACHE_SECONDS="0",
               FRONTEND_DIST=args.frontend_dist, WEBSITE_BUILD_RUNNER=("local" if args.source else "off"), PYTHONPATH=str(BACKEND), NO_PROXY="127.0.0.1,localhost,.lvh.me", no_proxy="127.0.0.1,localhost,.lvh.me")
    rec, server = Recorder(), None
    print(f"temp dir: {tmp}\nserver:   {base}\n")

    def run(cmd, **kw):
        return subprocess.run(cmd, cwd=BACKEND, env=env, capture_output=True, text=True, timeout=240, **kw)

    try:
        r = run([sys.executable, "-m", "alembic", "upgrade", "head"])
        if not rec.check("alembic upgrade head on a throw-away SQLite DB (includes 0021)", r.returncode == 0, r.stderr[-300:]):
            return 1
        r = run([sys.executable, "-c", SEED])
        m = re.search(r"SEED_JSON=(.*)", r.stdout)
        if not rec.check("seed Super Admin + 3 shops", bool(m), r.stderr[-300:]):
            return 1
        ids = json.loads(m.group(1))
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)], cwd=BACKEND, env=env,
                                  stdout=open(tmp / "server.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(60):
            try:
                if httpx.get(f"{base}/healthz", timeout=2, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            rec.check("server started", False, (tmp / "server.log").read_text()[-400:])
            return 1
        rec.check("server started (real uvicorn)", True)

        host = {n: f"shop{n}.lvh.me:{port}" for n in (1, 2, 3)}
        site = {n: Sess(base, host[n]) for n in (1, 2, 3)}

        # 1. three shops with the built-in Website Builder storefront, published on <slug>.lvh.me
        for n in (1, 2, 3):
            o = Sess(base, f"app.lvh.me:{port}")
            ok = o.post("/api/auth/login", json={"username": f"own_shop{n}", "password": PW_OWNER}).status_code == 200
            ok &= o.req("PUT", "/api/storefront/admin/config", json={"theme": "modern_green", "layout": "product_grid", "pickup_enabled": True,
                                                                     "delivery_enabled": True, "store_name": f"E2E Shop {n}"}).status_code == 200
            ok &= o.req("PUT", f"/api/storefront/admin/products/{ids[f'shop{n}']['product_id']}", json={"is_listed": True}).status_code == 200
            ok &= o.req("PUT", "/api/storefront/admin/subdomain", json={"slug": f"shop{n}"}).status_code == 200
            ok &= o.post("/api/storefront/admin/publish").status_code == 200
            rec.check(f"shop{n}: built-in storefront configured and published", ok)

        builtin1 = site[1].get("/")
        rec.check("BEFORE: shop1 host shows the BUILT-IN app (no custom site yet)", builtin1.status_code == 200 and "x-site-version" not in builtin1.headers
                  and "/assets/index-" in builtin1.text, f"status {builtin1.status_code}")

        # 2. Super Admin: upload -> validate -> process -> publish
        adm = Sess(base, f"app.lvh.me:{port}")
        rec.check("Super Admin login (real CSRF cookie flow)", adm.post("/api/superadmin/login", json={"username": "root", "password": PW_ADMIN}).status_code == 200)
        cid = {n: ids[f"shop{n}"]["client_id"] for n in (1, 2, 3)}
        wb = lambda n: f"/api/superadmin/clients/{cid[n]}/website"   # noqa: E731

        def upload(n, data, label):
            return adm.post(f"{wb(n)}/versions", params={"filename": "storefront-out.zip", "label": label}, content=data, headers={"Content-Type": "application/zip"})

        u1 = upload(1, zip_v1, "v1 original")
        v1 = u1.json().get("version", {})
        rec.check("upload storefront ZIP for shop1 -> validated (existing validator)", u1.status_code == 200 and v1.get("status") == "validated"
                  and v1.get("detected_type") == ("next_source" if args.source else "static_site"), u1.text[:200])
        v2 = upload(1, zip_v2, "v2 title change").json()["version"]
        u_bad = upload(1, b"PK\x03\x04 not really a zip" + b"0" * 40, "bad")
        rec.check("a broken ZIP is refused (422) and changes nothing live", u_bad.status_code == 422)
        s2 = upload(2, zip_shop2, "shop2 build").json()["version"]

        pre = adm.post(f"{wb(1)}/publish", json={"version_id": v1["id"], "expected_live_version_id": None})
        rec.check("publishing an UNPROCESSED version is refused (409)", pre.status_code == 409, pre.text[:160])
        rec.check("queue processing -> 202 (nothing is extracted inside the request)", adm.post(f"{wb(1)}/versions/{v1['id']}/build").status_code == 202)
        adm.post(f"{wb(1)}/versions/{v2['id']}/build")
        adm.post(f"{wb(2)}/versions/{s2['id']}/build")
        st = adm.get(f"{wb(1)}/publication").json()["versions"]
        rec.check("build is 'queued' until the worker runs", st[str(v1["id"])]["build_status"] == "queued")
        w = run([sys.executable, "-m", "app.worker", "--once"])
        st = adm.get(f"{wb(1)}/publication").json()["versions"]
        rec.check("separate worker process processed the builds -> ready", all(st[str(v["id"])]["build_status"] == "ready" for v in (v1, v2))
                  and st[str(v1["id"])]["build_files"] > 5, (w.stdout + w.stderr)[-300:])

        pub1 = adm.post(f"{wb(1)}/publish", json={"version_id": v1["id"], "expected_live_version_id": None, "reason": "e2e"})
        rec.check("PUBLISH v1 for shop1", pub1.status_code == 200, pub1.text[:200])

        # 3. the right tenant's website is served
        r = site[1].get("/")
        t1 = title_of(r.text)
        rec.check("shop1 host now serves the CUSTOM site (X-Site-Version header, exported HTML)", r.status_code == 200 and r.headers.get("x-site-version", "").startswith(f"v{v1['version_no']}-")
                  and "ShivBilling Pharmacy" in t1 and "/_next/static/" in r.text, f"title={t1!r} hdr={r.headers.get('x-site-version')}")
        rec.check("shop2 host (no custom site published) still shows the BUILT-IN app", "x-site-version" not in site[2].get("/").headers and "/assets/index-" in site[2].get("/").text)
        rec.check("shop3 host still shows the BUILT-IN app", "x-site-version" not in site[3].get("/").headers)
        m = re.search(r'src="(/_next/static/chunks/[^"]+\.js)"', r.text)
        a = site[1].get(m.group(1)) if m else None
        rec.check("a hashed JS asset is served with the right type + long cache", bool(a) and a.status_code == 200 and a.headers["content-type"].startswith("text/javascript")
                  and "immutable" in a.headers.get("cache-control", ""))
        csp = r.headers.get("content-security-policy", "")
        rec.check("CSP allows only 'self' + the hashes of the inline bootstrap scripts (no unsafe-inline / eval)", "script-src 'self' 'sha256-" in csp and "unsafe" not in csp)
        rec.check("static response sets no cookies; nosniff + frame DENY", "set-cookie" not in r.headers and r.headers.get("x-content-type-options") == "nosniff"
                  and r.headers.get("x-frame-options") == "DENY")
        deep = site[1].get("/product/5")
        rec.check("deep link /product/5 returns the app shell of the same version (client-side routing)", deep.status_code == 200 and deep.headers.get("x-site-version") == r.headers.get("x-site-version"))
        rec.check("missing file with extension is a real 404", site[1].get("/nope.js").status_code == 404)
        rec.check("path traversal attempt is refused", site[1].get("/%2e%2e/%2e%2e/etc/passwd").status_code == 404)
        spoof = Sess(base, host[1])
        rs = spoof.c.get("/", headers={"X-Forwarded-Host": host[2]})
        rec.check("spoofed X-Forwarded-Host (shop2) does NOT switch tenant: still shop1's version", rs.headers.get("x-site-version") == r.headers.get("x-site-version"))

        # 4. /healthz, /api and CSRF on the custom host
        h = site[1].get("/healthz")
        rec.check("/healthz works on the custom host (JSON from the app, not the site)", h.status_code == 200 and h.json() == {"status": "ok"} and "x-site-version" not in h.headers)
        home = site[1].get("/api/storefront/public/home")
        home2 = site[2].get("/api/storefront/public/home")
        rec.check("/api/storefront/public/home resolves the tenant by Host (shop1 vs shop2)", home.status_code == 200 and home.json()["store"]["store_name"] == "E2E Shop 1"
                  and home2.json()["store"]["store_name"] == "E2E Shop 2")
        rec.check("unknown /api path keeps the JSON error contract", site[1].get("/api/nope").json().get("success") is False)
        quote = {"items": [{"product_id": ids["shop1"]["product_id"], "quantity": 2}], "fulfilment_type": "pickup"}
        fresh = Sess(base, host[1])
        nt = fresh.req("POST", "/api/storefront/public/cart/quote", csrf=False, json=quote)
        rec.check("POST without CSRF token is rejected (400)", nt.status_code == 400 and "security token" in nt.json().get("error", ""))
        fresh.c.get("/healthz")
        ok = fresh.post("/api/storefront/public/cart/quote", json=quote)
        rec.check("POST with the CSRF cookie + header (how the storefront does it) -> server-priced quote", ok.status_code == 200 and ok.json().get("success") is True, ok.text[:160])
        rec.check("shop1 host cannot read shop2's product", site[1].get(f"/api/storefront/public/products/{ids['shop2']['product_id']}").status_code == 404)

        # 5. verify (real HTTP probe of the serving path)
        vr = adm.post(f"{wb(1)}/verify")
        rec.check("VERIFY probe passes through the real HTTP path", vr.status_code == 200 and vr.json().get("verified") is True, json.dumps(vr.json().get("checks"))[:400])

        # 6. second version, rollback
        p2 = adm.post(f"{wb(1)}/publish", json={"version_id": v2["id"], "expected_live_version_id": v1["id"]})
        t2 = title_of(site[1].get("/").text)
        rec.check("publish v2 -> shop1 serves v2 (different title)", p2.status_code == 200 and t2.endswith("V2"), f"title={t2!r}")
        rec.check("a new publication is NOT verified until verified again", adm.get(f"{wb(1)}/publication").json()["publication"]["verified"] is False)
        stale = adm.post(f"{wb(1)}/publish", json={"version_id": v1["id"], "expected_live_version_id": None})
        rec.check("stale publish (wrong expected_live_version_id) is refused (409)", stale.status_code == 409)
        rb = adm.post(f"{wb(1)}/rollback", json={"expected_live_version_id": v2["id"], "reason": "e2e rollback"})
        t3 = title_of(site[1].get("/").text)
        rec.check("ROLLBACK -> shop1 serves v1 again", rb.status_code == 200 and t3 == t1, f"title={t3!r}")
        rec.check("verify after rollback", adm.post(f"{wb(1)}/verify").json().get("verified") is True)

        # 7. tenant isolation with two live custom sites
        adm.post(f"{wb(2)}/publish", json={"version_id": s2["id"], "expected_live_version_id": None})
        ta, tb = title_of(site[1].get("/").text), title_of(site[2].get("/").text)
        rec.check("shop1 and shop2 each serve THEIR OWN site", ta == t1 and tb.endswith("SHOP-TWO"), f"{ta!r} / {tb!r}")
        hist = adm.get(f"{wb(1)}/publication").json()["history"]
        rec.check("audit trail records publish, rollback and verify events", {"publish", "rollback", "verify"} <= {h["action"] for h in hist}, str([h["action"] for h in hist]))

        # 8. unpublish -> built-in fallback
        up = adm.post(f"{wb(1)}/unpublish", json={"expected_live_version_id": v1["id"], "reason": "e2e"})
        back = site[1].get("/")
        rec.check("UNPUBLISH -> shop1 is back on the BUILT-IN storefront", up.status_code == 200 and "x-site-version" not in back.headers and "/assets/index-" in back.text)
        rec.check("shop2's custom site is unaffected by shop1's unpublish", site[2].get("/").headers.get("x-site-version", "").startswith("v1-"))

        if args.browser:
            browser_checks(rec, adm, wb, v1, v2, port, args.shots or str(tmp))
            ui_card_check(rec, port, cid[1], v1, v2, args.shots or str(tmp))

        # 9. worker log / server log sanity
        log = (tmp / "server.log").read_text()
        rec.check("no server errors (tracebacks) in the server log", "Traceback" not in log, log[-300:])
    finally:
        if server:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{len(rec.rows) - len(rec.failed)}/{len(rec.rows)} checks passed")
    for name, _, detail in rec.failed:
        print("FAILED:", name, detail)
    return 1 if rec.failed else 0


def browser_checks(rec, adm, wb, v1, v2, port, shots):
    """Chromium against shop1.lvh.me:<port> (resolved to 127.0.0.1): the exported storefront really renders and calls the API."""
    from playwright.sync_api import sync_playwright
    adm.post(f"{wb(1)}/publish", json={"version_id": v1["id"], "expected_live_version_id": None})
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--host-resolver-rules=MAP *.lvh.me 127.0.0.1"])
        page = b.new_page()
        console, api_calls, bad = [], [], []
        page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: api_calls.append((r.request.method, r.url.split(str(port))[-1], r.status)) if "/api/" in r.url else None)
        page.on("pageerror", lambda e: bad.append(str(e)[:120]))
        page.goto(f"http://shop1.lvh.me:{port}/", wait_until="networkidle")
        page.wait_for_timeout(1500)
        body = page.inner_text("body")
        Path(shots).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(shots) / "shop1_home_custom_site.png"), full_page=True)
        rec.check("BROWSER: custom storefront renders the store name from the API", "E2E Shop 1" in body, body[:200].replace("\n", " "))
        csp_errs = [c for c in console if "Content Security Policy" in c or "Refused to" in c]
        rec.check("BROWSER: no CSP violations and no page errors", not csp_errs and not bad, str(csp_errs[:2] + bad[:2]))
        rec.check("BROWSER: the page called /api/storefront/public/* on its own host (200)", any(u.startswith("/api/storefront/public/home") and s == 200 for _, u, s in api_calls), str(api_calls[:4]))
        page.goto(f"http://shop1.lvh.me:{port}/catalog", wait_until="networkidle")
        page.wait_for_timeout(1000)
        page.screenshot(path=str(Path(shots) / "shop1_catalog_deep_link.png"), full_page=True)
        rec.check("BROWSER: deep link /catalog renders the product from the API", "Dolo 650 shop1" in page.inner_text("body"))
        add = page.get_by_role("button", name=re.compile(r"add", re.I)).first
        if add.count():
            add.click()
            page.wait_for_timeout(800)
            page.goto(f"http://shop1.lvh.me:{port}/cart", wait_until="networkidle")
            page.wait_for_timeout(1000)
            page.screenshot(path=str(Path(shots) / "shop1_cart_quote.png"), full_page=True)
            posts = [(m, u, s) for m, u, s in api_calls if m == "POST" and "cart/quote" in u]
            rec.check("BROWSER: add to cart -> POST /cart/quote with CSRF header succeeded in the browser", any(s == 200 for _, _, s in posts), str(posts[:3]))
            rec.check("BROWSER: cart shows a server-priced total", "Dolo 650 shop1" in page.inner_text("body"), page.inner_text("body")[:160].replace("\n", " "))
        else:
            rec.check("BROWSER: found an Add-to-cart button on the catalog", False)
        b.close()
    adm.post(f"{wb(1)}/unpublish", json={"expected_live_version_id": v1["id"]})


def ui_card_check(rec, port, client_id, v1, v2, shots):
    """Click through the REAL Super Admin card (Process is skipped: both versions are already built): publish, verify, replace, roll back, unpublish."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--host-resolver-rules=MAP *.lvh.me 127.0.0.1"])
        page = b.new_page(viewport={"width": 1280, "height": 1100})
        page.on("dialog", lambda d: d.accept("ui click-through"))
        app = f"http://app.lvh.me:{port}"
        page.goto(f"{app}/superadmin/login")
        page.get_by_label("Username").fill("root")
        page.get_by_label("Password").fill(PW_ADMIN)
        page.get_by_role("button", name=re.compile("sign in", re.I)).click()
        page.wait_for_url(re.compile(r"/superadmin(?!/login)"), timeout=15000)
        page.goto(f"{app}/superadmin/clients/{client_id}")
        card = page.locator(".card", has=page.get_by_role("heading", name=re.compile("Custom website")))
        try:
            card.get_by_text("Not published").first.wait_for(timeout=10000)
        except Exception:
            pass
        rec.check("UI: the card shows 'Not published - built-in storefront shown' before publishing", card.get_by_text("Not published").count() > 0, card.inner_text()[:200].replace("\n", " "))
        row = lambda n: card.locator("tr", has=page.locator("strong", has_text=re.compile(rf"^v{n}$")))   # noqa: E731
        row(v1["version_no"]).get_by_role("button", name="Publish").click()
        card.get_by_text(re.compile(r"Published v\d+, NOT verified")).wait_for(timeout=10000)
        rec.check("UI: Publish -> badge says 'Published v1, NOT verified' (not called live yet)", True)
        site_page = b.new_page()
        resp = site_page.goto(f"http://shop1.lvh.me:{port}/")
        rec.check("UI: after Publish the customer address serves the custom site", resp.headers.get("x-site-version", "").startswith("v1-"), str(resp.headers.get("x-site-version")))
        card.get_by_role("button", name="Verify").click()
        card.get_by_text(re.compile(r"Live \(verified\) v\d+")).wait_for(timeout=15000)
        rec.check("UI: Verify -> 'Live (verified)' with every check listed", card.locator("li", has_text="forwarded_host").count() == 1)
        page.screenshot(path=str(Path(shots) / "superadmin_card_live_verified.png"), full_page=True)
        row(v2["version_no"]).get_by_role("button", name="Publish").click()
        card.get_by_text(re.compile(r"Published v2, NOT verified")).wait_for(timeout=10000)
        rec.check("UI: publishing v2 resets verification", True)
        card.get_by_role("button", name="Roll back").click()
        card.get_by_text(re.compile(r"Published v1, NOT verified")).wait_for(timeout=10000)
        resp = site_page.goto(f"http://shop1.lvh.me:{port}/")
        rec.check("UI: Roll back -> v1 is served again", resp.headers.get("x-site-version", "").startswith("v1-"))
        card.get_by_text("Publish history").click()
        rec.check("UI: publish history lists publish / rollback entries", card.locator("tbody tr", has_text="rollback").count() >= 1)
        card.get_by_role("button", name="Unpublish").click()
        card.get_by_text("Not published").first.wait_for(timeout=10000)
        resp = site_page.goto(f"http://shop1.lvh.me:{port}/")
        rec.check("UI: Unpublish -> built-in storefront again (no X-Site-Version)", "x-site-version" not in resp.headers)
        b.close()


if __name__ == "__main__":
    sys.exit(main())
