"""Recovery safety, persistent state and optional real PostgreSQL replacement tests."""
import json
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
import threading

import pytest

from app import runtime
from app.desktop.backup import BackupError, BackupService
from app.desktop.backup_jobs import BackupJobs
from app.desktop.backup_state import atomic_json, operation_lock, read_json
from app.desktop.recovery_bundle import (new_key, encrypt_file, decrypt_file, create_bundle,
                                         unpack_bundle, copy_verified, classify_storage)


def test_state_publication_retries_windows_file_lock_without_losing_prior_record(tmp_path, monkeypatch):
    from app.desktop import backup_state
    path = tmp_path / "state.json"
    backup_state.atomic_json(path, {"state": "previous"})
    replace = backup_state.os.replace
    attempts = []

    def transient(source, destination):
        attempts.append(1)
        if len(attempts) < 3:
            raise PermissionError("Windows reader holds file")
        replace(source, destination)

    monkeypatch.setattr(backup_state.os, "replace", transient)
    monkeypatch.setattr(backup_state.time, "sleep", lambda delay: None)
    backup_state.atomic_json(path, {"state": "completed"})
    assert len(attempts) == 3 and backup_state.read_json(path) == {"state": "completed"}
    monkeypatch.setattr(backup_state.os, "replace", lambda *args: (_ for _ in ()).throw(PermissionError("locked")))
    with pytest.raises(PermissionError):
        backup_state.atomic_json(path, {"state": "unpublished"})
    assert backup_state.read_json(path) == {"state": "completed"}
    assert not list(tmp_path.glob("*.part"))


def service(tmp_path):
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "home")})
    paths.ensure()
    return BackupService(SimpleNamespace(s=SimpleNamespace(paths=paths, app_db="medverse")))


def test_streamed_bundle_authentication_and_wrong_key_leave_no_plaintext(tmp_path):
    source = tmp_path / "source"
    source.write_bytes(secrets.token_bytes(2 * 1024 * 1024 + 137))
    bundle, restored = tmp_path / "encrypted", tmp_path / "restored"
    key = new_key()
    encrypt_file(source, bundle, key)
    decrypt_file(bundle, restored, key)
    assert restored.read_bytes() == source.read_bytes()
    with pytest.raises(BackupError):
        decrypt_file(bundle, tmp_path / "wrong", new_key())
    assert not (tmp_path / "wrong").exists()


def test_truncated_bundle_rejected_and_verified_external_copy_is_exact(tmp_path):
    source, target = tmp_path / "source", tmp_path / "bundle"
    source.write_bytes(b"private pharmacy records")
    encrypt_file(source, target, new_key())
    external = tmp_path / "external"
    external.mkdir()
    assert copy_verified(target, external)["state"] == "verified"
    assert (external / target.name).read_bytes() == target.read_bytes()
    target.write_bytes(target.read_bytes()[:-7])
    with pytest.raises(BackupError):
        decrypt_file(target, tmp_path / "partial", new_key())
    assert not (tmp_path / "partial").exists()
    with pytest.raises(BackupError):
        copy_verified(target, tmp_path / "removed-drive")


def test_operation_lock_excludes_other_threads_and_is_reentrant_for_caller(tmp_path):
    svc = service(tmp_path)
    blocked = []
    def attempt():
        try:
            with operation_lock(svc):
                blocked.append(False)
        except BackupError:
            blocked.append(True)
    with operation_lock(svc), operation_lock(svc):
        thread = threading.Thread(target=attempt)
        thread.start(); thread.join(10)
        assert not thread.is_alive() and blocked == [True]
    with operation_lock(svc):
        pass


def test_interrupted_restore_stays_blocked_across_multiple_restarts(tmp_path):
    svc = service(tmp_path)
    runner = BackupJobs(svc)
    path = runner.directory / ("a" * 32 + ".json")
    atomic_json(path, {"id": "a" * 32, "type": "restore", "state": "running"})
    first = BackupJobs(svc)
    assert first.maintenance and read_json(path)["state"] == "interrupted"
    assert BackupJobs(svc).maintenance
    with pytest.raises(BackupError):
        first.submit("backup")


def test_recovery_key_cannot_be_silently_rotated_and_status_never_exposes_it(tmp_path):
    runner = BackupJobs(service(tmp_path))
    key = runner.initialize_key()
    assert len(key) > 32
    with pytest.raises(BackupError):
        runner.initialize_key()
    assert key not in json.dumps(runner.status())
    assert runner.status()["portable_enabled"]


def test_missing_manifest_is_not_reported_as_verified(tmp_path):
    svc = service(tmp_path)
    svc.m.exe = lambda name: name
    svc.m._run = lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr="")
    svc.dir.mkdir(exist_ok=True)
    dump = svc.dir / "orphan.dump"
    dump.write_bytes(b"archive")
    assert any("manifest" in error for error in svc.verify_backup(dump))


def test_new_file_storage_category_blocks_portable_completeness(tmp_path):
    paths = service(tmp_path).m.s.paths
    classify_storage(paths)
    (paths.data / "new-customer-documents").mkdir()
    with pytest.raises(BackupError, match="file-backed"):
        classify_storage(paths)


def test_scheduled_pass_does_not_overlap_an_owner_job(tmp_path):
    runner = BackupJobs(service(tmp_path))
    runner.lock.acquire()
    try:
        assert runner.backup_if_due() is None
        assert runner.status()["busy"]
    finally:
        runner.lock.release()


def test_retention_preserves_a_verified_keeper_when_newest_is_corrupt(tmp_path):
    from tests.test_desktop_backup_migrate import _svc, _fake_backup, T0
    from app.desktop.backup import RetentionPolicy
    from datetime import timedelta
    svc = _svc(tmp_path)
    good = _fake_backup(svc, T0, "scheduled")
    corrupt = _fake_backup(svc, T0 + timedelta(days=1), "scheduled")
    corrupt.file.write_bytes(b"damaged")
    svc.apply_retention(RetentionPolicy(keep_scheduled=0))
    assert good.file.exists()


def test_future_timestamp_cannot_suppress_backup_indefinitely(tmp_path, monkeypatch):
    from tests.test_desktop_backup_migrate import _svc, _fake_backup, T0
    from datetime import timedelta
    svc = _svc(tmp_path)
    _fake_backup(svc, T0 + timedelta(days=365), "manual")
    made = []
    monkeypatch.setattr(svc, "create_backup", lambda reason, now=None: made.append(reason) or SimpleNamespace(path="new"))
    monkeypatch.setattr(svc, "apply_retention", lambda: [])
    assert svc.backup_if_due(now=T0).path == "new" and made == ["scheduled"]


@pytest.mark.parametrize("failure", [None, "connected_writer", "sync_writer", "swap_failure"])
def test_supervisor_quiesces_writers_and_failed_recovery_stays_paused(tmp_path, monkeypatch, failure):
    from app.desktop.supervisor import Supervisor, ServerHandle
    from app import main
    svc = service(tmp_path)
    events = []
    info = SimpleNamespace(file=tmp_path / "backup.dump")
    runner = BackupJobs(svc)
    job = {"id": "b" * 32, "type": "restore", "state": "queued", "backup_id": "point"}
    runner.restore_request = job
    runner.maintenance = True
    runner.lock.acquire()
    runner.resolve = lambda backup_id: info
    def restore(path, **kwargs):
        events.append("restore")
        if failure == "swap_failure":
            raise BackupError("swap refused")
        return SimpleNamespace(previous_database="medverse_before_restore_test")
    monkeypatch.setattr(svc, "restore_to_live", restore)
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, *args): events.append("connections.check")
        def fetchone(self): return [1 if failure == "connected_writer" else 0]
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def cursor(self): return Cursor()
        def close(self): pass
    svc.m.connect = lambda *a, **kw: Connection()
    svc.m.database_url = lambda: "sqlite://"
    supervisor = Supervisor(runtime.SINGLE, svc.m.s.paths)
    supervisor.manager = svc.m
    supervisor.scheduler = SimpleNamespace(stop=lambda timeout: events.append("scheduler.stop"), start=lambda: events.append("scheduler.start"))
    alive = [True]
    def stop(timeout): events.append("server.stop"); alive[0] = False
    supervisor.server = ServerHandle(is_alive=lambda: alive[0], is_started=lambda: True, stop=stop, error=lambda: None)
    def build():
        events.append("server.build")
        alive[0] = True
        return ServerHandle(is_alive=lambda: True, is_started=lambda: True, stop=lambda timeout: None, error=lambda: None)
    monkeypatch.setattr(supervisor, "build_server", build)
    monkeypatch.setattr(supervisor, "_wait_started", lambda: True)
    monkeypatch.setattr(supervisor, "dispose_engine", lambda: events.append("connections.dispose"))
    monkeypatch.setattr(supervisor, "prepare_database", lambda: events.append("migrate"))
    monkeypatch.setattr(supervisor, "start_background_jobs", lambda: events.append("worker.start"))
    monkeypatch.setattr(main.app.state, "sync_ensure", None, raising=False)
    monkeypatch.setattr(main.app.state, "sync_thread", SimpleNamespace(is_alive=lambda: failure == "sync_writer"), raising=False)
    supervisor._restore(runner)
    saved = read_json(runner.directory / (job["id"] + ".json"))
    assert not runner.lock.locked()
    if failure:
        assert runner.maintenance and saved["state"] == "failed"
        assert "worker.start" not in events and "scheduler.start" not in events
        if failure != "swap_failure":
            assert "restore" not in events
    else:
        assert not runner.maintenance and saved["state"] == "succeeded"
        assert events.index("server.stop") < events.index("connections.dispose") < events.index("restore") < events.index("migrate") < events.index("worker.start")


def test_removable_destination_rejects_browser_paths_and_probes_service_access(tmp_path, monkeypatch):
    from app.desktop import backup_jobs
    destination = tmp_path / "USB" / "MediverseBackups"
    destination.parent.mkdir()
    runner = BackupJobs(service(tmp_path))
    monkeypatch.setattr(backup_jobs, "removable_destinations", lambda: [{"id": "E-123", "label": "USB E:", "path": str(destination)}])
    with pytest.raises(BackupError):
        runner.select_destination("C:\\Windows\\System32")
    runner.select_destination("E-123")
    assert read_json(runner.settings_file)["external_directory"] == str(destination)
    assert read_json(runner.settings_file)["volume_id"] == "E-123"
    assert not list(destination.glob(".mediverse-probe-*"))


@pytest.fixture
def owner_backup_api(client, monkeypatch, tmp_path):
    from app.main import app
    from app.desktop import backup_router
    saved = list(app.router.routes)
    runner = BackupJobs(service(tmp_path))
    monkeypatch.setattr(backup_router, "current", lambda: runner)
    app.include_router(backup_router.router)
    yield client, runner
    app.router.routes[:] = saved


def test_backup_api_is_not_registered_in_cloud(client):
    assert client.get("/api/desktop-backups/status").status_code == 404


def test_full_backup_denies_shared_installation_owners(owner_backup_api, make_tenant):
    from tests.test_client_sales import _login
    client, runner = owner_backup_api
    make_tenant("A", "ownerA")
    make_tenant("B", "ownerB")
    _login(client)
    assert client.get("/api/desktop-backups/status").status_code == 403


def test_recovery_key_requires_owner_password_and_is_uncacheable(owner_backup_api, make_tenant):
    from tests.test_client_sales import _login
    client, runner = owner_backup_api
    make_tenant()
    assert client.get("/api/desktop-backups/status").status_code == 403
    _login(client)
    assert client.post("/api/desktop-backups/recovery-key", json={"password": "wrong"}).status_code == 403
    response = client.post("/api/desktop-backups/recovery-key", json={"password": "correct-horse-battery"})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["key"] not in client.get("/api/desktop-backups/status").text


@pytest.mark.parametrize("scope", ["empty", "foreign", "shared"])
def test_owner_cannot_view_download_or_restore_other_installations_points(owner_backup_api, make_tenant, tmp_path, scope):
    from tests.test_client_sales import _login
    client, runner = owner_backup_api
    tenant, _ = make_tenant()
    shops = [] if scope == "empty" else [{"id": 999, "code": "CL-OTHER", "name": "Other shop"}]
    if scope == "shared":
        shops.append({"id": tenant.id, "code": tenant.client_code, "name": tenant.shop_name})
    info = SimpleNamespace(file=tmp_path / "not-owned.dump", shops=shops)
    runner.service.list_backups = lambda: [info]
    atomic_json(runner.service.m.s.paths.data / "run" / "backup-status.json", {"state": "succeeded", "last_success": "2026-12-21T00:00:00+00:00"})
    _login(client)
    assert client.get("/api/desktop-backups").json()["backups"] == []
    assert client.get("/api/desktop-backups/status").json()["overdue"]
    assert client.get("/api/desktop-backups/not-owned/portable").status_code == 403
    response = client.post("/api/desktop-backups/restore", json={"backup_id": "not-owned", "password": "correct-horse-battery", "confirmation": "RESTORE not-owned"})
    assert response.status_code == 403 and not runner.maintenance and runner.thread is None


@pytest.mark.skipif(not os.environ.get("MEDVERSE_TEST_PG_BIN"), reason="Requires isolated real PostgreSQL")
def test_full_catalog_content_bundle_and_fresh_cluster_recovery(tmp_path, monkeypatch):
    from tests.test_desktop_pg_real import _free_port, _seed
    from app.desktop.pg_manager import PgSettings, PostgresManager
    from app.desktop.migrate import prepare_database
    from app.desktop.backup_inventory import inventory
    from app.desktop.backup import _sha256
    managers = []
    try:
        for name in ("original", "replacement"):
            paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / name)})
            paths.ensure()
            paths.secret_key_file.write_text(secrets.token_hex(32))
            manager = PostgresManager(PgSettings.from_environment({"MEDVERSE_HOME": str(paths.root), "MEDVERSE_PG_BIN": os.environ["MEDVERSE_TEST_PG_BIN"], "MEDVERSE_PG_PORT": str(_free_port())}))
            managers.append(manager)
            prepare_database(manager, BackupService(manager))
        original, replacement = managers
        _seed(original)
        conn = original.connect()
        with conn, conn.cursor() as cur:
            cur.execute("CREATE TABLE recovery_new_module (id bigserial PRIMARY KEY, payload jsonb NOT NULL, amount numeric(18,4), bytes bytea)")
            cur.execute("INSERT INTO recovery_new_module(payload, amount, bytes) VALUES (%s::jsonb, %s, %s)", ('{"note":"new feature automatically covered"}', "123.4500", b"attachment"))
        conn.close()
        svc = BackupService(original)
        info = svc.create_backup("manual")
        assert len(info.inventory["tables"]) > 16 and "public.recovery_new_module" in info.inventory["tables"]
        assert svc.restore_drill(info.file).report.ok
        # Same row counts but changed values must fail verification.
        restored = svc.restore_to_new_database(info.file)
        conn = original.connect(restored.database)
        with conn, conn.cursor() as cur:
            cur.execute("UPDATE recovery_new_module SET amount=999")
        conn.close()
        checked = svc.check_integrity(restored.database, expected_inventory=info.inventory)
        assert not checked.ok and any("content" in error for error in checked.problems)
        original.drop_database(restored.database)
        key = new_key()
        bundle = create_bundle(svc, info, key)
        external = tmp_path / "external-drive"
        external.mkdir()
        copy_verified(bundle, external)
        unpacked = tmp_path / "unpacked"
        unpack_bundle(external / bundle.name, key, unpacked)
        assert _sha256(unpacked / "database.dump") == info.sha256
        fresh = BackupService(replacement)
        result = fresh.restore_to_live(unpacked / "database.dump")
        assert result.report.ok
        conn = replacement.connect()
        with conn, conn.cursor() as cur:
            assert inventory(cur) == info.inventory
        conn.close()
        assert result.previous_database and replacement.database_exists(result.previous_database)
        # Exercise the shipped support CLI as well: restore app identity while
        # retaining the replacement cluster's own credentials and durable result.
        from app.desktop import cli
        key_file = tmp_path / "separate-recovery-key.txt"
        key_file.write_text(key, encoding="ascii")
        old_db_key = replacement.s.paths.config.joinpath("db.key").read_bytes()
        monkeypatch.setenv("DEPLOY_MODE", "single")
        monkeypatch.setenv("MEDVERSE_HOME", str(replacement.s.paths.root))
        monkeypatch.setenv("MEDVERSE_PG_PORT", str(replacement.s.port))
        args = cli._build_parser().parse_args(["--pg-bin", os.environ["MEDVERSE_TEST_PG_BIN"], "recover-bundle", "--file", str(external / bundle.name), "--key-file", str(key_file), "--yes"])
        assert cli.run(args) == 0
        assert replacement.s.paths.secret_key_file.read_bytes() == original.s.paths.secret_key_file.read_bytes()
        assert replacement.s.paths.config.joinpath("db.key").read_bytes() == old_db_key
        records = [read_json(p) for p in (replacement.s.paths.data / "run" / "backup-jobs").glob("*.json")]
        assert any(j.get("type") == "restore" and j.get("state") == "succeeded" for j in records)
    finally:
        for manager in managers:
            manager.stop(mode="immediate")
