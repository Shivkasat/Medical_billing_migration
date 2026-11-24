"""Migration rehearsal (S5d, D15.9): backup -> restore the backup into a COPY -> upgrade the copy (timed) -> check -> downgrade the copy -> check -> upgrade again.
The source database is only READ (pg_dump / a file copy). Use it before 0026 / 0027 on any real database; run it on a copy of the cloud database in Test 17.

    python -m scripts.migration_rehearsal --url postgresql+psycopg2://user@host:5432/dbname --pg-bin /usr/lib/postgresql/16/bin --from 0025 --to 0027 [--json out.json]
    python -m scripts.migration_rehearsal --url sqlite:////path/to/medverse.db --from 0025 --to 0027

PostgreSQL 13+ (the migrations use nothing newer). SQLite is the test database only.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.desktop import migrate as mg


def _snapshot(engine) -> dict:
    """What must be IDENTICAL after upgrade -> downgrade, and what must not move on upgrade: every printed / internal invoice key, row counts of the document tables."""
    with engine.connect() as c:
        tables = {t: c.execute(text(f'SELECT count(*) FROM "{t}"')).scalar() for t in ("sales", "sale_items", "products", "inventory_movements")}
        keys = sorted(r[0] for r in c.execute(text("SELECT invoice_no FROM sales")).all())
    return {"counts": tables, "invoice_keys": keys}


def _pg_cmd(pg_bin: str, name: str) -> str:
    p = Path(pg_bin) / name
    return str(p if p.exists() else Path(pg_bin) / (name + ".exe"))


def backup_and_copy(url: str, work: Path, pg_bin: str | None) -> tuple[str, dict]:
    """-> (url of the COPY, timings). PostgreSQL: pg_dump -Fc then pg_restore into a new database; SQLite: a file copy."""
    u = make_url(url)
    t = {}
    if u.get_backend_name() == "sqlite":
        t0 = time.monotonic(); dst = work / "copy.db"; shutil.copy(u.database, work / "backup.db"); t["backup_seconds"] = round(time.monotonic() - t0, 2)
        t0 = time.monotonic(); shutil.copy(work / "backup.db", dst); t["restore_seconds"] = round(time.monotonic() - t0, 2)
        return f"sqlite:///{dst}", t
    if not pg_bin:
        raise RuntimeError("--pg-bin (the PostgreSQL bin folder) is needed for a PostgreSQL rehearsal")
    env = {**os.environ, "PGPASSWORD": u.password or ""}
    common = ["-h", u.host or "127.0.0.1", "-p", str(u.port or 5432), "-U", u.username]
    dump = work / "backup.dump"
    t0 = time.monotonic()
    subprocess.run([_pg_cmd(pg_bin, "pg_dump"), *common, "-Fc", "-f", str(dump), u.database], check=True, env=env, stdin=subprocess.DEVNULL, timeout=3600)
    t["backup_seconds"] = round(time.monotonic() - t0, 2)
    copy_db = f"{u.database}_rehearsal_{uuid.uuid4().hex[:6]}"
    t0 = time.monotonic()
    subprocess.run([_pg_cmd(pg_bin, "createdb"), *common, copy_db], check=True, env=env, stdin=subprocess.DEVNULL, timeout=600)
    subprocess.run([_pg_cmd(pg_bin, "pg_restore"), *common, "-d", copy_db, "--no-owner", str(dump)], check=True, env=env, stdin=subprocess.DEVNULL, timeout=3600)
    t["restore_seconds"] = round(time.monotonic() - t0, 2)
    return u.set(database=copy_db).render_as_string(hide_password=False), t


def rehearse(url: str, *, from_rev: str, to_rev: str, pg_bin: str | None = None, workdir: Path | None = None, extra_checks=None, drop_copy: bool = True) -> dict:
    work = Path(workdir or tempfile.mkdtemp(prefix="medverse_rehearsal_"))
    work.mkdir(parents=True, exist_ok=True)
    out: dict = {"from": from_rev, "to": to_rev, "dialect": make_url(url).get_backend_name()}
    src = create_engine(url)
    try:
        out["source_before"] = _snapshot(src)
    finally:
        src.dispose()
    copy_url, timings = backup_and_copy(url, work, pg_bin)
    out.update(timings)
    eng = create_engine(copy_url)
    cfg = mg.alembic_config(copy_url)
    try:
        out["copy_before"] = _snapshot(eng)
        out["restore_equals_source"] = out["copy_before"] == out["source_before"]
        t0 = time.monotonic(); command.upgrade(cfg, to_rev); out["upgrade_seconds"] = round(time.monotonic() - t0, 2)
        out["copy_after_upgrade"] = _snapshot(eng)
        out["invoice_keys_unchanged_by_upgrade"] = out["copy_after_upgrade"]["invoice_keys"] == out["copy_before"]["invoice_keys"]
        if extra_checks:
            out["extra"] = extra_checks(eng)
        t0 = time.monotonic(); command.downgrade(cfg, from_rev); out["downgrade_seconds"] = round(time.monotonic() - t0, 2)
        out["copy_after_downgrade"] = _snapshot(eng)
        out["downgrade_restores_state"] = out["copy_after_downgrade"] == out["copy_before"]
        t0 = time.monotonic(); command.upgrade(cfg, to_rev); out["reupgrade_seconds"] = round(time.monotonic() - t0, 2)
        out["reupgrade_equals_first_upgrade"] = _snapshot(eng) == out["copy_after_upgrade"]
        out["ok"] = bool(out["restore_equals_source"] and out["invoice_keys_unchanged_by_upgrade"] and out["downgrade_restores_state"] and out["reupgrade_equals_first_upgrade"])
    finally:
        eng.dispose()
        if drop_copy and out["dialect"] == "postgresql":
            u = make_url(url)
            cu = make_url(copy_url)
            env = {**os.environ, "PGPASSWORD": u.password or ""}
            subprocess.run([_pg_cmd(pg_bin, "dropdb"), "-h", u.host or "127.0.0.1", "-p", str(u.port or 5432), "-U", u.username, "--if-exists", cu.database],
                           env=env, stdin=subprocess.DEVNULL, timeout=300)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--pg-bin", default=os.environ.get("MEDVERSE_PG_BIN", ""))
    ap.add_argument("--from", dest="from_rev", default="0025")
    ap.add_argument("--to", dest="to_rev", default="0027")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    res = rehearse(a.url, from_rev=a.from_rev, to_rev=a.to_rev, pg_bin=a.pg_bin or None)
    print(json.dumps(res, indent=2, default=str))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=str))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
