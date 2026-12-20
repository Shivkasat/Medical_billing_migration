"""LAN client PC (S4b): find the server, test it, trust its certificate authority, remember the address, open the server's UI.

A LAN client PC has NO backend and NO database (ADR D1): this module is part of the launcher. Everything the owner types or clicks in the
setup window ends up in functions here, so it is tested without a window. Rules:
  * the address is https only, a host name or a private IPv4 address (PC NAME preferred: a DHCP address can change), default port 8443;
  * the server is checked with `GET /api/lan/identity` over a VERIFIED TLS connection (Windows trust store + the pinned store CA);
  * a certificate that does not verify is never accepted silently: the owner compares the CA fingerprint (at least 20 hex characters) with the one
    shown on the server PC, and only then the CA is pinned and added to the CURRENT USER's trusted roots so the WebView2 window trusts it too;
  * an API version different from this launcher's is refused with a plain sentence that says which PC to update.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import tempfile
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from app.desktop import discovery
from app.desktop.lan_identity import API_COMPAT_VERSION

DEFAULT_PORT = 8443
PROBE_TIMEOUT = 4.0
MIN_FINGERPRINT_CHARS = 20
SETTINGS_FILE = "lan_client.json"
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


class AddressError(ValueError):
    pass


# ── address ───────────────────────────────────────────────────────────────────

def normalize_address(raw: str) -> str:
    """'shop-pc', 'shop-pc:9443', '192.168.1.20', 'https://shop-pc:8443/' -> 'https://host:port'. Raises AddressError with a plain sentence."""
    text = (raw or "").strip()
    if not text:
        raise AddressError("Type the server's PC name or address.")
    if re.search(r"\s", text) or "@" in text or "\\" in text:
        raise AddressError("The address must not contain spaces, '@' or backslashes.")
    low = text.lower()
    if low.startswith("http://"):
        raise AddressError("The LAN server uses a secure address (https://). Remove 'http://' or type only the PC name.")
    if low.startswith("https://"):
        text = text[8:]
    if "/" in text.rstrip("/") or "?" in text or "#" in text:
        raise AddressError("Type only the PC name or address (and port), without a path.")
    text = text.rstrip("/")
    host, port = text, DEFAULT_PORT
    if text.startswith("["):
        raise AddressError("IPv6 addresses are not supported; use the PC name or its IPv4 address.")
    if ":" in text:
        host, _, p = text.rpartition(":")
        if not p.isdigit() or not 1024 <= int(p) <= 65535:
            raise AddressError("The port must be a number between 1024 and 65535.")
        port = int(p)
    host = host.strip().rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if not _HOST_RE.match(host) or len(host) > 253:
            raise AddressError("That is not a valid PC name.") from None
    else:
        if ip.version != 4 or not (ip.is_private and not ip.is_loopback or ip.is_loopback):
            raise AddressError("That address is not on a private shop network (it should look like 192.168.x.x or 10.x.x.x).")
    return f"https://{host}:{port}" if port != 443 else f"https://{host}"


# ── settings (per Windows user) ─────────────────────────────────────────────────

@dataclass
class Settings:
    server_url: str = ""
    ca_sha256: str = ""
    saved_at: str = ""

    @classmethod
    def path(cls, base: Path) -> Path:
        return base / "lan" / SETTINGS_FILE

    @classmethod
    def load(cls, base: Path) -> "Settings":
        try:
            doc = json.loads(cls.path(base).read_text(encoding="utf-8"))
            return cls(server_url=str(doc.get("server_url", "")), ca_sha256=str(doc.get("ca_sha256", "")), saved_at=str(doc.get("saved_at", "")))
        except (OSError, ValueError, AttributeError):
            return cls()

    def save(self, base: Path) -> None:
        p = self.path(base)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".lan_client.")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"server_url": self.server_url, "ca_sha256": self.ca_sha256, "saved_at": self.saved_at}, f)
        os.replace(tmp, p)


def ca_path(base: Path) -> Path:
    return base / "lan" / "ca.pem"


# ── probing ─────────────────────────────────────────────────────────────────────

@dataclass
class Probe:
    ok: bool
    code: str                    # ok | unreachable | untrusted_certificate | not_medverse | not_lan_server | version_mismatch | bad_response
    message: str
    identity: dict = field(default_factory=dict)


def _context(ca_file: Path | None, verify: bool = True) -> ssl.SSLContext:
    if not verify:
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        return ctx
    ctx = ssl.create_default_context()                    # includes the Windows trust store
    if ca_file is not None and ca_file.is_file():
        ctx.load_verify_locations(cafile=str(ca_file))
    return ctx


def _get(url: str, ctx: ssl.SSLContext, timeout: float, limit: int = 65536) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Medverse-Launcher"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:        # noqa: S310 (https only, checked by normalize_address)
            return r.status, r.read(limit)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(limit)


def judge_identity(doc: object) -> Probe:
    """Pure: is this identity document a Medverse LAN server this launcher can work with?"""
    if not isinstance(doc, dict) or doc.get("product") != "Medverse":
        return Probe(False, "not_medverse", "That address answered, but it is not a Medverse server.")
    if doc.get("mode") != "lan_server":
        return Probe(False, "not_lan_server", "That PC runs Medverse but is not set up as a LAN Server.", doc)
    api = doc.get("api_version")
    if not isinstance(api, int):
        return Probe(False, "bad_response", "The server's answer is not understood. Update Medverse on both PCs.", doc)
    if api > API_COMPAT_VERSION:
        return Probe(False, "version_mismatch", "The server is newer than this PC. Update Medverse on THIS PC (run the newest Medverse setup).", doc)
    if api < API_COMPAT_VERSION:
        return Probe(False, "version_mismatch", "This PC is newer than the server. Update Medverse on the SERVER PC first.", doc)
    return Probe(True, "ok", "Connected.", doc)


def _certificate_problem(exc) -> Probe:
    code = getattr(exc, "verify_code", None)
    if code in (9, 10):
        return Probe(False, "certificate_expired", "The server certificate is expired or not yet valid. Check both PC clocks and restart Medverse on the server to renew it.")
    if code in (62, 64):
        return Probe(False, "certificate_name", "This address is not on the server certificate. Search again using the server PC name, or restart the server after an address change.")
    return Probe(False, "untrusted_certificate", "This PC does not trust the server's certificate yet.")


def probe(url: str, base: Path | None = None, *, timeout: float = PROBE_TIMEOUT, get=_get) -> Probe:
    try:
        ctx = _context(ca_path(base) if base else None)
    except (OSError, ValueError):
        return Probe(False, "untrusted_certificate", "The saved certificate could not be read. Compare the server fingerprint and approve Trust again.")
    try:
        status, body = get(url + "/api/lan/identity", ctx, timeout)
    except ssl.SSLCertVerificationError as exc:
        return _certificate_problem(exc)
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, ssl.SSLCertVerificationError) or (isinstance(reason, ssl.SSLError) and "CERTIFICATE_VERIFY_FAILED" in str(reason)):
            return _certificate_problem(reason)
        return Probe(False, "unreachable", "The server cannot be reached. Check that the server PC is on, on the same network, and that the address is right.")
    except (OSError, socket.timeout, ValueError):
        return Probe(False, "unreachable", "The server cannot be reached. Check that the server PC is on, on the same network, and that the address is right.")
    if status != 200:
        return Probe(False, "not_medverse", f"That address answered with an error ({status}); it is not a Medverse LAN server.")
    try:
        return judge_identity(json.loads(body.decode("utf-8")))
    except (ValueError, UnicodeDecodeError):
        return Probe(False, "not_medverse", "That address answered, but it is not a Medverse server.")


# ── trusting the store CA (trust on first use, confirmed by the owner) ───────────────

def fingerprint_of_pem(pem: bytes) -> str:
    cert = x509.load_pem_x509_certificate(pem)
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()


def fetch_ca(url: str, *, timeout: float = PROBE_TIMEOUT, get=_get) -> tuple[bytes, str]:
    """The CA download is fetched WITHOUT verification (there is nothing to verify against yet); the owner's fingerprint check is what protects it."""
    try:
        status, body = get(url + "/api/lan/ca.crt", _context(None, verify=False), timeout, 20000)
    except (OSError, urllib.error.URLError, ValueError):
        raise AddressError("The server could not be reached to get its certificate.") from None
    if status != 200 or b"BEGIN CERTIFICATE" not in body:
        raise AddressError("The server did not give a certificate. Is it a Medverse LAN server?")
    try:
        return body, fingerprint_of_pem(body)
    except ValueError:
        raise AddressError("The server's certificate file is damaged.") from None


def fingerprint_matches(full: str, typed: str) -> bool:
    t = re.sub(r"[^0-9A-Fa-f]", "", typed or "").upper()
    return len(t) >= MIN_FINGERPRINT_CHARS and full.upper().startswith(t)


def add_to_user_roots_command(pem_path: Path) -> list[str]:
    """Current USER's trusted roots (no administrator needed; Windows shows its own confirmation). WebView2 / Edge read this store."""
    return ["certutil", "-user", "-addstore", "-f", "Root", str(pem_path)]


def trust_ca(url: str, typed_fingerprint: str, base: Path, *, fetch=fetch_ca, run=subprocess.run, get=_get) -> Probe:
    pem, full = fetch(url)
    if not fingerprint_matches(full, typed_fingerprint):
        return Probe(False, "fingerprint_mismatch", f"The characters you typed do not match this server's certificate (it starts {full[:4]}...). "
                                                      "Do not continue unless you are sure this is your own server PC.")
    from app.desktop.lan_cert import validate_local_ca, LanCertError
    try:
        actual = validate_local_ca(x509.load_pem_x509_certificate(pem))
        if actual.lower() != full.lower():
            raise LanCertError("CA fingerprint changed")
    except (ValueError, LanCertError):
        return Probe(False, "invalid_ca", "This CA does not have the required local-network constraints. Nothing was trusted.")
    p = ca_path(base)
    # Validate a candidate without replacing the last successfully installed pin.
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".trust-", dir=p.parent) as staging:
            candidate_base = Path(staging)
            candidate = ca_path(candidate_base)
            candidate.parent.mkdir(parents=True)
            candidate.write_bytes(pem)
            check = probe(url, candidate_base, get=get)
            if not check.ok:
                return check
            if os.name == "nt" or run is not subprocess.run:
                kwargs = dict(capture_output=True, text=True, timeout=60)
                if os.name == "nt":
                    kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                try:
                    result = run(add_to_user_roots_command(candidate), **kwargs)
                except (OSError, subprocess.TimeoutExpired):
                    return Probe(False, "store_failed", "Windows could not complete certificate approval. Retry Trust and accept the Windows prompt.", check.identity)
                if result.returncode != 0:
                    return Probe(False, "store_failed", "Windows did not accept the certificate. Answer Yes to its security question, then try again.", check.identity)
            os.replace(candidate, p)
            return check
    except OSError:
        return Probe(False, "store_failed", "The certificate could not be saved. Check this PC's folder permissions and retry.")


def save_server(url: str, base: Path, ca_sha256: str = "", now: datetime | None = None) -> None:
    keep = ca_sha256 or Settings.load(base).ca_sha256
    Settings(server_url=url, ca_sha256=keep, saved_at=(now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")).save(base)


def discover_servers(timeout: float = 2.0, *, find=discovery.discover) -> list[dict]:
    out = []
    for s in find(timeout=timeout):
        out.append({"name": s["hostname"], "address": f"{s.get('address') or s['hostname']}:{s['port']}", "ips": s.get("ips") or [], "version": s.get("app_version")})
    return out
