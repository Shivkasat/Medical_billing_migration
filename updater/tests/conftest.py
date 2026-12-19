import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from medverse_updater import verify as V
from medverse_updater.authenticode import AuthenticodeError
from medverse_updater.flow import Config, Ports, Updater


def pub_raw(k):
    return k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def sign(payload, key, kid="upd-t"):
    return json.dumps({"payload": payload, "signature": {"alg": "Ed25519", "kid": kid, "sig": V.b64u_encode(key.sign(V.signing_input(payload)))}}).encode()


def payload_for(exe: bytes, version="1.1", channel="stable", revision="0028", min_supported="1.0", **kw):
    p = {"typ": V.TYP_UPDATE, "product": "medverse-desktop", "version": version, "channel": channel, "min_supported_version": min_supported,
         "db_schema_revision": revision, "notes": "Faster billing.", "released_at": "2026-12-01T00:00:00Z", "fake": False, "authenticode": "signed",
         "updater": {"included": False, "reserved_for": "S6b"},
         "installer": {"file": "Medverse_Setup.exe", "path": f"releases/v{version}/Medverse_Setup.exe", "size": len(exe), "sha256": hashlib.sha256(exe).hexdigest()}}
    p.update(kw)
    return p


class Server:
    """Real HTTP on 127.0.0.1 with Range support and fault injection."""

    def __init__(self):
        self.files, self.log = {}, []
        self.user_agents = []
        self.cut_after = None          # send only this many bytes of the next body, then drop the connection (once)
        self.ignore_range = False
        self.extra = b""
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.user_agents.append(self.headers.get("User-Agent", ""))
                body = outer.files.get(self.path.lstrip("/"))
                outer.log.append((self.path, self.headers.get("Range")))
                if body is None:
                    self.send_response(404); self.end_headers(); return
                start, status = 0, 200
                rng = self.headers.get("Range")
                if rng and not outer.ignore_range:
                    start = int(rng.split("=")[1].split("-")[0]); status = 206
                inst = "Medverse_Setup" in self.path
                data = body[start:] + (outer.extra if inst else b"")
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if outer.cut_after is not None and inst:
                    n, outer.cut_after = outer.cut_after, None
                    self.wfile.write(data[:n]); self.wfile.flush(); self.close_connection = True
                    return
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.02), daemon=True).start()

    def publish(self, key, exe: bytes, payload=None, channel_file="channels/latest-stable.json", sign_key=None, **kw):
        p = payload or payload_for(exe, **kw)
        self.files[p["installer"]["path"]] = exe
        self.files[channel_file] = sign(p, sign_key or key)
        return p

    def close(self):
        self.httpd.shutdown(); self.httpd.server_close()


class World:
    """A fake PC: program folder, database revision + rows, a service."""

    def __init__(self, tmp: Path, version="1.0", revision="0027"):
        self.home, self.app = tmp / "ProgramData" / "Medverse", tmp / "Program Files" / "Medverse"
        for d in ("config", "data", "logs", "backups", "license"):
            (self.home / d).mkdir(parents=True)
        (self.home / "config" / "install.json").write_text(json.dumps({"schema": 1, "mode": "single", "version": version}))
        (self.home / "data" / "pgdata.bin").write_bytes(b"shop data")
        (self.home / "license" / "licence.json").write_text("{}")
        (self.app / "service").mkdir(parents=True)
        (self.app / "VERSION").write_text(version)
        (self.app / "service" / "medverse_service.exe").write_bytes(b"old program " * 100)
        self.db_revision, self.rows = revision, ["bill-1", "bill-2"]
        self.running = True
        self.running_version = version
        self.safe = {"safe": True, "reasons": []}
        self.installer_exit = 0
        self.migration_fails = False
        self.restore_fails = False
        self.backup_fails = False
        self.calls = []
        self.auth_error = None
        self.new_files = None

    def tree(self, *folders):
        out = {}
        for f in folders:
            base = self.home / f if f in ("config", "data", "logs", "license", "backups") else f
            for p in sorted(Path(base).rglob("*")):
                if p.is_file():
                    out[str(p.relative_to(self.home if self.home in p.parents else self.app.parent))] = hashlib.sha256(p.read_bytes()).hexdigest()
        return out

    def app_tree(self):
        return {str(p.relative_to(self.app)): p.read_bytes() for p in sorted(self.app.rglob("*")) if p.is_file()}


class FakeHealth:
    def __init__(self, w): self.w = w

    def get(self, path):
        if path == "/api/update/safe":
            return self.w.safe
        if not self.w.running:
            return None
        if self.w.running_version == "BROKEN":
            return {"status": "error", "detail": "database unreachable"}
        return {"status": "ok", "version": self.w.running_version, "mode": "single", "database": {"status": "ok", "revision": self.w.db_revision}}


class FakeService:
    def __init__(self, w): self.w = w
    def stop(self): self.w.calls.append("service.stop"); self.w.running = False
    def start(self):
        self.w.calls.append("service.start"); self.w.running = True
        self.w.running_version = (self.w.app / "VERSION").read_text()


class FakeBackup:
    def __init__(self, w): self.w = w
    def capacity_plan(self):
        return {"data_dir": str(self.w.home / "data"), "backup_dir": str(self.w.home / "backups"), "data_bytes": 1024}
    def create(self):
        self.w.calls.append("backup.create")
        if self.w.backup_fails:
            raise RuntimeError("pg_dump failed")
        p = self.w.home / "backups" / "medverse_manual_1.dump"
        p.write_text(json.dumps({"rev": self.w.db_revision, "rows": list(self.w.rows)}))
        return str(p)
    def verify(self, path): self.w.calls.append("backup.verify")
    def restore(self, path):
        self.w.calls.append("backup.restore")
        if self.w.restore_fails:
            raise RuntimeError("restore failed")
        d = json.loads(Path(path).read_text()); self.w.db_revision, self.w.rows = d["rev"], d["rows"]


class FakeInstaller:
    def __init__(self, w): self.w = w
    def run(self, exe, log):
        self.w.calls.append("installer.run")
        assert Path(exe).is_file()
        if self.w.installer_exit:
            return self.w.installer_exit
        self.w.running = False
        (self.w.app / "VERSION").write_text("1.1")
        (self.w.app / "service" / "medverse_service.exe").write_bytes(b"new program " * 100)
        if self.w.migration_fails:
            self.w.running, self.w.running_version = True, "BROKEN"
            self.w.db_revision = "0028-half"
        else:
            self.w.db_revision, self.w.running, self.w.running_version = "0028", True, "1.1"
            self.w.rows.append("migrated")
        return 0


class FakeAuth:
    def __init__(self, w): self.w = w
    def verify(self, path):
        self.w.calls.append("authenticode")
        if self.w.auth_error:
            raise AuthenticodeError(self.w.auth_error)


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t
    def sleep(self, s): self.t += s


@pytest.fixture()
def key():
    return Ed25519PrivateKey.generate()


@pytest.fixture()
def server():
    s = Server(); yield s; s.close()


@pytest.fixture()
def world(tmp_path):
    return World(tmp_path)


EXE = b"MZ-signed-installer-bytes " * 400


def make(world, server, key, confirm_cb=None, notes_cb=None, **cfg_kw):
    clock = Clock()
    ports = Ports(health=FakeHealth(world), service=FakeService(world), backup=FakeBackup(world), installer=FakeInstaller(world),
                  authenticode=FakeAuth(world), sleep=clock.sleep, clock=clock, disk_free=lambda p: 10 ** 12)
    cfg = Config(home=world.home, app_dir=world.app, base_url=server.url, keys={"upd-t": pub_raw(key)}, health_timeout=20, health_interval=1, **cfg_kw)
    return Updater(cfg, ports, confirm_cb=confirm_cb, notes_cb=notes_cb), ports, cfg, clock
