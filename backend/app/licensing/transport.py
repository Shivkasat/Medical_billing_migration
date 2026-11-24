"""HTTPS client for the licence server (S3b). Standard library only (no new dependency).

* A network problem, a timeout, a non-JSON answer (captive portal) or any 5xx is a TransportError / an `ok=False` reply that the manager treats
  as "no verdict": the last token and its grace period stay as they were.
* Redirects are refused (a licence API never redirects; a redirect to http would drop TLS).
* https is mandatory, except http://127.0.0.1 / localhost / ::1 for a local development server (S3a server on the same PC).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

MAX_BODY = 64 * 1024
_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


class TransportError(Exception):
    """No usable answer from the server (never a licence verdict)."""


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict | None


class Transport(Protocol):
    def post(self, path: str, body: dict) -> Reply: ...


def validate_base_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        raise TransportError("The licence server address is not set (MEDVERSE_LICENSE_SERVER_URL).")
    parts = urllib.parse.urlsplit(u)
    host = (parts.hostname or "")
    if parts.scheme == "https" and host:
        return u
    if parts.scheme == "http" and host in _LOOPBACK:
        return u
    raise TransportError("The licence server address must be https:// (http only for localhost).")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class HttpTransport:
    def __init__(self, base_url: str, *, timeout: float = 15.0, user_agent: str = "Medverse-Desktop"):
        self.base_url = validate_base_url(base_url)
        self.timeout = timeout
        self.user_agent = user_agent
        self._opener = urllib.request.build_opener(_NoRedirect)

    def post(self, path: str, body: dict) -> Reply:
        req = urllib.request.Request(
            self.base_url + path, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": self.user_agent})
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                status, raw = resp.status, resp.read(MAX_BODY + 1)
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                raw = exc.read(MAX_BODY + 1)
            except Exception:
                raw = b""
        except (urllib.error.URLError, OSError, ValueError) as exc:
            # The exception text can contain the URL; it never contains the request body.
            raise TransportError(f"licence server not reachable ({type(exc).__name__})") from None
        if len(raw) > MAX_BODY:
            return Reply(status, None)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return Reply(status, None)
        return Reply(status, data if isinstance(data, dict) else None)
