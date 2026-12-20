"""
Run the backend for a DESKTOP install (single / lan_server / sync) with exactly ONE uvicorn worker.

    cd backend
    set DEPLOY_MODE=single            (PowerShell: $env:DEPLOY_MODE="single")
    python -m app.serve

Cloud keeps using `uvicorn app.main:app` / the Procfile; this module refuses DEPLOY_MODE=cloud on purpose so a desktop
launcher can never start the SaaS by mistake. The Windows service wrapper (S2c) will call the same function.

  single / sync : 127.0.0.1 only, plain HTTP, default port 8470            (ADR D3)
  lan_server    : 0.0.0.0, HTTPS only, default port 8443; needs MEDVERSE_TLS_CERT + MEDVERSE_TLS_KEY (files made by
                  the per-store CA in S4a). Without them it refuses to start: cookie_secure=true would make a plain-HTTP
                  login silently fail on every client PC.
Ports are proposals (ARCHITECTURE.md section 4): override with MEDVERSE_PORT.
"""
from __future__ import annotations

import os
import sys

from app import runtime
from app.config import settings

DEFAULT_PORTS = {runtime.SINGLE: 8470, runtime.SYNC: 8470, runtime.LAN_SERVER: 8443}


def bind_host(mode: str, env) -> str:
    """single / sync: always 127.0.0.1. lan_server: 0.0.0.0 (every network card) unless MEDVERSE_BIND names one IPv4 address of this PC."""
    if mode != runtime.LAN_SERVER:
        return "127.0.0.1"
    raw = (env.get("MEDVERSE_BIND") or "").strip()
    if not raw:
        return "0.0.0.0"
    import ipaddress
    try:
        ip = ipaddress.IPv4Address(raw)
    except ValueError:
        raise RuntimeError(f"MEDVERSE_BIND={raw!r} must be one IPv4 address, e.g. 192.168.1.20 (or empty for all).") from None
    if ip.is_multicast or ip.is_loopback or ip.is_link_local:
        raise RuntimeError("MEDVERSE_BIND is not a usable address.")
    return str(ip)


def _own_certificate(env) -> tuple[str, str]:
    from app.desktop import lan_cert

    paths = runtime.resolve_paths(env)
    result = lan_cert.ensure_lan_tls(paths.tls)
    if result.ca_created or result.server_issued:
        print("LAN certificate:", "; ".join(result.reasons), file=sys.stderr)      # reasons only, never a key
    tp = lan_cert.TlsPaths(paths.tls)
    return str(tp.server_cert), str(tp.server_key)


def build_uvicorn_kwargs(mode: str, environ=None) -> dict:
    env = os.environ if environ is None else environ
    if mode == runtime.CLOUD:
        raise RuntimeError("app.serve is for desktop installs. Cloud runs with `uvicorn app.main:app` (see Procfile).")
    runtime.require_backend_mode(mode)
    runtime.check_single_worker(mode, env)
    port_raw = (env.get("MEDVERSE_PORT") or "").strip()
    try:
        port = int(port_raw) if port_raw else DEFAULT_PORTS[mode]
    except ValueError:
        raise RuntimeError(f"MEDVERSE_PORT={port_raw!r} is not a number.") from None
    if not 1024 <= port <= 65535:
        raise RuntimeError(f"MEDVERSE_PORT={port} must be between 1024 and 65535.")
    kwargs = {
        "app": "app.main:app",
        "host": bind_host(mode, env),
        "port": port,
        "workers": 1,
        "proxy_headers": False,    # nothing sits in front of a desktop server; never trust X-Forwarded-For
        "server_header": False,
    }
    if mode == runtime.LAN_SERVER:
        cert = (env.get("MEDVERSE_TLS_CERT") or "").strip()
        key = (env.get("MEDVERSE_TLS_KEY") or "").strip()
        if not (cert or key):                    # normal case: the per-store CA of S4a (created on the first start, renewed when needed)
            cert, key = _own_certificate(env)
        if not (cert and key and os.path.isfile(cert) and os.path.isfile(key)):
            raise RuntimeError(
                "DEPLOY_MODE=lan_server needs HTTPS: set MEDVERSE_TLS_CERT and MEDVERSE_TLS_KEY to existing files, "
                "or leave both empty to use the store's own certificate authority."
            )
        kwargs["ssl_certfile"] = cert
        kwargs["ssl_keyfile"] = key
    return kwargs


def _start_discovery(mode: str, env=None):
    """lan_server only: answer the UDP broadcast of client PCs looking for this server (MEDVERSE_DISCOVERY=0 switches it off)."""
    e = os.environ if env is None else env
    if mode != runtime.LAN_SERVER or (e.get("MEDVERSE_DISCOVERY") or "1").strip() == "0":
        return
    from app.desktop.discovery import DISCOVERY_PORT, DiscoveryResponder
    from app.desktop.lan_identity import base_info

    try:
        port = int((e.get("MEDVERSE_DISCOVERY_PORT") or "").strip() or DISCOVERY_PORT)
        responder = DiscoveryResponder(lambda: base_info(e), port=port)
        responder.start()
        return responder
    except (OSError, ValueError) as exc:      # discovery is a convenience: the server must still start (clients can type the address)
        print(f"Discovery is off ({type(exc).__name__}); clients must type the server address.", file=sys.stderr)


def main() -> int:
    kwargs = build_uvicorn_kwargs(settings.deploy_mode)
    responder = _start_discovery(settings.deploy_mode)
    import uvicorn
    try:
        uvicorn.run(**kwargs)
    finally:
        if responder is not None:
            responder.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
