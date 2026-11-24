"""Settings come from the process environment only. Nothing secret has a default and nothing is read from the repo.
Only PUBLIC keys are configured here: this server never holds a private key (tokens are signed by the licence server / the owner's ops key)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    pass


def _int(env: Mapping[str, str], name: str, default: int, lo: int = 0, hi: int = 1_000_000_000) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}")
    return value


@dataclass(frozen=True)
class Limits:
    """Decision C (defaults, all changeable by environment)."""
    max_event_bytes: int = 256 * 1024
    max_batch_events: int = 500
    max_batch_bytes: int = 5 * 1024 * 1024
    max_pull_page: int = 500
    max_conflicts_per_request: int = 200
    max_conflict_value_chars: int = 4000
    schema_versions: tuple = (1, 2)                # S5d (D15.10): the event schema versions this server accepts; devices never push a version that is not listed
    clock_skew_flag_seconds: int = 24 * 3600       # S5d: an event whose occurred_at differs from the server time by more than this is ACCEPTED but flagged in its push result
    rate_device_per_min: int = 6000                # S5d D16 F: events per minute one device may push (0 = unlimited); burst = 2 minutes' worth
    rate_tenant_per_min: int = 20000               # S5d D16 F: events per minute one store may push, all its devices together (0 = unlimited)

    def as_json(self) -> dict:
        return {"max_event_bytes": self.max_event_bytes, "max_batch_events": self.max_batch_events, "max_batch_bytes": self.max_batch_bytes,
                "max_pull_page": self.max_pull_page, "schema_versions": list(self.schema_versions),
                "rate": {"device_events_per_minute": self.rate_device_per_min, "tenant_events_per_minute": self.rate_tenant_per_min}}


@dataclass(frozen=True)
class Settings:
    env: str                                       # dev | test | prod
    database_url: str = field(repr=False)          # may contain a password
    device_keys_file: Path | None = None           # PUBLIC keys that sign device tokens (the licence server's key file, purpose "licence")
    ops_keys_file: Path | None = None              # PUBLIC keys that sign operations tokens (purpose "sync-ops"); absent = ops API disabled
    limits: Limits = Limits()
    token_max_lifetime_seconds: int = 24 * 3600    # a device token that lives longer than this is refused, whatever it claims
    clock_skew_seconds: int = 300
    lock_timeout_ms: int = 10_000                  # waiting for the per-store log lock longer than this answers 503 busy
    statement_timeout_ms: int = 60_000
    pool_size: int = 10
    docs_enabled: bool = False

    def safe_dict(self) -> dict:
        return {"env": self.env, "device_keys_file": str(self.device_keys_file), "ops_keys_file": str(self.ops_keys_file) if self.ops_keys_file else None,
                "limits": self.limits.as_json(), "token_max_lifetime_seconds": self.token_max_lifetime_seconds}


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    mode = (env.get("SYNC_ENV") or "prod").strip().lower()
    if mode not in {"dev", "test", "prod"}:
        raise ConfigError("SYNC_ENV must be dev, test or prod")
    url = (env.get("SYNC_DATABASE_URL") or "").strip()
    if not url:
        raise ConfigError("SYNC_DATABASE_URL is required")
    dk = (env.get("SYNC_DEVICE_KEYS_FILE") or "").strip()
    if not dk:
        raise ConfigError("SYNC_DEVICE_KEYS_FILE is required (the licence server's public key file)")
    ok = (env.get("SYNC_OPS_KEYS_FILE") or "").strip()
    d = Limits()
    limits = Limits(
        max_event_bytes=_int(env, "SYNC_MAX_EVENT_BYTES", d.max_event_bytes, 1024),
        max_batch_events=_int(env, "SYNC_MAX_BATCH_EVENTS", d.max_batch_events, 1, 5000),
        max_batch_bytes=_int(env, "SYNC_MAX_BATCH_BYTES", d.max_batch_bytes, 1024),
        max_pull_page=_int(env, "SYNC_MAX_PULL_PAGE", d.max_pull_page, 1, 5000),
        rate_device_per_min=_int(env, "SYNC_RATE_DEVICE_PER_MIN", d.rate_device_per_min, 0, 10_000_000),
        rate_tenant_per_min=_int(env, "SYNC_RATE_TENANT_PER_MIN", d.rate_tenant_per_min, 0, 10_000_000),
    )
    if limits.max_event_bytes > limits.max_batch_bytes:
        raise ConfigError("SYNC_MAX_EVENT_BYTES must not exceed SYNC_MAX_BATCH_BYTES")
    return Settings(
        env=mode, database_url=url, device_keys_file=Path(dk), ops_keys_file=Path(ok) if ok else None, limits=limits,
        token_max_lifetime_seconds=_int(env, "SYNC_TOKEN_MAX_LIFETIME_SECONDS", 24 * 3600, 60, 30 * 24 * 3600),
        clock_skew_seconds=_int(env, "SYNC_CLOCK_SKEW_SECONDS", 300, 0, 3600),
        lock_timeout_ms=_int(env, "SYNC_LOCK_TIMEOUT_MS", 10_000, 100, 600_000),
        statement_timeout_ms=_int(env, "SYNC_STATEMENT_TIMEOUT_MS", 60_000, 1000, 3_600_000),
        pool_size=_int(env, "SYNC_POOL_SIZE", 10, 1, 100),
        docs_enabled=(mode != "prod" and (env.get("SYNC_DOCS") or "") == "1"),
    )
