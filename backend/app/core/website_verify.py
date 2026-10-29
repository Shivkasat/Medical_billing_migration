"""
Probe of the REAL serving path of a published custom site (stdlib only, so scripts/verify_custom_site.py can reuse it).

It talks HTTP(S) to a base URL while sending the shop's Host header, exactly like a browser / reverse proxy would, and checks:
  site            GET /                       200 HTML, with the X-Site-Version header of the expected version
  spa_fallback    GET /<unknown>/<route>      the app shell of the same version (client-side routes work after a refresh)
  missing_file    GET /_next/static/..missing 404 (a missing file is never the shell)
  health          GET /healthz                200 {"status": "ok"} from the app itself (not the custom site)
  api             GET /api/storefront/public/host-kind   200 JSON from the app (not the custom site) and kind == storefront
  csrf_cookie     the /healthz response sets the csrf_token cookie (needed by the site's POST calls)
  forwarded_host  GET / with a spoofed X-Forwarded-Host still returns THIS shop's site (the header is not trusted)
It never follows redirects. A passing probe through the real proxy is the only thing that justifies calling a site live.
"""
from __future__ import annotations

import http.client
import json
import ssl
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class ProbeResult:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    def as_dict(self) -> dict:
        return {"ok": self.ok, "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in self.checks]}


def _get(base_url: str, host: str, path: str, extra: dict | None = None, timeout: float = 6.0):
    parts = urlsplit(base_url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(parts.hostname, port, timeout=timeout, context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(parts.hostname, port, timeout=timeout)
    try:
        headers = {"Host": host, "Accept": "*/*", "User-Agent": "website-verify/1"}
        headers.update(extra or {})
        conn.request("GET", path, headers=headers)
        r = conn.getresponse()
        body = r.read(2 * 1024 * 1024)
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body, r.msg.get_all("Set-Cookie") or []
    finally:
        conn.close()


def probe(base_url: str, host: str, expected_version_prefix: str, expect_csrf_cookie: bool = True) -> ProbeResult:
    res = ProbeResult()

    def add(name, ok, detail=""):
        res.checks.append(Check(name, bool(ok), detail))

    def attempt(name, fn):
        try:
            fn()
        except Exception as e:   # connection refused, TLS error, timeout ...
            add(name, False, f"request failed: {type(e).__name__}: {str(e)[:120]}")

    def site():
        st, h, body, _ = _get(base_url, host, "/")
        v = h.get("x-site-version", "")
        add("site", st == 200 and v.startswith(expected_version_prefix) and "text/html" in h.get("content-type", ""),
            f"status {st}, X-Site-Version={v or 'absent (the built-in app answered)'}, expected {expected_version_prefix}*")

    def spa():
        st, h, _, _ = _get(base_url, host, "/catalog/__verify__/deep-route")
        add("spa_fallback", st == 200 and h.get("x-site-version", "").startswith(expected_version_prefix), f"status {st}")

    def missing():
        st, _, _, _ = _get(base_url, host, "/_next/static/__verify_missing__.js")
        add("missing_file", st == 404, f"status {st}")

    def health():
        st, h, body, cookies = _get(base_url, host, "/healthz")
        try:
            ok = json.loads(body).get("status") == "ok"
        except ValueError:
            ok = False
        add("health", st == 200 and ok and "x-site-version" not in h, f"status {st}")
        if expect_csrf_cookie:
            add("csrf_cookie", any(c.startswith("csrf_token=") for c in cookies), "csrf_token cookie set by /healthz" if cookies else "no Set-Cookie on /healthz")

    def api():
        st, h, body, _ = _get(base_url, host, "/api/storefront/public/host-kind")
        try:
            data = json.loads(body)
        except ValueError:
            data = {}
        add("api", st == 200 and data.get("kind") == "storefront" and "x-site-version" not in h, f"status {st}, kind={data.get('kind')}")

    def spoof():
        st, h, _, _ = _get(base_url, host, "/", {"X-Forwarded-Host": "forwarded-host-spoof.invalid"})
        add("forwarded_host", st == 200 and h.get("x-site-version", "").startswith(expected_version_prefix), f"status {st}")

    for name, fn in (("site", site), ("spa_fallback", spa), ("missing_file", missing), ("health", health), ("api", api), ("forwarded_host", spoof)):
        attempt(name, fn)
    return res
