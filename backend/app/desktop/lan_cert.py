"""LAN Server certificates (ADR D3, step S4a): one per-store local CA, one server certificate issued by it.

    <config>/tls/ca.pem        public CA certificate (copied to every LAN client PC; safe to hand out)
    <config>/tls/ca.key        CA private key: stays on the server, never leaves it, owner-only
    <config>/tls/server.pem    server certificate (leaf) issued by the CA
    <config>/tls/server.key    server private key

The CA carries a CRITICAL name constraint: it may sign only this PC's host name, `<name>.local`, `localhost` and private IP ranges. A stolen CA
file therefore cannot sign a certificate for google.com or a bank. Consequence (documented in DECISIONS D3 addendum): a PC RENAME needs a new CA,
and every LAN client PC must trust the new one (`lan-cert rotate-ca`). A change of IP address inside the private ranges only re-issues the
server certificate; clients keep trusting the same CA.

Everything here is pure `cryptography` (already a dependency); no OpenSSL command line, nothing compiled, nothing downloaded.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import socket
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_DAYS = 3650
SERVER_DAYS = 730
RENEW_SERVER_BEFORE_DAYS = 30
RENEW_CA_BEFORE_DAYS = 90
PRIVATE_NETS = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16")
_HOST_RE_BAD = set(" /\\:;,'\"<>@")


class LanCertError(RuntimeError):
    pass


def validate_local_ca(cert: x509.Certificate) -> str:
    """Validate the generated CA contract before adding it to a trust store."""
    try:
        cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        org = cert.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
        if (len(cn) != 1 or not cn[0].value.startswith("Medverse LAN CA ")
                or len(org) != 1 or org[0].value != "Medverse" or cert.issuer != cert.subject):
            raise ValueError("Unexpected LAN CA identity")
        basic = cert.extensions.get_extension_for_class(x509.BasicConstraints)
        if not basic.critical or not basic.value.ca or basic.value.path_length != 0:
            raise ValueError("LAN CA must have a critical path length of zero")
        usage = cert.extensions.get_extension_for_class(x509.KeyUsage)
        if not usage.critical or not usage.value.key_cert_sign or not usage.value.crl_sign:
            raise ValueError("Unexpected LAN CA key usage")
        constraints = cert.extensions.get_extension_for_class(x509.NameConstraints)
        if not constraints.critical or constraints.value.excluded_subtrees:
            raise ValueError("Unexpected LAN CA name constraints")
        names = constraints.value.permitted_subtrees or []
        dns = [n.value.lower() for n in names if isinstance(n, x509.DNSName)]
        ips = [str(n.value) for n in names if isinstance(n, x509.IPAddress)]
        hosts = [n for n in dns if n != "localhost" and "." not in n]
        if (len(hosts) != 1 or not hosts[0] or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in hosts[0])
                or len(dns) != 3 or set(dns) != {hosts[0], hosts[0] + ".local", "localhost"}
                or len(ips) != len(PRIVATE_NETS) or set(ips) != set(PRIVATE_NETS)
                or len(names) != len(dns) + len(ips)):
            raise ValueError("LAN CA permitted names or IP ranges do not match the installation contract")
        now = datetime.now(timezone.utc)
        if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
            raise ValueError("LAN CA is not currently valid")
        cert.verify_directly_issued_by(cert)
        return cert.fingerprint(hashes.SHA256()).hex()
    except Exception as exc:
        raise LanCertError(f"LAN CA validation failed: {exc}") from None


@dataclass
class TlsPaths:
    dir: Path

    @property
    def ca_cert(self) -> Path: return self.dir / "ca.pem"
    @property
    def ca_key(self) -> Path: return self.dir / "ca.key"
    @property
    def server_cert(self) -> Path: return self.dir / "server.pem"
    @property
    def server_key(self) -> Path: return self.dir / "server.key"


@dataclass
class EnsureResult:
    ca_created: bool = False
    server_issued: bool = False
    reasons: list[str] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def clean_hostname(name: str) -> str:
    n = (name or "").strip().lower().rstrip(".")
    if not n or len(n) > 63 or any(c in _HOST_RE_BAD for c in n) or not n.isascii():
        raise LanCertError(f"The PC name {name!r} cannot be used in a certificate (ASCII letters, digits and '-' only, up to 63 characters).")
    return n


def local_hostname() -> str:
    return clean_hostname(os.environ.get("MEDVERSE_LAN_HOSTNAME") or socket.gethostname().split(".")[0])


def private_ips(extra: list[str] | None = None) -> list[str]:
    """This PC's private IPv4 addresses (certificate SAN + identity page). MEDVERSE_LAN_IPS=a,b overrides detection."""
    found: list[str] = []
    override = (os.environ.get("MEDVERSE_LAN_IPS") or "").strip()
    candidates = [x.strip() for x in override.split(",") if x.strip()] if override else []
    if not override:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                candidates.append(info[4][0])
        except OSError:
            pass
        try:                                              # the address of the interface that would reach the LAN (no packet is sent)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))
                candidates.append(s.getsockname()[0])
        except OSError:
            pass
    for c in [*candidates, *(extra or [])]:
        try:
            ip = ipaddress.ip_address(c)
        except ValueError:
            continue
        if ip.version == 4 and any(ip in ipaddress.ip_network(n) for n in PRIVATE_NETS) and not ip.is_loopback and str(ip) not in found:
            found.append(str(ip))
    return sorted(found, key=lambda x: tuple(int(p) for p in x.split(".")))


def desired_names(hostname: str, ips: list[str]) -> tuple[list[str], list[str]]:
    return [hostname, f"{hostname}.local", "localhost"], sorted({*ips, "127.0.0.1"})


# ── key / certificate construction ────────────────────────────────────────────

def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Medverse"), x509.NameAttribute(NameOID.COMMON_NAME, cn[:64])])


def _ski(key) -> x509.SubjectKeyIdentifier:
    return x509.SubjectKeyIdentifier.from_public_key(key.public_key())


def make_ca(hostname: str, store_label: str, now: datetime | None = None) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    now = now or _now()
    key = ec.generate_private_key(ec.SECP256R1())
    subtrees = [x509.DNSName(hostname), x509.DNSName(f"{hostname}.local"), x509.DNSName("localhost"),
                *[x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVATE_NETS]]
    cert = (x509.CertificateBuilder().subject_name(_name(f"Medverse LAN CA {store_label}")).issuer_name(_name(f"Medverse LAN CA {store_label}"))
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.NameConstraints(permitted_subtrees=subtrees, excluded_subtrees=None), critical=True)
            .add_extension(_ski(key), critical=False)
            .sign(key, hashes.SHA256()))
    return cert, key


def issue_server_cert(ca_cert: x509.Certificate, ca_key, hostname: str, ips: list[str], now: datetime | None = None
                      ) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    now = now or _now()
    key = ec.generate_private_key(ec.SECP256R1())
    dns, addrs = desired_names(hostname, ips)
    san = [*[x509.DNSName(d) for d in dns], *[x509.IPAddress(ipaddress.ip_address(a)) for a in addrs]]
    not_after = min(now + timedelta(days=SERVER_DAYS), ca_cert.not_valid_after_utc - timedelta(days=1))
    cert = (x509.CertificateBuilder().subject_name(_name(hostname)).issuer_name(ca_cert.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5)).not_valid_after(not_after)
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False)
            .add_extension(_ski(key), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return cert, key


# ── files ─────────────────────────────────────────────────────────────────────

def _write_atomic(path: Path, data: bytes, private: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if private:
            try:
                os.chmod(tmp, 0o600)           # POSIX; on Windows the folder ACL (installer_tool acl) is what protects it
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _pem_cert(c: x509.Certificate) -> bytes:
    return c.public_bytes(serialization.Encoding.PEM)


def _pem_key(k) -> bytes:
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def load_cert(path: Path) -> x509.Certificate | None:
    try:
        return x509.load_pem_x509_certificate(path.read_bytes())
    except (OSError, ValueError):
        return None


def load_key(path: Path):
    try:
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (OSError, ValueError, TypeError):
        return None


def fingerprint_sha256(cert: x509.Certificate) -> str:
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()


def _san(cert: x509.Certificate) -> tuple[set[str], set[str]]:
    ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return set(ext.get_values_for_type(x509.DNSName)), {str(i) for i in ext.get_values_for_type(x509.IPAddress)}


def _ca_permits_host(ca: x509.Certificate, hostname: str) -> bool:
    try:
        nc = ca.extensions.get_extension_for_class(x509.NameConstraints).value
    except x509.ExtensionNotFound:
        return False
    return hostname in nc.permitted_subtrees_names() if hasattr(nc, "permitted_subtrees_names") else \
        any(isinstance(s, x509.DNSName) and s.value == hostname for s in (nc.permitted_subtrees or []))


def ensure_lan_tls(tls_dir: Path, hostname: str | None = None, ips: list[str] | None = None, *, now: datetime | None = None,
                   store_label: str = "") -> EnsureResult:
    """Create what is missing, renew what is about to expire, re-issue when the name or IP set changed. Idempotent."""
    now = now or _now()
    host = clean_hostname(hostname) if hostname else local_hostname()
    ip_list = private_ips() if ips is None else list(ips)
    p, res = TlsPaths(Path(tls_dir)), EnsureResult()
    ca, ca_key = load_cert(p.ca_cert), load_key(p.ca_key)
    why = None
    if ca is None or ca_key is None:
        why = "no CA yet"
    elif ca.not_valid_after_utc - now < timedelta(days=RENEW_CA_BEFORE_DAYS):
        why = "CA about to expire"
    elif not _ca_permits_host(ca, host):
        why = f"PC name changed to {host}: the CA's name constraint no longer permits it"
    if why:
        ca, ca_key = make_ca(host, store_label or host, now)
        _write_atomic(p.ca_key, _pem_key(ca_key), True)
        _write_atomic(p.ca_cert, _pem_cert(ca), False)
        res.ca_created = True
        res.reasons.append(why)
    srv, srv_key = load_cert(p.server_cert), load_key(p.server_key)
    dns, addrs = desired_names(host, ip_list)
    reissue = None
    if res.ca_created or srv is None or srv_key is None:
        reissue = "no server certificate" if not res.ca_created else "new CA"
    elif srv.not_valid_after_utc - now < timedelta(days=RENEW_SERVER_BEFORE_DAYS):
        reissue = "server certificate about to expire"
    else:
        have_dns, have_ips = _san(srv)
        if have_dns != set(dns) or have_ips != set(addrs):
            reissue = "host name or IP addresses changed"
        elif srv.issuer != ca.subject:
            reissue = "issued by a different CA"
        else:
            try:
                srv.verify_directly_issued_by(ca)
            except Exception:
                reissue = "signature does not match the CA"
    if reissue:
        srv, srv_key = issue_server_cert(ca, ca_key, host, ip_list, now)
        _write_atomic(p.server_key, _pem_key(srv_key), True)
        _write_atomic(p.server_cert, _pem_cert(srv), False)
        res.server_issued = True
        res.reasons.append(reissue)
    return res


def rotate_ca(tls_dir: Path, **kw) -> EnsureResult:
    """Throw the CA away on purpose (PC renamed, CA key suspected stolen). Every client must trust the new CA afterwards."""
    p = TlsPaths(Path(tls_dir))
    for f in (p.ca_cert, p.ca_key, p.server_cert, p.server_key):
        try:
            f.unlink()
        except FileNotFoundError:
            pass
    return ensure_lan_tls(tls_dir, **kw)


def describe(tls_dir: Path) -> dict:
    """Public facts only (no key material, no path of a key): safe for the pre-login identity page."""
    p = TlsPaths(Path(tls_dir))
    ca, srv = load_cert(p.ca_cert), load_cert(p.server_cert)
    if ca is None or srv is None:
        return {"ready": False}
    dns, ips = _san(srv)
    return {"ready": True, "ca_sha256": fingerprint_sha256(ca), "ca_not_after": ca.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "server_not_after": srv.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "names": sorted(dns), "ips": sorted(ips)}


def ca_public_pem(tls_dir: Path) -> bytes | None:
    c = load_cert(TlsPaths(Path(tls_dir)).ca_cert)
    return _pem_cert(c) if c is not None else None
