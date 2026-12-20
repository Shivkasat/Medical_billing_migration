import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from medverse_updater import authenticode as A
from medverse_updater import net, ports, state
from medverse_updater import verify as V
from medverse_updater.__main__ import EXIT, main

REPO = Path(__file__).resolve().parents[2]


def test_closed_stdin_never_confirms_an_update(monkeypatch):
    from medverse_updater.__main__ import _answer
    def closed(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", closed)
    assert _answer("Confirm update") == ""


def test_verify_module_is_byte_identical_to_the_release_tool_copy():
    assert (REPO / "updater" / "medverse_updater" / "verify.py").read_bytes() == (REPO / "release" / "medverse_release" / "update_verify.py").read_bytes()


# ── net ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", ["http://example.com/x", "ftp://a/b", "file:///etc/passwd", "https:///x", "javascript:1", "//a/b", ""])
def test_only_https_or_loopback_http(url):
    with pytest.raises(net.NetError) as e:
        net.check_url(url)
    assert e.value.code == "bad_url"


def test_https_and_loopback_http_pass():
    for u in ("https://downloads.example.com/a", "http://127.0.0.1:8000/a", "http://localhost/a", "http://[::1]:1/a"):
        assert net.check_url(u) == u


def test_download_size_limits(tmp_path):
    for bad in (0, -1, net.MAX_INSTALLER_BYTES + 1):
        with pytest.raises(net.NetError) as e:
            net.download("https://x/y", tmp_path / "f", expected_size=bad)
        assert e.value.code == "too_large"


def test_oversized_partial_file_is_discarded(tmp_path, server):
    server.files["f.bin"] = b"a" * 100
    (tmp_path / "f.bin.part").write_bytes(b"b" * 500)
    d = net.download(server.url + "/f.bin", tmp_path / "f.bin", expected_size=100)
    assert d.read_bytes() == b"a" * 100


def test_fetch_small_limit(server):
    server.files["big"] = b"x" * 100
    with pytest.raises(net.NetError) as e:
        net.fetch_small(server.url + "/big", limit=10)
    assert e.value.code == "too_large"
    with pytest.raises(net.NetError) as e:
        net.fetch_small(server.url + "/nope")
    assert e.value.code == "http_error"


def test_feed_and_resumed_download_identify_the_updater(tmp_path, server):
    server.files["feed.json"] = b"{}"
    server.files["installer"] = b"test"
    assert net.fetch_small(server.url + "/feed.json") == b"{}"
    destination = tmp_path / "installer"
    (tmp_path / "installer.part").write_bytes(b"te")
    assert net.download(server.url + "/installer", destination, expected_size=4).read_bytes() == b"test"
    assert server.log[-1] == ("/installer", "bytes=2-")
    assert len(server.user_agents) == 2
    assert all(agent.startswith("Mediverese-Updater/") for agent in server.user_agents)


def test_progress_is_reported(tmp_path, server):
    server.files["f"] = b"z" * 1000
    seen = []
    net.download(server.url + "/f", tmp_path / "f", expected_size=1000, progress=lambda a, b: seen.append((a, b)))
    assert seen[-1] == (1000, 1000)


# ── authenticode ────────────────────────────────────────────────────────────
PIN = "A" * 40


def test_authenticode_rules():
    A.check_result({"Status": "Valid", "Thumbprint": PIN.lower()}, [PIN])
    for doc in ({"Status": "NotSigned", "Thumbprint": ""}, {"Status": "HashMismatch", "Thumbprint": PIN}, {"Status": "UnknownError", "Thumbprint": PIN}, {}):
        with pytest.raises(A.AuthenticodeError):
            A.check_result(doc, [PIN])
    with pytest.raises(A.AuthenticodeError):                       # valid, but another publisher
        A.check_result({"Status": "Valid", "Thumbprint": "B" * 40}, [PIN])
    for pins in ([], ["short"], [""]):                             # no usable pin = refuse (never "trust any valid signature")
        with pytest.raises(A.AuthenticodeError):
            A.check_result({"Status": "Valid", "Thumbprint": PIN}, pins)


def test_powershell_verifier_passes_the_path_in_the_environment_not_the_command(tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"Status": "Valid", "Thumbprint": PIN}), stderr="")
    v = A.PowerShellVerifier([PIN], run=fake_run)
    evil = str(tmp_path / "a'; calc; '.exe")
    v.verify(evil)
    assert evil not in " ".join(seen["cmd"]) and seen["env"]["MEDVERSE_VERIFY_PATH"] == evil
    assert "Get-AuthenticodeSignature -LiteralPath $env:MEDVERSE_VERIFY_PATH" in seen["cmd"][-1]


@pytest.mark.parametrize("rc,out", [(1, ""), (0, "not json"), (0, '{"Status":"NotSigned","Thumbprint":""}')])
def test_powershell_verifier_failures(rc, out):
    v = A.PowerShellVerifier([PIN], run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, rc, stdout=out, stderr=""))
    with pytest.raises(A.AuthenticodeError):
        v.verify("x.exe")


def test_powershell_missing_is_an_error_not_a_crash():
    def boom(*a, **k):
        raise FileNotFoundError()
    with pytest.raises(A.AuthenticodeError):
        A.PowerShellVerifier([PIN], run=boom).verify("x.exe")


# ── ports (command construction; nothing is executed) ───────────────────────
def test_silent_installer_command_is_the_documented_upgrade_switch():
    cmd = ports.SilentInstaller().command("C:\\u\\Medverse_Setup.exe", "C:\\u\\installer.log")
    assert cmd == ["C:\\u\\Medverse_Setup.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPGRADE", "/LOG=C:\\u\\installer.log"]


def test_silent_installer_launch_failure_is_a_failure_code():
    def boom(*a, **k):
        raise OSError()
    assert ports.SilentInstaller(run=boom).run("x", "y") == -1


def test_backup_port_parses_the_cli_line_and_builds_restore():
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        out = "OK backup written: C:\\ProgramData\\Medverse\\backups\\medverse_manual_20261201.dump (123456 bytes, revision 0027, 99 rows in 16 key tables)\n"
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
    b = ports.ServiceExeBackup("C:\\app\\service\\medverse_service.exe", "C:\\ProgramData\\Medverse", run=fake_run)
    assert b.create() == "C:\\ProgramData\\Medverse\\backups\\medverse_manual_20261201.dump"
    b.verify("C:\\x.dump")
    assert calls[0][1:] == ["db", "start"]
    assert calls[1][1:] == ["db", "backup", "--reason", "manual"]
    assert calls[2][1:] == ["db", "stop"]
    assert calls[3][1:] == ["db", "verify", "C:\\x.dump"]


def test_restore_starts_postgresql_first_and_stops_it_after_even_when_the_restore_fails():
    """Regression (found while writing S6b): the service is stopped during a roll back, and `db restore` does not start PostgreSQL itself."""
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd[2])
        return subprocess.CompletedProcess(cmd, 1 if cmd[2] == "restore" and fail["on"] else 0, stdout="", stderr="ERROR boom")
    fail = {"on": False}
    b = ports.ServiceExeBackup("e", "h", run=fake_run)
    b.restore("C:\\x.dump")
    assert calls == ["start", "restore", "stop"]
    calls.clear(); fail["on"] = True
    with pytest.raises(ports.PortError):
        b.restore("C:\\x.dump")
    assert calls == ["start", "restore", "stop"]


def test_backup_port_failures():
    fail = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ERROR no disk")
    with pytest.raises(ports.PortError):
        ports.ServiceExeBackup("e", "h", run=fail).create()
    odd = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout="OK something else", stderr="")
    with pytest.raises(ports.PortError):
        ports.ServiceExeBackup("e", "h", run=odd).create()


def test_sc_service_state_and_stop():
    seq = iter(["STATE              : 4  RUNNING", "", "STATE              : 3  STOP_PENDING", "STATE              : 1  STOPPED"])
    cmds = []

    def fake_run(cmd, **kw):
        cmds.append(cmd[1:3])
        return subprocess.CompletedProcess(cmd, 0, stdout=next(seq) if cmd[1] == "query" else "", stderr="")
    s = ports.ScService("Medverse", run=fake_run, sleep=lambda x: None)
    s.stop()
    assert ["stop", "Medverse"] in cmds
    s2 = ports.ScService("Medverse", run=lambda c, **k: subprocess.CompletedProcess(c, 0, stdout="STATE : 4  RUNNING", stderr=""), sleep=lambda x: None)
    t0 = time.monotonic()
    with pytest.raises(ports.PortError):
        s2.stop(timeout=0.05)


# ── state ───────────────────────────────────────────────────────────────────
def test_lock_blocks_then_stale_lock_is_taken_over(tmp_path):
    p = tmp_path / "u" / "update.lock"
    with state.UpdateLock(p):
        with pytest.raises(state.Busy):
            with state.UpdateLock(p):
                pass
    assert not p.exists()
    p.parent.mkdir(exist_ok=True); p.write_text("old")
    old = time.time() - state.STALE_LOCK_SECONDS - 10
    os.utime(p, (old, old))
    with state.UpdateLock(p):
        pass


def test_result_file_is_atomic_and_log_is_json_lines(tmp_path):
    state.write_result(tmp_path, {"state": "success"})
    assert json.loads((tmp_path / state.LAST_RESULT).read_text()) == {"state": "success"} and not (tmp_path / (state.LAST_RESULT + ".tmp")).exists()
    log = state.UpdateLog(tmp_path / "update.log")
    log.event("a", x=1); log.event("b")
    lines = [json.loads(l) for l in (tmp_path / "update.log").read_text().splitlines()]
    assert [l["event"] for l in lines] == ["a", "b"] and lines[0]["x"] == 1


# ── CLI ─────────────────────────────────────────────────────────────────────
def test_status_without_result(tmp_path, capsys):
    assert main(["status", "--home", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"state": "none"}


def test_exit_codes_cover_every_state_and_postponed_is_not_failure():
    for s in ("up_to_date", "update_available", "success", "deferred", "failed_no_change", "needs_manual", "rolled_back", "rollback_failed"):
        assert s in EXIT
    assert EXIT["deferred"] == 10 and EXIT["rolled_back"] == 2 and EXIT["rollback_failed"] == 3 and EXIT["success"] == 0
