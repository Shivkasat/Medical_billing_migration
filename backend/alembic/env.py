"""
Alembic environment (K39) - replaces the old Flask-Migrate env.py (which needed flask.current_app).

  * Target metadata = app.database.Base.metadata (every model is registered by `import app.models`).
  * Database URL: the "sqlalchemy.url" option when a caller sets one (tests, scripts/generate_baseline.ps1),
    otherwise settings.database_url (backend/.env DATABASE_URL, `postgres://` already normalised).
    alembic.ini does not hold a URL, so `python -m alembic upgrade head` runs on the database in backend/.env.
  * Nothing here creates, drops or alters anything by itself; only the revision files do.

Run from backend/:   python -m alembic current | check | upgrade head | stamp <rev>
"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.config import settings
from app.database import Base

config = context.config
if config.config_file_name is not None:
    # keep the application's own loggers alive (the default would disable them)
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or settings.database_url


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: emit SQL without a connection."""
    url = _url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                # SQLite cannot ALTER most things in place; batch mode is only used there (tests / scratch DB)
                render_as_batch=connection.dialect.name == "sqlite",
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
