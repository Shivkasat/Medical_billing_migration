"""LAN server discovery (S4a, item 4): UDP broadcast, stdlib only.

Why UDP broadcast and not mDNS: mDNS needs a third-party package (zeroconf; one more thing to freeze with Nuitka and to patch), Windows already
runs its own mDNS responder that competes for port 5353, and many shop routers drop multicast on Wi-Fi while subnet broadcast works exactly where
the app itself works. UDP broadcast uses only `socket` (nothing to compile), one UDP port (default 8444) and the same Private-profile firewall rule.
It is a CONVENIENCE: the client wizard always also offers typing the host name or IP (host name preferred: an IP address from DHCP can change).

Protocol: client sends exactly b"MEDVERSE-DISCOVER/1"; a server answers the sender with one JSON datagram (< 1 kB):
  {"magic": "medverse-lan/1", "hostname", "ips", "port", "app_version", "api_version", "ca_sha256"}
No store name, no user, no customer data, nothing secret. Anything else received is ignored silently. Replies are rate limited.
"""
from __future__ import annotations

import json
import os
import ipaddress
import subprocess
import logging
import socket
import threading
import time
from typing import Callable

log = logging.getLogger("medverse.discovery")
DISCOVERY_PORT = 8444
REQUEST = b"MEDVERSE-DISCOVER/1"
MAGIC = "medverse-lan/1"
MAX_REPLY = 1000
MAX_REPLIES_PER_SECOND = 20


def build_reply(info: dict) -> bytes:
    keep = {k: info.get(k) for k in ("hostname", "ips", "port", "app_version", "api_version", "ca_sha256")}
    data = json.dumps({"magic": MAGIC, **keep}, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_REPLY:
        raise ValueError("discovery reply too large")
    return data


def parse_reply(data: bytes) -> dict | None:
    if len(data) > MAX_REPLY:
        return None
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("magic") != MAGIC or not isinstance(doc.get("hostname"), str) or not isinstance(doc.get("port"), int):
        return None
    ips = doc.get("ips")
    if not (isinstance(ips, list) and all(isinstance(i, str) for i in ips)):
        return None
    return {k: doc.get(k) for k in ("hostname", "ips", "port", "app_version", "api_version", "ca_sha256")}


class DiscoveryResponder:
    def __init__(self, info_provider: Callable[[], dict], *, port: int = DISCOVERY_PORT, bind: str = "0.0.0.0", clock=time.monotonic):
        self.info_provider, self.port, self.bind, self._clock = info_provider, port, bind, clock
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._window = (0, 0)
        self.answered = 0

    def start(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.bind, self.port))
        s.settimeout(0.5)
        self._sock = s
        self.port = s.getsockname()[1]
        self._thread = threading.Thread(target=self._loop, name="medverse-discovery", daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        if self._sock:
            self._sock.close()

    def _allowed(self) -> bool:
        sec = int(self._clock())
        start, n = self._window
        if start != sec:
            self._window = (sec, 1)
            return True
        if n >= MAX_REPLIES_PER_SECOND:
            return False
        self._window = (sec, n + 1)
        return True

    def handle(self, data: bytes, addr) -> bytes | None:
        """Pure part (tested without a socket): the answer for one datagram, or None."""
        if data != REQUEST or not self._allowed():
            return None
        try:
            return build_reply(self.info_provider())
        except Exception:
            log.warning("discovery reply could not be built")
            return None

    def _loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                return
            reply = self.handle(data, addr)
            if reply is not None:
                try:
                    self._sock.sendto(reply, addr)
                    self.answered += 1
                except OSError:
                    pass


def broadcast_targets() -> list[str]:
    """Directed broadcasts on every Windows IPv4 subnet, plus legacy fallback.

    The command is fixed (no user-supplied shell code) and returns only adapter
    addresses/prefixes. Failure retains manual entry and limited broadcast.
    """
    targets = {"255.255.255.255"}
    if os.name == "nt":
        try:
            executable = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
            result = subprocess.run([executable, "-NoProfile", "-NonInteractive", "-Command",
                "Get-NetIPAddress -AddressFamily IPv4 | Select-Object IPAddress,PrefixLength | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            rows = json.loads(result.stdout) if result.returncode == 0 else []
            for row in ([rows] if isinstance(rows, dict) else rows):
                address = ipaddress.ip_interface(f"{row['IPAddress']}/{row['PrefixLength']}")
                if address.version == 4 and address.ip.is_private and not address.ip.is_loopback and not address.ip.is_link_local and address.network.prefixlen < 31:
                    targets.add(str(address.network.broadcast_address))
        except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
            log.info("Adapter discovery unavailable; using limited broadcast")
    return sorted(targets)


def discover(timeout: float = 2.0, *, port: int = DISCOVERY_PORT, targets: list[str] | None = None) -> list[dict]:
    """Client side (used by the S4b wizard). Returns the distinct servers that answered within `timeout` seconds."""
    found: dict[tuple, dict] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.3)
        for t in targets or broadcast_targets():
            try:
                s.sendto(REQUEST, (t, port))
            except OSError:
                continue
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, addr = s.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            doc = parse_reply(data)
            if doc is not None:
                doc["address"] = addr[0]
                found[(doc["hostname"], doc["port"])] = doc
    finally:
        s.close()
    return sorted(found.values(), key=lambda d: d["hostname"])
