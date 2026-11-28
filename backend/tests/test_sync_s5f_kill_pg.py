"""S5f-3 (real SIGKILL on real PostgreSQL 16). Same three-process pattern as test_sync_s5e_kill.py (setup -> child killed at a named point -> a fresh process verifies), but the two desktops and the
sync server live in PostgreSQL databases of a scratch cluster that THIS test process started (tests/crash_child.py with S5F_PG_PORT). Cases:
  * the 7 S5e points: the desktop (or the sync server process) dies by SIGKILL while its PostgreSQL transaction is open -> the server side rolls it back, the restart finishes the work;
  * `pgkill:` cases: the PostgreSQL POSTMASTER itself is SIGKILLed at the point (a crashed database server), the test starts the cluster again (PostgreSQL crash recovery) and the verify
    process finishes the work. Process kill only: the OS keeps its page cache, and the scratch cluster runs fsync=off. This is NOT a power-cut test.
Skipped without SYNC_TEST_PG_BIN (or as root). Windows: SIGKILL does not exist (the child exits with 137, no cleanup); the pgkill cases are skipped there."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.test_sync_s5d_onboarding import pg_cluster  # noqa: F401  (fixture)

BACKEND = Path(__file__).resolve().parents[1]
RESULTS: list[tuple[str, str]] = []

CASES = [
    ("push", "push:after_reply"),
    ("push", "push:before_mark"),
    ("push", "server:before_commit_push"),
    ("pull", "pull:after_store"),
    ("pull", "pull:after_apply"),
    ("pull", "pull:before_commit"),
    ("maint", "maintenance:after_sweep"),
    ("push", "pgkill:push:after_reply"),
    ("push", "pgkill:server:before_commit_push"),
    ("pull", "pgkill:pull:after_apply"),
]


def run(args, pg, extra=None, timeout=900):
    env = {**os.environ, "PYTHONPATH": str(BACKEND), "S5F_PG_PORT": str(pg.port), **(extra or {})}
    return subprocess.run([sys.executable, "-m", "tests.crash_child", *args], cwd=BACKEND, capture_output=True, text=True, timeout=timeout, env=env)


def pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


@pytest.mark.parametrize("scenario,point", CASES, ids=[c[1] for c in CASES])
def test_a_real_kill_on_postgresql_leaves_the_databases_consistent_and_the_restart_finishes(pg_cluster, tmp_path, scenario, point):
    pg = pg_cluster
    pgkill = point.startswith("pgkill:")
    if pgkill and not hasattr(signal, "SIGKILL"):
        pytest.skip("no SIGKILL on this OS")
    r = run(["setup", str(tmp_path), scenario], pg)
    assert r.returncode == 0 and "SETUP OK" in r.stdout, r.stdout[-800:] + r.stderr[-1500:]
    pm = pg.pid()
    assert pm
    r = run(["crash", str(tmp_path), scenario, point], pg, {"S5F_PG_PID": str(pm)})
    assert r.returncode in (-9, 137), f"the child was not killed at {point}: rc={r.returncode}\n{r.stdout[-500:]}{r.stderr[-1500:]}"
    assert f"KILLING at {point[len('pgkill:'):] if pgkill else point}" in r.stdout
    if pgkill:
        assert "POSTGRES KILLED" in r.stdout
        for _ in range(100):                                          # the postmaster is gone (its children follow)
            if not pid_alive(pm):
                break
            time.sleep(0.1)
        assert not pid_alive(pm), "the postmaster survived SIGKILL"
        pg.start_again()                                              # PostgreSQL crash recovery
    r = run(["verify", str(tmp_path)], pg)
    assert r.returncode == 0 and "VERIFY OK" in r.stdout, r.stdout[-800:] + r.stderr[-2500:]
    RESULTS.append((point, r.stdout.strip().splitlines()[-1]))


def test_zz_print_the_matrix():
    print("\nCRASH MATRIX (real SIGKILL, PostgreSQL 16 scratch cluster):")
    for p, line in RESULTS:
        print("  %-36s killed (-9 / 137) -> restart: %s" % (p, line))
