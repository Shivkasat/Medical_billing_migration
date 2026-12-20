"""Launch regression cases: disposable files/DB; no installed Windows state."""
import dataclasses
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi.middleware import SlowAPIMiddleware
from slowapi.errors import RateLimitExceeded

from app import runtime
from app.atomic_files import create_private_file
from app.config import settings
from app.core.ratelimit import build_limiter, rate_limit_handler
from app.database import SessionLocal
from app.desktop import lan_client as lc
from app.desktop import supervisor as sv
from app.licensing import gate
from app.licensing.state_guard import DatabaseStateGuard
from app.licensing.store import LicenceStore
from tests.test_lan_client import server
from tests.test_licence_state_guard import record


@pytest.mark.parametrize("mode", ["single", "lan_server", "sync"])
def test_desktop_polling_is_unlimited_but_login_limit_remains(mode):
    limiter = build_limiter(dataclasses.replace(settings, deploy_mode=mode, ratelimit_enabled=True,
        ratelimit_default="2/minute", ratelimit_storage_url="memory://"))
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    app.add_middleware(SlowAPIMiddleware)

    @app.get("/poll")
    def poll(request: Request):
        return {}

    @app.post("/login")
    @limiter.limit("2/minute")
    def login(request: Request):
        return {}

    with TestClient(app) as client:
        assert all(client.get("/poll").status_code == 200 for _ in range(6))
        assert [client.post("/login").status_code for _ in range(3)] == [200, 200, 429]


def test_atomic_secret_publication_never_exposes_partial_winner(tmp_path):
    target = tmp_path / "key"
    def publish(i):
        data = str(i).encode() * 65536
        try:
            create_private_file(target, data)
            return data
        except FileExistsError:
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = [data for data in pool.map(publish, range(8)) if data is not None]
    assert len(winners) == 1 and target.read_bytes() == winners[0]
    assert list(tmp_path.iterdir()) == [target]


def test_env_loaded_before_mode_and_path_overrides(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path))
    monkeypatch.delenv("DEPLOY_MODE", raising=False)
    monkeypatch.delenv("MEDVERSE_DATA_DIR", raising=False)
    config = tmp_path / "config"
    config.mkdir()
    custom = tmp_path / "custom-data"
    (config / "medverse.env").write_text(f"DEPLOY_MODE=lan_server\nMEDVERSE_DATA_DIR={custom.as_posix()}\n")
    paths, mode = runtime.load_desktop_environment()
    assert mode == "lan_server" and paths.data == custom


@pytest.mark.parametrize("timeout", [False, True])
def test_cancelled_certificate_trust_leaves_no_candidate_pin(server, tmp_path, timeout):
    def refuse(*args, **kwargs):
        if timeout:
            raise subprocess.TimeoutExpired("certutil", 60)
        return SimpleNamespace(returncode=1)
    result = lc.trust_ca(server.url, server.fingerprint[:20], tmp_path, run=refuse)
    assert result.code == "store_failed"
    assert not lc.ca_path(tmp_path).exists()
    assert lc.probe(server.url, tmp_path).code == "untrusted_certificate"


def test_failed_certificate_replacement_preserves_previous_pin(server, tmp_path):
    previous = lc.ca_path(tmp_path)
    previous.parent.mkdir(parents=True)
    previous.write_bytes(b"previous pin remains untouched")
    result = lc.trust_ca(server.url, server.fingerprint[:20], tmp_path,
                        run=lambda *a, **kw: SimpleNamespace(returncode=1))
    assert result.code == "store_failed"
    assert previous.read_bytes() == b"previous pin remains untouched"


@pytest.mark.parametrize("code, expected", [(10, "certificate_expired"), (64, "certificate_name"), (20, "untrusted_certificate")])
def test_certificate_diagnostics_are_actionable(code, expected):
    assert lc._certificate_problem(SimpleNamespace(verify_code=code)).code == expected


def test_failed_licence_file_publish_does_not_advance_database_guard(tmp_path, monkeypatch):
    store = LicenceStore(tmp_path, b"test-only", guard=DatabaseStateGuard(SessionLocal))
    store.save(record())
    old = store.load()
    real_publish = store._publish
    def fail(record):
        raise PermissionError("simulated locked file")
    monkeypatch.setattr(store, "_publish", fail)
    with pytest.raises(PermissionError):
        store.save(old)
    assert store.load() == old
    monkeypatch.setattr(store, "_publish", real_publish)
    store.save(store.load())
    assert store.load()["guard_revision"] == old["guard_revision"] + 1


def test_checkpoint_disk_error_is_controlled_read_only(monkeypatch):
    def fail(**kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(gate, "_manager", SimpleNamespace(status=lambda **kw: SimpleNamespace(writable=True), touch=fail))
    assert "Read-only" in gate.write_block_reason("shop")


def test_supervisor_reloads_changed_lan_leaf_without_stopping_billing(tmp_path, monkeypatch):
    from app.desktop import lan_cert
    supervisor = sv.Supervisor("lan_server", runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)}))
    calls = []
    supervisor.server = sv.ServerHandle(lambda: True, lambda: True, lambda timeout: calls.append("stop"), reload_tls=lambda: calls.append("reload"))
    monkeypatch.delenv("MEDVERSE_TLS_CERT", raising=False)
    monkeypatch.delenv("MEDVERSE_TLS_KEY", raising=False)
    monkeypatch.setattr(lan_cert, "ensure_lan_tls", lambda path: SimpleNamespace(server_issued=True, ca_created=False))
    supervisor._maintain_tls()
    supervisor._maintain_tls()
    assert calls == ["reload"]  # throttled; no web-server restart or lost sessions


def test_pairing_code_can_be_corrected_before_registration_only(tmp_path, monkeypatch):
    import threading
    from app.sync import factory
    from app.licensing.router import require_owner
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path))
    monkeypatch.setenv("MEDVERSE_CONFIG_DIR", str(tmp_path / "config"))
    app = FastAPI()
    app.include_router(factory.router)
    app.state.sync_ensure = lambda: SimpleNamespace(lock=threading.RLock())
    app.dependency_overrides[require_owner] = lambda: SimpleNamespace(id=1)
    state = ["paired"]
    monkeypatch.setattr(factory, "_onboarding", lambda request: SimpleNamespace(state=lambda: state[0]))
    with TestClient(app) as client:
        assert client.post("/api/sync/pairing", json={"code": "bad code"}).status_code == 422
        assert client.post("/api/sync/pairing", json={"code": "PAIR-123456"}).status_code == 200
        path = tmp_path / "config" / "sync_pairing.code"
        assert path.read_text().strip() == "PAIR-123456"
        state[0] = "registered"
        assert client.post("/api/sync/pairing", json={"code": "NEW-123456"}).status_code == 409
        assert path.read_text().strip() == "PAIR-123456"


def test_sync_thread_exits_before_original_lifespan_cleanup(monkeypatch):
    import threading
    from contextlib import asynccontextmanager
    from app.sync import factory
    finished = threading.Event()
    stop = threading.Event()
    class Agent:
        def __init__(self):
            self.stop = stop
        def start(self):
            def worker():
                stop.wait(5)
                finished.set()
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            return thread
    @asynccontextmanager
    async def original(app):
        try:
            yield
        finally:
            assert finished.is_set()
    app = FastAPI(lifespan=original)
    app.state.licence_ensure = lambda: None
    monkeypatch.setenv("MEDVERSE_SYNC_BACKGROUND", "1")
    monkeypatch.setattr(factory, "build_agent", lambda **kwargs: Agent())
    factory.install(app, settings=SimpleNamespace(testing=False), session_factory=None)
    with TestClient(app):
        assert app.state.sync_thread.is_alive()
    assert finished.is_set() and not app.state.sync_thread.is_alive()


def test_windows_service_owns_discovery_lifetime(tmp_path, monkeypatch):
    from app import serve
    from tests.test_desktop_supervisor import make
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)})
    paths.ensure()
    supervisor = make(paths, mode="lan_server")
    def start(mode):
        assert mode == "lan_server"
        supervisor.events.append("discovery.start")
        return SimpleNamespace(stop=lambda: supervisor.events.append("discovery.stop"))
    monkeypatch.setattr(serve, "_start_discovery", start)
    supervisor.on_running = lambda instance: instance.stop_event.set()
    assert supervisor.run() == sv.EXIT_OK
    assert supervisor.events.index("discovery.start") < supervisor.events.index("discovery.stop") < supervisor.events.index("pg.stop(fast)")


@pytest.mark.skipif(os.name != "nt", reason="Windows adapter enumeration contract")
def test_discovery_broadcasts_cover_multiple_private_subnets(monkeypatch):
    from app.desktop import discovery
    monkeypatch.setattr(discovery.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout='[{"IPAddress":"192.168.1.20","PrefixLength":24},{"IPAddress":"10.10.0.2","PrefixLength":16},{"IPAddress":"127.0.0.1","PrefixLength":8}]'))
    assert discovery.broadcast_targets() == ["10.10.255.255", "192.168.1.255", "255.255.255.255"]
