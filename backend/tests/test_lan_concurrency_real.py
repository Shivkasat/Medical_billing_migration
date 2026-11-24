"""S4c: concurrency and failure drills for the LAN Server against REAL PostgreSQL 16 and the REAL service (lan_server mode, real HTTPS, licence gate on).

Skipped unless MEDVERSE_TEST_PG_BIN points at a PostgreSQL 16 'bin' folder; PostgreSQL refuses to run as root, so on Linux run as a normal user:

    MEDVERSE_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m pytest tests/test_lan_concurrency_real.py -p no:cacheprovider

Takes several minutes (the login rate limit is part of the real stack and the drills wait for recovery). The same scenarios run as a script:
`python -m scripts.lan_load` (prints a table, writes JSON). One scratch install is shared, in file order, on purpose.
"""
from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

PG_BIN = os.environ.get("MEDVERSE_TEST_PG_BIN", "").strip()


# ═══════════════════════════ no PostgreSQL needed: the lock helper ═══════════════════════════
class _Q:
    def __init__(self, log): self.log = log
    def filter_by(self, **kw): self.log.append(("filter_by", kw)); return self
    def with_for_update(self): self.log.append(("for_update",)); return self
    def first(self): self.log.append(("first",)); return None


class _Db:
    def __init__(self): self.log = []
    def query(self, model): self.log.append(("query", model.__name__)); return _Q(self.log)


def test_stock_lock_is_taken_in_desktop_modes_only(monkeypatch):
    from app.core import stock_lock
    cloud = _Db()
    stock_lock.lock_shop_for_stock(cloud, 7)
    assert cloud.log == []                                                     # cloud behaviour unchanged (K26 stays as documented)
    monkeypatch.setattr(stock_lock, "settings", dataclasses.replace(stock_lock.settings, deploy_mode="lan_server"))
    desk = _Db()
    stock_lock.lock_shop_for_stock(desk, 7)
    assert desk.log == [("query", "Client"), ("filter_by", {"id": 7}), ("for_update",), ("first",)]


def test_every_stock_writer_takes_the_shop_lock_before_it_reads_the_product():
    import ast
    app = Path(__file__).resolve().parents[1] / "app"
    expect = {"routers/purchases.py": {"add_purchase", "add_purchase_bulk"}, "routers/purchase_returns.py": {"add_purchase_return"},
              "routers/products.py": {"update_product"}}
    for rel, funcs in expect.items():
        tree = ast.parse((app / rel).read_text(encoding="utf-8"))
        seen = set()
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in funcs]:
            calls = [(n.lineno, n.func.id) for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
            lock = [l for l, name in calls if name == "lock_shop_for_stock"]
            first_read = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Attribute) and n.attr in ("first", "all") ]
            first_book = [l for l, name in calls if name in ("book_bulk_lines",)]
            assert lock, f"{rel}:{fn.name} has no shop lock"
            assert min(lock) < min(first_read + first_book + [10**9]), f"{rel}:{fn.name} locks after its first read"
            seen.add(fn.name)
        assert seen == funcs


# ═══════════════════════════ real PostgreSQL + real service ═══════════════════════════
@pytest.fixture(scope="module")
def lan(tmp_path_factory):
    if not PG_BIN or (hasattr(os, "geteuid") and os.geteuid() == 0) or os.name == "nt":
        pytest.skip("real-server drills not available here")
    from scripts.lan_load.harness import Install
    inst = Install(tmp_path_factory.mktemp("lanload") / "home", PG_BIN)
    inst.start(300)
    inst.cid = inst.seed()
    yield inst
    inst.stop()
    inst.cleanup()


def _check(r):
    assert r["ok"], (r["name"], r["violations"], r["numbers"])


@pytest.mark.skipif(not PG_BIN, reason="set MEDVERSE_TEST_PG_BIN to a PostgreSQL 16 bin folder to run the real-server drills")
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="PostgreSQL refuses to run as root")
@pytest.mark.skipif(os.name == "nt", reason="POSIX signals; Windows is drilled by hand (PROGRESS Test 12 / 13)")
@pytest.mark.parametrize("name", ["s1_many_billers_fefo", "s2_last_unit_race", "s3_sales_vs_refunds", "s4_purchase_vs_sale", "s5_same_key_at_once",
                                  "s6_double_click_everywhere", "s7_sessions_under_load", "d1_service_killed", "d2_postgres_stopped", "d3_postgres_killed",
                                  "d4_power_cut", "d5_ip_change"])
def test_scenario(lan, name):
    from scripts.lan_load import scenarios as sc
    _check(getattr(sc, name)(lan, lan.cid))

