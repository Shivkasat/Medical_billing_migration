"""S6c: the updater as a packaged program. Self-replacement (copy to updates\\runner and exit), updater.json written by the installer,
updates\\available.json written by `check`, health settings. Windows behaviour (a locked exe) is Test 23; here a /proc scan stands in for it."""
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization

from medverse_updater import __main__ as cli
from medverse_updater import flow, installcfg, selfcopy, state

from .conftest import EXE, World, make, pub_raw

THUMB = "AB" * 20


@pytest.fixture(autouse=True)
def fake_pc_security(monkeypatch):
    # These fixtures model an installed PC without touching real Windows ACLs.
    # Native boundary refusal/ACL cases live in test_windows_security.py.
    monkeypatch.setattr(cli, 'execution_boundary', lambda *a: nullcontext())
    monkeypatch.setattr(cli, 'trusted_file', lambda *a: nullcontext())
    monkeypatch.setattr(cli, 'check_tree', lambda *a: None)
    monkeypatch.setattr(cli, 'protect_policy_files', lambda *a: None)


# ── a fake PC with an installed updater folder ───────────────────────────────
class Pc:
    def __init__(self, tmp: Path, key):
        self.w = World(tmp)
        self.home, self.app = self.w.home, self.w.app
        self.updater = self.app / "updater"
        (self.updater / "sub").mkdir(parents=True)
        (self.updater / "medverse_updater.exe").write_bytes(b"MZ updater v1 " * 50)
        (self.updater / "python312.dll").write_bytes(b"dll " * 400)
        (self.updater / "sub" / "x.pyd").write_bytes(b"pyd")
        pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        import base64
        (self.updater / "update_public_keys.json").write_text(json.dumps(
            {"schema": 1, "purpose": "update", "keys": [{"kid": "upd-t", "alg": "Ed25519", "public_key_b64": base64.b64encode(pub).decode(), "status": "active"}]}))
        self.exe = self.updater / "medverse_updater.exe"
        (self.home / "config" / "updater.json").write_text(json.dumps(
            {"base_url": "https://downloads.example.com", "channel": "stable", "app_dir": str(self.app), "service_name": "Medverse", "trusted_thumbprints": [THUMB]}))


@pytest.fixture()
def pc(tmp_path, key):
    return Pc(tmp_path, key)


class Spy:
    """Replaces Popen: records the call, never starts anything."""
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, cmd, **kw):
        if self.fail:
            raise OSError("access denied")
        self.calls.append((cmd, kw))
        return type("P", (), {"wait": lambda s: pytest.fail("stage 1 must not wait for the copy")})()


class NoUpdater:
    def __init__(self, *a, **k):
        pytest.fail("stage 1 must not start the update in place")


@pytest.fixture(autouse=True)
def keep_cwd(tmp_path):
    old = os.getcwd()
    yield
    os.chdir(old)


# ── should_relaunch ──────────────────────────────────────────────────────────
def test_relaunch_only_from_inside_the_program_folder(pc, tmp_path):
    assert selfcopy.should_relaunch(pc.exe, pc.app, from_runner=False)
    assert not selfcopy.should_relaunch(pc.exe, pc.app, from_runner=True)                          # loop guard
    assert not selfcopy.should_relaunch(tmp_path / "py" / "python.exe", pc.app, from_runner=False)  # python -m medverse_updater
    assert not selfcopy.should_relaunch(pc.home / "updates" / "runner" / "1-2" / "medverse_updater.exe", pc.app, from_runner=False)
    sibling = pc.app.with_name(pc.app.name + "2") / "updater" / "medverse_updater.exe"              # 'Medverse2' is not inside 'Medverse'
    assert not selfcopy.should_relaunch(sibling, pc.app, from_runner=False)


def test_own_exe_is_the_compiled_program_or_argv0(tmp_path):
    entry = tmp_path / "__main__.py"
    updater = tmp_path / "medverse_updater.exe"
    interpreter = tmp_path / "python.exe"
    assert selfcopy.own_exe(argv0=str(entry), executable=str(updater)) == updater
    assert selfcopy.own_exe(argv0=str(entry), executable=str(interpreter)) == entry


# ── the copy ─────────────────────────────────────────────────────────────────
def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


def test_runner_copy_is_complete_and_outside_the_program_folder(pc):
    root = pc.home / "updates" / "runner"
    dest = selfcopy.make_runner_copy(pc.updater, root, pid=7, clock=lambda: 100)
    assert dest == root / "100-7" and tree(dest) == tree(pc.updater)
    assert not selfcopy.is_within(dest, pc.app)


def test_old_runner_copies_are_removed_when_a_new_one_is_made(pc):
    root = pc.home / "updates" / "runner"
    (root / "1-1").mkdir(parents=True); (root / "1-1" / "old.exe").write_bytes(b"x")
    dest = selfcopy.make_runner_copy(pc.updater, root, pid=2, clock=lambda: 5)
    assert [p.name for p in root.iterdir()] == [dest.name]


def test_missing_updater_folder_is_an_error(pc):
    with pytest.raises(selfcopy.RunnerError):
        selfcopy.make_runner_copy(pc.app / "nope", pc.home / "updates" / "runner")


def test_short_copy_is_detected_and_removed(pc, monkeypatch):
    real = shutil.copytree
    def short(src, dst, *a, **k):
        monkeypatch.setattr(selfcopy.shutil, "copytree", real)       # copytree calls itself for sub folders: only the top call may lose a file
        r = real(src, dst, *a, **k); (Path(dst) / "python312.dll").unlink(); return r
    monkeypatch.setattr(selfcopy.shutil, "copytree", short)
    root = pc.home / "updates" / "runner"
    with pytest.raises(selfcopy.RunnerError):
        selfcopy.make_runner_copy(pc.updater, root, pid=1, clock=lambda: 1)
    assert not list(root.iterdir())


def test_spawn_does_not_wait_and_uses_the_copy(pc):
    spy = Spy()
    selfcopy.spawn_runner(pc.home / "r", ["apply", "--from-runner"], pc.home / "updates", popen=spy)
    cmd, kw = spy.calls[0]
    assert cmd == [str(pc.home / "r" / "medverse_updater.exe"), "apply", "--from-runner"] and kw["cwd"] == str(pc.home / "updates")


def test_spawn_failure_removes_the_copy(pc):
    d = pc.home / "r"; d.mkdir()
    with pytest.raises(selfcopy.RunnerError):
        selfcopy.spawn_runner(d, ["apply"], pc.home / "updates", popen=Spy(fail=True))
    assert not d.exists()


# ── the command line ─────────────────────────────────────────────────────────
@pytest.fixture()
def in_place(pc, monkeypatch):
    """The program runs from {app}\\updater\\ (as the Start menu starts it)."""
    monkeypatch.setattr(selfcopy, "own_exe", lambda *a, **k: pc.exe)
    return pc


def test_apply_from_the_program_folder_relaunches_and_does_not_update(in_place, monkeypatch, capsys):
    monkeypatch.setattr(cli, "Updater", NoUpdater)
    spy = Spy()
    before = tree(in_place.home / "config")
    rc = cli.main(["apply", "--home", str(in_place.home), "--yes"], popen=spy, pid=11)
    assert rc == 0 and len(spy.calls) == 1
    cmd, kw = spy.calls[0]
    runner = Path(cmd[0])
    assert runner.name == "medverse_updater.exe" and selfcopy.is_within(runner, in_place.home / "updates" / "runner") and not selfcopy.is_within(runner, in_place.app)
    assert cmd[1:] == ["apply", "--home", str(in_place.home), "--yes", "--from-runner"]
    assert kw["cwd"] == str(in_place.home / "updates")
    assert tree(runner.parent) == tree(in_place.updater)                                     # the whole folder, keys file included
    assert tree(in_place.home / "config") == before and "separate window" in capsys.readouterr().out
    assert "installer.run" not in in_place.w.calls and "backup.create" not in in_place.w.calls


class FakeUp:
    runs = []
    def __init__(self, cfg, ports, **kw): self.cfg = cfg
    def run(self, check_only=False):
        FakeUp.runs.append((check_only, os.getcwd()))
        return {"state": "success", "message": "ok", "to_version": "1.1"}


def test_the_copy_runs_the_update_with_its_working_folder_outside_the_program_folder(in_place, monkeypatch):
    FakeUp.runs = []
    monkeypatch.setattr(cli, "Updater", FakeUp)
    in_place.home.joinpath("updates").mkdir()
    os.chdir(in_place.updater)                                                                # started with the program folder as working folder
    rc = cli.main(["apply", "--home", str(in_place.home), "--yes", "--from-runner"], popen=Spy())
    assert rc == 0 and FakeUp.runs == [(False, str(in_place.home / "updates"))]
    assert not selfcopy.is_within(Path(os.getcwd()), in_place.app)


def test_loop_guard_a_copy_never_starts_another_copy(in_place, monkeypatch):
    FakeUp.runs = []
    monkeypatch.setattr(cli, "Updater", FakeUp)
    spy = Spy()
    cli.main(["apply", "--home", str(in_place.home), "--yes", "--from-runner"], popen=spy)    # own_exe is still inside the program folder
    assert spy.calls == [] and len(FakeUp.runs) == 1


def test_copy_failure_stops_with_nothing_changed_and_never_updates_in_place(in_place, monkeypatch, capsys):
    monkeypatch.setattr(cli, "Updater", NoUpdater)
    monkeypatch.setattr(selfcopy, "make_runner_copy", lambda *a, **k: (_ for _ in ()).throw(selfcopy.RunnerError("disk full")))
    spy, before, app_before = Spy(), tree(in_place.home / "config"), tree(in_place.app)
    rc = cli.main(["apply", "--home", str(in_place.home), "--yes"], popen=spy)
    res = json.loads((in_place.home / "updates" / state.LAST_RESULT).read_text())
    assert rc == 1 and spy.calls == [] and res["state"] == "failed_no_change" and res["code"] == "runner_failed" and "disk full" in res["message"]
    assert tree(in_place.home / "config") == before and tree(in_place.app) == app_before


def test_spawn_failure_stops_with_nothing_changed(in_place, monkeypatch):
    monkeypatch.setattr(cli, "Updater", NoUpdater)
    rc = cli.main(["apply", "--home", str(in_place.home), "--yes"], popen=Spy(fail=True))
    res = json.loads((in_place.home / "updates" / state.LAST_RESULT).read_text())
    assert rc == 1 and res["code"] == "runner_failed" and not list((in_place.home / "updates" / "runner").iterdir())


def test_check_runs_in_place_a_schedule_must_not_leave_a_child_behind(in_place, monkeypatch):
    FakeUp.runs = []
    monkeypatch.setattr(cli, "Updater", FakeUp)
    spy = Spy()
    assert cli.main(["check", "--home", str(in_place.home)], popen=spy) == 0
    assert spy.calls == [] and FakeUp.runs == [(True, FakeUp.runs[0][1])]


def test_python_dash_m_is_not_relaunched(pc, monkeypatch, tmp_path):
    FakeUp.runs = []
    monkeypatch.setattr(cli, "Updater", FakeUp)
    monkeypatch.setattr(selfcopy, "own_exe", lambda *a, **k: tmp_path / "venv" / "python")
    (tmp_path / "venv").mkdir(); (tmp_path / "venv" / "update_public_keys.json").write_bytes((pc.updater / "update_public_keys.json").read_bytes())
    spy = Spy()
    assert cli.main(["apply", "--home", str(pc.home), "--yes"], popen=spy) == 0
    assert spy.calls == [] and len(FakeUp.runs) == 1


def test_update_command_asks_then_relaunches_apply_with_pause(in_place, monkeypatch):
    class Found:
        def __init__(self, *a, **k): pass
        def run(self, check_only=False):
            assert check_only
            return {"state": "update_available", "to_version": "1.1", "message": "Version 1.1 is available."}
    monkeypatch.setattr(cli, "Updater", Found)
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    spy = Spy()
    assert cli.main(["update", "--home", str(in_place.home), "--pause"], popen=spy, pid=3) == 0
    cmd, _ = spy.calls[0]
    assert cmd[1:] == ["apply", "--home", str(in_place.home), "--pause", "--from-runner"] and "--yes" not in cmd      # the 'all work saved?' question is still asked


def test_update_command_no_means_nothing_happens(in_place, monkeypatch):
    class Found:
        def __init__(self, *a, **k): pass
        def run(self, check_only=False): return {"state": "update_available", "to_version": "1.1", "message": "m"}
    monkeypatch.setattr(cli, "Updater", Found)
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    spy = Spy()
    assert cli.main(["update", "--home", str(in_place.home)], popen=spy) == 0 and spy.calls == []


def test_update_command_when_up_to_date_asks_nothing(in_place, monkeypatch):
    class Same:
        def __init__(self, *a, **k): pass
        def run(self, check_only=False): return {"state": "up_to_date", "message": "Medverse is up to date."}
    monkeypatch.setattr(cli, "Updater", Same)
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("no question when there is nothing to install"))
    assert cli.main(["update", "--home", str(in_place.home)], popen=Spy()) == 0


# ── keys, health settings ────────────────────────────────────────────────────
def test_public_keys_default_is_the_file_next_to_the_running_program(in_place, key, monkeypatch):
    cfg, _ = cli.build(in_place.home)
    assert cfg.keys == {"upd-t": pub_raw(key)}
    runner = selfcopy.make_runner_copy(in_place.updater, in_place.home / "updates" / "runner", pid=1, clock=lambda: 1)
    (runner / "update_public_keys.json").write_text(json.dumps({"schema": 1, "purpose": "update", "keys": []}))
    monkeypatch.setattr(selfcopy, "own_exe", lambda *a, **k: runner / "medverse_updater.exe")
    cfg2, _ = cli.build(in_place.home)
    assert cfg2.keys == {}                                                                    # the copy's own file is the one that is used, not the program folder's


def test_health_settings_come_from_updater_json_with_bounds(pc, monkeypatch):
    monkeypatch.setattr(selfcopy, "own_exe", lambda *a, **k: pc.exe)
    p = pc.home / "config" / "updater.json"
    doc = json.loads(p.read_text())
    cfg, _ = cli.build(pc.home)
    assert (cfg.health_timeout, cfg.health_interval) == (300.0, 2.0)
    p.write_text(json.dumps({**doc, "health_timeout_seconds": 600, "health_interval_seconds": 1.5}))
    cfg, _ = cli.build(pc.home)
    assert (cfg.health_timeout, cfg.health_interval) == (600.0, 1.5)
    for bad in ({"health_timeout_seconds": 5}, {"health_timeout_seconds": 99999}, {"health_interval_seconds": 0}, {"health_timeout_seconds": "300"}, {"health_timeout_seconds": True}):
        p.write_text(json.dumps({**doc, **bad}))
        with pytest.raises(SystemExit):
            cli.build(pc.home)


# ── updater.json written by the installer ────────────────────────────────────
def wc(home, **kw):
    args = dict(base_url="https://downloads.example.com", channel="stable", app_dir=r"C:\Program Files\Medverse", service_name="Medverse", thumbprints=THUMB)
    args.update(kw)
    return installcfg.write_config(home, **args)


def test_write_config_creates_the_file_once(tmp_path):
    what, path = wc(tmp_path, thumbprints=f"{THUMB.lower()} ; {'cd ' * 19}cd")
    doc = json.loads(path.read_text())
    assert what == "written" and doc == {"base_url": "https://downloads.example.com", "channel": "stable", "app_dir": r"C:\Program Files\Medverse",
                                         "service_name": "Medverse", "trusted_thumbprints": [THUMB, "CD" * 20]}
    assert not list((tmp_path / "config").glob("*.tmp"))


def test_an_existing_updater_json_is_never_touched_not_even_when_the_new_values_are_bad(tmp_path):
    p = tmp_path / "config" / "updater.json"; p.parent.mkdir(parents=True)
    owner_file = b'{"base_url": "https://other.example.org", "channel": "beta", "app_dir": "D:\\\\M", "trusted_thumbprints": ["' + b"EF" * 20 + b'"]}'
    p.write_bytes(owner_file)
    assert wc(tmp_path)[0] == "kept" and p.read_bytes() == owner_file
    assert wc(tmp_path, thumbprints="", base_url="http://x")[0] == "kept" and p.read_bytes() == owner_file
    p.write_bytes(b"not json at all")
    assert wc(tmp_path)[0] == "kept" and p.read_bytes() == b"not json at all"


@pytest.mark.parametrize("kw", [{"thumbprints": ""}, {"thumbprints": " ; "}, {"thumbprints": "ABC"}, {"thumbprints": THUMB + ";xyz"}, {"thumbprints": "G" * 40},
                                {"base_url": "http://downloads.example.com"}, {"base_url": "https://u:p@downloads.example.com"}, {"base_url": "https://h/x?y=1"},
                                {"base_url": ""}, {"base_url": "ftp://h"}, {"channel": "nightly"}, {"app_dir": " "}, {"service_name": "a b"}, {"service_name": ""}])
def test_write_config_refuses_bad_input_and_writes_nothing(tmp_path, kw):
    with pytest.raises(installcfg.ConfigError):
        wc(tmp_path, **kw)
    assert not (tmp_path / "config").exists()


def test_write_config_command_exit_codes(tmp_path, capsys):
    base = ["write-config", "--home", str(tmp_path), "--base-url", "https://d.example.com", "--app-dir", r"C:\M", "--thumbprints", THUMB]
    assert cli.main(base) == 0 and "written" in capsys.readouterr().out
    assert cli.main(base) == 0 and "kept" in capsys.readouterr().out
    other = tmp_path / "o"
    assert cli.main(["write-config", "--home", str(other), "--base-url", "https://d.example.com", "--app-dir", r"C:\M"]) == 1
    assert "REFUSED" in capsys.readouterr().err and not (other / "config").exists()


# ── updates\available.json ───────────────────────────────────────────────────
def avail(cfg):
    p = cfg.updates / state.AVAILABLE
    return json.loads(p.read_text()) if p.exists() else None


def test_check_writes_available_json_and_leaves_the_last_result_alone(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    state.write_result(cfg.updates, {"state": "rolled_back", "message": "earlier failure"})
    before = (cfg.updates / state.LAST_RESULT).read_bytes()
    assert up.run(check_only=True)["state"] == "update_available"
    a = avail(cfg)
    assert a["version"] == "1.1" and a["installed_version"] == "1.0" and a["channel"] == "stable" and a["notes"] == "Faster billing." and a["checked_at"]
    assert (cfg.updates / state.LAST_RESULT).read_bytes() == before


def test_up_to_date_removes_available_json(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    up.run(check_only=True); assert avail(cfg)
    server.publish(key, EXE, version="1.0", revision="0027")
    up, ports, cfg, _ = make(world, server, key)
    assert up.run(check_only=True)["state"] == "up_to_date" and avail(cfg) is None


def test_a_failed_check_keeps_the_known_available_update(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    up.run(check_only=True); first = avail(cfg)
    server.files.pop("channels/latest-stable.json")                                           # server unreachable / 404
    up, ports, cfg, _ = make(world, server, key)
    assert up.run(check_only=True)["state"] == "failed_no_change" and avail(cfg) == first


def test_a_rollback_keeps_the_available_update(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    up.run(check_only=True)
    world.migration_fails = True
    up, ports, cfg, _ = make(world, server, key)
    assert up.run()["state"] == "rolled_back" and avail(cfg)["version"] == "1.1"


def test_success_removes_available_json(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    up.run(check_only=True); assert avail(cfg)
    up, ports, cfg, _ = make(world, server, key)
    assert up.run()["state"] == "success" and avail(cfg) is None


def test_long_release_notes_are_cut_in_available_json(world, server, key):
    server.publish(key, EXE, notes="n" * 9000)
    up, ports, cfg, _ = make(world, server, key)
    up.run(check_only=True)
    assert len(avail(cfg)["notes"]) == state.NOTES_LIMIT


def test_check_writes_only_under_updates(world, server, key):
    server.publish(key, EXE)
    before = world.tree(world.home)
    up, ports, cfg, _ = make(world, server, key)
    up.run(check_only=True)
    after = world.tree(world.home)
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    assert changed and all(p.replace("\\", "/").startswith("updates/") for p in changed)


# ── self-replacement against a fake installer (real processes; /proc stands in for Windows' "file in use") ──
PROC = Path("/proc/self/cwd")
pytestmark_proc = pytest.mark.skipif(not PROC.exists(), reason="needs /proc (Linux); on Windows this is Test 23")


class SharingViolation(Exception):
    pass


def users_of(folder: Path, ignore_pid: int) -> list[str]:
    """Processes that hold something of `folder`: working folder, program image, an open file, a mapped file (what Windows would refuse to replace)."""
    found, folder = [], os.path.realpath(folder)
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) == ignore_pid:
            continue
        paths = []
        for link in ("cwd", "exe"):
            try:
                paths.append(os.readlink(p / link))
            except OSError:
                pass
        try:
            paths += [os.readlink(f) for f in (p / "fd").iterdir()]
        except OSError:
            pass
        try:
            paths += [line.split(None, 5)[5].strip() for line in (p / "maps").read_text().splitlines() if len(line.split(None, 5)) > 5]
        except OSError:
            pass
        if any(os.path.realpath(x) == folder or os.path.realpath(x).startswith(folder + os.sep) for x in paths if x.startswith("/")):
            found.append(p.name)
    return found


def fake_installer(app: Path) -> None:
    """Replaces {app}\\updater\\ like the Inno upgrade does; refuses (as Windows would) while a process still uses the folder."""
    busy = users_of(app / "updater", os.getpid())
    if busy:
        raise SharingViolation(f"{app / 'updater'} is in use by process(es) {busy}")
    shutil.rmtree(app / "updater")
    (app / "updater").mkdir()
    (app / "updater" / "medverse_updater.exe").write_bytes(b"MZ updater v2")


CHILD = """#!{python}
import json, os, sys, time
from pathlib import Path
me = Path(os.path.abspath(sys.argv[0]))
Path(sys.argv[sys.argv.index('--report') + 1] if '--report' in sys.argv else os.devnull).write_text(json.dumps({{'cwd': os.getcwd(), 'exe': str(me), 'argv': sys.argv[1:]}}))
go = Path(sys.argv[sys.argv.index('--go') + 1])
end = time.time() + 30
while not go.exists() and time.time() < end:
    time.sleep(0.05)
sys.exit(0)
"""


@pytest.mark.skipif(not PROC.exists(), reason="needs /proc (Linux); on Windows this is Test 23")
def test_fake_installer_can_replace_the_updater_folder_while_the_update_copy_is_alive(pc, monkeypatch, tmp_path):
    report, go = tmp_path / "report.json", tmp_path / "go"
    script = CHILD.format(python=sys.executable)
    pc.exe.write_text(script)
    pc.exe.chmod(pc.exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(selfcopy, "own_exe", lambda *a, **k: pc.exe)
    handles = []
    def real_popen(cmd, **kw):
        h = subprocess.Popen([*cmd, "--report", str(report), "--go", str(go)], **kw); handles.append(h); return h
    os.chdir(pc.updater)                                                                       # worst case: the Start menu left the program folder as working folder
    try:
        rc = cli.main(["apply", "--home", str(pc.home), "--yes"], popen=real_popen)
        os.chdir(tmp_path)                                                                      # (stage 1 is this test process; a real stage 1 has exited)
        assert rc == 0 and len(handles) == 1
        deadline = time.time() + 20
        while not report.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert handles[0].poll() is None, "the update copy must still be running while the installer replaces the program folder"
        info = json.loads(report.read_text())
        assert selfcopy.is_within(Path(info["cwd"]), pc.home / "updates") and not selfcopy.is_within(Path(info["cwd"]), pc.app)
        assert selfcopy.is_within(Path(info["exe"]), pc.home / "updates" / "runner") and "--from-runner" in info["argv"]
        fake_installer(pc.app)                                                                   # must not raise
        assert (pc.updater / "medverse_updater.exe").read_bytes() == b"MZ updater v2"
        assert handles[0].poll() is None and Path(info["exe"]).is_file()                         # the copy was not affected
    finally:
        go.write_text("go")
        for h in handles:
            h.wait(timeout=20)


@pytest.mark.skipif(not PROC.exists(), reason="needs /proc (Linux); on Windows this is Test 23")
def test_the_fake_installer_does_refuse_when_the_updater_runs_in_place(pc, tmp_path):
    """Control for the test above: a process whose working folder is the updater folder (what an in-place run has) makes the fake installer fail."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=str(pc.updater))
    try:
        time.sleep(0.3)
        with pytest.raises(SharingViolation):
            fake_installer(pc.app)
    finally:
        p.kill(); p.wait()
