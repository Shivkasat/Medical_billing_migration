"""Test harness for the desktop licence client (S3b): the REAL licence server (../license-server, S3a) runs in-process
(FastAPI TestClient, in-memory SQLite, FakeClock, its own signing code), so no network is used and the tokens are the ones the real
server signs. TEST ONLY: the desktop application code never imports license_server (a test checks that).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

LICENSE_SERVER_DIR = Path(__file__).resolve().parents[2] / "license-server"
HAVE_SERVER = (LICENSE_SERVER_DIR / "license_server" / "main.py").exists()
if HAVE_SERVER and str(LICENSE_SERVER_DIR) not in sys.path:
    sys.path.append(str(LICENSE_SERVER_DIR))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.licensing.keys import KeySet  # noqa: E402
from app.licensing.manager import LicenceManager  # noqa: E402
from app.licensing.store import LicenceStore, mac_key_from_secret  # noqa: E402
from app.licensing.transport import Reply, TransportError  # noqa: E402

if HAVE_SERVER:
    from license_server.clock import FakeClock  # noqa: E402
    from license_server.config import load_settings  # noqa: E402
    from license_server.db import make_engine, unit_of_work  # noqa: E402
    from license_server.keys import EnvSigner  # noqa: E402
    from license_server.main import create_app as create_server  # noqa: E402
    from license_server.models import Base  # noqa: E402
    from license_server.services import admin as admin_svc  # noqa: E402

START = datetime(2026, 11, 13, 9, 0, 0, tzinfo=timezone.utc)
SECRET_KEY = "test-secret-key-not-for-production"
ADMIN_PW = "correct-horse-battery"


def fp(name: str) -> str:
    return hashlib.sha256(f"test-device:{name}".encode()).hexdigest()


def _entry(kid, raw, status):
    return {"kid": kid, "alg": "Ed25519", "public_key_b64": base64.b64encode(raw).decode(), "status": status}


class HookTransport:
    """Transport that talks to the in-process server. Hooks let a test break the network or tamper with answers."""

    def __init__(self, client: TestClient):
        self.client = client
        self.calls: list[tuple[str, dict, Reply | None]] = []
        self.down = False                 # simulate: no network
        self.before = None                # fn(path, body) -> Reply | None   (return a Reply to answer instead of the server)
        self.after = None                 # fn(path, body, reply) -> Reply    (change the server answer)

    def post(self, path: str, body: dict) -> Reply:
        if self.down:
            self.calls.append((path, body, None))
            raise TransportError("simulated: no network")
        if self.before:
            fake = self.before(path, body)
            if fake is not None:
                self.calls.append((path, body, fake))
                return fake
        r = self.client.post(path, json=body)
        try:
            data = r.json()
        except ValueError:
            data = None
        reply = Reply(r.status_code, data if isinstance(data, dict) else None)
        if self.after:
            reply = self.after(path, body, reply)
        self.calls.append((path, body, reply))
        return reply

    def bodies(self, path_suffix: str):
        return [b for p, b, _ in self.calls if p.endswith(path_suffix)]


class Desktop:
    """One desktop installation: licence file in its own folder, own fingerprint, own 'local shop' (tenant)."""

    def __init__(self, world: "World", name: str, tmp: Path, tenant: str | None = None, keys: KeySet | None = None):
        self.world, self.name = world, name
        self.tenant = tenant
        self.fingerprint = fp(name)
        self.mirrored: list[dict] = []
        self.skew = timedelta(0)           # this computer's clock minus the server clock (negative = clock set back)
        self.store = LicenceStore(tmp / f"license-{name}", mac_key_from_secret(SECRET_KEY))
        self.keys = keys or world.keyset()
        self.manager = LicenceManager(
            store=self.store, keys=self.keys, transport_factory=lambda: world.transport, clock=lambda: world.clock.now() + self.skew,
            fingerprint=lambda: self.fingerprint, app_version="1.0.0-test", device_name=name.upper(),
            local_tenant=lambda: self.tenant, on_token=self.mirrored.append)

    def activate(self, key: str):
        pending = self.manager.prepare_activation(key)
        if self.tenant is None:
            self.tenant = pending.payload["tenant_id"]
        self.manager.commit_activation(pending)
        return pending

    def status(self):
        return self.manager.status()

    def record(self) -> dict:
        return self.store.load()


class World:
    def __init__(self, tmp_path: Path):
        assert HAVE_SERVER, "license-server/ not found next to backend/"
        self.tmp = tmp_path
        self.clock = FakeClock(START)
        self.engine = make_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.keys: dict[str, Ed25519PrivateKey] = {}
        self.add_key("lic-test-1")
        self.active_kid = "lic-test-1"
        self._build_server()

    # -- keys / server
    def add_key(self, kid: str) -> None:
        self.keys[kid] = Ed25519PrivateKey.generate()

    def _raw(self, kid):
        return EnvSigner(kid, self.keys[kid]).public_key_raw()

    def keyset(self, kids=None, active=None) -> KeySet:
        kids = kids or list(self.keys)
        return KeySet("test", {k: self._raw(k) for k in kids}, active or self.active_kid)

    def _build_server(self) -> None:
        import json
        signer = EnvSigner(self.active_kid, self.keys[self.active_kid])
        entries = [_entry(k, self._raw(k), "active" if k == self.active_kid else "retiring") for k in self.keys]
        keyfile = self.tmp / f"pub-{self.active_kid}.json"
        keyfile.write_text(json.dumps({"schema": 1, "purpose": "licence", "environment": "test", "keys": entries}), encoding="utf-8")
        env = {"LICENSE_ENV": "test", "LICENSE_DATABASE_URL": "sqlite://", "LICENSE_SIGNER": "env", "LICENSE_KEY_ID": self.active_kid,
               "LICENSE_PUBLIC_KEYS_FILE": str(keyfile)}
        for n in ("ACTIVATE_IP_PER_MIN", "ACTIVATE_KEY_PER_10MIN", "REFRESH_IP_PER_MIN", "REFRESH_DEVICE_PER_MIN", "DEACTIVATE_IP_PER_MIN",
                  "ADMIN_LOGIN_IP_PER_MIN", "ADMIN_API_PER_MIN"):
            env[f"LICENSE_RL_{n}"] = "100000"
        self.app = create_server(load_settings(env), signer=signer, clock=self.clock, engine=self.engine)
        self.client = TestClient(self.app)
        old = getattr(self, "transport", None)
        self.transport = HookTransport(self.client)
        if old:
            self.transport.down, self.transport.before, self.transport.after = old.down, old.before, old.after
        self._admin_ready = False

    def rotate_to(self, kid: str) -> None:
        """Server switches to a new signing key (KEYS_AND_ROTATION.md step 3). Same database, same clock."""
        if kid not in self.keys:
            self.add_key(kid)
        self.active_kid = kid
        self._build_server()

    # -- admin API of the real server
    def _admin_headers(self) -> dict:
        ctx = self.app.state.ctx
        if not self._admin_ready:
            with unit_of_work(ctx.sessionmaker) as db:
                admin_svc.create_admin_user(db, ctx.clock.now(), "boss", ADMIN_PW, "owner", None)
            self._admin_ready = True
        r = self.client.post("/admin/v1/auth/login", json={"username": "boss", "password": ADMIN_PW})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def admin(self, method: str, path: str, json=None):
        r = self.client.request(method, "/admin/v1" + path, json=json, headers=self._admin_headers())
        return r

    def new_licence(self, *, store_id=None, **extra) -> dict:
        c = self.admin("POST", "/customers", {"name": "Shree Medical"}).json()
        t = self.admin("POST", "/tenants", {"customer_id": c["id"], "name": "Shree Medical Main", **({"store_id": store_id} if store_id else {})}).json()
        r = self.admin("POST", "/licences", {"tenant_id": t["id"], "plan": "standard", "term": "annual", **extra})
        assert r.status_code == 201, r.text
        body = r.json()
        return {"id": body["licence"]["id"], "key": body["license_key"], "store_id": t["store_id"]}

    def desktop(self, name="pc-1", tenant: str | None = None, keys: KeySet | None = None) -> Desktop:
        return Desktop(self, name, self.tmp, tenant, keys)

    def advance(self, **kw) -> None:
        self.clock.advance(**kw)

    def device_row(self, device_id: str) -> dict:
        r = self.admin("GET", f"/licences")
        return r.json()
