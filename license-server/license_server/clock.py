from __future__ import annotations

from datetime import datetime, timedelta, timezone


class Clock:
    """Real UTC clock. Tests replace it with FakeClock so expiry and grace can be tested without sleeping."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc).replace(microsecond=0)


class FakeClock(Clock):
    def __init__(self, start: datetime):
        if start.tzinfo is None:
            raise ValueError("FakeClock needs an aware datetime")
        self._now = start.astimezone(timezone.utc).replace(microsecond=0)

    def now(self) -> datetime:
        return self._now

    def advance(self, **kw) -> None:
        self._now = self._now + timedelta(**kw)

    def set(self, value: datetime) -> None:
        self._now = value.astimezone(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    """UTC, seconds precision, trailing Z: the only date format used in signed payloads."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def add_months(dt: datetime, months: int) -> datetime:
    """Calendar month add; the day is clamped (31 Jan + 1 month = 28/29 Feb)."""
    import calendar
    total = dt.month - 1 + months
    year = dt.year + total // 12
    month = total % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)
