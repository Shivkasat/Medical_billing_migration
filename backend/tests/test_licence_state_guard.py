"""State persistence tests; isolated test DB and temporary licence files only."""
import copy

import pytest

from app.database import SessionLocal
from app.licensing.state_guard import DatabaseStateGuard
from app.licensing.store import LicenceStore, StoreProblem


def record(when="2026-12-19T10:00:00Z"):
    return {"licence": {}, "state": {"last_trusted_time": when}}


def test_old_file_restore_requires_online_activation(tmp_path):
    store = LicenceStore(tmp_path, b"test-only", guard=DatabaseStateGuard(SessionLocal))
    store.save(record())
    old = store.path.read_bytes()
    current = store.load()
    current["state"]["verdict"] = "revoked"
    store.save(current)
    assert store.load()["state"]["verdict"] == "revoked"
    store.path.write_bytes(old)
    with pytest.raises(StoreProblem, match="older licence file"):
        store.load()


def test_delete_prevents_restoring_last_file(tmp_path):
    store = LicenceStore(tmp_path, b"test-only", guard=DatabaseStateGuard(SessionLocal))
    store.save(record())
    old = store.path.read_bytes()
    store.delete()
    store.path.write_bytes(old)
    with pytest.raises(StoreProblem, match="older licence file"):
        store.load()
    store.save(record("2026-12-18T10:00:00Z"))
    assert store.load()["state"]["last_trusted_time"] == "2026-12-19T10:00:00Z"


def test_legacy_file_adopted_once_and_stale_writer_rejected(tmp_path):
    legacy = LicenceStore(tmp_path, b"test-only")
    legacy.save(record())
    old = legacy.path.read_bytes()
    guarded = LicenceStore(tmp_path, b"test-only", guard=DatabaseStateGuard(SessionLocal))
    current = guarded.load()
    guarded.save(current)
    stale = copy.deepcopy(guarded.load())
    guarded.save(guarded.load())
    with pytest.raises(StoreProblem, match="state changed"):
        guarded.save(stale)
    guarded.path.write_bytes(old)
    with pytest.raises(StoreProblem, match="older licence file"):
        guarded.load()
