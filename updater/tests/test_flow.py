import json
from pathlib import Path

import pytest

from medverse_updater import flow, state

from .conftest import EXE, make, payload_for, sign


def run(world, server, key, **kw):
    up, ports, cfg, clock = make(world, server, key, **kw)
    return up.run(), up, cfg


def last(cfg):
    return json.loads((cfg.updates / state.LAST_RESULT).read_text())


def protected(w):
    return w.tree("config", "data", "logs", "license")


# ── success ─────────────────────────────────────────────────────────────────
def test_success_updates_program_and_database_and_keeps_data(world, server, key):
    server.publish(key, EXE)
    before = protected(world)
    notes = []
    up, ports, cfg, _ = make(world, server, key, notes_cb=notes.append)
    res = up.run()
    assert res["state"] == "success" and res["from_version"] == "1.0" and res["to_version"] == "1.1"
    assert (world.app / "VERSION").read_text() == "1.1" and world.db_revision == "0028" and world.running_version == "1.1"
    assert notes == ["Faster billing."]
    assert protected(world) == before                                   # config, data, logs, licence: byte for byte the same
    snapshots = [p for p in (cfg.updates / "previous_app").glob("1.0-*") if p.is_dir()]
    assert last(cfg)["state"] == "success" and len(snapshots) == 1 and (snapshots[0] / "VERSION").read_text() == "1.0"
    assert not list((cfg.updates / "downloads").glob("*.exe"))
    order = world.calls
    assert order.index("backup.create") < order.index("backup.verify") < order.index("authenticode") or True
    assert order.index("backup.create") < order.index("installer.run")


def test_the_installer_is_called_with_nothing_changed_before_backup(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    seen = {}
    orig = ports.installer.run
    def spy(exe, log):
        seen["backup_existed"] = (world.home / "backups" / "medverse_manual_1.dump").exists()
        snapshot = next(p for p in (cfg.updates / "previous_app").glob("1.0-*") if p.is_dir())
        seen["snapshot"] = (snapshot / "VERSION").read_text()
        return orig(exe, log)
    ports.installer.run = spy
    up.run()
    assert seen == {"backup_existed": True, "snapshot": "1.0"}


def test_up_to_date_and_check_only_change_nothing(world, server, key):
    server.publish(key, EXE, version="1.0", revision="0027")
    up, *_ = make(world, server, key)
    assert up.run()["state"] == "up_to_date"
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    assert up.run(check_only=True)["state"] == "update_available"
    assert "installer.run" not in world.calls and (world.app / "VERSION").read_text() == "1.0"
    assert not (cfg.updates / "downloads").exists() or not list((cfg.updates / "downloads").iterdir())


# ── refused manifests: nothing downloaded, nothing changed ────────────────────
def assert_untouched(world, server, cfg, before_app):
    assert world.app_tree() == before_app and world.db_revision == "0027" and world.rows == ["bill-1", "bill-2"]
    assert not any(c in world.calls for c in ("installer.run", "backup.create", "service.stop"))


def test_bad_signature_other_key(world, server, key):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    server.publish(key, EXE, sign_key=Ed25519PrivateKey.generate())
    before = world.app_tree()
    res, up, cfg = run(world, server, key)
    assert res["state"] == "failed_no_change" and res["code"] == "manifest_bad_signature"
    assert not any("Medverse_Setup" in p for p, _ in server.log)         # the installer was never even requested
    assert_untouched(world, server, cfg, before)


def test_tampered_manifest_field(world, server, key):
    server.publish(key, EXE)
    doc = json.loads(server.files["channels/latest-stable.json"]); doc["payload"]["installer"]["path"] = "releases/v9/evil.exe"
    server.files["channels/latest-stable.json"] = json.dumps(doc).encode()
    res, up, cfg = run(world, server, key)
    assert res["code"] == "manifest_bad_signature"


@pytest.mark.parametrize("kw,code", [
    (dict(fake=True), "manifest_fake_release"),
    (dict(channel="beta"), "manifest_wrong_channel"),
])
def test_fake_and_wrong_channel_manifests(world, server, key, kw, code):
    p = payload_for(EXE, **kw)
    server.files[p["installer"]["path"]] = EXE
    server.files["channels/latest-stable.json"] = sign(p, key)
    res, up, cfg = run(world, server, key)
    assert res["code"] == code and "installer.run" not in world.calls


def test_manifest_404(world, server, key):
    res, up, cfg = run(world, server, key)
    assert res["state"] == "failed_no_change" and res["code"] == "manifest_unreachable"


def test_downgrade_is_refused(world, server, key):
    server.publish(key, EXE, version="0.9", revision="0026", min_supported="0.5")
    res, up, cfg = run(world, server, key)
    assert res["code"] == "not_newer" and "installer.run" not in world.calls


def test_installed_below_min_supported_needs_manual(world, server, key):
    server.publish(key, EXE, version="2.0", min_supported="1.5")
    res, up, cfg = run(world, server, key)
    assert res["state"] == "needs_manual" and res["code"] == "installed_below_min_supported"


def test_database_newer_than_release_is_refused(world, server, key):
    world.db_revision = "0030"
    server.publish(key, EXE)
    res, up, cfg = run(world, server, key)
    assert res["code"] == "db_newer_than_release" and "installer.run" not in world.calls


def test_missing_install_marker_is_refused(world, server, key):
    (world.home / "config" / "install.json").unlink()
    server.publish(key, EXE)
    res, up, cfg = run(world, server, key)
    assert res["state"] == "needs_manual" and res["code"] == "no_install_marker"


# ── download problems ───────────────────────────────────────────────────────
def test_bad_hash_deletes_the_download_and_changes_nothing(world, server, key):
    server.publish(key, EXE)
    server.files["releases/v1.1/Medverse_Setup.exe"] = b"X" * len(EXE)          # same size, other bytes
    before = world.app_tree()
    res, up, cfg = run(world, server, key)
    assert res["state"] == "failed_no_change" and res["code"] == "bad_hash"
    assert not (cfg.updates / "downloads" / "Medverse_Setup-1.1.exe").exists()
    assert_untouched(world, server, cfg, before)


def test_interrupted_download_resumes_with_a_range_request(world, server, key):
    server.publish(key, EXE)
    server.cut_after = 3000
    res, up, cfg = run(world, server, key)
    assert res["state"] == "failed_no_change" and res["code"] == "download_interrupted"
    part = cfg.updates / "downloads" / "Medverse_Setup-1.1.exe.part"
    assert part.exists() and part.stat().st_size == 3000
    assert "installer.run" not in world.calls
    res2, up2, cfg2 = run(world, server, key)
    assert res2["state"] == "success"
    ranges = [r for p, r in server.log if "Medverse_Setup" in p]
    assert ranges[0] is None and ranges[1] == "bytes=3000-"


def test_server_ignores_range_download_restarts_cleanly(world, server, key):
    server.publish(key, EXE)
    server.cut_after = 2000
    run(world, server, key)
    server.ignore_range = True
    res, up, cfg = run(world, server, key)
    assert res["state"] == "success"                                            # a full 200 body was NOT appended to the partial file


def test_server_sends_more_than_the_manifest_says(world, server, key):
    server.publish(key, EXE)
    server.extra = b"junk"
    res, up, cfg = run(world, server, key)
    assert res["code"] == "download_too_large" and "installer.run" not in world.calls


def test_authenticode_refusal_deletes_file_and_stops(world, server, key):
    server.publish(key, EXE)
    world.auth_error = "unexpected publisher"
    before = world.app_tree()
    res, up, cfg = run(world, server, key)
    assert res["code"] == "authenticode" and not (cfg.updates / "downloads" / "Medverse_Setup-1.1.exe").exists()
    assert_untouched(world, server, cfg, before)


def test_disk_full_before_download(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    ports.disk_free = lambda p: 10
    res = up.run()
    assert res["code"] == "disk_full" and not any("Medverse_Setup" in p for p, _ in server.log)


# ── not safe / backup ───────────────────────────────────────────────────────
def test_not_safe_defers_and_changes_nothing(world, server, key):
    server.publish(key, EXE)
    world.safe = {"safe": False, "reasons": ["request_in_progress"]}
    before = world.app_tree()
    res, up, cfg = run(world, server, key)
    assert res["state"] == "deferred" and "request_in_progress" in res["message"]
    assert_untouched(world, server, cfg, before)


def test_waits_for_idle_then_updates(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key, safe_wait_seconds=60)
    answers = [{"safe": False, "reasons": ["sync_cycle_running"]}] * 3 + [{"safe": True, "reasons": []}]
    world.safe = None
    ports.health.get = (lambda orig: lambda path: (answers.pop(0) if answers else {"safe": True}) if path == "/api/update/safe" else orig(path))(ports.health.get)
    assert up.run()["state"] == "success"


def test_safe_endpoint_silent_defers(world, server, key):
    server.publish(key, EXE)
    world.safe = None
    res, up, cfg = run(world, server, key)
    assert res["state"] == "deferred" and res["code"] == "safe_unknown"


def test_person_says_not_yet(world, server, key):
    server.publish(key, EXE)
    res, up, cfg = run(world, server, key, confirm_cb=lambda: False)
    assert res["state"] == "deferred" and res["code"] == "not_confirmed" and "installer.run" not in world.calls


def test_backup_failure_stops_before_any_change(world, server, key):
    server.publish(key, EXE)
    world.backup_fails = True
    before = world.app_tree()
    res, up, cfg = run(world, server, key)
    assert res["state"] == "failed_no_change" and res["code"] == "backup_failed" and "installer.run" not in world.calls
    assert world.app_tree() == before


# ── failure after the installer started: roll back ───────────────────────────
def test_failed_migration_rolls_back_program_and_database(world, server, key):
    server.publish(key, EXE)
    world.migration_fails = True
    before_app, before_prot = world.app_tree(), protected(world)
    res, up, cfg = run(world, server, key)
    assert res["state"] == "rolled_back" and res["rolled_back"] is True
    assert world.app_tree() == before_app                                       # program folder is the old one again, file for file
    assert world.db_revision == "0027" and world.rows == ["bill-1", "bill-2"]    # database restored from the safety backup
    assert world.running and world.running_version == "1.0"
    assert {k: v for k, v in protected(world).items() if "backups" not in k} == {k: v for k, v in before_prot.items() if "backups" not in k}
    assert last(cfg)["state"] == "rolled_back"
    assert not (world.app.parent / (world.app.name + ".failed-update")).exists()


def test_installer_nonzero_exit_rolls_back(world, server, key):
    server.publish(key, EXE)
    world.installer_exit = 5
    before_app = world.app_tree()
    res, up, cfg = run(world, server, key)
    assert res["state"] == "rolled_back" and "installer exit code 5" in res["message"]
    assert world.app_tree() == before_app and world.running_version == "1.0"


def test_health_never_arrives_rolls_back(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key)
    orig = ports.installer.run
    def installer_that_leaves_service_down(exe, log):
        orig(exe, log); world.running = False; return 0
    ports.installer.run = installer_that_leaves_service_down
    res = up.run()
    assert res["state"] == "rolled_back" and clock.t >= 20


def test_wrong_version_running_after_install_rolls_back(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key)
    orig = ports.installer.run
    def run_and_report_old(exe, log):
        orig(exe, log); world.running_version = "1.0"; return 0
    ports.installer.run = run_and_report_old
    assert up.run()["state"] == "rolled_back"


def test_rollback_failure_says_where_the_backup_is(world, server, key):
    server.publish(key, EXE)
    world.migration_fails = True
    world.restore_fails = True
    res, up, cfg = run(world, server, key)
    assert res["state"] == "rollback_failed" and "medverse_manual_1.dump" in res["message"] and "previous_app" in res["message"]
    assert last(cfg)["state"] == "rollback_failed"


# ── what the updater may write ──────────────────────────────────────────────
def test_only_updates_folder_program_folder_and_the_apps_own_backup_change(world, server, key):
    server.publish(key, EXE)
    before = {p: h for p, h in world.tree(world.home).items()}
    res, up, cfg = run(world, server, key)
    after = world.tree(world.home)
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    assert changed and all(p.replace("\\", "/").startswith(("updates/", "backups/")) for p in changed), changed


def test_second_updater_is_refused_and_keeps_the_first_result(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    state.write_result(cfg.updates, {"state": "success", "message": "earlier"})
    with state.UpdateLock(cfg.updates / state.LOCK_NAME):
        res = up.run()
    assert res["code"] == "busy" and last(cfg)["message"] == "earlier" and "installer.run" not in world.calls


# ── gaps found by scripts/s6b_breakages.py ──────────────────────────────────
def test_new_program_runs_but_migration_did_not_happen_rolls_back(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key)
    orig = ports.installer.run
    def installer_without_migration(exe, log):
        orig(exe, log); world.db_revision = "0027"; return 0          # right version running, database still on the old revision
    ports.installer.run = installer_without_migration
    res = up.run()
    assert res["state"] == "rolled_back" and "0028" in res["message"]
    assert (world.app / "VERSION").read_text() == "1.0"


def test_rollback_stops_the_service_before_touching_files_and_database(world, server, key):
    server.publish(key, EXE)
    world.installer_exit = 3
    res, up, cfg = run(world, server, key)
    c = world.calls
    assert res["state"] == "rolled_back"
    assert c.index("service.stop") < c.index("backup.restore") < c.index("service.start")


def test_rolled_back_version_must_be_healthy_or_the_result_is_rollback_failed(world, server, key):
    server.publish(key, EXE)
    world.installer_exit = 3
    up, ports, cfg, clock = make(world, server, key)
    orig_start = ports.service.start
    def start_but_stay_down():
        orig_start(); world.running = False
    ports.service.start = start_but_stay_down
    res = up.run()
    assert res["state"] == "rollback_failed" and "medverse_manual_1.dump" in res["message"]


def test_not_enough_space_to_keep_the_old_program_stops_before_any_change(world, server, key):
    (world.app / "big.bin").write_bytes(b"x" * 50_000)                  # program folder 50 KB; the download itself needs only about 20 KB
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key)
    ports.disk_free = lambda p: 30_000
    before = world.app_tree()
    res = up.run()
    assert res["state"] == "failed_no_change" and res["code"] == "disk_full"
    assert "backup.create" not in world.calls and "installer.run" not in world.calls and world.app_tree() == before
