"""Local database checkpoint for licence-file restore detection.

No tokens, keys or device secrets are stored here. This supplements the protected
file for accidental/stale file restores; it is not protection against restoring
the entire machine/database or an administrator controlling both stores.
"""
import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models.sync import SyncState
from app.licensing.store import StoreProblem

KEY = "licence_guard:v1"


class DatabaseStateGuard:
    def __init__(self, session_factory):
        self.sf = session_factory

    def check(self, record):
        try:
            with self.sf() as db:
                row = db.get(SyncState, KEY)
                state = json.loads(row.value) if row else None
                if state is None:
                    if "guard_revision" not in record:
                        return  # One-time compatibility with pre-checkpoint installs.
                elif not state.get("deleted") and record.get("guard_revision") == state["revision"]:
                    return
        except Exception as exc:
            raise StoreProblem("Licence safety state is unavailable. Restore the database connection and try again.") from None
        raise StoreProblem("An older licence file was restored. Activate online again to confirm the current licence.")

    def _change(self, record=None, publish=None):
        try:
            with self.sf() as db:
                insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
                db.execute(insert(SyncState).values(key=KEY, value='{"revision":0}').on_conflict_do_nothing(index_elements=["key"]))
                row = db.execute(select(SyncState).where(SyncState.key == KEY).with_for_update()).scalar_one()
                state = json.loads(row.value)
                if record is not None:
                    expected = record.get("guard_revision")
                    if expected is not None and (state.get("deleted") or expected != state["revision"]):
                        raise StoreProblem("Licence state changed. Read its current state before retrying.")
                    old = state.get("last_trusted_time")
                    new = record["state"].get("last_trusted_time")
                    if old and (not new or datetime.fromisoformat(old.replace("Z", "+00:00")) > datetime.fromisoformat(new.replace("Z", "+00:00"))):
                        record["state"]["last_trusted_time"] = old
                    state["last_trusted_time"] = record["state"].get("last_trusted_time")
                state.update(revision=int(state["revision"]) + 1, deleted=record is None)
                row.value = json.dumps(state, separators=(",", ":"))
                if record is not None:
                    record["guard_revision"] = state["revision"]
                if publish is not None:
                    publish(record)  # File error rolls back the reserved revision.
                db.commit()
        except (StoreProblem, OSError):
            raise
        except Exception:
            raise StoreProblem("Could not persist licence safety state. Check the database and retry; activate online again if state cannot be verified.") from None

    def save(self, record, publish):
        self._change(record, publish=publish)

    def reserve(self, record):
        self._change(record)

    def invalidate(self):
        self._change()
