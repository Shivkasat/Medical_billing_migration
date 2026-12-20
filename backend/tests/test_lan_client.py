"""LAN client PC (S4b, Python side): address rules, verified probe over REAL TLS, trusting the store CA, setup shell API, launcher decisions.
NOT covered: pywebview / WebView2 windows, the Windows certificate store, a real second PC (PROGRESS Test 13)."""
from __future__ import annotations

import json
import re
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.desktop import lan_cert, lan_client as lc, lan_shell
from app.desktop import launcher
from app.desktop.lan_identity import API_COMPAT_VERSION

ROOT = Path(__file__).resolve().parents[2]


# ═══════════════════════════ address ═══════════════════════════
@pytest.mark.parametrize("raw,expect", [
    ("shop-pc", "https://shop-pc:8443"), ("SHOP-PC:9443", "https://shop-pc:9443"), ("https://shop-pc:8443/", "https://shop-pc:8443"),
    ("192.168.1.20", "https://192.168.1.20:8443"), ("10.0.0.5:8500", "https://10.0.0.5:8500"), (" shop-pc. ", "https://shop-pc:8443"),
    ("shop.local", "https://shop.local:8443")])
def test_good_addresses(raw, expect):
    assert lc.normalize_address(raw) == expect


@pytest.mark.parametrize("raw", ["", "  ", "http://shop-pc", "shop pc", "user@shop-pc", "shop-pc/path", "shop-pc?x=1", "pc:80", "pc:70000", "pc:abc", "8.8.8.8",
                                 "1.1.1.1:8443", "[::1]", "-bad-", "a..b", "pc\\share", "x" * 300])
def test_bad_addresses_give_a_plain_sentence(raw):
    with pytest.raises(lc.AddressError) as e:
        lc.normalize_address(raw)
    assert len(str(e.value)) > 10 and "Traceback" not in str(e.value)


# ═══════════════════════════ identity judgement ═══════════════════════════
def ident(**kw):
    return {"product": "Medverse", "mode": "lan_server", "api_version": API_COMPAT_VERSION, "hostname": "shop-pc", "app_version": "1.0.0", "store_id": "CL-1",
            "tls": {"ca_sha256": "AB" * 32}, **kw}


def test_judge_identity_variants():
    assert lc.judge_identity(ident()).ok
    assert lc.judge_identity("nope").code == "not_medverse" and lc.judge_identity({"product": "Other"}).code == "not_medverse"
    assert lc.judge_identity(ident(mode="single")).code == "not_lan_server"
    newer = lc.judge_identity(ident(api_version=API_COMPAT_VERSION + 1))
    older = lc.judge_identity(ident(api_version=API_COMPAT_VERSION - 1))
    assert newer.code == older.code == "version_mismatch" and "THIS PC" in newer.message and "SERVER PC" in older.message
    assert lc.judge_identity(ident(api_version="1")).code == "bad_response"


# ═══════════════════════════ real TLS server ═══════════════════════════
class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        s = self.server
        if self.path == "/api/lan/identity":
            body, code = json.dumps(s.identity).encode(), s.identity_status
        elif self.path == "/api/lan/ca.crt":
            body, code = s.ca_body, 200
        else:
            body, code = b"{}", 404
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def server(tmp_path):
    tls = tmp_path / "srv-tls"
    lan_cert.ensure_lan_tls(tls, "shop-pc", ["192.168.1.20"])
    tp = lan_cert.TlsPaths(tls)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(tp.server_cert), str(tp.server_key))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    httpd.identity, httpd.identity_status, httpd.ca_body = ident(), 200, tp.ca_cert.read_bytes()
    t = threading.Thread(target=httpd.serve_forever, daemon=True); t.start()
    httpd.url = f"https://localhost:{httpd.server_address[1]}"
    httpd.fingerprint = lan_cert.describe(tls)["ca_sha256"]
    httpd.tls_dir = tls
    yield httpd
    httpd.shutdown(); httpd.server_close()


def fake_run(calls):
    def run(cmd, **kw):
        calls.append(cmd)
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    return run


def test_probe_unreachable_when_nothing_listens(tmp_path):
    r = lc.probe("https://localhost:1", tmp_path, timeout=1.0)
    assert r.code == "unreachable" and "same network" in r.message


def test_untrusted_certificate_is_never_accepted_silently(server, tmp_path):
    r = lc.probe(server.url, tmp_path)
    assert not r.ok and r.code == "untrusted_certificate"


def test_trust_flow_with_the_right_fingerprint_pins_the_ca_and_asks_windows_for_the_current_user_store(server, tmp_path):
    calls: list = []
    r = lc.trust_ca(server.url, server.fingerprint[:20].lower(), tmp_path, run=fake_run(calls))
    assert r.ok and r.identity["hostname"] == "shop-pc"
    assert lc.ca_path(tmp_path).is_file() and lc.fingerprint_of_pem(lc.ca_path(tmp_path).read_bytes()) == server.fingerprint
    assert len(calls) == 1 and calls[0][:5] == ["certutil", "-user", "-addstore", "-f", "Root"]
    assert ".trust-" in calls[0][5]  # approval happens before publishing the final pin
    assert lc.probe(server.url, tmp_path).ok                                                         # now verified, no more warning


@pytest.mark.parametrize("typed", ["", "ABCDEF", "00000000000000", "zzzzzzzzzzzz"])
def test_wrong_or_short_fingerprint_is_refused_and_nothing_is_saved(server, tmp_path, typed):
    calls: list = []
    r = lc.trust_ca(server.url, typed, tmp_path, run=fake_run(calls))
    assert not r.ok and r.code == "fingerprint_mismatch" and calls == [] and not lc.ca_path(tmp_path).exists()


def test_fingerprint_typing_tolerates_spaces_dashes_and_case(server):
    grouped = " ".join(server.fingerprint[i:i + 4] for i in range(0, 20, 4)).lower()
    assert lc.fingerprint_matches(server.fingerprint, grouped) and lc.fingerprint_matches(server.fingerprint, server.fingerprint[:20].replace("", "-")[1:-1])
    assert not lc.fingerprint_matches(server.fingerprint, server.fingerprint[:19])                  # 20 characters minimum


def test_a_ca_that_does_not_belong_to_the_server_is_not_kept(server, tmp_path):
    other = tmp_path / "other-tls"
    lan_cert.ensure_lan_tls(other, "shop-pc", [])
    server.ca_body = lan_cert.TlsPaths(other).ca_cert.read_bytes()                                   # a MITM serves ITS OWN CA file
    fp = lan_cert.describe(other)["ca_sha256"]
    calls: list = []
    r = lc.trust_ca(server.url, fp[:20], tmp_path, run=fake_run(calls))
    assert not r.ok and r.code == "untrusted_certificate" and not lc.ca_path(tmp_path).exists() and calls == []


def test_windows_refusing_the_certificate_is_reported(server, tmp_path):
    bad = lambda cmd, **kw: type("R", (), {"returncode": 1, "stdout": "", "stderr": ""})()
    r = lc.trust_ca(server.url, server.fingerprint[:20], tmp_path, run=bad)
    assert not r.ok and r.code == "store_failed" and "Yes" in r.message


def test_probe_ok_after_pinning_and_checks_versions_and_kind(server, tmp_path):
    lc.trust_ca(server.url, server.fingerprint[:20], tmp_path, run=fake_run([]))
    server.identity = ident(api_version=API_COMPAT_VERSION + 1)
    assert lc.probe(server.url, tmp_path).code == "version_mismatch"
    server.identity = {"hello": "world"}
    assert lc.probe(server.url, tmp_path).code == "not_medverse"
    server.identity_status = 500
    assert lc.probe(server.url, tmp_path).code == "not_medverse"


def test_fetch_ca_rejects_garbage(tmp_path):
    with pytest.raises(lc.AddressError):
        lc.fetch_ca("https://x:8443", get=lambda *a, **k: (200, b"not a certificate"))
    with pytest.raises(lc.AddressError):
        lc.fetch_ca("https://x:8443", get=lambda *a, **k: (404, b""))
    with pytest.raises(lc.AddressError):
        lc.fetch_ca("https://x:8443", get=lambda *a, **k: (200, b"-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----"))


def test_settings_round_trip_and_damage(tmp_path):
    assert lc.Settings.load(tmp_path) == lc.Settings()
    lc.save_server("https://shop-pc:8443", tmp_path, "AB" * 32)
    s = lc.Settings.load(tmp_path)
    assert s.server_url == "https://shop-pc:8443" and s.ca_sha256 == "AB" * 32 and s.saved_at.endswith("Z")
    lc.save_server("https://other:8443", tmp_path)                                                    # changing the server keeps the pinned CA id
    assert lc.Settings.load(tmp_path).ca_sha256 == "AB" * 32
    lc.Settings.path(tmp_path).write_text("{broken")
    assert lc.Settings.load(tmp_path) == lc.Settings()


# ═══════════════════════════ shell API ═══════════════════════════
def make_api(tmp_path, **kw):
    opened: list = []
    api = lan_shell.ShellApi(tmp_path, open_url=opened.append, **kw)
    return api, opened


def test_shell_test_reports_name_version_shop_and_compat(tmp_path):
    good = lc.Probe(True, "ok", "Connected.", ident())
    api, _ = make_api(tmp_path, probe=lambda u, b: good)
    r = api.test("shop-pc")
    assert r["ok"] and r["name"] == "shop-pc" and r["version"] == "1.0.0" and r["store_id"] == "CL-1" and "ca_sha256" in r


def test_shell_untrusted_shows_the_grouped_fingerprint_and_bad_address_is_plain(tmp_path):
    pem_fp = "0123456789ABCDEF" * 4
    api, _ = make_api(tmp_path, probe=lambda u, b: lc.Probe(False, "untrusted_certificate", "x"), fetch_ca=lambda u: (b"", pem_fp))
    r = api.test("shop-pc")
    assert r["code"] == "untrusted_certificate" and r["fingerprint"].split(" ")[0] == "0123" and len(r["fingerprint"].split(" ")) == 16
    assert api.test("http://x")["code"] == "bad_address" and api.trust("a b", "123")["code"] == "bad_address"


def test_shell_save_and_open_only_after_a_good_probe(tmp_path):
    api, opened = make_api(tmp_path, probe=lambda u, b: lc.Probe(False, "unreachable", "no"))
    assert api.save_and_open("shop-pc")["ok"] is False and opened == [] and lc.Settings.load(tmp_path).server_url == ""
    api2, opened2 = make_api(tmp_path, probe=lambda u, b: lc.Probe(True, "ok", "ok", ident()))
    r = api2.save_and_open("shop-pc")
    assert r["ok"] and opened2 == ["https://shop-pc:8443"] and lc.Settings.load(tmp_path).server_url == "https://shop-pc:8443"


def test_shell_discover_never_raises_and_start_prefills(tmp_path):
    def boom(): raise OSError("blocked")
    assert make_api(tmp_path, find=boom)[0].discover() == {"ok": True, "servers": []}
    api, _ = make_api(tmp_path, prefill="https://shop-pc:8443", status=lc.Probe(False, "unreachable", "Cannot reach"))
    assert api.start() == {"prefill": "shop-pc:8443", "code": "unreachable", "message": "Cannot reach"}
    found = lc.discover_servers(find=lambda timeout: [{"hostname": "shop-pc", "port": 8443, "ips": ["192.168.1.20"], "app_version": "1.0.0"}])
    assert found == [{"name": "shop-pc", "address": "shop-pc:8443", "ips": ["192.168.1.20"], "version": "1.0.0"}]


def test_shell_page_is_self_contained_and_asks_for_the_fingerprint():
    html = lan_shell.SHELL_HTML
    assert not re.search(r"(src|href)=[\"']https?://", html) and "fetch(" not in html and "XMLHttpRequest" not in html            # no network from the page itself
    for call in ("api().test", "api().discover", "api().trust", "api().save_and_open", "api().start"):
        assert call in html
    assert "first 20 characters" in html and "Trying again in" in html and "backoff=[5,10,20,30]" in html


# ═══════════════════════════ launcher decisions ═══════════════════════════
class FakeInstance:
    def __init__(self, ok=True): self.ok, self.released = ok, False
    def acquire(self): return self.ok
    def release(self): self.released = True


def go(tmp_path, *, saved=None, initial=None, probe=None, shell=None, instance=None):
    opened, shown, said = [], [], []
    if saved:
        lc.save_server(saved, tmp_path)
    inst = instance or FakeInstance()
    code = launcher.run_client(initial, base=tmp_path, instance=inst, probe=probe or (lambda u, b: lc.Probe(True, "ok", "ok", ident())),
                               shell=shell or (lambda base, prefill, status: shown.append((prefill, status))),
                               opener=lambda url, prefer_browser=False: opened.append(url) or "webview", message=lambda t, m: said.append(m))
    return code, opened, shown, said, inst


def test_launcher_opens_the_saved_server_directly(tmp_path):
    code, opened, shown, _, inst = go(tmp_path, saved="https://shop-pc:8443")
    assert (code, opened, shown, inst.released) == (0, ["https://shop-pc:8443"], [], True)


def test_launcher_uses_and_remembers_the_installers_address_the_first_time(tmp_path):
    code, opened, shown, _, _ = go(tmp_path, initial="https://shop-pc")
    assert opened == ["https://shop-pc:8443"] and lc.Settings.load(tmp_path).server_url == "https://shop-pc:8443"


def test_launcher_shows_the_setup_window_when_the_server_is_not_usable(tmp_path):
    down = lambda u, b: lc.Probe(False, "unreachable", "Cannot reach")
    code, opened, shown, _, inst = go(tmp_path, saved="https://shop-pc:8443", probe=down)
    assert code == 0 and opened == [] and shown[0][0] == "https://shop-pc:8443" and shown[0][1].code == "unreachable" and inst.released
    code, opened, shown, *_ = go(tmp_path / "fresh")
    assert opened == [] and shown[0][0] == "" and shown[0][1] is None                                 # nothing saved yet: the setup window, no probe
    mismatch = lambda u, b: lc.Probe(False, "version_mismatch", "Update THIS PC")
    assert go(tmp_path / "m", saved="https://shop-pc:8443", probe=mismatch)[1] == []


def test_launcher_without_a_window_says_why(tmp_path):
    def nowindow(base, prefill, status): raise RuntimeError("no webview")
    code, opened, shown, said, _ = go(tmp_path, saved="https://shop-pc:8443", probe=lambda u, b: lc.Probe(False, "unreachable", "Cannot reach the server"), shell=nowindow)
    assert code == launcher.EXIT_NOT_READY and "Cannot reach the server" in said[0] and "WebView2" in said[0] and "Traceback" not in said[0]


def test_launcher_second_instance_exits_quietly_and_flag_is_parsed(tmp_path, monkeypatch):
    code, opened, shown, *_ = go(tmp_path, instance=FakeInstance(ok=False))
    assert (code, opened, shown) == (0, [], [])
    seen = {}
    monkeypatch.setattr(launcher, "run_client", lambda url: seen.setdefault("url", url) or 0)
    monkeypatch.setattr(launcher, "setup_logging", lambda d: None)
    launcher.main(["--lan-client", "--url", "https://shop-pc"])
    assert seen["url"] == "https://shop-pc"


def test_client_shortcut_passes_lan_client_flag_in_the_installer_script():
    iss = (ROOT / "installer" / "medverse.iss").read_text(encoding="utf-8")
    assert "Result := '--lan-client'" in iss and "' --url \"' + ServerUrl" in iss
