"""Download with progress, resume and a hard size limit. HTTPS only (plain http only to the loopback address, for tests). Nothing is trusted here:
the caller verifies size, SHA-256, the manifest signature and Authenticode afterwards."""
from __future__ import annotations

import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

MAX_MANIFEST_BYTES = 64 * 1024
MAX_INSTALLER_BYTES = 2 * 1024 ** 3
CHUNK = 256 * 1024
USER_AGENT = "Mediverese-Updater/1.0"
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class NetError(Exception):
    """`code`: bad_url, http_error, network, too_large, interrupted, bad_range."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def check_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    if u.scheme == "https" and u.hostname:
        return url
    if u.scheme == "http" and u.hostname in _LOOPBACK:
        return url
    raise NetError("bad_url", "only https:// URLs are allowed")


class CheckedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        if urllib.parse.urlsplit(req.full_url).scheme == "https" and urllib.parse.urlsplit(newurl).scheme != "https":
            raise NetError("bad_url", "HTTPS redirects must remain HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(opener, req, timeout):
    try:
        return opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 416:
            raise NetError("bad_range", "server refused the range") from None
        raise NetError("http_error", f"HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise NetError("network", type(exc).__name__) from None


def fetch_small(url: str, *, opener=None, timeout: float = 20.0, limit: int = MAX_MANIFEST_BYTES) -> bytes:
    opener = opener or urllib.request.build_opener(CheckedRedirectHandler())
    with _open(opener, urllib.request.Request(check_url(url), headers={"Cache-Control": "no-cache", "User-Agent": USER_AGENT}), timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise NetError("too_large", "response is larger than allowed")
    return data


def download(url: str, dest: Path, *, expected_size: int, opener=None, timeout: float = 30.0,
             progress: Callable[[int, int], None] | None = None) -> Path:
    """Writes dest + '.part' and resumes it with a Range request when it already exists; renames to dest only when exactly expected_size bytes are there.
    A short read leaves the .part file for the next try (code `interrupted`)."""
    if not (0 < expected_size <= MAX_INSTALLER_BYTES):
        raise NetError("too_large", "installer size in the manifest is not acceptable")
    opener = opener or urllib.request.build_opener(CheckedRedirectHandler())
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    if have > expected_size:
        part.unlink(); have = 0
    if have < expected_size:
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        with _open(opener, urllib.request.Request(check_url(url), headers=headers), timeout) as r:
            status = getattr(r, "status", 200)
            if have and status != 206:               # the server ignored the range: start again, never append a full body to a partial file
                have = 0
            mode = "ab" if have else "wb"
            with open(part, mode) as fh:
                total = have
                while True:
                    try:
                        chunk = r.read(CHUNK)
                    except (OSError, TimeoutError) as exc:
                        raise NetError("interrupted", type(exc).__name__) from None
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > expected_size:
                        fh.close(); part.unlink(missing_ok=True)
                        raise NetError("too_large", "server sent more than the manifest says")
                    fh.write(chunk)
                    if progress:
                        progress(total, expected_size)
                fh.flush(); os.fsync(fh.fileno())
    if part.stat().st_size != expected_size:
        raise NetError("interrupted", f"got {part.stat().st_size} of {expected_size} bytes; run again to resume")
    os.replace(part, dest)
    return dest
