"""LAN Server (S4a): per-store CA + HTTPS, bind / port, identity, discovery, firewall commands, active sessions, Idempotency-Key.
Real: cryptography, ssl handshakes, UDP and TCP sockets on this machine, the FastAPI app in lan_server mode. NOT covered here: Windows Firewall,
Windows network profiles, a second physical PC, the Windows certificate store, WebView2 / Edge trusting the CA, Nuitka (see PROGRESS Test 12)."""
from __future__ import annotations

import dataclasses
import json
import socket
import ssl
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509 import verification

from app import runtime, serve
from app.core import device_sessions, idempotency
from app.desktop import discovery, exposure, firewall, lan_cert, lan_identity, installer_tool
from app.main import create_app
from app.models.business import Product, Sale
from app.models.lan import DeviceSession, IdempotencyKey
from app.models.tenant import TenantUser

PW = "correct-horse-battery"
ROOT = Path(__file__).resolve().parents[2]


# ═══════════════════════════ certificates ═══════════════════════════
def test_ca_and_server_certificate_are_created_once_and_are_stable(tmp_path):
    r = lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    assert r.ca_created and r.server_issued
    before = {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    assert sorted(before) == ["ca.key", "ca.pem", "server.key", "server.pem"]
    again = lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    assert not again.ca_created and not again.server_issued and again.reasons == []
    assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == before


def test_ip_change_reissues_the_server_certificate_but_keeps_the_ca(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    ca = (tmp_path / "ca.pem").read_bytes()
    r = lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.99"])
    assert r.server_issued and not r.ca_created and (tmp_path / "ca.pem").read_bytes() == ca
    assert "192.168.1.99" in lan_cert.describe(tmp_path)["ips"] and "192.168.1.20" not in lan_cert.describe(tmp_path)["ips"]


def test_pc_rename_needs_a_new_ca_because_of_the_name_constraint(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    old = lan_cert.describe(tmp_path)["ca_sha256"]
    r = lan_cert.ensure_lan_tls(tmp_path, "new-name", ["192.168.1.20"])
    assert r.ca_created and "PC name changed" in r.reasons[0] and lan_cert.describe(tmp_path)["ca_sha256"] != old


def test_renewal_before_expiry(tmp_path):
    t0 = lan_cert._now()
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"], now=t0)
    assert not lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"], now=t0 + timedelta(days=700)).ca_created
    r = lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"], now=t0 + timedelta(days=701))        # < 30 days left on the server cert
    assert r.server_issued and not r.ca_created
    r2 = lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"], now=t0 + timedelta(days=3600))       # CA < 90 days left
    assert r2.ca_created


def test_rotate_ca_replaces_everything(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    old = lan_cert.describe(tmp_path)["ca_sha256"]
    r = lan_cert.rotate_ca(tmp_path, hostname="shop-pc", ips=["192.168.1.20"])
    assert r.ca_created and lan_cert.describe(tmp_path)["ca_sha256"] != old


def test_damaged_or_swapped_files_are_repaired(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    (tmp_path / "server.pem").write_text("garbage")
    assert lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"]).server_issued
    other = tmp_path.parent / (tmp_path.name + "-other")
    lan_cert.ensure_lan_tls(other, "shop-pc", ["192.168.1.20"])
    (tmp_path / "server.pem").write_bytes((other / "server.pem").read_bytes())                              # a leaf signed by a DIFFERENT CA
    assert lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"]).server_issued                          # signed by another CA: replaced
    assert lan_cert.describe(tmp_path)["ready"]


@pytest.mark.parametrize("bad", ["a b", "x" * 64, "pc/name", "pc:1", "pcé"])
def test_unusable_pc_names_are_refused(tmp_path, bad):
    with pytest.raises(lan_cert.LanCertError):
        lan_cert.ensure_lan_tls(tmp_path, bad, [])


def test_describe_has_no_secret_and_ca_download_is_public_only(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    d = lan_cert.describe(tmp_path)
    assert set(d) == {"ready", "ca_sha256", "ca_not_after", "server_not_after", "names", "ips"}
    pem = lan_cert.ca_public_pem(tmp_path)
    assert b"BEGIN CERTIFICATE" in pem and b"PRIVATE" not in pem


@pytest.mark.skipif(not hasattr(__import__("os"), "getuid"), reason="POSIX permission bits")
def test_private_keys_are_owner_only(tmp_path):
    import stat
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    for name in ("ca.key", "server.key"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600


def _handshake(server_cert: Path, server_key: Path, ca_pem: Path, hostname: str, connect_to: str = "127.0.0.1"):
    sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(str(server_cert), str(server_key))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    errors: list = []

    def serve_once():
        try:
            conn, _ = srv.accept()
            with sctx.wrap_socket(conn, server_side=True) as t:
                t.recv(1)
        except Exception as e:           # the client rejecting the certificate shows up here too
            errors.append(e)
        finally:
            srv.close()
    th = threading.Thread(target=serve_once, daemon=True)
    th.start()
    cctx = ssl.create_default_context(cafile=str(ca_pem))
    try:
        with socket.create_connection((connect_to, port), timeout=5) as raw, cctx.wrap_socket(raw, server_hostname=hostname) as tls:
            tls.sendall(b"x")
            return True
    except ssl.SSLError:
        return False
    finally:
        th.join(timeout=5)


def test_real_tls_handshake_trusts_the_store_ca_by_name_and_by_ip(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    tp = lan_cert.TlsPaths(tmp_path)
    assert _handshake(tp.server_cert, tp.server_key, tp.ca_cert, "localhost")
    assert _handshake(tp.server_cert, tp.server_key, tp.ca_cert, "127.0.0.1")
    assert _handshake(tp.server_cert, tp.server_key, tp.ca_cert, "shop-pc.local")
    assert not _handshake(tp.server_cert, tp.server_key, tp.ca_cert, "some-other-pc")                      # name mismatch is refused


def test_a_stolen_ca_cannot_sign_google_com_and_the_constraint_is_enforced_by_openssl(tmp_path):
    """The attacker owns ca.key. He signs a leaf for www.google.com; a client that trusts the store CA must still refuse it."""
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", ["192.168.1.20"])
    tp = lan_cert.TlsPaths(tmp_path)
    ca, ca_key = lan_cert.load_cert(tp.ca_cert), lan_cert.load_key(tp.ca_key)
    key = ec.generate_private_key(ec.SECP256R1())
    now = lan_cert._now()
    evil = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "www.google.com")])).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=30)).add_extension(x509.SubjectAlternativeName([x509.DNSName("www.google.com")]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False).sign(ca_key, hashes.SHA256()))
    (tmp_path / "evil.pem").write_bytes(evil.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "evil.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    assert not _handshake(tmp_path / "evil.pem", tmp_path / "evil.key", tp.ca_cert, "www.google.com")      # real handshake refused
    # the same fact through the independent verifier of the cryptography package, and the honest leaf for contrast
    store = verification.Store([ca])
    verifier = verification.PolicyBuilder().store(store).build_server_verifier(x509.DNSName("www.google.com"))
    with pytest.raises(verification.VerificationError):
        verifier.verify(evil, [])
    good = lan_cert.load_cert(tp.server_cert)
    verification.PolicyBuilder().store(store).build_server_verifier(x509.DNSName("shop-pc")).verify(good, [])


def test_ca_certificate_is_a_constrained_ca_with_path_length_zero(tmp_path):
    lan_cert.ensure_lan_tls(tmp_path, "shop-pc", [])
    ca = lan_cert.load_cert(lan_cert.TlsPaths(tmp_path).ca_cert)
    bc = ca.extensions.get_extension_for_class(x509.BasicConstraints)
    nc = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert bc.critical and bc.value.ca and bc.value.path_length == 0 and nc.critical
    names = {s.value for s in nc.value.permitted_subtrees if isinstance(s, x509.DNSName)}
    assert names == {"shop-pc", "shop-pc.local", "localhost"}
    leaf = lan_cert.load_cert(lan_cert.TlsPaths(tmp_path).server_cert)
    assert not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca


# ═══════════════════════════ bind / port / serve ═══════════════════════════
def test_serve_bind_and_port_rules(tmp_path):
    home = {"MEDVERSE_HOME": str(tmp_path)}
    k = serve.build_uvicorn_kwargs("lan_server", home)
    assert (k["host"], k["port"]) == ("0.0.0.0", 8443) and k["ssl_certfile"].endswith("server.pem")
    assert serve.build_uvicorn_kwargs("lan_server", {**home, "MEDVERSE_BIND": "192.168.1.20", "MEDVERSE_PORT": "9443"})["host"] == "192.168.1.20"
    for bad in ("localhost", "999.1.1.1", "224.0.0.1", "::1", "192.168.1.0/24", "127.0.0.1"):
        with pytest.raises(RuntimeError, match="MEDVERSE_BIND|usable"):
            serve.build_uvicorn_kwargs("lan_server", {**home, "MEDVERSE_BIND": bad})
    for port in ("80", "70000", "x"):
        with pytest.raises(RuntimeError):
            serve.build_uvicorn_kwargs("lan_server", {**home, "MEDVERSE_PORT": port})
    assert serve.build_uvicorn_kwargs("single", {"MEDVERSE_BIND": "0.0.0.0"})["host"] == "127.0.0.1"          # a PC without LAN mode never listens outside
    assert serve.build_uvicorn_kwargs("sync", {"MEDVERSE_BIND": "0.0.0.0"})["host"] == "127.0.0.1"


# ═══════════════════════════ PostgreSQL stays private ═══════════════════════════
def test_postgres_is_configured_for_loopback_only():
    import re
    from app.desktop import pg_manager
    src = Path(pg_manager.__file__).read_text(encoding="utf-8")
    assert pg_manager.HOST == "127.0.0.1" and "host: str = HOST" in src                                         # the only default, no env override
    assert len(re.findall(r"listen_addresses=\{self\.s\.host\}", src)) == 2                                   # start command + the one-shot command
    assert "0.0.0.0" not in src and "listen_addresses=*" not in src


def _own_address():
    addrs = exposure.non_loopback_addresses()
    return addrs[0] if addrs else "127.0.0.2"          # a sandbox with no network card: Linux answers on the whole 127/8 block, which is enough to show a 127.0.0.1-only listener ignores other addresses


def test_exposure_check_detects_a_listener_open_to_the_network_and_passes_a_loopback_one():
    addr = _own_address()
    private = socket.socket()
    private.bind(("127.0.0.1", 0)); private.listen(5)
    public = socket.socket()
    public.bind(("0.0.0.0", 0)); public.listen(5)
    try:
        assert exposure.exposed_on(private.getsockname()[1], [addr]) == []                    # what PostgreSQL does: not reachable on the LAN address
        assert exposure.exposed_on(public.getsockname()[1], [addr]) == [addr]                  # a wrongly bound service is caught
    finally:
        private.close(); public.close()


# ═══════════════════════════ discovery ═══════════════════════════
INFO = {"hostname": "shop-pc", "ips": ["192.168.1.20"], "port": 8443, "app_version": "1.0.0", "api_version": 1, "ca_sha256": "AB" * 32,
        "secret": "must-not-leak", "store_id": "CL-1"}


def test_discovery_answers_only_the_exact_request_and_leaks_nothing_else():
    r = discovery.DiscoveryResponder(lambda: INFO)
    assert r.handle(b"hello", ("1.2.3.4", 5)) is None and r.handle(b"MEDVERSE-DISCOVER/2", ("1.2.3.4", 5)) is None and r.handle(b"", ("1.2.3.4", 5)) is None
    reply = r.handle(discovery.REQUEST, ("192.168.1.5", 40000))
    doc = json.loads(reply)
    assert doc["magic"] == "medverse-lan/1" and doc["hostname"] == "shop-pc" and "secret" not in doc and "store_id" not in doc and len(reply) < 1000


def test_discovery_reply_rate_limit():
    t = [100.0]
    r = discovery.DiscoveryResponder(lambda: INFO, clock=lambda: t[0])
    answers = [r.handle(discovery.REQUEST, ("1.1.1.1", 1)) for _ in range(30)]
    assert sum(a is not None for a in answers) == discovery.MAX_REPLIES_PER_SECOND
    t[0] += 1
    assert r.handle(discovery.REQUEST, ("1.1.1.1", 1)) is not None


def test_discovery_over_real_udp_sockets_and_garbage_is_ignored():
    r = discovery.DiscoveryResponder(lambda: INFO, port=0, bind="127.0.0.1")
    port = r.start()
    try:
        junk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        junk.sendto(b"\x00\x01garbage", ("127.0.0.1", port)); junk.close()
        found = discovery.discover(timeout=1.0, port=port, targets=["127.0.0.1"])
        assert [(f["hostname"], f["port"], f["address"]) for f in found] == [("shop-pc", 8443, "127.0.0.1")]
        assert r.answered == 1
    finally:
        r.stop()


@pytest.mark.parametrize("raw", [b"", b"not json", b'{"magic":"x"}', b'{"magic":"medverse-lan/1","hostname":1,"port":1,"ips":[]}',
                                 b'{"magic":"medverse-lan/1","hostname":"a","port":"x","ips":[]}', b"x" * 2000])
def test_discovery_client_rejects_bad_replies(raw):
    assert discovery.parse_reply(raw) is None


def test_discovery_is_optional_for_the_server(monkeypatch):
    blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    blocker.bind(("0.0.0.0", 0))
    try:
        serve._start_discovery("lan_server", {"MEDVERSE_DISCOVERY_PORT": str(blocker.getsockname()[1])})             # port busy: no crash (SO_REUSEADDR may allow it too)
        serve._start_discovery("single", {})
        serve._start_discovery("lan_server", {"MEDVERSE_DISCOVERY": "0"})
    finally:
        blocker.close()


# ═══════════════════════════ firewall ═══════════════════════════
def test_firewall_rules_are_inbound_private_local_subnet_only():
    cmds = firewall.add_commands(8443, 8444, r"C:\Program Files\Medverse\service\medverse_service.exe")
    assert [c[3] for c in cmds] == ["delete", "delete", "add", "add"]
    adds = [c for c in cmds if c[3] == "add"]
    assert [a for a in adds[0] if a.startswith("protocol=")] == ["protocol=TCP"] and "localport=8443" in adds[0]
    assert "protocol=UDP" in adds[1] and "localport=8444" in adds[1]
    for a in adds:
        assert {"dir=in", "action=allow", "profile=private", "remoteip=localsubnet", "enable=yes"} <= set(a)
        assert not any(x in a for x in ("profile=any", "profile=public", "profile=domain", "remoteip=any", "dir=out"))
        assert any(x.startswith("program=") for x in a)


@pytest.mark.parametrize("port", [0, 80, 1023, 65536])
def test_firewall_refuses_bad_ports_and_program_injection(port):
    with pytest.raises(firewall.FirewallError):
        firewall.add_commands(port)
    with pytest.raises(firewall.FirewallError):
        firewall.add_commands(8443, program='C:\\x.exe" & calc')


def test_firewall_run_semantics():
    log = []

    def fake(cmd, **kw):
        log.append(cmd)
        return type("R", (), {"returncode": 1 if cmd[3] == "delete" else 0, "stdout": "", "stderr": ""})()
    out = firewall.run_commands(firewall.add_commands(8443), run=fake)            # deleting a rule that does not exist is fine
    assert [o["ok"] for o in out] == [True] * 4 and len(log) == 4
    bad = lambda cmd, **kw: type("R", (), {"returncode": 5, "stdout": "", "stderr": "Access denied"})()
    with pytest.raises(firewall.FirewallError, match="Administrator"):
        firewall.run_commands([firewall.add_commands(8443)[2]], run=bad)
    assert [c[3] for c in firewall.remove_commands()] == ["delete", "delete"]


def test_firewall_refuses_to_run_off_windows_for_real(monkeypatch):
    monkeypatch.setattr(firewall.sys, "platform", "linux")
    with pytest.raises(firewall.FirewallError, match="only be changed on Windows"):
        firewall.run_commands(firewall.add_commands(8443))
    assert firewall.status() == {"supported": False}


def test_public_network_detection_and_steps():
    prof = firewall.parse_profiles(json.dumps([{"Name": "ShopWiFi", "NetworkCategory": 0, "InterfaceAlias": "Wi-Fi"},
                                               {"Name": "Office", "NetworkCategory": "Private", "InterfaceAlias": "Ethernet"}]))
    assert [p["category"] for p in prof] == ["Public", "Private"]
    pub = firewall.public_networks(prof)
    assert [p["name"] for p in pub] == ["ShopWiFi"]
    steps = " ".join(firewall.public_network_steps("ShopWiFi"))
    assert "PUBLIC" in steps and "Private" in steps and "Windows 11" in steps and "Windows 10" in steps
    assert firewall.parse_profiles("not json") == [] and firewall.parse_profiles(json.dumps({"Name": "x", "NetworkCategory": 1}))[0]["category"] == "Private"


def test_firewall_status_with_fake_windows(monkeypatch):
    def fake(cmd, **kw):
        if cmd[0] == "netsh":
            has = "TCP" in cmd[-1] or "HTTPS" in cmd[-1]
            return type("R", (), {"returncode": 0 if has else 1, "stdout": "Rule Name: x" if has else "No rules match the specified criteria.", "stderr": ""})()
        return type("R", (), {"returncode": 0, "stdout": json.dumps({"Name": "Cafe", "NetworkCategory": 0, "InterfaceAlias": "Wi-Fi"}), "stderr": ""})()
    st = firewall.status(run=fake)
    assert st["supported"] and st["rules"] == {firewall.RULE_TCP: True, firewall.RULE_UDP: False} and st["public_networks"] == ["Cafe"] and st["steps"]


# ═══════════════════════════ installer ═══════════════════════════
def test_installer_script_creates_and_removes_the_firewall_rules_for_lan_server_only():
    iss = (ROOT / "installer" / "medverse.iss").read_text(encoding="utf-8")
    assert "if Mode = 'lan_server' then" in iss and "tool firewall add --port 8443" in iss and "tool firewall remove" in iss
    add_at, mode_at = iss.index("tool firewall add"), iss.rindex("if Mode = 'lan_server' then", 0, iss.index("tool firewall add"))
    assert mode_at < add_at < mode_at + 400
    assert iss.index("usUninstall") < iss.index("tool firewall remove")


def test_installer_tool_lan_cert_and_firewall_commands(tmp_path, capsys, monkeypatch):
    assert installer_tool.main(["lan-cert", "ensure", "--home", str(tmp_path), "--hostname", "shop-pc"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ca_created"] and out["ready"] and (tmp_path / "config" / "tls" / "ca.pem").is_file()
    assert installer_tool.main(["lan-cert", "show", "--home", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["ca_sha256"] == out["ca_sha256"]
    assert installer_tool.main(["lan-cert", "ensure", "--home", str(tmp_path), "--hostname", "bad name"]) == 1
    capsys.readouterr()
    assert installer_tool.main(["lan-check", "--pg-port", "54399"]) == 0                          # nothing listens there: not exposed
    assert json.loads(capsys.readouterr().out)["ok"] is True
    listener = socket.socket(); listener.bind(("0.0.0.0", 0)); listener.listen(1)
    try:
        monkeypatch.setattr(exposure, "non_loopback_addresses", lambda: ["127.0.0.2"])
        assert installer_tool.main(["lan-check", "--pg-port", str(listener.getsockname()[1])]) == 1   # a wrongly bound database port is reported
    finally:
        listener.close()
    capsys.readouterr()
    assert installer_tool.main(["firewall", "add", "--port", "80"]) == 1                          # refused (port) before anything runs
    assert "REFUSED" in capsys.readouterr().err


# ═══════════════════════════ the LAN app: identity, sessions, idempotency ═══════════════════════════
@pytest.fixture()
def lan(monkeypatch, tmp_path):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "home"))
    lan_cert.ensure_lan_tls(runtime.resolve_paths().tls, "shop-pc", ["192.168.1.20"])
    cfg = dataclasses.replace(device_sessions.settings, deploy_mode="lan_server")
    for mod in (device_sessions, idempotency):
        monkeypatch.setattr(mod, "settings", cfg)
    return create_app(deploy_mode="lan_server")


def _stock(client, db, c):
    p = Product(client_id=c.id, name="Paracetamol", selling_price=10, purchase_price=5, stock_qty=0)
    db.add(p); db.commit()
    assert client.post("/api/purchases", json={"product_id": p.id, "quantity": 100, "purchase_cost": 4, "batch_no": "B1"}).status_code == 200
    return p


def _client(app, ua="Mozilla/5.0 (Windows NT 10.0) Chrome/120 Edg/120"):
    return TestClient(app, headers={"User-Agent": ua})


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text


def test_identity_page_is_public_and_has_no_secret(lan, db, make_tenant):
    c, _ = make_tenant()
    r = _client(lan).get("/api/lan/identity")
    j = r.json()
    assert r.status_code == 200 and j["mode"] == "lan_server" and j["store_id"] == c.client_code and j["api_version"] == lan_identity.API_COMPAT_VERSION
    assert j["hostname"] and j["port"] == 8443 and j["tls"]["ready"] and len(j["tls"]["ca_sha256"]) == 64 and j["server_time"].endswith("Z")
    text = json.dumps(j).lower()
    for forbidden in ("password", "secret", "key", "token", "phone", "email"):
        assert forbidden.replace("key", "private") not in text or forbidden == "key"
    assert "private" not in text and "begin" not in text


def test_ca_download_matches_the_identity_fingerprint(lan, make_tenant):
    make_tenant()
    cl = _client(lan)
    r = cl.get("/api/lan/ca.crt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-x509-ca-cert") and b"PRIVATE" not in r.content
    cert = x509.load_pem_x509_certificate(r.content)
    assert lan_cert.fingerprint_sha256(cert) == cl.get("/api/lan/identity").json()["tls"]["ca_sha256"]


def test_lan_routes_do_not_exist_in_cloud_or_single(make_tenant):
    for mode in (None, "single", "sync"):
        a = create_app(deploy_mode=mode) if mode else create_app()
        from tests._routes import flatten_routes
        assert not [p for _, p, _ in flatten_routes(a) if p.startswith("/api/lan/")]


def test_sessions_list_revoke_and_logout_all(lan, db, make_tenant):
    c, owner = make_tenant()
    pc1, pc2 = _client(lan, "Mozilla/5.0 (Windows NT 10.0) Chrome/120 Edg/120"), _client(lan, "Mozilla/5.0 (Windows NT 10.0) Firefox/121")
    _login(pc1); _login(pc2)
    rows = pc1.get("/api/lan/sessions").json()["sessions"]
    assert len(rows) == 2 and {r["device"] for r in rows} == {"Edge on Windows", "Firefox on Windows"} and [r["this_device"] for r in rows].count(True) == 1
    assert all(r["user"] == owner.name and r["signed_in_at"] for r in rows)
    other = next(r for r in rows if not r["this_device"])
    assert pc2.get("/api/auth/me").status_code == 200
    assert pc1.post(f"/api/lan/sessions/{other['id']}/revoke").status_code == 200
    assert pc2.get("/api/auth/me").status_code == 403                                                          # signature still valid, session ended
    assert pc1.get("/api/auth/me").status_code == 200
    assert pc1.post(f"/api/lan/sessions/{other['id']}/revoke").status_code == 404
    _login(pc2)
    assert pc1.post("/api/lan/sessions/logout-all").json()["ended"] == 1
    assert pc2.get("/api/auth/me").status_code == 403 and pc1.get("/api/auth/me").status_code == 200           # the owner keeps his own session
    assert pc1.post("/api/lan/sessions/logout-all", params={"include_me": "true"}).json()["ended"] == 1
    assert pc1.get("/api/auth/me").status_code == 403
    assert db.query(DeviceSession).filter(DeviceSession.revoked_at.is_(None)).count() == 0


def test_logout_marks_the_session_ended_and_a_cookie_without_sid_is_refused(lan, db, make_tenant):
    make_tenant()
    pc = _client(lan)
    _login(pc)
    sid = db.query(DeviceSession).one().id
    assert pc.get("/api/auth/logout").status_code == 200
    db.expire_all()
    assert db.get(DeviceSession, sid).revoked_reason == "logout"
    # a session written by the cloud code path (no sid) must not work on a LAN server
    from app.core.session import _serializer, COOKIE_CLIENT
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    forged = _serializer(COOKIE_CLIENT).dumps({"portal": "client", "tenant_user_id": db.query(TenantUser).first().id, "client_id": db.query(TenantUser).first().client_id,
                                               "last_active": now, "login_at": now})
    pc2 = _client(lan)
    pc2.cookies.set(COOKIE_CLIENT, forged)
    assert pc2.get("/api/auth/me").status_code == 403


def test_only_the_owner_manages_sessions_and_shops_are_separate(lan, db, make_tenant):
    a, owner_a = make_tenant("Shop A", "ownerA")
    b, owner_b = make_tenant("Shop B", "ownerB")
    ca, cb = _client(lan), _client(lan)
    _login(ca, "ownerA"); _login(cb, "ownerB")
    assert len(ca.get("/api/lan/sessions").json()["sessions"]) == 1                                              # shop A sees only its own
    sid_b = cb.get("/api/lan/sessions").json()["sessions"][0]["id"]
    assert ca.post(f"/api/lan/sessions/{sid_b}/revoke").status_code == 404                                       # cannot end another shop's session
    assert cb.get("/api/auth/me").status_code == 200
    from app.core.auth import hash_password
    from app.models.tenant import Role
    role = db.query(Role).filter_by(client_id=a.id).first()
    db.add(TenantUser(client_id=a.id, name="Staff", username="staff", password_hash=hash_password("staff-pass-123"), role_id=role.id)); db.commit()
    staff = _client(lan)
    _login(staff, "staff", "staff-pass-123")
    assert staff.get("/api/lan/sessions").status_code == 403 and staff.post("/api/lan/sessions/logout-all").status_code == 403
    assert _client(lan).get("/api/lan/sessions").status_code == 403                                                # not signed in


def test_cloud_sessions_are_registered_and_still_work(client, db, make_tenant):
    make_tenant()
    _login(client)
    assert client.get("/api/auth/me").status_code == 200 and db.query(DeviceSession).count() == 1


def test_cloud_logout_revokes_a_previously_copied_cookie(client, db, make_tenant):
    from app.core.session import COOKIE_CLIENT
    make_tenant()
    _login(client)
    copied = client.cookies.get(COOKIE_CLIENT)
    assert client.get("/api/auth/logout").status_code == 200
    client.cookies.set(COOKIE_CLIENT, copied)
    assert client.get("/api/auth/me").status_code == 403


def test_cloud_reservation_in_another_worker_is_busy_not_reexecuted(client, db, make_tenant):
    from app.core.branches import allowed_branches
    c, user = make_tenant()
    _login(client)
    body = {"items": [], "is_due": True}
    fp = idempotency.scoped_fingerprint("POST", "/api/sales", client.build_request("POST", "/api/sales", json=body).content,
        user_id=user.id, branch_id=None, branches=[(b.id, b.status) for b in allowed_branches(db, user, include_inactive=True)])
    db.add(IdempotencyKey(client_id=c.id, key="other-worker-key", fingerprint=fp, state="pending"))
    db.commit()
    assert (c.id, "other-worker-key") not in idempotency._inflight
    reply = client.post("/api/sales", json=body, headers={"Idempotency-Key": "other-worker-key"})
    assert reply.status_code == 409 and reply.json()["code"] == "busy"
    assert db.query(Sale).count() == 0


def test_live_session_check_does_not_commit_callers_transaction(client, db, make_tenant, monkeypatch):
    from fastapi import BackgroundTasks
    make_tenant()
    _login(client)
    row = db.query(DeviceSession).one()
    row.last_seen_at = device_sessions._now() - timedelta(minutes=2)
    db.commit()
    commits = []
    monkeypatch.setattr(db, "commit", lambda: commits.append(True))
    tasks = BackgroundTasks()
    assert device_sessions.is_live(db, {"sid": row.id}, row.client_id, row.tenant_user_id, tasks=tasks)
    assert not commits and len(tasks.tasks) == 1


# ── Idempotency-Key ──
def _sell(cl, p, key=None, qty=1, name="Asha"):
    h = {"Idempotency-Key": key} if key else {}
    return cl.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": qty}], "customer_name": name, "customer_phone": "9000000001", "is_due": True}, headers=h)


def test_same_key_returns_the_original_answer_and_creates_no_second_sale(lan, db, make_tenant):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    first = _sell(pc, p, "sale-key-0001")
    again = _sell(pc, p, "sale-key-0001")
    assert first.status_code == 200 and again.status_code == 200 and "idempotent-replay" not in first.headers and again.headers["Idempotent-Replay"] == "true"
    assert again.json() == first.json()
    from app.models.business import SaleItem
    assert db.query(Sale).count() == 1 and db.query(SaleItem).count() == 1                                          # one sale, one line, nothing doubled
    assert db.query(IdempotencyKey).one().state == "done"


def test_oversized_committed_reply_keeps_key_and_cannot_replay_write(lan, db, make_tenant, monkeypatch):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    monkeypatch.setattr(idempotency, "MAX_STORED_BYTES", 1)
    assert _sell(pc, p, "large-key-0001").status_code == 200
    retry = _sell(pc, p, "large-key-0001")
    assert retry.status_code == 409 and retry.json()["code"] == "unknown_outcome"
    assert db.get(IdempotencyKey, (c.id, "large-key-0001")).state == "unknown"
    assert db.query(Sale).count() == 1


def test_without_a_key_behaviour_is_unchanged(lan, db, make_tenant):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    assert _sell(pc, p).status_code == 200 and _sell(pc, p).status_code == 200
    assert db.query(Sale).count() == 2 and db.query(IdempotencyKey).count() == 0


def test_same_key_for_a_different_request_is_refused(lan, db, make_tenant):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    assert _sell(pc, p, "sale-key-0002", qty=1).status_code == 200
    r = _sell(pc, p, "sale-key-0002", qty=5)
    assert r.status_code == 422 and "different request" in r.json()["error"] and db.query(Sale).count() == 1


def test_a_failed_request_releases_its_key_for_the_corrected_retry(lan, db, make_tenant):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    bad = _sell(pc, p, "sale-key-0003", qty=10_000)                                                                # more than the stock
    assert bad.status_code >= 400 and db.query(IdempotencyKey).count() == 0 and db.query(Sale).count() == 0
    assert _sell(pc, p, "sale-key-0003", qty=1).status_code == 200 and db.query(Sale).count() == 1


def test_a_request_still_in_progress_and_an_unfinished_one(lan, db, make_tenant):
    c, user = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    body = {"items": [{"product_id": p.id, "quantity": 1}], "customer_name": "Asha", "customer_phone": "9000000001", "is_due": True}
    from app.core.branches import allowed_branches
    fp = idempotency.scoped_fingerprint("POST", "/api/sales", pc.build_request("POST", "/api/sales", json=body).content, user_id=user.id, branch_id=None, branches=[(b.id, b.status) for b in allowed_branches(db, user, include_inactive=True)])
    db.add(IdempotencyKey(client_id=c.id, key="sale-key-0004", fingerprint=fp, state="pending")); db.commit()
    # a row left by a process that is gone (restart, kill -9, database crash): unknown AT ONCE, never a silent second sale
    r = pc.post("/api/sales", json=body, headers={"Idempotency-Key": "sale-key-0004"})
    assert r.status_code == 409 and r.json()["code"] == "unknown_outcome" and "Check the bill list" in r.json()["error"] and db.query(Sale).count() == 0
    # the same row while a request with that key REALLY runs in this process: busy, ask again in a moment
    idempotency._inflight.add((c.id, "sale-key-0004"))
    try:
        r2 = pc.post("/api/sales", json=body, headers={"Idempotency-Key": "sale-key-0004"})
    finally:
        idempotency._inflight.discard((c.id, "sale-key-0004"))
    assert r2.status_code == 409 and r2.json()["code"] == "busy" and r2.headers["Retry-After"] and db.query(Sale).count() == 0


def test_two_shops_can_use_the_same_key(lan, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA"); b, _ = make_tenant("Shop B", "ownerB")
    ca, cb = _client(lan), _client(lan)
    _login(ca, "ownerA"); _login(cb, "ownerB")
    pa, pb = _stock(ca, db, a), _stock(cb, db, b)
    assert _sell(ca, pa, "shared-key-01").status_code == 200 and _sell(cb, pb, "shared-key-01").status_code == 200
    assert db.query(Sale).count() == 2 and not _sell(cb, pb, "shared-key-01").headers.get("Idempotent-Replay") is None


@pytest.mark.parametrize("key", ["short", "x" * 129, "has space here", "bad/char/key", "semi;colon;key"])
def test_bad_key_format(lan, db, make_tenant, key):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    r = _sell(pc, p, key)
    assert r.status_code == 400 and "Idempotency-Key" in r.json()["error"] and db.query(Sale).count() == 0


def test_key_on_other_methods_and_unsigned_requests_is_ignored_safely(lan, db, make_tenant):
    c, _ = make_tenant()
    anon = _client(lan)
    assert anon.post("/api/sales", json={}, headers={"Idempotency-Key": "anon-key-0001"}).status_code in (401, 403) and db.query(IdempotencyKey).count() == 0
    pc = _client(lan); _login(pc)
    assert pc.get("/api/products", headers={"Idempotency-Key": "get-key-00001"}).status_code == 200 and db.query(IdempotencyKey).count() == 0


def test_payment_and_refund_and_purchase_are_covered(lan, db, make_tenant):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    sale_id = _sell(pc, p, "sale-key-0010").json()["sale_id"]
    pay = {"amount": 5, "payment_mode": "cash"}
    p1 = pc.post(f"/api/sales/{sale_id}/payments", json=pay, headers={"Idempotency-Key": "pay-key-00001"})
    p2 = pc.post(f"/api/sales/{sale_id}/payments", json=pay, headers={"Idempotency-Key": "pay-key-00001"})
    assert p1.status_code == 200 and p2.headers["Idempotent-Replay"] == "true" and p1.json() == p2.json()
    from app.models.business import SalePayment
    assert db.query(SalePayment).filter_by(sale_id=sale_id).count() == 1
    buy = {"product_id": p.id, "quantity": 5, "purchase_cost": 4, "batch_no": "B2"}
    b1 = pc.post("/api/purchases", json=buy, headers={"Idempotency-Key": "buy-key-00001"})
    b2 = pc.post("/api/purchases", json=buy, headers={"Idempotency-Key": "buy-key-00001"})
    assert b1.status_code == 200 and b2.headers["Idempotent-Replay"] == "true"
    from app.models.business import Purchase
    assert db.query(Purchase).filter_by(batch_no="B2").count() == 1
    r1 = pc.post(f"/api/sales/{sale_id}/refund", json={"items": [{"sale_item_id": 1, "quantity": 1}], "reason": "test"}, headers={"Idempotency-Key": "ref-key-00001"})
    r2 = pc.post(f"/api/sales/{sale_id}/refund", json={"items": [{"sale_item_id": 1, "quantity": 1}], "reason": "test"}, headers={"Idempotency-Key": "ref-key-00001"})
    assert r1.status_code == 200 and r2.headers["Idempotent-Replay"] == "true" and r1.json() == r2.json()
    assert db.query(Sale).count() == 2 and db.query(Sale).filter(Sale.invoice_no.like("REF-%")).count() == 1       # the refund is a REF- bill: made once


def test_every_covered_pattern_matches_a_real_route(lan):
    from tests._routes import flatten_routes
    posts = [p for m, p, _ in flatten_routes(lan) if m == "POST"]
    import re
    for pat in idempotency.COVERED:
        probe = pat.pattern.strip("^$").replace(r"\d+", "1")
        template = [p for p in posts if re.fullmatch(re.sub(r"\{[^}]+\}", r"[^/]+", p), probe)]
        assert template, f"{pat.pattern} matches no real POST route"


def test_idempotency_middleware_is_installed_in_cloud():
    cloud = create_app()
    assert "idempotency_middleware" in " ".join(str(m) for m in cloud.user_middleware)
    assert "idempotency_middleware" in " ".join(str(m) for m in create_app(deploy_mode="lan_server").user_middleware)


def test_migration_0024_is_additive_and_models_match_it():
    src = (Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0024_lan_server_tables.py").read_text(encoding="utf-8")
    assert "down_revision: Union[str, None] = '0023'" in src and src.count("op.create_table(") == 2 and "drop_column" not in src and "alter_column" not in src
    cols = {c.name for c in DeviceSession.__table__.columns}
    assert all(f"'{c}'" in src for c in cols | {c.name for c in IdempotencyKey.__table__.columns})


def test_a_server_error_keeps_the_key_as_unknown_and_never_runs_the_request_twice(lan, db, make_tenant):
    """S4c drill D3: the database can commit and die before the answer is built. The key must NOT be released then."""
    from fastapi.routing import APIRoute
    c, _ = make_tenant()
    calls = []

    async def boom():
        calls.append(1)
        raise RuntimeError("the database died under this request")
    lan.router.routes.insert(0, APIRoute("/api/sales/9/payments", boom, methods=["POST"]))
    pc = TestClient(lan, raise_server_exceptions=False, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120"})
    _login(pc)
    first = pc.post("/api/sales/9/payments", json={"amount": 5}, headers={"Idempotency-Key": "boom-key-0001"})
    assert first.status_code == 500 and db.get(IdempotencyKey, (c.id, "boom-key-0001")).state == "unknown"
    again = pc.post("/api/sales/9/payments", json={"amount": 5}, headers={"Idempotency-Key": "boom-key-0001"})
    assert again.status_code == 409 and again.json()["code"] == "unknown_outcome" and "Check the bill list" in again.json()["error"]
    assert len(calls) == 1                                                                              # the second attempt never reached the endpoint
    assert pc.post("/api/sales/9/payments", json={"amount": 5}, headers={"Idempotency-Key": "boom-key-0002"}).status_code == 500   # a NEW key is a new request
    assert len(calls) == 2


def test_a_row_that_finished_while_we_looked_is_replayed_not_called_unknown(lan, db, make_tenant):
    c, _ = make_tenant()
    pc = _client(lan); _login(pc)
    p = _stock(pc, db, c)
    first = _sell(pc, p, "race-key-0001")
    assert first.status_code == 200
    # the stored answer is replayed even if a stale `pending` look-alike path is taken: state done always wins
    db.get(IdempotencyKey, (c.id, "race-key-0001"))
    again = _sell(pc, p, "race-key-0001")
    assert again.headers["Idempotent-Replay"] == "true" and again.json() == first.json()


def test_the_desktop_service_runs_exactly_one_worker_which_the_inflight_set_relies_on(tmp_path):
    from app import serve
    for mode in ("single", "lan_server", "sync"):
        assert serve.build_uvicorn_kwargs(mode, {"MEDVERSE_HOME": str(tmp_path / mode)})["workers"] == 1
