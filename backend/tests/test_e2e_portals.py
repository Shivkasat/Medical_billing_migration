"""
Step 10c - end-to-end journeys across the three portals (Super Admin, shop owner / client portal, Sales Executive).

In-process (FastAPI TestClient, in-memory SQLite) but with CSRF switched ON, so every write carries the same
double-submit header the SPA sends. The flows live in scripts/e2e_flows.py and are shared with scripts/e2e_live.py
(the same flows against a running server / Postgres). Rate limiting is off in APP_ENV=testing (as everywhere).
"""
from contextlib import ExitStack
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import csrf
from app.main import app
from scripts import e2e_flows as flows
from tests.test_superadmin import PW, _admin


@pytest.fixture()
def world(monkeypatch, db, seeded):
    monkeypatch.setattr(csrf, "settings", replace(settings, csrf_enabled=True))
    _admin(db)
    with ExitStack() as stack:
        yield flows.World(new_client=lambda: stack.enter_context(TestClient(app)), admin_user="root", admin_pass=PW)


@pytest.mark.parametrize("flow", flows.ALL_FLOWS, ids=lambda f: f.__name__)
def test_e2e_flow(world, flow):
    flow(world)


def test_every_flow_is_registered():
    names = {n for n in dir(flows) if n.startswith("flow_")}
    assert names == {f.__name__ for f in flows.ALL_FLOWS}
