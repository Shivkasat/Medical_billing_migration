"""Operator-managed block list: the only way this stateless gateway learns that a licence was revoked EARLIER than the token age limit.

File format (JSON, re-read when its modification time changes; a missing file = empty list, a damaged file keeps the last good list):
    {"tenants": ["CL-1234ABCD"], "licences": ["<licence uuid>"], "devices": ["<device uuid>"]}
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

log = logging.getLogger("cloud_gateway.denylist")


class Denylist:
    def __init__(self, path: Path | None):
        self.path = path
        self._mtime: float | None = None
        self._lock = threading.Lock()
        self.tenants: frozenset[str] = frozenset()
        self.licences: frozenset[str] = frozenset()
        self.devices: frozenset[str] = frozenset()

    def _refresh(self) -> None:
        if self.path is None:
            return
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return
        if mtime == self._mtime:
            return
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("not an object")
            self.tenants = frozenset(str(x) for x in doc.get("tenants") or [])
            self.licences = frozenset(str(x) for x in doc.get("licences") or [])
            self.devices = frozenset(str(x) for x in doc.get("devices") or [])
            self._mtime = mtime
        except (OSError, ValueError, TypeError) as exc:
            log.error("denylist file is damaged (%s); the previous list stays active", type(exc).__name__)
            self._mtime = mtime

    def blocked(self, payload: dict) -> bool:
        with self._lock:
            self._refresh()
            return (payload.get("tenant_id") in self.tenants or payload.get("licence_id") in self.licences
                    or payload.get("device_id") in self.devices)
