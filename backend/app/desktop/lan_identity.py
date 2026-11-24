"""What a LAN Server says about itself (S4a, item 2). Public facts only: nothing here is a secret and nothing identifies a customer or a user."""
from __future__ import annotations

import os

from app import runtime
from app.desktop import lan_cert
from app.version import app_version

# Bumped ONLY when the HTTP API changes in a way an older client cannot cope with. A client (S4b) refuses a server whose api_version differs and
# says "update this PC / update the server". 1 = the API of Medverse 1.0.
API_COMPAT_VERSION = 1


def server_port(env=None) -> int:
    e = os.environ if env is None else env
    try:
        return int((e.get("MEDVERSE_PORT") or "").strip() or 8443)
    except ValueError:
        return 8443


def base_info(env=None) -> dict:
    """No database needed: used by the UDP discovery answer and as the first half of the HTTPS identity page."""
    paths = runtime.resolve_paths(env)
    tls = lan_cert.describe(paths.tls)
    return {"hostname": lan_cert.local_hostname(), "ips": lan_cert.private_ips(), "port": server_port(env), "app_version": app_version(),
            "api_version": API_COMPAT_VERSION, "ca_sha256": tls.get("ca_sha256")}
