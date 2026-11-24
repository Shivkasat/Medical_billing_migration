"""Per-tenant rate limit (per minute) and quotas (per day, per month), counted in the database so several instances share them.

reserve() books one unit in all three windows in ONE transaction (all or nothing, atomic UPDATE ... WHERE count + 1 <= limit);
release() gives the day/month unit back when the provider did not process the request (outage, wrong key on our side, bad input),
so a provider problem never uses up a shop's allowance. The minute window is not refunded (it bounds retry storms).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.engine import Engine

from . import errors as E
from .models import UsageCounter

PERIODS = ("minute", "day", "month")


def _insert(engine: Engine):
    if engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert


def period_start(period: str, now: datetime) -> int:
    now = now.astimezone(timezone.utc)
    if period == "minute":
        return int(now.replace(second=0, microsecond=0).timestamp())
    if period == "day":
        return int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return int(first.timestamp())


def period_end(period: str, now: datetime) -> int:
    now = now.astimezone(timezone.utc)
    start = period_start(period, now)
    if period == "minute":
        return start + 60
    if period == "day":
        return start + 86400
    nxt = datetime(now.year + (now.month // 12), now.month % 12 + 1, 1, tzinfo=timezone.utc)
    return int(nxt.timestamp())


@dataclass(frozen=True)
class Reservation:
    tenant_id: str
    endpoint: str
    day_start: int
    month_start: int


def reserve(engine: Engine, tenant_id: str, endpoint: str, limits: tuple[int, int, int], now: datetime) -> Reservation:
    per_min, per_day, per_month = limits
    spec = (("minute", per_min), ("day", per_day), ("month", per_month))
    ins = _insert(engine)
    with engine.begin() as conn:
        for period, limit in spec:
            start = period_start(period, now)
            conn.execute(ins(UsageCounter).values(tenant_id=tenant_id, endpoint=endpoint, period=period, period_start=start, count=0)
                         .on_conflict_do_nothing())
            res = conn.execute(
                update(UsageCounter)
                .where(UsageCounter.tenant_id == tenant_id, UsageCounter.endpoint == endpoint, UsageCounter.period == period,
                       UsageCounter.period_start == start, UsageCounter.count + 1 <= limit)
                .values(count=UsageCounter.count + 1))
            if res.rowcount != 1:
                conn.rollback()
                if period == "minute":
                    retry = max(1, period_end("minute", now) - int(now.timestamp()))
                    raise E.RateLimited(details={"endpoint": endpoint, "retry_after_seconds": retry}, headers={"Retry-After": str(retry)})
                raise E.QuotaExceeded(
                    f"The {period}ly limit of {limit} for this service is reached for this store.",
                    details={"endpoint": endpoint, "period": period, "limit": limit,
                             "resets_at": datetime.fromtimestamp(period_end(period, now), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return Reservation(tenant_id, endpoint, period_start("day", now), period_start("month", now))


def release(engine: Engine, r: Reservation) -> None:
    with engine.begin() as conn:
        for period, start in (("day", r.day_start), ("month", r.month_start)):
            conn.execute(update(UsageCounter)
                         .where(UsageCounter.tenant_id == r.tenant_id, UsageCounter.endpoint == r.endpoint, UsageCounter.period == period,
                                UsageCounter.period_start == start, UsageCounter.count > 0)
                         .values(count=UsageCounter.count - 1))


def snapshot(engine: Engine, tenant_id: str, endpoints_limits: dict[str, tuple[int, int, int]], now: datetime) -> dict:
    """What the desktop may show: used / limit per endpoint for today and this month."""
    out: dict = {}
    with engine.connect() as conn:
        for endpoint, (_pm, per_day, per_month) in endpoints_limits.items():
            row: dict = {}
            for period, limit in (("day", per_day), ("month", per_month)):
                used = conn.execute(select(UsageCounter.count).where(
                    UsageCounter.tenant_id == tenant_id, UsageCounter.endpoint == endpoint, UsageCounter.period == period,
                    UsageCounter.period_start == period_start(period, now))).scalar() or 0
                row[period] = {"used": int(used), "limit": limit, "remaining": max(0, limit - int(used))}
            out[endpoint] = row
    return out


def prune(engine: Engine, now: datetime, keep_days: int = 100) -> int:
    cutoff = int(now.timestamp()) - keep_days * 86400
    with engine.begin() as conn:
        res = conn.execute(delete(UsageCounter).where(UsageCounter.period_start < cutoff))
    return res.rowcount or 0


class FailedAuthLimiter:
    """In-memory, per process: counts FAILED authentications per client address so a guessing client is slowed down before any
    cryptography runs. (Behind several instances the real protection is the load balancer / WAF rate rule; see AWS notes.)"""

    def __init__(self, limit_per_minute: int, clock=time.time):
        self.limit, self._clock = limit_per_minute, clock
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[int, int]] = {}

    def blocked(self, ident: str) -> int:
        """Seconds to wait, or 0."""
        now = int(self._clock())
        with self._lock:
            start, count = self._windows.get(ident, (0, 0))
            if start == now - now % 60 and count >= self.limit:
                return max(1, start + 60 - now)
        return 0

    def fail(self, ident: str) -> None:
        now = int(self._clock())
        window = now - now % 60
        with self._lock:
            start, count = self._windows.get(ident, (window, 0))
            self._windows[ident] = (window, (count + 1) if start == window else 1)
            if len(self._windows) > 10_000:
                self._windows = {k: v for k, v in self._windows.items() if v[0] == window}
