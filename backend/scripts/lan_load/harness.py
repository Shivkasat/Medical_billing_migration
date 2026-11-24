from __future__ import annotations

import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import base64
import hmac
import uuid
from datetime import datetime, timezone

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import runtime
from app.desktop.pg_manager import PgSettings, PostgresManager

BACKEND = Path(__file__).resolve().parents[2]
PW = "correct-horse-battery"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Install:
    """One scratch LAN Server install: real service process, real PostgreSQL, real TLS."""

    def __init__(self, home: Path, pg_bin: str):
        self.home, self.pg_bin = home, pg_bin
        self.app_port, self.pg_port = free_port(), free_port()
        self.env = {**os.environ, "DEPLOY_MODE": "lan_server", "MEDVERSE_HOME": str(home), "MEDVERSE_PG_BIN": pg_bin, "MEDVERSE_PG_PORT": str(self.pg_port),
                    "MEDVERSE_PORT": str(self.app_port), "MEDVERSE_DISCOVERY": "0"}
        for k in ("DATABASE_URL", "SECRET_KEY", "APP_ENV", "WEB_CONCURRENCY"):
            self.env.pop(k, None)
        self.paths = runtime.resolve_paths(self.env)
        # The LAN Server is read-only without a valid licence (S3b gate, fail closed). The drills use the REAL gate with a licence signed by a
        # throw-away DEV key that only this scratch install trusts (the override is refused for a prod key set).
        self._lic_key = Ed25519PrivateKey.generate()
        self._lic_kid = "lic-load-dev"
        pub = self._lic_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.home.mkdir(parents=True, exist_ok=True)
        keyfile = self.home / "dev_licence_keys.json"
        keyfile.write_text(json.dumps({"schema": 1, "purpose": "licence", "environment": "dev", "token_alg": "EdDSA", "token_typ": "medverse-licence/1",
                                       "keys": [{"kid": self._lic_kid, "alg": "Ed25519", "public_key_b64": base64.b64encode(pub).decode(), "status": "active"}]}))
        self.env["MEDVERSE_LICENSE_PUBLIC_KEYS_FILE"] = str(keyfile)
        self.env["MEDVERSE_ALLOW_DEV_LICENCE_KEYS"] = "1"
        self.proc: subprocess.Popen | None = None
        self.generation = 0

    @property
    def base_url(self) -> str:
        return f"https://localhost:{self.app_port}"

    @property
    def ca(self) -> str:
        return str(self.paths.tls / "ca.pem")

    def manager(self) -> PostgresManager:
        return PostgresManager(PgSettings.from_environment(self.env))

    def start(self, wait: float = 180) -> None:
        self.generation += 1
        self.home.parent.mkdir(parents=True, exist_ok=True)
        log = open(self.home.parent / f"service-{self.generation}.out", "wb")
        self.proc = subprocess.Popen([sys.executable, "-m", "app.desktop.medverse_service", "run"], cwd=BACKEND, env=self.env, stdout=log, stderr=subprocess.STDOUT)
        self.wait_healthy(wait)

    def health(self, timeout: float = 2.0):
        try:
            r = httpx.get(self.base_url + "/healthz", verify=self.ca if Path(self.ca).exists() else False, timeout=timeout)
            return r.status_code, r.json()
        except (httpx.HTTPError, ValueError, ssl.SSLError):
            return None, None

    def wait_healthy(self, timeout: float = 180) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.proc is not None and self.proc.poll() is not None:
                raise RuntimeError(f"service exited early ({self.proc.returncode})")
            code, _ = self.health()
            if code == 200:
                return
            time.sleep(0.5)
        raise RuntimeError("service not healthy in time")

    def kill9(self) -> None:
        assert self.proc is not None
        self.proc.send_signal(signal.SIGKILL)
        self.proc.wait(30)

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(60)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def cleanup(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        try:
            self.manager().stop(mode="immediate")
        except Exception:
            pass

    # ── database ──
    def sql(self, query: str, params=()):
        m = self.manager()
        conn = m.connect()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                return cur.fetchall() if cur.description else None
        finally:
            conn.close()

    def install_licence(self, client_code: str, days: int = 300) -> None:
        """Write a valid, signed licence record for this shop (the service reads it on every write)."""
        from app.licensing.store import LicenceStore, mac_key_from_secret

        def b64u(raw: bytes) -> str:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
        iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
        now = datetime.now(timezone.utc).replace(microsecond=0)
        device = str(uuid.uuid4())
        payload = {"schema": 1, "licence_id": str(uuid.uuid4()), "tenant_id": client_code, "device_id": device, "plan": "standard", "term": "annual",
                   "limits": {"device_limit": 1, "max_users": 50, "max_branches": 1}, "starts_at": iso(now - timedelta(days=1)),
                   "expires_at": iso(now + timedelta(days=days)), "issued_at": iso(now), "offline_grace_days": 30, "nonce": "n" * 22,
                   "response_id": str(uuid.uuid4())}
        h = b64u(json.dumps({"alg": "EdDSA", "kid": self._lic_kid, "typ": "medverse-licence/1"}).encode())
        p = b64u(json.dumps(payload).encode())
        sig = self._lic_key.sign(b"medverse-licence-v1\x00" + f"{h}.{p}".encode("ascii"))
        record = {"licence": {"token": f"{h}.{p}.{b64u(sig)}", "kid": self._lic_kid, "device_id": device, "device_secret": "s" * 43, "activated_at": iso(now)},
                  "state": {"last_trusted_time": iso(now), "last_seen_at": iso(now), "last_refresh_ok_at": iso(now), "last_attempt_at": iso(now),
                            "last_error": None, "verdict": None}}
        secret = runtime.load_or_create_secret_key(self.paths.secret_key_file)
        LicenceStore(self.paths.license, mac_key_from_secret(secret)).save(record)

    def seed(self) -> int:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from app.core.provisioning import create_client_with_owner, default_trial_expiry
        from app.models.platform import SubscriptionPlan
        from app.models.tenant import Permission

        eng = create_engine(self.manager().database_url())
        with Session(eng) as db:
            Permission.seed_defaults(db)
            plan = SubscriptionPlan(name="Plan", price_monthly=100, max_users=50, max_products=5000, max_bills_per_month=100000,
                                    cloud_backup=True, advanced_reports=True, barcode_module=True, multi_user=True)
            db.add(plan); db.commit()
            c = create_client_with_owner(db, shop_name="Load Shop", owner_name="Owner", mobile="9990000000", email=None, address=None, gst_number=None,
                                         plan_id=plan.id, subscription_expiry=default_trial_expiry(), username="owner", password=PW, is_trial=False,
                                         created_by_type="super_admin", created_by_id=1)
            cid, code = c.id, c.client_code
        eng.dispose()
        self.install_licence(code)
        return cid

    def new_product(self, client_id: int, name: str, batches: list[tuple[str, int, int]]) -> int:
        """batches = [(batch_no, qty, days_to_expiry)] ; returns product id. stock_qty = sum of batch quantities."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from app.models.business import Product, ProductBatch

        eng = create_engine(self.manager().database_url())
        with Session(eng) as db:
            p = Product(client_id=client_id, name=name, selling_price=10, purchase_price=5, stock_qty=sum(q for _, q, _ in batches))
            db.add(p); db.flush()
            for no, qty, days in batches:
                db.add(ProductBatch(client_id=client_id, product_id=p.id, batch_no=no, expiry_date=date.today() + timedelta(days=days), qty_received=qty, qty_remaining=qty,
                                    purchase_price=5))
            db.commit()
            pid = p.id
        eng.dispose()
        return pid


class Biller:
    """One PC: own HTTPS client, own session. Never raises for HTTP errors; returns (status, json|None) so drills can count outcomes."""

    def __init__(self, inst: Install, name: str = "owner"):
        self.inst = inst
        self.c = httpx.Client(base_url=inst.base_url, verify=inst.ca, timeout=30)
        self.name = name

    def _csrf(self) -> dict:
        if "csrf_token" not in self.c.cookies:
            self.c.get("/healthz")
        t = self.c.cookies.get("csrf_token")
        return {"X-CSRF-Token": t} if t else {}

    def login(self, retries: int = 30) -> None:
        """The server rate-limits logins per address (a real protection that stays on); a pool of PCs behind ONE address waits for the window."""
        for _ in range(retries):
            r = self.c.post("/api/auth/login", json={"username": self.name, "password": PW}, headers=self._csrf())
            if r.status_code == 200:
                return
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", "5")) if r.headers.get("Retry-After", "").isdigit() else 5)
                continue
            raise RuntimeError(f"login failed {r.status_code} {r.text[:120]}")
        raise RuntimeError("login stayed rate limited")

    def post(self, path: str, body: dict, key: str | None = None):
        h = self._csrf()
        if key:
            h["Idempotency-Key"] = key
        try:
            r = self.c.post(path, json=body, headers=h)
        except httpx.HTTPError as e:
            return 0, {"error": type(e).__name__}
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, None

    def get(self, path: str):
        try:
            r = self.c.get(path)
            return r.status_code, r.json()
        except (httpx.HTTPError, ValueError):
            return 0, None

    def sell(self, product_id: int, qty: int = 1, key: str | None = None, name: str = "Walk-in"):
        return self.post("/api/sales", {"items": [{"product_id": product_id, "quantity": qty}], "customer_name": name, "customer_phone": "9000000001", "is_due": True}, key)

    def close(self) -> None:
        self.c.close()


def make_billers(inst: Install, n: int, fresh: bool = False) -> list[Biller]:
    """n signed-in PCs. They come from a pool (one login each, reused by every scenario) unless `fresh` (a scenario that ends sessions)."""
    pool = inst.__dict__.setdefault("_pool", [])
    out: list[Biller] = []
    if fresh:
        for _ in range(n):
            b = Biller(inst); b.login(); out.append(b)
        return out
    while len(pool) < n:
        b = Biller(inst); b.login(); pool.append(b)
    return pool[:n]


def parallel(tasks, workers: int | None = None):
    """Run callables at once; returns their results in order. A barrier makes them start together."""
    n = len(tasks)
    barrier = threading.Barrier(n)

    def wrap(fn):
        def run():
            barrier.wait()
            return fn()
        return run
    with ThreadPoolExecutor(max_workers=workers or n) as ex:
        return [f.result() for f in [ex.submit(wrap(t)) for t in tasks]]


def audit(inst: Install, client_id: int) -> dict:
    """Invariants that must hold after ANY drill. Returns the numbers and the list of violations."""
    q = inst.sql
    v: list[str] = []
    dup = q("SELECT invoice_no, count(*) FROM sales WHERE client_id=%s GROUP BY invoice_no HAVING count(*)>1", (client_id,))
    if dup:
        v.append(f"duplicate invoice numbers: {dup[:5]}")
    neg = q("SELECT id, stock_qty FROM products WHERE client_id=%s AND stock_qty<0", (client_id,))
    if neg:
        v.append(f"negative product stock: {neg[:5]}")
    negb = q("SELECT id, qty_remaining FROM product_batches WHERE client_id=%s AND qty_remaining<0", (client_id,))
    if negb:
        v.append(f"negative batch stock: {negb[:5]}")
    mism = q("""SELECT p.id, p.stock_qty, COALESCE(SUM(b.qty_remaining),0) FROM products p JOIN product_batches b ON b.product_id=p.id
                WHERE p.client_id=%s GROUP BY p.id, p.stock_qty HAVING p.stock_qty <> COALESCE(SUM(b.qty_remaining),0)""", (client_id,))
    if mism:
        v.append(f"product stock differs from its batches: {mism[:5]}")
    ledger = q("""SELECT p.id, p.stock_qty,
                    COALESCE((SELECT SUM(b.qty_received) FROM product_batches b WHERE b.product_id=p.id),0)
                  - COALESCE((SELECT SUM(i.quantity) FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE i.product_id=p.id AND s.invoice_no NOT LIKE 'REF-%%'),0)
                  + COALESCE((SELECT SUM(i.quantity) FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE i.product_id=p.id AND s.invoice_no LIKE 'REF-%%'),0) AS expected
                  FROM products p WHERE p.client_id=%s""", (client_id,))
    bad = [(pid, have, exp) for pid, have, exp in ledger if have != exp]
    if bad:
        v.append(f"stock does not equal received - sold + refunded: {bad[:5]}")
    empty = q("SELECT s.id, s.invoice_no FROM sales s WHERE s.client_id=%s AND NOT EXISTS (SELECT 1 FROM sale_items i WHERE i.sale_id=s.id)", (client_id,))
    if empty:
        v.append(f"sales without any line: {empty[:5]}")
    # S5a: the inventory ledger must reproduce all three counters after every drill (it is written in the same transaction as the stock change)
    lp = q("""SELECT p.id, p.stock_qty, COALESCE((SELECT SUM(m.qty_delta) FROM inventory_movements m WHERE m.product_id=p.id), 0) FROM products p WHERE p.client_id=%s""", (client_id,))
    bad_lp = [(i, c, l) for i, c, l in lp if c != l]
    if bad_lp:
        v.append(f"ledger differs from products.stock_qty: {bad_lp[:5]}")
    lb = q("""SELECT b.id, b.qty_remaining, COALESCE((SELECT SUM(m.qty_delta) FROM inventory_movements m WHERE m.batch_id=b.id), 0) FROM product_batches b WHERE b.client_id=%s""", (client_id,))
    bad_lb = [(i, c, l) for i, c, l in lb if c != l]
    if bad_lb:
        v.append(f"ledger differs from batch quantities: {bad_lb[:5]}")
    lr = q("""SELECT s.product_id, s.branch_id, s.qty, COALESCE((SELECT SUM(m.qty_delta) FROM inventory_movements m WHERE m.product_id=s.product_id AND m.branch_id=s.branch_id), 0)
              FROM branch_stock s WHERE s.client_id=%s""", (client_id,))
    bad_lr = [(i, b, c, l) for i, b, c, l in lr if c != l]
    if bad_lr:
        v.append(f"ledger differs from branch stock: {bad_lr[:5]}")
    n_sales = q("SELECT count(*) FROM sales WHERE client_id=%s", (client_id,))[0][0]
    return {"sales_rows": n_sales, "violations": v}
