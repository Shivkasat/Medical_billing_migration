from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Iterator

from fastapi import Request
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from .. import errors as E
from ..context import Context
from ..db import unit_of_work


def ctx_of(request: Request) -> Context:
    return request.app.state.ctx


@contextmanager
def db_session(ctx: Context) -> Iterator[Session]:
    """One transaction per request. A lock or statement timeout becomes 503 `busy` (the client retries) instead of a hung request."""
    try:
        with unit_of_work(ctx.sessionmaker) as s:
            yield s
    except OperationalError as exc:
        text = str(getattr(exc, "orig", exc)).lower()
        if "lock timeout" in text or "statement timeout" in text or "canceling statement" in text:
            raise E.Busy() from None
        raise


async def read_json_limited(request: Request, max_bytes: int) -> object:
    """Refuse an oversize body BEFORE it is parsed: by Content-Length when present, and by counting the real bytes while streaming."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise E.BatchTooLarge(details={"max_batch_bytes": max_bytes})
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise E.BatchTooLarge(details={"max_batch_bytes": max_bytes})
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks) or b"null")
    except (ValueError, UnicodeDecodeError):
        raise E.InvalidRequest("The body is not valid JSON.") from None
