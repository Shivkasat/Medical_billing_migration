from __future__ import annotations

from datetime import datetime, timezone


class Clock:
    """Injectable time source (tests move it)."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class FrozenClock(Clock):
    def __init__(self, at: datetime):
        self.at = at

    def now(self) -> datetime:
        return self.at

    def advance(self, **kw) -> None:
        from datetime import timedelta
        self.at = self.at + timedelta(**kw)
