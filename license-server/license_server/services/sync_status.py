"""S7: sync health of one shop, read from the sync server's ops API (S5e `devices/status`). Read-only. The licence server signs a SHORT ops token (60 s) with role
owner for the signed-in OWNER admin; the sync server checks it like any ops token. Nothing is cached or stored here."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Protocol

from .. import errors as E
from ..context import Context
from ..sync_token import encode_ops_token
from .sync_push import HttpSyncOpsTransport


class SyncOpsReader(Protocol):
    def get(self, path: str, bearer: str) -> tuple[int, dict | None]:
        """(HTTP status, parsed JSON or None); raises OSError for 'could not reach'."""


def http_get(self: HttpSyncOpsTransport, path: str, bearer: str) -> tuple[int, dict | None]:
    req = urllib.request.Request(self.base + path, method="GET", headers={"Authorization": "Bearer " + bearer, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.status, json.loads(resp.read(1_000_000) or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, ValueError) as exc:
        raise OSError(type(exc).__name__) from None


HttpSyncOpsTransport.get = http_get          # the transport of S5c only posted; reading is added here, in one place


SyncUnreachable = type("SyncUnreachable", (E.ApiError,), {"status": 502, "code": "sync_unreachable", "message": "The sync server could not be reached."})
SyncNotConfigured = type("SyncNotConfigured", (E.ApiError,), {"status": 503, "code": "sync_not_configured", "message": "This server does not know the sync server (LICENSE_SYNC_SERVER_URL)."})


def tenant_status(ctx: Context, store_id: str, admin_username: str, transport: SyncOpsReader | None = None) -> dict:
    if transport is None:
        if not ctx.settings.sync_server_url:
            raise SyncNotConfigured()
        transport = HttpSyncOpsTransport(ctx.settings.sync_server_url)
    bearer = encode_ops_token(ctx.signer, sub=f"admin:{admin_username}"[:60], role="owner", issued_at=ctx.clock.now(), ttl_seconds=60)
    try:
        code, body = transport.get(f"/v1/ops/tenants/{store_id}/devices/status", bearer)
    except OSError:
        raise SyncUnreachable() from None
    if code == 200 and isinstance(body, dict):
        return body
    if code == 404:
        raise E.NotFound("The sync server does not know this shop yet (no device has synced).")
    raise SyncUnreachable(f"The sync server answered {code}.", details={"http_status": code})
