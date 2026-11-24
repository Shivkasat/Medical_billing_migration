"""
Helper for scripts/dev_local_stack.ps1 (S2b manual test): write / look for a marker row in the managed database, so the
script can prove that committed data survives a restart, a hard kill and a restore.

    python scripts/dev_marker.py add <name>              # inserts a subscription plan called "S2B-MARKER <name>" and commits
    python scripts/dev_marker.py check <name> [--db X]   # prints FOUND / MISSING for it (in database X, default: the live one)

Exit code 0 = ok / FOUND, 1 = MISSING, 2 = error. Needs DEPLOY_MODE=single, MEDVERSE_HOME and MEDVERSE_PG_PORT in the environment
(the same ones the script sets). The password is read from db.key through app.desktop.pg_manager and never printed.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.environ.setdefault("DEPLOY_MODE", "single")

from sqlalchemy import create_engine, text  # noqa: E402

from app.desktop.pg_manager import read_database_url  # noqa: E402


def main(argv) -> int:
    if len(argv) < 3 or argv[1] not in ("add", "check"):
        print(__doc__)
        return 2
    url = read_database_url()
    if not url:
        print("ERROR no managed database found (db.key missing); run `python -m app.desktop up` first", file=sys.stderr)
        return 2
    if "--db" in argv:
        url = url.rsplit("/", 1)[0] + "/" + argv[argv.index("--db") + 1]
    name = "S2B-MARKER " + argv[2]
    engine = create_engine(url)
    try:
        with engine.begin() as c:
            if argv[1] == "add":
                c.execute(text("INSERT INTO subscription_plans (name, price_monthly, max_users, max_products, max_bills_per_month, "
                               "cloud_backup, advanced_reports, barcode_module, multi_user) VALUES (:n, 1, 1, 1, 1, false, false, false, false)"),
                          {"n": name})
                print(f"ADDED {name}")
                return 0
            n = c.execute(text("SELECT count(*) FROM subscription_plans WHERE name = :n"), {"n": name}).scalar()
            print(f"{'FOUND' if n else 'MISSING'} {name}")
            return 0 if n else 1
    except Exception as exc:
        print(f"ERROR {type(exc).__name__}: {str(exc)[:300]}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
