"""S5e crash matrix, part 2: REAL process kills. Each case runs three child processes on SQLite FILES (tests/crash_child.py): build the world, run the step and die by SIGKILL
at a named point (exit code -9, so the process really did not finish), then a fresh process reopens the files, finishes the work and checks that both desktops hold the same data,
the ledger agrees, nothing is unpushed or unapplied, the server holds every event exactly once and the integrity check says `match`. SQLite files only (no PostgreSQL here)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
RESULTS: list[tuple[str, str]] = []

CASES = [
    ("push", "push:after_reply"),                  # the server committed, the desktop dies before it marks anything
    ("push", "push:before_mark"),
    ("push", "server:before_commit_push"),         # the SERVER process dies inside its commit of the batch
    ("pull", "pull:after_store"),                  # the desktop dies inside the one transaction (page stored, not yet applied)
    ("pull", "pull:after_apply"),                  # applied, cursor not yet moved
    ("pull", "pull:before_commit"),                # everything written, not yet committed
    ("maint", "maintenance:after_sweep"),
]


def run(args, cwd=BACKEND, timeout=600):
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    command = [sys.executable, "-m", "tests.crash_child", *args]
    # File-backed capture avoids waiting forever for inherited pipe handles
    # after a Windows venv launcher/child is killed. Bound the whole child tree.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        process = subprocess.Popen(command, cwd=cwd, stdout=stdout, stderr=stderr, env=env)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            else:
                process.kill()
            process.wait(timeout=30)
            raise
        stdout.seek(0)
        stderr.seek(0)
        return subprocess.CompletedProcess(command, process.returncode,
                                           stdout.read().decode("utf-8", errors="replace"),
                                           stderr.read().decode("utf-8", errors="replace"))


@pytest.mark.parametrize("scenario,point", CASES, ids=[c[1] for c in CASES])
def test_a_real_kill_leaves_the_files_consistent_and_the_restart_finishes(tmp_path, scenario, point):
    r = run(["setup", str(tmp_path), scenario])
    assert r.returncode == 0 and "SETUP OK" in r.stdout, r.stdout[-800:] + r.stderr[-1500:]
    r = run(["crash", str(tmp_path), scenario, point])
    assert r.returncode in (-9, 137), f"the child was not killed at {point}: rc={r.returncode}\n{r.stdout[-500:]}{r.stderr[-1500:]}"
    assert f"KILLING at {point}" in r.stdout
    r = run(["verify", str(tmp_path)])
    assert r.returncode == 0 and "VERIFY OK" in r.stdout, r.stdout[-800:] + r.stderr[-2500:]
    RESULTS.append((point, r.stdout.strip().splitlines()[-1]))


def test_zz_print_the_matrix():
    print("\nCRASH MATRIX (real SIGKILL, SQLite files):")
    for p, line in RESULTS:
        print("  %-30s killed (-9 / 137) -> restart: %s" % (p, line))
