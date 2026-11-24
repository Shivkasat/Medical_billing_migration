"""HTTPS client for the cloud gateway. Standard library only. The licence token is the only credential and it is sent only in the
Authorization header, never logged. Redirects are refused; https is mandatory except for a loopback development gateway."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol

from app.gateway.errors import GatewayError

log = logging.getLogger("medverse.gateway")
MAX_REPLY = 2 * 1024 * 1024
_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


class TransportError(Exception):
    """No usable answer (network, timeout, TLS). Carries no URL, header or body."""


@dataclass(frozen=True)
class Reply:
    status: int
    body: dict | None


class Transport(Protocol):
    def request(self, method: str, path: str, body: dict | None, headers: dict, timeout: float) -> Reply: ...


def validate_base_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(u)
    if not u:
        raise GatewayError("not_configured")
    if (parts.scheme == "https" and parts.hostname) or (parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK):
        return u
    raise GatewayError("not_configured", "The Medverse cloud address must be https:// (http only for localhost).")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class HttpTransport:
    def __init__(self, base_url: str):
        self.base_url = validate_base_url(base_url)
        self._opener = urllib.request.build_opener(_NoRedirect)

    def request(self, method: str, path: str, body: dict | None, headers: dict, timeout: float) -> Reply:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        h = {"Accept": "application/json", "User-Agent": "Medverse-Desktop", **headers}
        if data is not None:
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=h)
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                status, raw = resp.status, resp.read(MAX_REPLY + 1)
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                raw = exc.read(MAX_REPLY + 1)
            except Exception:
                raw = b""
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise TransportError(type(exc).__name__) from None
        if len(raw) > MAX_REPLY:
            return Reply(status, None)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return Reply(status, None)
        return Reply(status, parsed if isinstance(parsed, dict) else None)


class GatewayClient:
    """credentials() -> (token, tenant_id), or raises GatewayError('licence_unavailable', ...). refresh() tries one licence refresh."""

    def __init__(self, *, transport_factory: Callable[[], Transport], credentials: Callable[[], tuple[str, str]],
                 refresh: Callable[[], None] | None = None):
        self._transport_factory, self._credentials, self._refresh = transport_factory, credentials, refresh

    def configured(self) -> bool:
        try:
            self._transport_factory()
            self._credentials()
            return True
        except GatewayError:
            return False

    def _call(self, method: str, path: str, body: dict | None, timeout: float, _retried: bool = False) -> dict:
        transport = self._transport_factory()                       # GatewayError(not_configured)
        token, tenant = self._credentials()                         # GatewayError(licence_unavailable)
        try:
            reply = transport.request(method, path, body, {"Authorization": f"Bearer {token}", "X-Medverse-Tenant": tenant}, timeout)
        except TransportError:
            raise GatewayError("no_internet") from None
        data = reply.body
        if 200 <= reply.status < 300 and isinstance(data, dict) and data.get("success") is True:
            return data
        err = (data or {}).get("error") if isinstance(data, dict) else None
        if not isinstance(err, dict) or not isinstance(err.get("code"), str):
            log.warning("gateway answered HTTP %s without an error body", reply.status)
            raise GatewayError("bad_response", http=reply.status)
        code, details = err["code"], err.get("details") if isinstance(err.get("details"), dict) else {}
        if code == "token_stale" and not _retried and self._refresh is not None:
            try:
                self._refresh()
            except Exception:
                log.warning("licence refresh before a gateway retry failed")
            return self._call(method, path, body, timeout, _retried=True)
        log.info("gateway refused (%s) HTTP %s", code, reply.status)
        raise GatewayError(code, http=reply.status, details=details)

    # --- services
    def bill_scan(self, image_base64: str, mime_type: str) -> dict:
        return self._call("POST", "/v1/bill-scan", {"image_base64": image_base64, "mime_type": mime_type}, 100.0)

    def send_email(self, payload: dict) -> dict:
        return self._call("POST", "/v1/email/send", payload, 25.0)

    def send_whatsapp(self, payload: dict) -> dict:
        return self._call("POST", "/v1/whatsapp/send", payload, 20.0)

    def usage(self) -> dict:
        return self._call("GET", "/v1/usage", None, 10.0)
