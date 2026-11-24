"""
Helper for scripts/dev_local_stack.ps1 (S2b-8): uses the REAL application engine (app.database.engine, pool_pre_ping=True)
while the script restarts PostgreSQL under it.

    python scripts/dev_engine_probe.py <flag folder>

Phase A: an idle pooled connection, then PostgreSQL restarts -> the next query must work.
Phase B: a transaction that is open while PostgreSQL restarts -> that one query fails (expected), the next request works.
The script talks to the PowerShell script through files: A_ready / A_go / B_ready / B_go in the flag folder.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ.setdefault("DEPLOY_MODE", "single")

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402

from app.database import SessionLocal, engine  # noqa: E402


def wait(flag: Path, name: str, seconds: int = 180) -> None:
    end = time.time() + seconds
    while not (flag / name).exists():
        if time.time() > end:
            raise SystemExit(f"TIMEOUT waiting for {name}")
        time.sleep(0.2)


def main() -> int:
    flag = Path(sys.argv[1])
    with engine.connect() as c:
        assert c.execute(text("select 1")).scalar() == 1
    (flag / "A_ready").write_text("x")
    wait(flag, "A_go")
    with engine.connect() as c:
        assert c.execute(text("select 1")).scalar() == 1
    print("A_OK idle pooled connection recovered after the restart", flush=True)
    db = SessionLocal()
    db.execute(text("select 1"))
    (flag / "B_ready").write_text("x")
    wait(flag, "B_go")
    try:
        db.execute(text("select 2"))
        print("B_UNEXPECTED the in-flight transaction survived a restart", flush=True)
    except OperationalError:
        print("B_OK the open transaction failed as expected", flush=True)
    db.rollback()
    db.close()
    with engine.connect() as c:
        assert c.execute(text("select 3")).scalar() == 3
    print("B_OK the next request works", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
