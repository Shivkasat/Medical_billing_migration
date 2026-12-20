"""Licence manager (S3b): activate, refresh, deactivate, status, background refresher. No database code here.

Server answers are handled like this (API_CONTRACT.md section 1):
  * 200 + token that verifies (signature, pinned alg/typ, kid, OUR fresh nonce, device, tenant, not from the future) -> stored.
  * A listed verdict code (revoked, expired, device_deactivated ...) -> stored as verdict, writes stop until a refresh succeeds.
  * EVERYTHING ELSE is not a verdict and changes nothing but `last_error`: no network, timeout, non-JSON answer, 5xx, 429,
    nonce_replayed (one retry with a new nonce), invalid_request, unknown codes, and answers whose token fails verification
    (bad signature, replayed answer = nonce_mismatch, wrong tenant, future issued_at).
Network calls run OUTSIDE the lock so a slow server never blocks a billing request that only needs status().
Nothing secret is logged: only state / error codes, kid and the first 8 characters of the device id.
"""
from __future__ import annotations

import logging
import re
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from app.licensing import fingerprint as fp_mod
from app.licensing import rules
from app.licensing import verify as v
from app.licensing.store import LicenceStore, StoreProblem
from app.licensing.transport import Reply, Transport, TransportError

log = logging.getLogger("medverse.licence")
_UNSET = object()
_TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,19}$")     # clients.client_code is String(20)
TOUCH_EVERY = timedelta(minutes=5)

ERROR_TEXT = {
    "licence_unknown": "Licence key not recognised.",
    "licence_expired": "This licence has expired.",
    "licence_not_started": "This licence has not started yet.",
    "licence_revoked": "This licence was withdrawn. Contact support.",
    "device_limit_reached": "The device limit of this licence is reached. Deactivate another computer first, or contact support.",
    "wrong_tenant": "This licence belongs to another shop.",
    "device_unknown": "This installation is not registered on the licence server. Activate again.",
    "device_auth_failed": "The licence server does not accept this installation. Activate again.",
    "device_deactivated": "This computer was deactivated.",
    "fingerprint_mismatch": "This computer does not match the activated one. Activate again with the licence key.",
    "rate_limited": "Too many attempts. Wait a minute and try again.",
    "network": "Cannot reach the licence server. Check the internet connection and try again.",
    "server_error": "The licence server had a problem. Try again later.",
    "bad_response": "The licence server answer was not accepted.",
    "not_configured": "The licence server address is not set.",
    "fingerprint_unavailable": "This computer cannot be identified for licensing.",
    "not_activated": "This computer is not activated.",
}


class LicenceError(Exception):
    def __init__(self, code: str, message: str | None = None, *, detail: str | None = None):
        super().__init__(message or ERROR_TEXT.get(code, code))
        self.code = code
        self.message = message or ERROR_TEXT.get(code, code)
        self.detail = detail


@dataclass
class Pending:
    """A verified activation answer that is not stored yet (the first install creates the shop in between)."""
    payload: dict
    token: str
    kid: str
    device_id: str
    status_word: str
    _secret: str = field(repr=False, default="")


@dataclass
class RefreshResult:
    outcome: str            # ok | verdict | offline | error | rejected | no_licence
    code: str | None = None


def _iso(dt: datetime) -> str:
    return rules.iso(dt)


def _new_nonce() -> str:
    return secrets.token_urlsafe(18)       # 24 chars, 144 random bits


def error_code(reply: Reply) -> str | None:
    err = (reply.body or {}).get("error") if reply.body else None
    code = err.get("code") if isinstance(err, dict) else None
    return code if isinstance(code, str) else None


@dataclass
class SyncTokenResult:
    outcome: str                      # ok | no_licence | offline | not_configured | rate_limited | server_error | verdict:<code> | <error code>
    token: str | None = None
    expires_in: int = 0
    tenant_id: str | None = None


class LicenceManager:
    def __init__(self, *, store: LicenceStore, keys, transport_factory: Callable[[], Transport],
                 clock: Callable[[], datetime], fingerprint: Callable[[], str], app_version: str, device_name: str,
                 local_tenant: Callable[[], str | None], on_token: Callable[[dict], None] | None = None,
                 refresh_interval: timedelta = timedelta(hours=24), retry_interval: timedelta = timedelta(hours=1)):
        self.store, self.keys = store, keys
        self._transport_factory = transport_factory
        self._clock, self._fingerprint = clock, fingerprint
        self.app_version, self.device_name = app_version, device_name
        self._local_tenant, self._on_token = local_tenant, on_token
        self.refresh_interval, self.retry_interval = refresh_interval, retry_interval
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # ---------------------------------------------------------------- helpers
    def now(self) -> datetime:
        return self._clock().astimezone(timezone.utc).replace(microsecond=0)

    def _load(self) -> tuple[dict | None, str | None]:
        try:
            return self.store.load(), None
        except StoreProblem as exc:
            return None, str(exc)

    def _transport(self) -> Transport:
        try:
            return self._transport_factory()
        except TransportError as exc:
            raise LicenceError("not_configured", str(exc)) from None

    def _post(self, path: str, body: dict) -> Reply:
        try:
            return self._transport().post(path, body)
        except TransportError:
            raise LicenceError("network") from None

    def configured(self) -> bool:
        try:
            self._transport_factory()
            return True
        except TransportError:
            return False

    def _tenant(self, local_tenant) -> str | None:
        return self._local_tenant() if local_tenant is _UNSET else local_tenant

    # ---------------------------------------------------------------- status
    def status(self, local_tenant=_UNSET) -> rules.LicenceStatus:
        tenant = self._tenant(local_tenant)
        with self._lock:
            record, problem = self._load()
            return rules.evaluate(record=record, problem=problem, keys=self.keys, now=self.now(), local_tenant=tenant)

    def touch(self, local_tenant=_UNSET) -> None:
        """Move the 'last trusted time' forward (clock rollback memory), in EVERY state: a clock set back after the grace
        ended must not make the licence look valid again. Written at most every 5 minutes, never backwards.
        An online refresh replaces the value by the server time, which repairs a clock that once jumped forward."""
        with self._lock:
            record, problem = self._load()
            if record is None or problem:
                return
            now = self.now()
            st = record["state"]
            seen = rules.parse_dt(st.get("last_seen_at"))
            if seen is not None and seen <= now < seen + TOUCH_EVERY:
                return
            trusted = rules.parse_dt(st.get("last_trusted_time"))
            new_trusted = max(now, trusted) if trusted else now
            if now < (trusted or now) - rules.CLOCK_TOLERANCE:
                return                      # clock is behind: remember nothing new, the state stays clock_rollback
            st["last_seen_at"] = _iso(now)
            st["last_trusted_time"] = _iso(new_trusted)
            self.store.save(record)

    # ---------------------------------------------------------------- cloud gateway (S3d)
    def gateway_credentials(self, local_tenant=_UNSET) -> tuple[str, str]:
        """(token, tenant_id) for the cloud gateway. Only a currently valid licence may use cloud services; anything else raises
        GatewayError('licence_unavailable') with the licence status text. The token is a bearer credential: never log it."""
        from app.gateway.errors import GatewayError
        st = self.status(local_tenant=local_tenant)
        if not st.writable or not st.tenant_id:
            raise GatewayError("licence_unavailable", f"{st.message} Cloud services are paused.")
        with self._lock:
            record, _problem = self._load()
        token = ((record or {}).get("licence") or {}).get("token")
        if not token:
            raise GatewayError("licence_unavailable")
        return token, st.tenant_id

    # ---------------------------------------------------------------- activation
    def prepare_activation(self, license_key: str, local_tenant=_UNSET) -> Pending:
        tenant = self._tenant(local_tenant)
        key = (license_key or "").strip()
        if not key or len(key) > 64:
            raise LicenceError("licence_unknown")
        try:
            fingerprint = self._fingerprint()
        except fp_mod.FingerprintError as exc:
            raise LicenceError("fingerprint_unavailable", str(exc)) from None
        reply = nonce = None
        for attempt in range(2):
            nonce = _new_nonce()
            body = {"license_key": key, "fingerprint_hash": fingerprint, "device_name": self.device_name[:120],
                    "app_version": self.app_version, "nonce": nonce}
            if tenant:
                body["tenant_id"] = tenant
            reply = self._post("/v1/licences/activate", body)
            if error_code(reply) == "nonce_replayed" and attempt == 0:
                continue
            break
        if reply.status != 200 or not reply.body:
            self._raise_for(reply)
        data = reply.body
        token, device_id, secret, kid = data.get("token"), data.get("device_id"), data.get("device_secret"), data.get("kid")
        if not (isinstance(token, str) and isinstance(device_id, str) and isinstance(secret, str) and len(secret) >= 32):
            raise LicenceError("bad_response", detail="fields")
        try:
            payload = v.verify_licence_token(token, self.keys.keys, expected_nonce=nonce, expected_tenant=tenant,
                                             expected_device=device_id, now=self.now())
        except v.TokenError as exc:
            log.warning("activation answer refused: %s", exc.code)
            raise LicenceError("bad_response", detail=exc.code) from None
        tid = payload.get("tenant_id")
        if not isinstance(tid, str) or not _TENANT_RE.match(tid):
            raise LicenceError("bad_response", detail="tenant_id")
        return Pending(payload, token, str(kid or ""), device_id, str(data.get("status") or "activate"), secret)

    def commit_activation(self, pending: Pending, *, notify: bool = True) -> None:
        now = self.now()
        issued = rules.parse_dt(pending.payload.get("issued_at")) or now
        record = {
            "licence": {"token": pending.token, "kid": pending.kid, "device_id": pending.device_id,
                        "device_secret": pending._secret, "activated_at": _iso(now)},
            "state": {"last_trusted_time": _iso(issued), "last_seen_at": _iso(now), "last_refresh_ok_at": _iso(now),
                      "last_attempt_at": _iso(now), "last_error": None, "verdict": None},
        }
        with self._lock:
            self.store.save(record)
        log.info("licence activated (%s) kid=%s device=%s", pending.status_word, pending.kid, pending.device_id[:8])
        if notify:
            self._notify(pending.payload)

    def abandon_activation(self, pending: Pending) -> None:
        """Best effort: give the slot back when the local shop could not be created after a successful activation."""
        try:
            self._post("/v1/devices/deactivate", {"device_id": pending.device_id, "device_secret": pending._secret})
        except LicenceError:
            log.warning("could not release the device slot after a failed first install; deactivate it from the vendor side")

    def _raise_for(self, reply: Reply) -> None:
        code = error_code(reply)
        if reply.status == 429 or code == "rate_limited":
            raise LicenceError("rate_limited")
        if reply.status >= 500 or code == "internal_error":
            raise LicenceError("server_error")
        if code in ERROR_TEXT:
            raise LicenceError(code)
        if reply.body is None:
            raise LicenceError("bad_response", detail=f"http {reply.status}")
        raise LicenceError("bad_response", detail=code or f"http {reply.status}")

    # ---------------------------------------------------------------- refresh
    def refresh(self, local_tenant=_UNSET) -> RefreshResult:
        tenant = self._tenant(local_tenant)
        with self._lock:
            record, problem = self._load()
        if record is None or problem:
            return RefreshResult("no_licence")
        lic = record["licence"]
        try:
            fingerprint = self._fingerprint()
        except fp_mod.FingerprintError:
            return self._note_failure(lic["device_id"], "fingerprint_unavailable")
        reply = nonce = None
        try:
            for attempt in range(2):
                nonce = _new_nonce()
                body = {"device_id": lic["device_id"], "device_secret": lic["device_secret"], "fingerprint_hash": fingerprint,
                        "app_version": self.app_version, "nonce": nonce}
                if tenant:
                    body["tenant_id"] = tenant
                reply = self._post("/v1/licences/refresh", body)
                if self._stop.is_set() and threading.current_thread() is self._thread:
                    return RefreshResult("cancelled")
                if error_code(reply) == "nonce_replayed" and attempt == 0:
                    continue
                break
        except LicenceError as exc:
            if self._stop.is_set() and threading.current_thread() is self._thread:
                return RefreshResult("cancelled")
            if exc.code == "not_configured":
                return self._note_failure(lic["device_id"], "not_configured")
            return self._note_failure(lic["device_id"], "network", outcome="offline")
        code = error_code(reply)
        if reply.status == 200 and reply.body and isinstance(reply.body.get("token"), str):
            return self._accept_refresh(lic["device_id"], reply.body["token"], nonce, tenant)
        if code in rules.VERDICT_STATE and 400 <= reply.status < 500:
            return self._store_verdict(lic["device_id"], code)
        if reply.status == 429 or code == "rate_limited":
            return self._note_failure(lic["device_id"], "rate_limited")
        if reply.status >= 500:
            return self._note_failure(lic["device_id"], "server_error")
        return self._note_failure(lic["device_id"], code or ("bad_response" if reply.body is None else f"http_{reply.status}"))

    def sync_token(self, local_tenant=_UNSET) -> SyncTokenResult:
        """A short-lived access token for the cloud sync server (S5c). Same proof as a refresh; the token itself is NOT stored (it lives about an hour, the agent
        keeps it in memory). A licence verdict (revoked, expired, device deactivated) is stored exactly like a refresh would store it."""
        tenant = self._tenant(local_tenant)
        with self._lock:
            record, problem = self._load()
        if record is None or problem:
            return SyncTokenResult("no_licence")
        lic = record["licence"]
        try:
            fingerprint = self._fingerprint()
        except fp_mod.FingerprintError:
            return SyncTokenResult("fingerprint_unavailable")
        reply = None
        try:
            for attempt in range(2):
                body = {"device_id": lic["device_id"], "device_secret": lic["device_secret"], "fingerprint_hash": fingerprint, "app_version": self.app_version,
                        "nonce": _new_nonce()}
                if tenant:
                    body["tenant_id"] = tenant
                reply = self._post("/v1/sync/token", body)
                if error_code(reply) == "nonce_replayed" and attempt == 0:
                    continue
                break
        except LicenceError as exc:
            return SyncTokenResult("not_configured" if exc.code == "not_configured" else "offline")
        code = error_code(reply)
        if reply.status == 200 and reply.body and isinstance(reply.body.get("token"), str):
            return SyncTokenResult("ok", reply.body["token"], int(reply.body.get("expires_in") or 3600), reply.body.get("tenant_id"))
        if code in rules.VERDICT_STATE and 400 <= reply.status < 500:
            self._store_verdict(lic["device_id"], code)
            return SyncTokenResult(f"verdict:{code}")
        if reply.status == 429 or code == "rate_limited":
            return SyncTokenResult("rate_limited")
        if reply.status >= 500:
            return SyncTokenResult("server_error")
        return SyncTokenResult(code or f"http_{reply.status}")

    def _mutate(self, device_id: str, fn) -> dict | None:
        with self._lock:
            record, problem = self._load()
            if record is None or problem or record["licence"].get("device_id") != device_id:
                return None      # changed while we were talking to the server (re-activated / deactivated): drop this answer
            fn(record)
            self.store.save(record)
            return record

    def _note_failure(self, device_id: str, code: str, outcome: str = "error") -> RefreshResult:
        def fn(rec):
            rec["state"]["last_attempt_at"] = _iso(self.now())
            rec["state"]["last_error"] = code
        self._mutate(device_id, fn)
        log.info("licence refresh: no verdict (%s)", code)
        return RefreshResult(outcome, code)

    def _store_verdict(self, device_id: str, code: str) -> RefreshResult:
        def fn(rec):
            now = _iso(self.now())
            rec["state"].update(verdict=code, verdict_at=now, last_attempt_at=now, last_error=code)
        self._mutate(device_id, fn)
        log.warning("licence refresh: server verdict %s", code)
        return RefreshResult("verdict", code)

    def _accept_refresh(self, device_id: str, token: str, nonce: str, tenant: str | None) -> RefreshResult:
        now = self.now()
        try:
            payload = v.verify_licence_token(token, self.keys.keys, expected_nonce=nonce, expected_tenant=tenant,
                                             expected_device=device_id, now=now)
            issued = v.parse_iso(payload["issued_at"])
        except (v.TokenError, KeyError, ValueError) as exc:
            code = getattr(exc, "code", "bad_payload")
            log.warning("licence refresh answer refused: %s", code)
            self._mutate(device_id, lambda rec: rec["state"].update(last_attempt_at=_iso(now), last_error=f"bad_response:{code}"))
            return RefreshResult("rejected", code)

        def fn(rec):
            rec["licence"]["token"] = token
            rec["licence"]["kid"] = json_kid(token)
            # The server clock is authoritative: it replaces the remembered trusted time (also repairs a clock that jumped forward).
            rec["state"].update(last_trusted_time=_iso(issued), last_seen_at=_iso(now), last_refresh_ok_at=_iso(now),
                                last_attempt_at=_iso(now), last_error=None, verdict=None)
            rec["state"].pop("verdict_at", None)
        if self._mutate(device_id, fn) is None:
            return RefreshResult("error", "changed_meanwhile")
        log.info("licence refreshed, expires %s", payload.get("expires_at"))
        self._notify(payload)
        return RefreshResult("ok")

    def _notify(self, payload: dict) -> None:
        if self._on_token is None:
            return
        try:
            self._on_token(payload)
        except Exception:
            log.exception("could not mirror the licence into the local database")

    # ---------------------------------------------------------------- deactivate
    def deactivate(self) -> None:
        with self._lock:
            record, problem = self._load()
        if record is None or problem:
            raise LicenceError("not_activated")
        lic = record["licence"]
        reply = self._post("/v1/devices/deactivate", {"device_id": lic["device_id"], "device_secret": lic["device_secret"]})
        code = error_code(reply)
        if reply.status == 200 or code in ("device_unknown", "device_deactivated"):
            with self._lock:
                self.store.delete()
            log.info("licence deactivated on this computer")
            return
        self._raise_for(reply)

    # ---------------------------------------------------------------- background refresher
    def due(self, *, startup: bool = False) -> bool:
        with self._lock:
            record, problem = self._load()
        if record is None or problem:
            return False
        st = record["state"]
        verdict = st.get("verdict")
        if verdict in rules.TERMINAL_VERDICTS:
            return False
        if startup:
            return True
        now = self.now()
        if rules.evaluate(record=record, problem=None, keys=self.keys, now=now, local_tenant=None).state == "clock_rollback":
            att = rules.parse_dt(st.get("last_attempt_at"))
            return att is None or now - att >= timedelta(minutes=10)   # the server time can repair an old forward jump
        last_ok, attempt = rules.parse_dt(st.get("last_refresh_ok_at")), rules.parse_dt(st.get("last_attempt_at"))
        if verdict:
            base, wait = attempt or last_ok, self.refresh_interval
        elif st.get("last_error"):
            base, wait = attempt or last_ok, self.retry_interval
        else:
            base, wait = last_ok, self.refresh_interval
        return base is None or self.now() - base >= wait

    def run_once(self, *, startup: bool = False) -> None:
        try:
            if self.due(startup=startup):
                self.refresh()
            if not self._stop.is_set():
                self.touch()
        except Exception:
            log.exception("licence background check failed")

    def start_background(self, *, poll_seconds: float = 300.0, first_delay: float = 20.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def loop():
            if self._stop.wait(first_delay):
                return
            self.run_once(startup=True)
            while not self._stop.wait(poll_seconds):
                self.run_once()

        self._thread = threading.Thread(target=loop, name="medverse-licence", daemon=True)
        self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=20)
            if self._thread.is_alive():
                log.warning("Licence transport is still draining; its cancelled response will not update local state")
            else:
                self._thread = None


def json_kid(token: str) -> str:
    try:
        import json
        return str(json.loads(v.b64u_decode(token.split(".")[0])).get("kid") or "")
    except Exception:
        return ""
