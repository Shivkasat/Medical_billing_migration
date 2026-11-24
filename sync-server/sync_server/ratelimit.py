"""Per-device and per-tenant token buckets for event pushes (S5d, decision D16 F).

One bucket per device and one per store; a push of N events takes N tokens from BOTH, all or nothing (a refused batch consumes nothing and the device keeps
its outbox). The answer is 429 `rate_limited` with `details.retry_after` (seconds) and a Retry-After header; the agent obeys it and nothing is lost.
Memory only, per server process: with several workers each has its own buckets, so the effective limit is workers x rate (documented in AWS_DEPLOYMENT.md);
the buckets restart empty-full after a restart, which is harmless. Limits are announced to devices in register / heartbeat (`limits.rate`)."""
from __future__ import annotations

import math
import threading
import time


class Bucket:
    __slots__ = ("rate", "burst", "tokens", "stamp")

    def __init__(self, per_minute: int, burst: int, now: float):
        self.rate, self.burst, self.tokens, self.stamp = per_minute / 60.0, float(burst), float(burst), now

    def refill(self, now: float) -> None:
        self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
        self.stamp = now

    def wait_for(self, n: float) -> float:
        return 0.0 if self.tokens >= n else math.ceil((n - self.tokens) / self.rate) if self.rate > 0 else 3600.0


class RateLimiter:
    def __init__(self, device_per_min: int, tenant_per_min: int, burst_minutes: float = 2.0, clock=time.monotonic, max_buckets: int = 20000):
        self.dev_rate, self.ten_rate, self.burst_minutes, self.clock = device_per_min, tenant_per_min, burst_minutes, clock
        self._b: dict[tuple, Bucket] = {}
        self._lock = threading.Lock()
        self.max_buckets = max_buckets

    def _bucket(self, key: tuple, per_min: int, now: float) -> Bucket:
        b = self._b.get(key)
        if b is None:
            if len(self._b) >= self.max_buckets:                 # bounded memory: forget the idle half
                for k in sorted(self._b, key=lambda k: self._b[k].stamp)[: self.max_buckets // 2]:
                    del self._b[k]
            b = self._b[key] = Bucket(per_min, max(1, int(per_min * self.burst_minutes)), now)
        b.refill(now)
        return b

    def take(self, tenant_id: str, device_id: str, n: int) -> tuple[bool, float, str | None]:
        """-> (allowed, retry_after_seconds, scope that refused). n larger than a bucket's burst is clamped (a huge batch must be able to pass once the bucket is full)."""
        if self.dev_rate <= 0 and self.ten_rate <= 0:
            return True, 0.0, None
        with self._lock:
            now = self.clock()
            checks = []
            if self.dev_rate > 0:
                checks.append(("device", self._bucket(("d", tenant_id, device_id), self.dev_rate, now)))
            if self.ten_rate > 0:
                checks.append(("tenant", self._bucket(("t", tenant_id), self.ten_rate, now)))
            worst, scope = 0.0, None
            for name, b in checks:
                w = b.wait_for(min(n, b.burst))
                if w > worst:
                    worst, scope = w, name
            if worst > 0:
                return False, worst, scope
            for _, b in checks:
                b.tokens -= min(n, b.burst)
            return True, 0.0, None
