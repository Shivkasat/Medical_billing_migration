"""Proof that PostgreSQL is NOT reachable from the network (S4a, item 1). PostgreSQL listens on 127.0.0.1 only (pg_manager passes
`-c listen_addresses=127.0.0.1`); this module checks it from the outside: it tries to connect to the database port on each of this PC's
non-loopback addresses. Run by the installer's check step and by `python -m app.desktop.cli lan-check` (and by tests with real sockets)."""
from __future__ import annotations

import socket

from app.desktop.lan_cert import private_ips


def reachable(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def non_loopback_addresses() -> list[str]:
    ips = set(private_ips())
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


def exposed_on(port: int, addresses: list[str] | None = None) -> list[str]:
    """Addresses on which `port` accepts a connection although it must not (empty list = good)."""
    return [a for a in (addresses if addresses is not None else non_loopback_addresses()) if reachable(a, port)]
