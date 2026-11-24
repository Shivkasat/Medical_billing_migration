"""The read-only gate (S3b). core/deps.py calls `write_block_reason` on every write request, in desktop modes only.

Fail closed: in a desktop mode without an initialised licence manager every write is refused.
"""
from __future__ import annotations

from app.licensing.manager import LicenceManager

_manager: LicenceManager | None = None


def set_manager(m: LicenceManager | None) -> None:
    global _manager
    _manager = m


def get_manager() -> LicenceManager | None:
    return _manager


def write_block_reason(client_code: str | None) -> str | None:
    """None = writes allowed. Otherwise the text of the 403 answer. `client_code` comes from the request's own client row (no extra query)."""
    m = _manager
    if m is None:
        return "Licence check is not available. Read-only mode."
    status = m.status(local_tenant=client_code)
    if status.writable:
        m.touch(local_tenant=client_code)
        return None
    return f"{status.message} Read-only mode."
