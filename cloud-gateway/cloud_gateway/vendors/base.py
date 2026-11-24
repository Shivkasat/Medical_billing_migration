"""One tiny HTTP seam for all providers. Production uses urllib (standard library); tests inject a fake, so no test ever touches the network."""
from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol


class NetworkError(Exception):
    """No answer from the provider (DNS, connect, TLS, timeout). Carries no URL, header or body."""


@dataclass(frozen=True)
class HttpResult:
    status: int
    body: bytes


class HttpFn(Protocol):
    def __call__(self, method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> HttpResult: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)
MAX_RESPONSE = 4 * 1024 * 1024


def urllib_http(method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> HttpResult:
    if not url.startswith("https://"):
        raise NetworkError("only https providers are called")
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with _opener.open(req, timeout=timeout) as resp:      # noqa: S310 (https only, checked above)
            return HttpResult(resp.status, resp.read(MAX_RESPONSE))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_RESPONSE)
        except Exception:
            raw = b""
        return HttpResult(exc.code, raw)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise NetworkError(type(exc).__name__) from None
