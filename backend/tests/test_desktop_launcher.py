"""
S2c - the launcher, with fakes (no window, no browser, no sleeping). The real window needs Windows (PENDING MANUAL TESTS).
"""
from __future__ import annotations

import argparse
import http.server
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.desktop import launcher as lc
from app.desktop import svc_files as sf


def args(**kw):
    base = dict(url=None, timeout=5.0, browser=False, no_wait=False)
    base.update(kw)
    return argparse.Namespace(**base)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


# ── address ─────────────────────────────────────────────────────────────────────

def test_url_default_env_port_and_explicit_order():
    assert lc.resolve_url(None, {}) == "http://127.0.0.1:8470"
    assert lc.resolve_url(None, {"MEDVERSE_PORT": "9000"}) == "http://127.0.0.1:9000"
    assert lc.resolve_url(None, {"MEDVERSE_URL": "https://server.shop.lan:8443/", "MEDVERSE_PORT": "1"}) == "https://server.shop.lan:8443"
    assert lc.resolve_url("http://10.0.0.5:8470", {"MEDVERSE_URL": "http://x"}) == "http://10.0.0.5:8470"


@pytest.mark.parametrize("bad", ["server:8470", "ftp://x", "file:///etc/passwd", "javascript:alert(1)"])
def test_only_http_and_https_addresses_are_accepted(bad):
    with pytest.raises(ValueError):
        lc.resolve_url(bad, {})


def test_a_non_numeric_port_is_reported():
    with pytest.raises(ValueError):
        lc.resolve_url(None, {"MEDVERSE_PORT": "abc"})


# ── waiting ─────────────────────────────────────────────────────────────────────

OK = (200, {"status": "ok", "version": "1", "mode": "single", "database": {"status": "ok"}})


def test_ready_at_once():
    clk = Clock()
    r = lc.wait_for_health("http://x", fetch=lambda u: OK, sleep=clk.sleep, clock=clk)
    assert r == lc.WaitResult(True, "ready") and clk.t == 0


def test_waits_while_nothing_answers_then_succeeds():
    clk = Clock()
    answers = iter([(None, None), (None, None), (503, {"status": "error"}), OK])
    seen = []
    r = lc.wait_for_health("http://x", timeout=30, fetch=lambda u: next(answers), sleep=clk.sleep, clock=clk,
                           read_status=lambda: {"state": "starting", "message": "Starting the database."}, on_wait=seen.append)
    assert r.ok and clk.t == 3
    assert len(seen) == 3 and seen[0]["state"] == "starting"


def test_a_200_without_status_ok_is_not_ready():
    clk = Clock()
    r = lc.wait_for_health("http://x", timeout=3, fetch=lambda u: (200, {"status": "starting"}), sleep=clk.sleep, clock=clk)
    assert not r.ok and r.reason == "timeout"
    r = lc.wait_for_health("http://x", timeout=3, fetch=lambda u: (200, None), sleep=clk.sleep, clock=clk)
    assert not r.ok


@pytest.mark.parametrize("state", ["blocked", "error"])
def test_stops_waiting_at_once_when_the_service_says_it_failed(state):
    clk = Clock()
    r = lc.wait_for_health("http://x", timeout=60, fetch=lambda u: (None, None), sleep=clk.sleep, clock=clk,
                           read_status=lambda: {"state": state, "message": "The database update failed."})
    assert r == lc.WaitResult(False, state, "The database update failed.") and clk.t == 0


def test_timeout_reports_the_last_status_message():
    clk = Clock()
    r = lc.wait_for_health("http://x", timeout=10, fetch=lambda u: (None, None), sleep=clk.sleep, clock=clk,
                           read_status=lambda: {"state": "starting", "message": "Starting the database."})
    assert r.reason == "timeout" and "Starting the database." in r.message and clk.t >= 10


def test_timeout_without_any_status_has_a_plain_message():
    clk = Clock()
    r = lc.wait_for_health("http://x", timeout=2, fetch=lambda u: (None, None), sleep=clk.sleep, clock=clk)
    assert r.reason == "timeout" and r.message


class _Health(http.server.BaseHTTPRequestHandler):
    code, body = 200, b'{"status": "ok"}'

    def do_GET(self):
        self.send_response(type(self).code)
        self.end_headers()
        self.wfile.write(type(self).body)

    def log_message(self, *a):
        pass


def test_fetch_health_against_a_real_local_http_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert lc.fetch_health(base) == (200, {"status": "ok"})
        _Health.code, _Health.body = 503, b'{"status": "error"}'
        assert lc.fetch_health(base) == (503, {"status": "error"})
        _Health.code, _Health.body = 200, b"not json"
        assert lc.fetch_health(base) == (200, None)
    finally:
        _Health.code, _Health.body = 200, b'{"status": "ok"}'
        srv.shutdown()
    assert lc.fetch_health(base) == (None, None)          # server gone: nothing answers


# ── opening ─────────────────────────────────────────────────────────────────────

def test_webview_is_tried_first_and_the_browser_is_not_opened_when_it_works():
    calls = []
    how = lc.open_app("http://x", webview_fn=lambda u: calls.append(("webview", u)), browser_fn=lambda u: calls.append(("browser", u)) or True)
    assert how == "webview" and calls == [("webview", "http://x")]


def test_a_broken_webview_falls_back_to_the_default_browser():
    calls = []

    def bad(u):
        raise RuntimeError("WebView2 runtime not found")
    how = lc.open_app("http://x", webview_fn=bad, browser_fn=lambda u: calls.append(u) or True)
    assert how == "browser" and calls == ["http://x"]


def test_missing_pywebview_package_falls_back_too(monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", None)       # `import webview` raises ImportError
    calls = []
    assert lc.open_app("http://x", browser_fn=lambda u: calls.append(u) or True) == "browser" and calls == ["http://x"]


def test_browser_flag_skips_the_window():
    calls = []
    how = lc.open_app("http://x", prefer_browser=True, webview_fn=lambda u: calls.append("webview"), browser_fn=lambda u: calls.append("browser") or True)
    assert how == "browser" and calls == ["browser"]


def test_if_both_fail_the_error_names_the_address():
    def bad(u):
        raise RuntimeError("no")
    with pytest.raises(RuntimeError, match="http://x"):
        lc.open_app("http://x", webview_fn=bad, browser_fn=lambda u: False)


# ── single instance ───────────────────────────────────────────────────────────

@pytest.mark.skipif(sys.platform == "win32", reason="the file-lock variant is the non-Windows one")
def test_second_launcher_cannot_acquire_while_the_first_runs(tmp_path):
    a, b = lc.LauncherInstance(tmp_path), lc.LauncherInstance(tmp_path)
    assert a.acquire() is True
    assert b.acquire() is False
    a.release()
    assert b.acquire() is True
    b.release()


def test_run_second_instance_exits_quietly_and_opens_nothing():
    class Busy:
        def acquire(self):
            return False

        def release(self):
            raise AssertionError("must not release what it never got")
    opened = []
    rc = lc.run(args(), instance=Busy(), wait=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no wait")),
                opener=lambda *a, **k: opened.append(1), message=lambda *a: opened.append("msg"))
    assert rc == lc.EXIT_OK and opened == []


# ── run ─────────────────────────────────────────────────────────────────────────

class Free:
    released = False

    def acquire(self):
        return True

    def release(self):
        Free.released = True


def test_run_waits_then_opens_and_releases_the_instance():
    Free.released = False
    seen = {}
    rc = lc.run(args(timeout=7), instance=Free(),
                wait=lambda url, **k: seen.update(url=url, timeout=k["timeout"]) or lc.WaitResult(True, "ready"),
                opener=lambda url, prefer_browser: seen.update(opened=url, browser=prefer_browser) or "webview",
                message=lambda *a: seen.update(msg=a), status_reader=lambda: None)
    assert rc == lc.EXIT_OK and seen["opened"] == seen["url"] == "http://127.0.0.1:8470" and seen["timeout"] == 7
    assert "msg" not in seen and Free.released


@pytest.mark.parametrize("reason,fragment", [("blocked", "could not start"), ("error", "could not start"), ("timeout", "not answering")])
def test_run_shows_a_message_and_opens_nothing_when_the_service_is_not_ready(reason, fragment):
    Free.released = False
    msgs, opened = [], []
    rc = lc.run(args(), instance=Free(), wait=lambda *a, **k: lc.WaitResult(False, reason, "THE-DETAIL"),
                opener=lambda *a, **k: opened.append(1), message=lambda t, m: msgs.append(m), status_reader=lambda: None)
    assert rc == lc.EXIT_NOT_READY and opened == [] and Free.released
    assert fragment in msgs[0] and "THE-DETAIL" in msgs[0]


def test_run_no_wait_opens_at_once():
    opened = []
    rc = lc.run(args(no_wait=True), instance=Free(), wait=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no wait")),
                opener=lambda url, prefer_browser: opened.append(url) or "browser", message=lambda *a: None)
    assert rc == lc.EXIT_OK and opened == ["http://127.0.0.1:8470"]


def test_run_bad_address_is_a_usage_error():
    msgs = []
    rc = lc.run(args(url="not-a-url"), instance=Free(), message=lambda t, m: msgs.append(m))
    assert rc == lc.EXIT_BAD_USAGE and "http" in msgs[0]


def test_run_open_failure_is_reported_not_raised():
    msgs = []

    def boom(url, prefer_browser):
        raise RuntimeError("Could not open the default browser")
    rc = lc.run(args(no_wait=True), instance=Free(), opener=boom, message=lambda t, m: msgs.append(m))
    assert rc == lc.EXIT_NOT_READY and "default browser" in msgs[0] and Free.released


def test_default_status_reader_reads_the_service_status_file(tmp_path, monkeypatch):
    from app import runtime

    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path))
    paths = runtime.resolve_paths()
    sf.StatusFile(sf.status_path(paths), "single").write("blocked", "The update failed.")
    got = {}
    lc.run(args(), instance=Free(), wait=lambda url, read_status, **k: got.update(s=read_status()) or lc.WaitResult(True, "ready"),
           opener=lambda *a, **k: "browser", message=lambda *a: None)
    assert got["s"]["state"] == "blocked"


# ── imports ─────────────────────────────────────────────────────────────────────

def test_the_launcher_imports_no_database_or_web_framework_library():
    """A LAN client PC installs only the launcher: it must not need psycopg2, alembic, SQLAlchemy or FastAPI."""
    code = ("import sys, app.desktop.launcher; "
            "bad = [m for m in ('psycopg2','alembic','sqlalchemy','fastapi','uvicorn','app.config','app.desktop.migrate','app.desktop.pg_manager','dotenv') if m in sys.modules]; "
            "print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1], timeout=60)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr


def test_the_status_file_the_launcher_reads_is_the_one_the_supervisor_writes():
    from app.desktop import supervisor as sv
    assert sv.StatusFile is sf.StatusFile and sv.status_path is sf.status_path and sv.STATUS_FILE_NAME == sf.STATUS_FILE_NAME
