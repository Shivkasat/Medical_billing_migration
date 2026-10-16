"""
K39 - Alembic is wired to the FastAPI models (alembic.ini + alembic/env.py live in backend/).

  * Always runs (no database): the config files exist and alembic.ini holds no database URL / secret.
  * Runs once the baseline revision exists (alembic/versions/*.py; made by scripts/generate_baseline.ps1):
    exactly one head, `upgrade head` on a throw-away SQLite file creates exactly the model tables, and the schema
    it produces has no difference from Base.metadata - so a model change without a migration fails here.
    Without a revision file these tests are SKIPPED (with the reason), not silently passed.

SQLite only: PostgreSQL types / constraints are not exercised here - on your database use `alembic check`
(backend/README.md section 1s). Never touches backend/.env or a real database: conftest forces an in-memory
SQLite DATABASE_URL and the tests pass their own temp-file URL to alembic.
"""
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.database import Base

BACKEND = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = BACKEND / "alembic"
SKIP_NO_BASELINE = "no baseline revision yet - run backend/scripts/generate_baseline.ps1 (K39), then commit alembic/versions/"


def _config(url: str | None = None) -> Config:
    cfg = Config()   # no ini file: env.py then skips fileConfig, so other tests' loggers stay untouched
    cfg.set_main_option("script_location", str(ALEMBIC_DIR).replace("%", "%%"))
    if url:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def _revision_files() -> list[Path]:
    return sorted((ALEMBIC_DIR / "versions").glob("*.py"))


def test_alembic_files_exist_and_ini_has_no_url():
    assert (BACKEND / "alembic.ini").is_file()
    assert (ALEMBIC_DIR / "env.py").is_file()
    assert (ALEMBIC_DIR / "script.py.mako").is_file()
    assert (ALEMBIC_DIR / "versions").is_dir()
    for line in (BACKEND / "alembic.ini").read_text(encoding="utf-8").splitlines():
        assert not line.strip().lower().startswith("sqlalchemy.url"), "alembic.ini must not hold a database URL"


def test_single_head():
    if not _revision_files():
        pytest.skip(SKIP_NO_BASELINE)
    assert len(ScriptDirectory.from_config(_config()).get_heads()) == 1


def test_upgrade_head_creates_exactly_the_model_tables_and_matches_models(tmp_path):
    if not _revision_files():
        pytest.skip(SKIP_NO_BASELINE)
    db_file = tmp_path / "migrations_check.db"
    url = "sqlite:///" + db_file.as_posix()
    command.upgrade(_config(url), "head")

    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert tables == set(Base.metadata.tables), "upgrade head must create exactly the model tables"
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
        assert diff == [], f"models and migrations differ (add a migration): {diff}"
    finally:
        engine.dispose()
