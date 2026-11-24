"""Device identity and recovery (S5d item 6, risk R5). The OWNER confirms every step; nothing here creates a new identity or deletes anything.

Situations:
 1. RESTORED OLD BACKUP   the server holds more events of this device than the device's outbox knows (heartbeat `own_events`): `assess` flags `recovery_needed`
                          and switches the numbering to the GAP range (9000+), so bills issued meanwhile cannot repeat a number printed before the backup.
                          `confirm` (owner) pulls the device's OWN events back (include_own), applies them, restores the numbering counters from the sales found, and
                          clears the flags. The exact check (`verify_exact`) lists which own events the device lacks.
 2. WIPED DEVICE, SAME IDENTITY   `recover_identity` (owner gives the device id from the server's owner-only device list; the server `rebind` endpoint moves the
                          identity to the new licence device first when the computer changed): refuses unless the device is empty and never registered; then registers,
                          pulls its own events, restores numbering.
 3. SERVER RESTORED FROM A BACKUP (`409 cursor_ahead`)   `rewind_after_server_restore` (owner): pull cursor back to 0 (the inbox ignores events it already has) and every
                          outbox row goes out again (the server acknowledges the ones it has as duplicates, accepts the ones it lost). Events of a device that no longer
                          exists cannot be re-sent by anyone else (the server refuses another device's event): they remain only as applied data on the devices that
                          pulled them (SYNC_RISKS R5, open).
"""
from __future__ import annotations

import json
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import numbering
from app.models.sync import DeviceInfo, InventoryMovement as M, SyncInbox, SyncOutbox
from app.sync import apply as apply_mod
from app.sync import capture, snapshot


class RecoveryError(Exception):
    pass


def assess(db: Session) -> dict:
    """Is the local state older than what the server holds for this device? Uses the count the server reported in the last heartbeat (cheap, no payloads)."""
    server = capture.get_state(db, "server_own_events")
    local = db.execute(select(func.count()).select_from(SyncOutbox)).scalar_one()
    out = {"server_own_events": None if server is None else int(server), "local_outbox_rows": local, "recovery_needed": capture.get_state(db, "recovery_needed"),
           "numbering_gap": bool(capture.get_state(db, "numbering_gap")), "suspected_restore": False}
    if server is not None and int(server) > local:
        out["suspected_restore"] = True
        if not capture.get_state(db, "recovery_needed"):
            capture.set_state(db, "recovery_needed", "restored_backup")
            capture.set_state(db, "numbering_gap", "1")
            capture.log_event(db, "error", "restore_detected", f"the server holds {server} events of this device, this database knows {local}: an older backup was probably restored; owner recovery needed")
        out["recovery_needed"] = capture.get_state(db, "recovery_needed")
        out["numbering_gap"] = True
    return out


def _own_pages(agent, own: uuid.UUID, after: int = 0):
    """Yield (events, next_cursor, has_more) for the whole log including this device's own events."""
    cursor = after
    while True:
        reply = agent._call("GET", "/v1/events/pull", params={"after": cursor, "limit": 500, "include_own": "true"})
        if reply is None:
            raise RecoveryError(agent.last_error or "the sync server could not be reached")
        if reply.status != 200 or not reply.body:
            agent._handle_refusal(reply)
            raise RecoveryError(agent.last_error or f"http {reply.status}")
        body = reply.body
        yield body
        cursor = body["next_cursor"]
        if not body["has_more"]:
            return


def verify_exact(agent, sf) -> dict:
    """Page through the server's copy of this device's events and list those the device has no outbox row for (what a restored backup lost)."""
    with sf() as db:
        own = capture.device_info(db).device_id
        db.commit()
    have_cache: set | None = None
    missing, total = [], 0
    for body in _own_pages(agent, own):
        with sf() as db:
            if have_cache is None:
                have_cache = set(db.execute(select(SyncOutbox.event_uuid)).scalars())
        for e in body["events"]:
            if e["device_id"] == str(own):
                total += 1
                if uuid.UUID(e["event_uuid"]) not in have_cache:
                    missing.append({"event_uuid": e["event_uuid"], "event_type": e["event_type"], "seq": e["seq"]})
    return {"own_events_on_server": total, "missing_locally": len(missing), "sample": missing[:50]}


def confirm(agent, sf, by: str) -> dict:
    """OWNER-confirmed recovery from a restored backup / wiped device. Idempotent; a crash in the middle is resumed by calling it again."""
    if not by:
        raise RecoveryError("The owner must confirm the recovery.")
    if agent.blocked() == "cursor_ahead":
        raise RecoveryError("The server was restored from a backup (cursor_ahead): use the server-restore recovery first.")
    if not agent.ensure_registered():
        raise RecoveryError(agent.last_error or "the device could not register")
    with sf() as db:
        own = capture.device_info(db).device_id
        db.commit()
    got = applied = 0
    for body in _own_pages(agent, own):
        with sf() as db:
            cid = agent._client_id(db)
            got += apply_mod.store_page(db, cid, body["events"])
            c = apply_mod.apply_pending(db, cid)
            applied += c["applied"] + c["conflict"]
            db.commit()
    with sf() as db:
        cid = agent._client_id(db)
        for _ in range(5):                                                     # events that waited for a row of a later page
            c = apply_mod.apply_pending(db, cid)
            if not c["pending"]:
                break
        info = capture.device_info(db)
        days = numbering.restore_counters(db, cid, info.device_code) if info.device_code else {}
        top = db.execute(select(func.max(M.id)).where(M.client_id == cid)).scalar_one() or 0
        capture.set_state(db, f"movements_wm:{cid}", top)                          # the ledger rows that came back are not exported a second time
        capture.set_state(db, "numbering_gap", None)
        capture.set_state(db, "recovery_needed", None)
        capture.set_state(db, "pull_cursor", int(capture.get_state(db, "pull_cursor", 0) or 0))
        capture.log_event(db, "info", "recovery_confirmed", json.dumps({"by": by, "events_stored": got, "applied": applied, "numbering_days": days}))
        db.commit()
    return {"events_stored": got, "applied": applied, "numbering_restored": days}


def recover_identity(agent, sf, device_id: str, by: str) -> dict:
    """A wiped / replaced computer takes over an EXISTING device id (from the owner's server device list). Refused unless this database is empty and never registered."""
    try:
        want = uuid.UUID(device_id)
    except ValueError:
        raise RecoveryError("That is not a device id.") from None
    with sf() as db:
        info = capture.device_info(db)
        if capture.get_state(db, "registered") or snapshot.has_data(db) or db.execute(select(func.count()).select_from(SyncOutbox)).scalar_one():
            raise RecoveryError("This device already has an identity or data; it will not be replaced silently. Use the backup recovery instead.")
        db.execute(update(DeviceInfo).where(DeviceInfo.id == info.id).values(device_id=want))
        capture.set_state(db, "recovery_needed", "adopted_identity")
        capture.set_state(db, "numbering_gap", "1")
        capture.log_event(db, "warning", "identity_adopted", f"by {by}: this computer now uses device id {want}")
        db.commit()
    return confirm(agent, sf, by)


def rewind_after_server_restore(agent, sf, by: str) -> dict:
    """409 cursor_ahead: the server lost recent events. Owner confirms: pull again from 0, push everything again (the server dedupes)."""
    with sf() as db:
        if capture.get_state(db, "blocked") != "cursor_ahead":
            raise RecoveryError("The device is not waiting on a restored server.")
        n = db.execute(update(SyncOutbox).where(SyncOutbox.pushed_at.isnot(None)).values(pushed_at=None, attempts=0, last_error=None)).rowcount
        capture.set_state(db, "pull_cursor", 0)
        capture.set_state(db, "blocked", None)
        capture.log_event(db, "warning", "server_restore_recovery", f"by {by}: cursor back to 0, {n} events will be sent again")
        db.commit()
    return {"events_to_resend": n}
