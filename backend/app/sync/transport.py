"""HTTPS client for the sync server (S5c). Standard library only (no new dependency), same rules as the licence client: https only (http for localhost), no
redirects, bounded answers. A network problem is `TransportError` (= no verdict, try again later), never a sync decision."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

MAX_BODY = 8 * 1024 * 1024
_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


class TransportError(Exception):
    pass


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict | None

    @property
    def code(self) -> str | None:
        err = (self.body or {}).get("error") if self.body else None
        return err.get("code") if isinstance(err, dict) and isinstance(err.get("code"), str) else None


class Transport(Protocol):
    def request(self, method: str, path: str, token: str, *, json_body: dict | None = None, params: dict | None = None) -> Reply: ...


def validate_base_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(u)
    if (parts.scheme == "https" and parts.hostname) or (parts.scheme == "http" and parts.hostname in _LOOPBACK):
        return u
    raise TransportError("The sync server address must be https:// (http only for localhost).")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class HttpTransport:
    def __init__(self, base_url: str, *, timeout: float = 30.0, user_agent: str = "Medverse-Desktop-Sync"):
        self.base_url, self.timeout, self.user_agent = validate_base_url(base_url), timeout, user_agent
        self._opener = urllib.request.build_opener(_NoRedirect)

    def request(self, method: str, path: str, token: str, *, json_body: dict | None = None, params: dict | None = None) -> Reply:
        url = self.base_url + path + (("?" + urllib.parse.urlencode(params)) if params else "")
        data = json.dumps(json_body, separators=(",", ":")).encode() if json_body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                                                                            "Accept": "application/json", "User-Agent": self.user_agent})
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
            raise TransportError(f"sync server not reachable ({type(exc).__name__})") from None
        if len(raw) > MAX_BODY:
            return Reply(status, None)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return Reply(status, None)
        return Reply(status, body if isinstance(body, dict) else None)
