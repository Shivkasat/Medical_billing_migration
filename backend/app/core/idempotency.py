"""Idempotency-Key for covered money-writing endpoints in cloud and desktop modes.

A client that sends `Idempotency-Key: <8..128 chars>` with a covered POST/PUT reserves one attempt per shop:
  * first request with a key  -> runs normally; its 2xx answer is stored with a fingerprint (sha256 of method + path + body);
  * same key + same request   -> the ORIGINAL answer is returned again (header `Idempotent-Replay: true`), nothing runs, no second row is created;
  * same key + another request -> 422, the key is not reused for something else;
  * same key while the first is still running -> 409 (the client waits and retries);
  * a request REFUSED by the endpoint (4xx) releases its key, so the corrected retry runs;
  * a request that ended in a SERVER error (5xx, or the process / database died under it) keeps its key as `unknown`: the database may have committed
    before the answer was lost (S4c drill D3: a PostgreSQL kill between COMMIT and reply made one bill twice while the key was released). The retry
    gets 409 with code `unknown_outcome`; the client tells the owner to check the bill list and then uses a NEW key if the bill is not there.
A crash between the database commit of the endpoint and the storing of its answer (a window of milliseconds) leaves a `pending` key: the retry is
answered 409 "unknown outcome, check the bill list" instead of running a second time, because a second sale is worse than a visible question.
Keys are kept 7 days. A request WITHOUT a key behaves exactly as before.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from fastapi.responses import JSONResponse
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request
from starlette.responses import Response

from app.config import settings
from app.database import SessionLocal
from app.models.lan import IdempotencyKey

log = logging.getLogger("medverse.idempotency")

COVERED = tuple(re.compile(p) for p in (
    r"^/api/sales$", r"^/api/sales/\d+/refund$", r"^/api/sales/\d+/payments$",
    r"^/api/purchases$", r"^/api/purchases/bulk$", r"^/api/purchase-returns$", r"^/api/expenses$",
    r"^/api/stock-transfers$",
))
PUT_COVERED = tuple(re.compile(p) for p in (r"^/api/sales/\d+$", r"^/api/purchases/bill$"))
KEY_RE = re.compile(r"^[A-Za-z0-9._:\-]{8,128}$")
MAX_STORED_BYTES = 1_000_000
KEEP_DAYS = 7
PENDING_STALE_SECONDS = 300

# Keys whose request is running IN THIS PROCESS right now. The desktop service runs ONE uvicorn worker (serve.build_uvicorn_kwargs never sets workers), so
# this is exact: a `pending` row that is not in this set belongs to a request that died with its process or its database connection (S4c drill D1:
# after a kill -9 every PC's last bill stayed "busy" for five minutes). Such a row is `unknown` at once, not after the five minutes.
_inflight: set[tuple[int, str]] = set()


def covered(method: str, path: str) -> bool:
    patterns = COVERED if method == "POST" else PUT_COVERED if method == "PUT" else ()
    return any(p.match(path) for p in patterns)


def permission_for(method: str, path: str) -> str:
    if path.startswith("/api/sales/"):
        return "billing.delete" if path.endswith("/refund") else "billing.edit"
    if path == "/api/sales":
        return "billing.create"
    if path == "/api/purchase-returns":
        return "purchase.return"
    if path == "/api/expenses":
        return "expense.create"
    if path == "/api/stock-transfers":
        return "inventory.edit"
    return "purchase.create"


UNKNOWN_TEXT = "An earlier attempt with this key failed and its result is unknown. Check the bill list; if the bill is not there, press Save again as a new bill."


def _err(status: int, msg: str, headers: dict | None = None, code: str | None = None) -> JSONResponse:
    body = {"success": False, "error": msg}
    if code:
        body["code"] = code
    return JSONResponse(body, status_code=status, headers=headers)


def fingerprint(method: str, path: str, body: bytes) -> str:
    return hashlib.sha256(method.encode() + b"\0" + path.encode() + b"\0" + body).hexdigest()


def scoped_fingerprint(method, path, body, *, user_id, branch_id, branches):
    scope = json.dumps([user_id, branch_id or "", sorted(branches)], separators=(",", ":"))
    return fingerprint(method, path, scope.encode() + b"\0" + body)


async def idempotency_middleware(request: Request, call_next):
    key = request.headers.get("idempotency-key")
    if key is None or not covered(request.method, request.url.path):
        return await call_next(request)
    if not KEY_RE.match(key):
        return _err(400, "Idempotency-Key must be 8 to 128 letters, digits or . _ : -")
    session = getattr(request.state, "session", None) or {}
    client_id = session.get("client_id") if session.get("portal") == "client" else None
    if not isinstance(client_id, int):
        return await call_next(request)                         # not signed in: the endpoint refuses it, nothing is stored
    body = await request.body()
    db = SessionLocal()
    try:
        # Replay bypasses the endpoint body, so recheck live authentication,
        # permissions and branch membership before returning any stored answer.
        from app.core.deps import require_client, require_permission
        from app.core.branches import allowed_branches
        try:
            ctx = require_client(request, session=session, db=db)
            require_permission(permission_for(request.method, request.url.path))(ctx)
        except HTTPException as exc:
            return _err(exc.status_code, str(exc.detail))
        fp = scoped_fingerprint(request.method, request.url.path, body, user_id=ctx.user.id,
                                branch_id=request.headers.get("X-Branch-Id"),
                                branches=[(b.id, b.status) for b in allowed_branches(db, ctx.user, include_inactive=True)])
        cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
        db.query(IdempotencyKey).filter(IdempotencyKey.client_id == client_id, IdempotencyKey.created_at < cutoff).delete(synchronize_session=False)
        db.add(IdempotencyKey(client_id=client_id, key=key, fingerprint=fp, state="pending"))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            row = db.get(IdempotencyKey, (client_id, key))
            if row is None:                                     # deleted between the two statements: let the client retry
                return _err(409, "Please retry the request.")
            if row.fingerprint != fp:
                return _err(422, "This request key belongs to a different request or access scope. Check History before creating a new bill.", code="key_mismatch")
            if row.state == "unknown":
                return _err(409, UNKNOWN_TEXT, code="unknown_outcome")
            if row.state == "done":
                return Response(row.response_body or "", status_code=row.status_code or 200, media_type=row.content_type or "application/json",
                                headers={"Idempotent-Replay": "true"})
            created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
            stale = (datetime.now(timezone.utc) - created).total_seconds() > PENDING_STALE_SECONDS
            if row.state == "pending" and not stale and (not settings.is_desktop or (client_id, key) in _inflight):
                return _err(409, "The same request is still being processed. Wait a moment, then retry.", {"Retry-After": "2"}, code="busy")
            db.refresh(row)                                     # it may have finished while we were looking
            if row.state == "done":
                return Response(row.response_body or "", status_code=row.status_code or 200, media_type=row.content_type or "application/json",
                                headers={"Idempotent-Replay": "true"})
            return _err(409, UNKNOWN_TEXT, code="unknown_outcome")
    finally:
        db.close()

    def finish_key(new_state: str | None) -> None:
        """None = delete the reservation (nothing was written); 'unknown' = keep it, the outcome cannot be known."""
        s = SessionLocal()
        try:
            q = s.query(IdempotencyKey).filter_by(client_id=client_id, key=key, state="pending")
            if new_state is None:
                q.delete(synchronize_session=False)
            else:
                q.update({"state": new_state}, synchronize_session=False)
            s.commit()
        except Exception:
            s.rollback()
            log.warning("could not update the idempotency key (database down?); it stays pending, which also answers 409 to a retry")
        finally:
            s.close()

    _inflight.add((client_id, key))
    try:
        response = await call_next(request)
    except BaseException:
        _inflight.discard((client_id, key))
        finish_key("unknown")                                   # the handler blew up: the database may or may not have committed
        raise
    _inflight.discard((client_id, key))
    if not 200 <= response.status_code < 300:
        finish_key("unknown" if response.status_code >= 500 else None)     # 4xx: nothing was written, the corrected retry may reuse the key
        return response
    chunks = [c async for c in response.body_iterator]
    data = b"".join(c if isinstance(c, bytes) else c.encode("utf-8") for c in chunks)
    s = SessionLocal()
    try:
        row = s.get(IdempotencyKey, (client_id, key))
        if row is not None and len(data) <= MAX_STORED_BYTES:
            row.state, row.status_code, row.response_body = "done", response.status_code, data.decode("utf-8", errors="replace")
            row.content_type, row.completed_at = (response.headers.get("content-type") or "application/json")[:80], datetime.now(timezone.utc)
            s.commit()
        else:
            log.warning("idempotent answer not stored (too large)")
            if row is not None:
                row.state, row.completed_at = "unknown", datetime.now(timezone.utc)
                s.commit()
    finally:
        s.close()
    out = Response(content=data, status_code=response.status_code)
    out.raw_headers = list(response.raw_headers)
    return out
