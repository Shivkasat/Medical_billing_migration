"""Pure licence rules (S3b). No I/O: the manager passes in the record, the keys and `now`.

GRACE RULE (confirmed in S3b, proposal of S3a README): writable only while ALL of
    starts_at <= now < expires_at
    now <= issued_at(last successful server answer) + offline_grace_days      (grace_days clamped to 7..15)
    now >= last_trusted_time - CLOCK_TOLERANCE                                  (clock rollback)
    no stored server verdict against this device / licence
    the token is signed by an accepted kid and its tenant_id equals the local clients.client_code
Everything else is READ-ONLY (reads and login keep working, every write is refused in core/deps.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.licensing import verify as v

GRACE_MIN, GRACE_MAX, GRACE_DEFAULT = 7, 15, 10
CLOCK_TOLERANCE = timedelta(minutes=10)
REFRESH_OVERDUE = timedelta(hours=36)       # UI hint only: the daily refresh has not worked for a while

# Server error codes that ARE a verdict about this licence / device (stored, read-only until a refresh succeeds).
VERDICT_STATE = {
    "licence_revoked": "revoked",
    "licence_expired": "expired",
    "licence_not_started": "not_started",
    "device_deactivated": "deactivated",
    "device_unknown": "reactivation_needed",
    "device_auth_failed": "reactivation_needed",
    "fingerprint_mismatch": "reactivation_needed",
    "wrong_tenant": "wrong_tenant",
}
# Verdicts that a plain refresh can never fix: the daily refresher stops asking, the owner must re-activate.
TERMINAL_VERDICTS = frozenset({"device_deactivated", "device_unknown", "device_auth_failed", "fingerprint_mismatch", "wrong_tenant"})
# Everything else (network, 5xx, 429, nonce_replayed, invalid_request, unknown codes, bad signature on an answer) is NOT a verdict.

MESSAGES = {
    "unlicensed": ("This computer is not activated.", "activate"),
    "valid": ("Licence is valid.", None),
    "not_started": ("The licence has not started yet.", "contact_support"),
    "expired": ("The licence has expired.", "renew"),
    "grace_exceeded": ("The licence could not be checked online for too long.", "connect_internet"),
    "revoked": ("The licence was withdrawn by the vendor.", "contact_support"),
    "deactivated": ("This computer was deactivated.", "activate"),
    "reactivation_needed": ("This installation is no longer recognised by the licence server. Activate again with the licence key.", "activate"),
    "wrong_tenant": ("This licence belongs to another shop.", "contact_support"),
    "clock_rollback": ("The computer clock is earlier than the last trusted time. Correct the date and time.", "fix_clock"),
    "tampered": ("The licence file is damaged or not trusted. Activate again.", "activate"),
}


@dataclass
class LicenceStatus:
    state: str
    writable: bool
    message: str
    action: str | None
    detail: str | None = None
    tenant_id: str | None = None
    plan: str | None = None
    term: str | None = None
    limits: dict = field(default_factory=dict)
    starts_at: str | None = None
    expires_at: str | None = None
    issued_at: str | None = None
    offline_grace_days: int | None = None
    grace_deadline: str | None = None
    refresh_overdue: bool = False
    last_refresh_ok_at: str | None = None
    device_id: str | None = None
    last_error: str | None = None
    key_environment: str | None = None

    def public(self) -> dict:
        """What the unauthenticated status endpoint may show: no tenant, device or plan details."""
        keep = ("state", "writable", "message", "action", "expires_at", "grace_deadline", "refresh_overdue", "key_environment")
        return {k: getattr(self, k) for k in keep}

    def full(self) -> dict:
        d = dict(self.__dict__)
        return d


def clamp_grace(value) -> int:
    try:
        return max(GRACE_MIN, min(GRACE_MAX, int(value)))
    except (TypeError, ValueError):
        return GRACE_DEFAULT


def parse_dt(text) -> datetime | None:
    try:
        return v.parse_iso(text)
    except (TypeError, ValueError):
        return None


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _status(state: str, *, detail=None, payload=None, record=None, key_env=None, grace=None, **extra) -> LicenceStatus:
    msg, action = MESSAGES[state]
    s = LicenceStatus(state=state, writable=state == "valid", message=msg, action=action, detail=detail, key_environment=key_env)
    if payload:
        s.tenant_id = payload.get("tenant_id")
        s.plan, s.term = payload.get("plan"), payload.get("term")
        s.limits = dict(payload.get("limits") or {})
        s.starts_at, s.expires_at, s.issued_at = payload.get("starts_at"), payload.get("expires_at"), payload.get("issued_at")
        s.offline_grace_days = grace
        s.device_id = payload.get("device_id")
    if record:
        s.last_refresh_ok_at = record["state"].get("last_refresh_ok_at")
        s.last_error = record["state"].get("last_error")
    for k, val in extra.items():
        setattr(s, k, val)
    return s


def evaluate(*, record: dict | None, problem: str | None, keys, now: datetime, local_tenant: str | None) -> LicenceStatus:
    """`keys` is a keys.KeySet. `problem` is set when the store said the file cannot be trusted."""
    key_env = keys.environment if keys else None
    if problem:
        return _status("tampered", detail=problem, key_env=key_env)
    if record is None:
        return _status("unlicensed", key_env=key_env)
    lic, st = record["licence"], record["state"]
    try:
        payload = v.verify_licence_token(lic["token"], keys.keys)
        issued = v.parse_iso(payload["issued_at"])
        expires = v.parse_iso(payload["expires_at"])
        v.parse_iso(payload["starts_at"])
    except v.TokenError as exc:
        return _status("tampered", detail=exc.code, key_env=key_env)
    except (KeyError, ValueError, TypeError):
        return _status("tampered", detail="payload", key_env=key_env)
    grace = clamp_grace(payload.get("offline_grace_days"))
    grace_deadline = issued + timedelta(days=grace)
    common = dict(payload=payload, record=record, key_env=key_env, grace=grace)
    deadline_s = iso(min(grace_deadline, expires))

    if payload.get("device_id") != lic.get("device_id"):
        return _status("tampered", detail="device", **common)
    if local_tenant is not None and payload.get("tenant_id") != local_tenant:
        return _status("wrong_tenant", detail="token tenant differs from the local shop", grace_deadline=deadline_s, **common)
    verdict = st.get("verdict")
    if verdict:
        state = VERDICT_STATE.get(verdict, "revoked")
        return _status(state, detail=verdict, grace_deadline=deadline_s, **common)
    trusted = parse_dt(st.get("last_trusted_time")) or issued
    if now < trusted - CLOCK_TOLERANCE:
        return _status("clock_rollback", detail=f"clock is {int((trusted - now).total_seconds() // 60)} minutes behind", grace_deadline=deadline_s, **common)
    base = v.licence_state(dict(payload, offline_grace_days=grace), now, last_refresh_issued_at=issued)
    overdue = now - issued > REFRESH_OVERDUE
    return _status(base, grace_deadline=deadline_s, refresh_overdue=overdue and base == "valid", **common)
