"""The contract is checked against the REAL S5a model file (parsed as text; nothing is imported from backend/)."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from sync_server.catalog import MOVEMENT_REASONS
from sync_server.contract_map import MISMATCHES, S5A

SYNC_PY = Path(__file__).resolve().parents[2] / "backend" / "app" / "models" / "sync.py"
pytestmark = pytest.mark.skipif(not SYNC_PY.exists(), reason="backend/app/models/sync.py is not next to sync-server")


def columns():
    tree = ast.parse(SYNC_PY.read_text(encoding="utf-8"))
    out = {}
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        cols = set()
        for st in cls.body:
            if isinstance(st, ast.Assign) and isinstance(st.value, ast.Call) and getattr(st.value.func, "id", "") == "Column":
                cols |= {t.id for t in st.targets if isinstance(t, ast.Name)}
        out[cls.name] = cols
    return out, tree


@pytest.mark.parametrize("model", sorted(S5A))
def test_every_column_of_the_s5a_table_is_accounted_for_in_the_contract(model):
    cols, _ = columns()
    assert cols[model] == set(S5A[model]), (model, "added:", sorted(cols[model] - set(S5A[model])), "removed:", sorted(set(S5A[model]) - cols[model]))


def test_movement_reasons_match_the_s5a_check_constraint():
    _, tree = columns()
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "MOVEMENT_REASONS" for t in n.targets):
            assert tuple(ast.literal_eval(n.value)) == MOVEMENT_REASONS
            return
    pytest.fail("MOVEMENT_REASONS not found in sync.py")


def test_field_lengths_the_server_enforces_fit_the_s5a_columns():
    src = SYNC_PY.read_text()
    assert 'event_type = Column(String(60)' in src and 'entity_type = Column(String(40)' in src and 'device_code = Column(String(8)' in src and 'source_type = Column(String(30)' in src


def test_mismatches_are_listed():
    assert len(MISMATCHES) >= 10 and len({m[0] for m in MISMATCHES}) == len(MISMATCHES)
