"""Fixed-window rate limiter stored in the database, so several server instances share the same counters."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete
from sqlalchemy.engine import Engine

from .crypto_util import sha256_hex
from .errors import RateLimited
from .models import RateLimitBucket


def _insert(engine: Engine):
    if engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert


def hit(engine: Engine, name: str, ident: str, limit: int, window_seconds: int, now: datetime) -> None:
    """Count one request; raise RateLimited when the window is over the limit. Runs in its own transaction so the
    count survives when the request itself fails."""
    epoch = int(now.timestamp())
    window_start = epoch - epoch % window_seconds
    bucket = f"{name}:{sha256_hex(ident)[:32]}"
    stmt = _insert(engine)(RateLimitBucket).values(bucket=bucket, window_start=window_start, count=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=[RateLimitBucket.bucket, RateLimitBucket.window_start],
        set_={"count": RateLimitBucket.count + 1},
    ).returning(RateLimitBucket.count)
    with engine.begin() as conn:
        count = conn.execute(stmt).scalar_one()
    if count > limit:
        retry = max(1, window_seconds - (epoch - window_start))
        raise RateLimited(details={"retry_after_seconds": retry}, headers={"Retry-After": str(retry)})


def prune(engine: Engine, now: datetime, keep_seconds: int = 86400) -> int:
    with engine.begin() as conn:
        res = conn.execute(delete(RateLimitBucket).where(RateLimitBucket.window_start < int(now.timestamp()) - keep_seconds))
    return res.rowcount or 0
