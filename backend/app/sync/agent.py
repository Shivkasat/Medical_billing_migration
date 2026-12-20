"""The device sync agent (S5c): register, heartbeat, push, pull, conflict upload. One instance per desktop process in mode `sync`.

Rules it keeps:
* offline is normal: every network problem leaves the outbox as it is; billing never waits for the agent;
* nothing is lost or doubled at any crash point: the outbox row is marked pushed only AFTER the server acknowledged it (and a resend is acknowledged as duplicate);
  the pull cursor is saved in the SAME transaction that stores and applies the page;
* a poison event (the server refuses it for good) is parked, visible in the status, and never blocks the events behind it;
* `409 cursor_ahead`, a revoked device, an expired licence or a suspended store STOP syncing and say why (status.blocked); nothing restarts from 0 on its own.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.business import Product
from app.models.sync import SyncConflict, SyncInbox, SyncOutbox
from app.sync import apply as apply_mod
from app.sync import capture, snapshot
from app.sync import schema as S
from app.sync.transport import Reply, Transport, TransportError

log = logging.getLogger("medverse.sync")

MAX_ATTEMPTS = 10                      # D14 C: a rejected event is parked after this many tries (permanent codes park at once)
PERMANENT = {"invalid_event", "unknown_event_type", "not_syncable", "unsupported_schema_version", "event_too_large", "payload_too_deep", "counter_value_forbidden",
             "invalid_movements", "integer_id_forbidden", "event_uuid_reused", "device_mismatch", "category_disabled"}
STOPPING = {"device_revoked", "licence_expired", "tenant_suspended"}
CONFLICT_NS = uuid.UUID("6f1c2f0e-5b7a-4d0c-9a53-1c1c2d6d7a11")        # uuid5 namespace of conflict ids (M7)


@dataclass
class Intervals:
    """D14 E: all configurable."""
    push_seconds: float = 5.0
    pull_seconds: float = 15.0
    heartbeat_seconds: float = 60.0
    max_backoff_seconds: float = 300.0
    maintenance_seconds: float = 86400.0       # S5e: the sweep (R7) and the ledger check (R6) run when this long has passed since their last run (0 = never)


@dataclass
class TokenCache:
    provider: Callable[[], tuple[str | None, int, str]]      # -> (token | None, expires_in_seconds, outcome)
    token: str | None = None
    until: float = 0.0
    clock: Callable[[], float] = time.monotonic

    def get(self) -> tuple[str | None, str]:
        if self.token and self.clock() < self.until - 120:
            return self.token, "ok"
        token, ttl, outcome = self.provider()
        if token:
            self.token, self.until = token, self.clock() + max(60, ttl)
            return token, "ok"
        self.token = None
        return None, outcome

    def forget(self) -> None:
        self.token = None


CLOCK_SET_BACK_TOLERANCE_SECONDS = 300

class SyncAgent:
    def __init__(self, session_factory: Callable[[], Session], transport: Transport, tokens: TokenCache, *, app_version: str = "dev", label: str | None = None,
                 intervals: Intervals | None = None, now: Callable[[], datetime] | None = None):
        self.sf, self.transport, self.tokens = session_factory, transport, tokens
        self.app_version, self.label = app_version, label
        self.iv = intervals or Intervals()
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.batch_events = 500
        self.batch_bytes = 4 * 1024 * 1024
        self.stop = threading.Event()
        self._fail = 0
        self._last = {"push": 0.0, "pull": 0.0, "heartbeat": 0.0}
        self.last_error: str | None = None
        self.mono: Callable[[], float] = time.monotonic      # injectable clock for the cool-down (tests)
        self._cool_until = 0.0                               # S5d-1: no call is made before this moment (server busy / failing)
        self._cool_n = 0
        self.lock = threading.RLock()                        # S5e: the background loop and "Sync now" never run a cycle at the same time
        self.hook: Callable[[str], None] = lambda point: None  # crash-injection points (tests only); never set in the product
        self.pairing_code: str | None = None                 # S5e (R18): set by the onboarding for ONE register call, then cleared; never stored or logged

    # ───────────────────────── plumbing ─────────────────────────
    def _call(self, method: str, path: str, *, body=None, params=None) -> Reply | None:
        """One authenticated call. Refreshes the token once on token_expired. None = could not talk (the reason is in self.last_error)."""
        if self.mono() < self._cool_until:
            self.last_error = "cooling down: the server asked for time (busy or failing); billing is not affected"
            return None
        for attempt in range(2):
            if self.stop.is_set():
                return None
            token, outcome = self.tokens.get()
            if token is None:
                self._note_token_problem(outcome)
                return None
            if self.stop.is_set():
                return None
            try:
                reply = self.transport.request(method, path, token, json_body=body, params=params)
            except TransportError as exc:
                self.last_error = str(exc)
                self._cool(None)
                return None
            if reply.status in (429, 502, 503, 504) or reply.status >= 500:
                self._cool(reply)                                    # S5d-1: back off (Retry-After wins), never hammer a struggling server; nothing is lost, the outbox stays
            elif reply.status < 400:
                self._cool_n = 0
            if reply.status == 401 and reply.code in ("token_expired", "token_invalid") and attempt == 0:
                self.tokens.forget()
                continue
            return reply
        return None

    def _cool(self, reply: Reply | None) -> None:
        """Exponential back-off 2, 4, 8 ... up to max_backoff_seconds; a Retry-After the server sent (error.details.retry_after, seconds) is obeyed when longer."""
        self._cool_n = min(self._cool_n + 1, 12)
        wait = min(self.iv.max_backoff_seconds, float(2 ** self._cool_n))
        if reply is not None and reply.body:
            ra = ((reply.body.get("error") or {}).get("details") or {}).get("retry_after") if isinstance(reply.body.get("error"), dict) else None
            if isinstance(ra, (int, float)) and ra > 0:
                wait = max(wait if reply.status >= 500 else 0, min(float(ra), 3600.0))
        self._cool_until = self.mono() + wait

    def _note_token_problem(self, outcome: str) -> None:
        self.last_error = f"no sync token ({outcome})"
        if outcome.startswith("verdict:"):
            self._block(f"licence_{outcome.split(':', 1)[1]}")

    def _block(self, reason: str) -> None:
        with self.sf() as db:
            capture.set_state(db, "blocked", reason)
            capture.log_event(db, "error", "blocked", reason)
            db.commit()
        self.last_error = f"blocked: {reason}"

    def blocked(self) -> str | None:
        with self.sf() as db:
            return capture.get_state(db, "blocked")

    def onboarding_active(self) -> bool:
        """S5d: while the join flow has not reached `live` the normal push / pull stay still (the flow drives them itself)."""
        with self.sf() as db:
            st = capture.get_state(db, "onboarding_state")
        return st is not None and st != "live"

    def unblock(self) -> None:
        with self.sf() as db:
            capture.set_state(db, "blocked", None)
            db.commit()

    def _client_id(self, db: Session) -> int:
        from app.models.platform import Client
        return db.execute(select(Client.id).order_by(Client.id).limit(1)).scalar_one()

    # ───────────────────────── register / heartbeat / policy ─────────────────────────
    def ensure_registered(self) -> bool:
        with self.sf() as db:
            info = capture.device_info(db)
            done = capture.get_state(db, "registered") == str(info.device_id)
            device_id = info.device_id
            db.commit()
        if done:
            return True
        body = {"device_id": str(device_id), "label": self.label, "app_version": self.app_version}
        if self.pairing_code:
            body["pairing_code"] = self.pairing_code
        try:
            reply = self._call("POST", "/v1/devices/register", body=body)
        finally:
            self.pairing_code = None                         # the code lives in memory for this one call only
        if reply is None:
            return False
        if reply.status != 200 or not reply.body:
            return self._handle_refusal(reply)
        with self.sf() as db:
            info = capture.device_info(db)
            info.device_code = reply.body["device_code"]
            capture.set_state(db, "registered", str(info.device_id))
            capture.set_state(db, "policy", json.dumps(reply.body.get("policy") or {}))
            capture.set_state(db, "policy_version", reply.body.get("policy_version"))
            capture.set_state(db, "server_limits", json.dumps(reply.body.get("limits") or {}))
            for t in ("sales", "sale_items", "sale_payments", "purchase_bills", "purchase_payments", "purchase_returns", "purchases", "stock_transfers", "expenses"):
                cls = S.model_for(t)
                db.execute(update(cls).where(cls.device_id.is_(None)).values(device_id=info.device_id))                  # M3: rows made before the id existed
            db.execute(update(SyncOutbox).where(SyncOutbox.device_id.is_(None)).values(device_id=info.device_id))
            capture.log_event(db, "info", "registered", reply.body["device_code"])
            first_device = int(reply.body.get("last_seq") or 0) == 0
            if capture.get_state(db, "register_last_seq") is None:
                capture.set_state(db, "register_last_seq", int(reply.body.get("last_seq") or 0))        # S5d: the role of the device is decided from this (onboarding.py)
            if capture.get_state(db, "onboarding_state") is not None:
                db.commit()                                                                              # onboarding decides snapshot / pull / merge itself
                return True
            if not snapshot.done(db):
                outbox_empty = db.execute(select(func.count()).select_from(SyncOutbox)).scalar_one() == 0
                if first_device and snapshot.has_data(db) and outbox_empty:
                    cid = self._client_id(db)
                    db.commit()
                    snapshot.run(db, cid)
                else:
                    capture.set_state(db, "snapshot_done", "skipped: " + ("nothing to publish (or the outbox already holds the history)" if first_device else "joined a store that already has events (pull only)"))
                    if not first_device and snapshot.has_data(db):
                        capture.log_event(db, "warning", "joined_with_local_data", "this device had data of its own; it is NOT published (join flow, S5d)")
            db.commit()
        return True

    def _handle_refusal(self, reply: Reply) -> bool:
        code = reply.code or f"http_{reply.status}"
        self.last_error = code
        if code.startswith("pairing_"):                      # S5e: the owner's server-checked code is missing or wrong; fixable by the owner, so NOT a block
            msg = ((reply.body or {}).get("error") or {}).get("message") if isinstance((reply.body or {}).get("error"), dict) else None
            self.last_error = f"{code}: {msg or 'pairing code refused by the sync server'}"
            return False
        if code in STOPPING or code in ("device_conflict", "device_id_taken"):
            self._block(code)
        elif code == "device_not_registered":
            with self.sf() as db:
                capture.set_state(db, "registered", None)
                db.commit()
        elif code == "cursor_ahead":
            self._block("cursor_ahead")
        return False

    def heartbeat(self) -> bool:
        with self.sf() as db:
            pending = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts < MAX_ATTEMPTS)).scalar_one()
            cursor = int(capture.get_state(db, "pull_cursor", 0) or 0)
            known = capture.get_state(db, "policy_version")
        reply = self._call("POST", "/v1/devices/heartbeat", body={"app_version": self.app_version, "pending_events": pending, "last_cursor": cursor})
        if reply is None or reply.status != 200 or not reply.body:
            return False if reply is None else self._handle_refusal(reply)
        if reply.body.get("own_events") is not None:
            with self.sf() as db:
                capture.set_state(db, "server_own_events", int(reply.body["own_events"]))
                from app.sync import recovery
                recovery.assess(db)                                    # S5d R5: more events on the server than this database knows = an old backup was restored
                db.commit()
        if reply.body.get("limits"):
            with self.sf() as db:
                old = capture.get_state(db, "server_limits")
                capture.set_state(db, "server_limits", json.dumps(reply.body["limits"]))
                if old != json.dumps(reply.body["limits"]):                 # the server was upgraded: events parked for its old versions go out now
                    db.execute(update(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.last_error.like("wait_server_upgrade%")).values(attempts=0, last_error=None))
                db.commit()
        if str(reply.body.get("policy_version")) != str(known):
            return self.refresh_policy()
        return True

    def refresh_policy(self) -> bool:
        reply = self._call("GET", "/v1/policy")
        if reply is None or reply.status != 200 or not reply.body:
            return False
        with self.sf() as db:
            capture.set_state(db, "policy", json.dumps({g: v["enabled"] for g, v in reply.body["entities"].items()}))
            capture.set_state(db, "policy_version", reply.body["policy_version"])
            db.commit()
        return True

    # ───────────────────────── push ─────────────────────────
    def _supported_versions(self, db: Session) -> list[int]:
        """What the server announced in `limits` (register / heartbeat). Unknown (never announced) = only version 1: the oldest contract is always understood."""
        try:
            return [int(v) for v in (json.loads(capture.get_state(db, "server_limits") or "{}").get("schema_versions") or [1])]
        except (ValueError, TypeError):
            return [1]

    def _envelope(self, o: SyncOutbox, own: uuid.UUID, supported: list[int] | None = None) -> dict | None:
        """-> the wire event, or None when its schema version is newer than what the server announced and it cannot be written in an older one (D15.10)."""
        payload = json.loads(o.payload)
        supported = supported or [1]
        if int(payload.get("v") or 1) not in supported:
            if int(payload.get("v") or 1) == 2 and 1 in supported and "base_version" in payload:
                for k in ("base_version", "base", "changed"):          # schema 2 only ADDS optional fields: dropping them is a valid schema 1 event
                    payload.pop(k, None)
                payload["v"] = 1
            else:
                return None
        return {"event_uuid": str(o.event_uuid), "device_id": str(o.device_id or own), "event_type": o.event_type, "entity_type": o.entity_type,
                "entity_uuid": str(o.entity_uuid) if o.entity_uuid else None, "schema_version": int(payload.get("v") or S.EVENT_SCHEMA_VERSION),
                "occurred_at": (o.created_at if o.created_at.tzinfo else o.created_at.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "payload": payload}

    def push_once(self) -> dict:
        """One batch. -> {"sent", "accepted", "duplicates", "rejected", "more", "ok"}."""
        out = {"sent": 0, "accepted": 0, "duplicates": 0, "rejected": 0, "more": False, "ok": False}
        if self.blocked() or self.onboarding_active() or not self.ensure_registered():
            return out
        with self.sf() as db:
            own = capture.device_info(db).device_id
            rows = db.execute(select(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts < MAX_ATTEMPTS).order_by(SyncOutbox.id).limit(self.batch_events)).scalars().all()
            envs, ids, size = [], [], 0
            supported = self._supported_versions(db)
            for o in rows:
                e = self._envelope(o, own, supported)
                if e is None:                                          # never push a version the server did not announce; park it VISIBLY, it is not dropped
                    o.attempts, o.last_error = MAX_ATTEMPTS, f"wait_server_upgrade: schema version {json.loads(o.payload).get('v')} is not supported by the server (supports {supported})"
                    capture.log_event(db, "warning", "event_waiting_server_upgrade", f"{o.event_type} {o.event_uuid}")
                    continue
                n = len(json.dumps(e, separators=(",", ":")))
                if envs and size + n > self.batch_bytes:
                    break
                envs.append(e); ids.append(o.id); size += n
            more = len(envs) < len(rows) or len(rows) == self.batch_events
        if not envs:
            out["ok"] = True
            return out
        self.hook("push:before_send")
        reply = self._call("POST", "/v1/events/push", body={"events": envs})
        self.hook("push:after_reply")
        if reply is None:
            return out
        if reply.status == 413:                                       # too big for the server: halve and try again next time
            self.batch_events = max(1, self.batch_events // 2)
            self.batch_bytes = max(64 * 1024, self.batch_bytes // 2)
            return out
        if reply.status != 200 or not reply.body or "results" not in reply.body:
            self._handle_refusal(reply)
            return out
        results = {str(r.get("event_uuid")): r for r in reply.body["results"] if isinstance(r, dict)}
        now = self.now()
        self.hook("push:before_mark")
        with self.sf() as db:
            for oid, e in zip(ids, envs):
                r = results.get(str(e["event_uuid"]))
                if r is None:
                    continue  # An incomplete response never acknowledges an unconfirmed event.
                o = db.get(SyncOutbox, oid)
                if r["status"] in ("accepted", "duplicate"):
                    o.pushed_at, o.last_error = now, None
                    out["accepted" if r["status"] == "accepted" else "duplicates"] += 1
                else:
                    code = r.get("code") or "rejected"
                    o.attempts = MAX_ATTEMPTS if code in PERMANENT else o.attempts + 1
                    o.last_error = f"{code}: {r.get('message', '')}"[:300]
                    out["rejected"] += 1
                    if o.attempts >= MAX_ATTEMPTS:
                        capture.log_event(db, "error", "event_parked", f"{o.event_type} {o.event_uuid} {o.last_error}")
            db.commit()
        out.update(sent=len(envs), more=more, ok=True)
        return out

    def push_all(self, max_batches: int = 1000) -> dict:
        total = {"accepted": 0, "duplicates": 0, "rejected": 0}
        for _ in range(max_batches):
            r = self.push_once()
            for k in total:
                total[k] += r[k]
            if not r["ok"] or not r["sent"] or not r["more"]:
                break
        return total

    # ───────────────────────── pull ─────────────────────────
    def pull_once(self) -> dict:
        out = {"events": 0, "applied": 0, "pending": 0, "failed": 0, "more": False, "ok": False}
        if self.blocked() or self.onboarding_active() or not self.ensure_registered():
            return out
        with self.sf() as db:
            cursor = int(capture.get_state(db, "pull_cursor", 0) or 0)
        reply = self._call("GET", "/v1/events/pull", params={"after": cursor, "limit": 500})
        if reply is None:
            return out
        if reply.status != 200 or not reply.body:
            self._handle_refusal(reply)
            return out
        body = reply.body
        self.hook("pull:after_fetch")
        with self.sf() as db:                                          # ONE transaction: store the page, apply it, move the cursor
            cid = self._client_id(db)
            apply_mod.store_page(db, cid, body["events"])
            self.hook("pull:after_store")
            counts = apply_mod.apply_pending(db, cid)
            self.hook("pull:after_apply")
            capture.set_state(db, "pull_cursor", body["next_cursor"])
            capture.set_state(db, "last_pull_at", self.now().isoformat())
            self.hook("pull:before_commit")
            db.commit()
        out.update(events=len(body["events"]), applied=counts["applied"] + counts["conflict"], pending=counts["pending"], failed=counts["failed"], more=bool(body["has_more"]), ok=True)
        return out

    def retry_inbox(self) -> dict:
        """Events that waited for another row: try again (also when the pull brought nothing new)."""
        with self.sf() as db:
            cid = self._client_id(db)
            counts = apply_mod.apply_pending(db, cid)
            db.commit()
        return counts

    def pull_all(self, max_pages: int = 100000) -> int:
        total = 0
        for _ in range(max_pages):
            r = self.pull_once()
            total += r["events"]
            if not r["ok"] or not r["more"]:
                break
        return total

    # ───────────────────────── conflicts ─────────────────────────
    def upload_conflicts(self) -> bool:
        if self.blocked() or not self.ensure_registered():
            return False
        with self.sf() as db:
            own = capture.device_info(db).device_id
            wm = int(capture.get_state(db, "conflicts_uploaded_id", 0) or 0)
            rows = db.execute(select(SyncConflict).where(SyncConflict.id > wm).order_by(SyncConflict.id).limit(200)).scalars().all()
            items = [{"conflict_uuid": str(uuid.uuid5(CONFLICT_NS, f"{own}:{c.id}")), "entity_type": c.entity_type, "entity_uuid": str(c.entity_uuid) if c.entity_uuid else None,
                      "field": c.field, "local_value": c.local_value, "remote_value": c.remote_value,
                      "detected_at": (c.detected_at if c.detected_at.tzinfo else c.detected_at.replace(tzinfo=timezone.utc)).isoformat().replace("+00:00", "Z"),
                      "resolved_at": c.resolved_at.isoformat().replace("+00:00", "Z") if c.resolved_at else None, "resolution": c.resolution} for c in rows]
            top = rows[-1].id if rows else wm
        if not items:
            return True
        reply = self._call("POST", "/v1/conflicts", body={"conflicts": items})
        if reply is None or reply.status != 200:
            return False
        with self.sf() as db:
            capture.set_state(db, "conflicts_uploaded_id", top)
            db.commit()
        return True

    # ───────────────────────── loops ─────────────────────────
    def run_cycle(self) -> dict:
        """Everything once, in order. Used by tests and by the loop."""
        with self.lock:
            if self.blocked():
                return {"blocked": self.blocked()}
            r = {"registered": self.ensure_registered()}
            if not r["registered"]:
                return r
            r["push"] = self.push_all()
            r["pull"] = self.pull_all()
            r["retry"] = self.retry_inbox()
            r["conflicts"] = self.upload_conflicts()
            r["heartbeat"] = self.heartbeat()
            return r

    # ───────────────────────── maintenance (S5e: the scheduler for R6 / R7) ─────────────────────────
    def maintenance_due(self, db: Session) -> bool:
        gap = self.iv.maintenance_seconds
        if gap <= 0:
            return False
        last = capture.get_state(db, "maintenance_last_at")
        if not last:
            return True
        try:
            elapsed = (self.now() - datetime.fromisoformat(last)).total_seconds()
        except (ValueError, TypeError):
            return True
        # S5f-B4: a last run that lies in the FUTURE means the clock was set back (it was wrong when the job last ran). Waiting for it to catch up could take days: run again.
        # A few minutes of tolerance so NTP jitter never makes the job run in a loop.
        return elapsed >= gap or elapsed < -CLOCK_SET_BACK_TOLERANCE_SECONDS

    def maintenance_once(self, *, force: bool = False) -> dict | None:
        """The sweep (rows written outside the ORM) and the ledger-vs-counters check, when due. REPORTS or ADDS events only: the ledger check is run WITHOUT fix, so a
        finding is written to the log and the status and waits for the owner; stock counters are never rewritten by the scheduler. Nothing runs while blocked or while
        the join flow is not `live`. -> None when not due / not allowed, else {"sweep": ..., "ledger": ...}."""
        from app.sync import consistency
        with self.lock:
            if self.blocked() or self.onboarding_active():
                return None
            with self.sf() as db:
                if not force and not self.maintenance_due(db):
                    return None
                cid = self._client_id(db)
                sweep = consistency.sweep(db, cid)
                self.hook("maintenance:after_sweep")
                ledger = consistency.ledger_check(db, cid, fix=False)
                capture.set_state(db, "maintenance_last_at", self.now().isoformat())
                db.commit()
            return {"sweep": sweep, "ledger": ledger}

    def run_forever(self) -> None:                                     # pragma: no cover  (thread entry point; the pieces are tested)
        while not self.stop.is_set():
            t = time.monotonic()
            try:
                if self.blocked():
                    self.stop.wait(self.iv.heartbeat_seconds)
                    continue
                ok = True
                with self.lock:
                    if t - self._last["push"] >= self.iv.push_seconds:
                        self._last["push"] = t
                        ok &= self.push_all(max_batches=20)["rejected"] >= 0
                    if t - self._last["pull"] >= self.iv.pull_seconds:
                        self._last["pull"] = t
                        self.pull_all(max_pages=20)
                        self.retry_inbox()
                        self.upload_conflicts()
                    if t - self._last["heartbeat"] >= self.iv.heartbeat_seconds:
                        self._last["heartbeat"] = t
                        self.heartbeat()
                    self.maintenance_once()
                self._fail = 0
            except Exception:
                self._fail += 1
                log.exception("sync cycle failed")
            self.stop.wait(min(self.iv.max_backoff_seconds, 1.0 * (2 ** min(self._fail, 8))) if self._fail else 1.0)

    def start(self) -> threading.Thread:                               # pragma: no cover
        th = threading.Thread(target=self.run_forever, name="medverse-sync", daemon=True)
        th.start()
        return th
