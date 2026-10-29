"""
SQLAlchemy 2.0 setup — replaces Flask-SQLAlchemy's `db`.

Models inherit from `Base` and keep the classic `Column(...)` style, so the
model files port over almost copy-paste. What does NOT carry over:
`Model.query` (Flask-SQLAlchemy only) -> use `db.query(Model)` with the
request-scoped session from `get_db()`.
"""
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings


class Base(DeclarativeBase):
    pass


def _build_engine():
    if settings.database_url.startswith("sqlite"):
        url = settings.database_url
        if ":memory:" not in url and url not in ("sqlite://", "sqlite:///"):
            # A SQLite FILE (local development / offline use): a normal pool, one connection per thread. Sharing ONE connection between the
            # server's worker threads makes parallel requests collide (sqlite3.InterfaceError) - e.g. a browser loading a page's scripts at once.
            # SQLite itself serialises writers (timeout = how long a writer waits for the lock).
            return create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})
        # In-memory (tests). Postgres pool kwargs are rejected by SQLite; StaticPool +
        # check_same_thread=False keeps ONE connection alive so an in-memory DB stays
        # visible across requests (same trick as the Flask TestingConfig).
        return create_engine(
            settings.database_url,
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=30,
        pool_recycle=1800,   # recycle connections every 30 min
    )


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=True)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed.
    Uncommitted work is rolled back on close, so a failed request never half-saves."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
