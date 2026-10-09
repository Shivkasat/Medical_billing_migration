"""
Read-only sanity check: do the ported SQLAlchemy models match your REAL database?

Run from backend/ (venv active, .env filled in):
    python -m scripts.check_models

It never changes anything — it only inspects. Expected result on the DB your old
Flask app already uses:  "Mappers OK" and "No differences found."
"""
import sys

from sqlalchemy import inspect
from sqlalchemy.orm import configure_mappers

from app.database import Base, engine
import app.models  # noqa: F401  (importing registers every model on Base.metadata)


def main() -> int:
    configure_mappers()   # raises immediately on a broken relationship()/back_populates
    print("Mappers OK: all relationships resolve.")

    insp = inspect(engine)
    db_tables = set(insp.get_table_names())
    model_tables = {t.name for t in Base.metadata.sorted_tables}
    problems = 0

    for table in Base.metadata.sorted_tables:
        if table.name not in db_tables:
            print(f"MISSING TABLE in DB:  {table.name}")
            problems += 1
            continue
        db_cols = {c["name"] for c in insp.get_columns(table.name)}
        model_cols = {c.name for c in table.columns}
        for col in sorted(model_cols - db_cols):
            print(f"MISSING COLUMN in DB: {table.name}.{col}")
            problems += 1
        for col in sorted(db_cols - model_cols):
            print(f"EXTRA COLUMN in DB:   {table.name}.{col}  (not in model)")
            problems += 1

    for t in sorted(db_tables - model_tables - {"alembic_version"}):
        print(f"EXTRA TABLE in DB:    {t}  (no model)")
        problems += 1

    print(f"\nModel tables: {len(model_tables)} | DB tables: {len(db_tables)}")
    print("No differences found." if problems == 0 else f"{problems} difference(s) found — see above.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
