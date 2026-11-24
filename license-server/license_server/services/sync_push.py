"""Revocation push to the sync server (S5c, decision A). Durable: the notification row is written in the SAME transaction as the status change; delivery is
retried with back-off by `deliver_pending` (by the CLI `deliver-sync-pushes`, run every minute by a scheduler). Without LICENSE_SYNC_SERVER_URL the rows
just wait. The sync server also refuses any token after its short lifetime, so a late push is bounded by the token TTL."""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..context import Context
from ..models import Device, Licence, SyncNotification, Tenant
from ..sync_token import encode_ops_token

log = logging.getLogger("license_server.sync_push")
_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


class SyncOpsTransport(Protocol):
    def post(self, path: str, bearer: str, body: dict) -> int:
        """HTTP status of the answer; raises OSError for 'could not reach'."""


class HttpSyncOpsTransport:
    def __init__(self, base_url: str, timeout: float = 10.0):
        u = urllib.parse.urlsplit(base_url)
        if not ((u.scheme == "https" and u.hostname) or (u.scheme == "http" and u.hostname in _LOOPBACK)):
            raise ValueError("the sync server address must be https:// (http only for localhost)")
        self.base, self.timeout = base_url.rstrip("/"), timeout

    def post(self, path: str, bearer: str, body: dict) -> int:
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + bearer})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:      # redirects are followed by urllib only for GET/HEAD-safe cases; POST redirects raise
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except (urllib.error.URLError, ValueError) as exc:
            raise OSError(type(exc).__name__) from None


def enqueue(db: Session, now: datetime, device: Device, new_status: str, reason: str | None = None) -> None:
    lic = db.get(Licence, device.licence_id)
    tenant = db.get(Tenant, lic.tenant_id)
    db.add(SyncNotification(created_at=now, store_id=tenant.store_id, licence_device_id=device.id, new_status=new_status, reason=(reason or "")[:200] or None,
                            status="pending", attempts=0, next_attempt_at=now))


def enqueue_licence(db: Session, now: datetime, licence: Licence, new_status: str, reason: str | None = None) -> None:
    """Every device of the licence that is still ACTIVE in the licence server (a deactivated device is already revoked at the sync server)."""
    for dev in db.execute(select(Device).where(Device.licence_id == licence.id, Device.status == "active")).scalars():
        enqueue(db, now, dev, new_status, reason)


def deliver_pending(ctx: Context, transport: SyncOpsTransport | None = None, limit: int = 100) -> dict:
    """Send what is due. Returns {"sent", "failed", "waiting"}. Never raises for a network problem."""
    if transport is None:
        if not ctx.settings.sync_server_url:
            return {"sent": 0, "failed": 0, "waiting": 0, "disabled": True}
        transport = HttpSyncOpsTransport(ctx.settings.sync_server_url)
    sent = failed = 0
    db = ctx.sessionmaker()
    try:
        now = ctx.clock.now()
        rows = db.execute(select(SyncNotification).where(SyncNotification.status == "pending", SyncNotification.next_attempt_at <= now)
                          .order_by(SyncNotification.id).limit(limit).with_for_update(skip_locked=True)).scalars().all()
        bearer = encode_ops_token(ctx.signer, sub="licence-server", role="licence-service", issued_at=now, ttl_seconds=300)
        for n in rows:
            path = f"/v1/ops/tenants/{n.store_id}/licence-devices/{n.licence_device_id}/status"
            try:
                code = transport.post(path, bearer, {"status": n.new_status, "reason": n.reason})
            except OSError as exc:
                code, n.last_error = 0, f"unreachable {exc}"[:100]
            if code == 200:
                n.status, n.done_at, n.last_error = "done", now, None
                sent += 1
            else:
                n.attempts += 1
                n.last_error = n.last_error or f"http {code}"
                n.next_attempt_at = now + timedelta(seconds=min(30 * 2 ** min(n.attempts, 8), 3600))
                failed += 1
        db.commit()
        waiting = db.execute(select(SyncNotification.id).where(SyncNotification.status == "pending")).all()
        return {"sent": sent, "failed": failed, "waiting": len(waiting)}
    except Exception:
        db.rollback()
        log.exception("sync push delivery failed")          # exception type + traceback only; no token is ever part of a message
        return {"sent": sent, "failed": failed, "waiting": -1}
    finally:
        db.close()
