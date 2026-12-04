"""Database engine, session factory and FastAPI dependency.

The application supports PostgreSQL (production, the client's laptop) and
SQLite (zero-config demo / unit tests).  All models are written to stay
portable across both dialects.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.models.base import Base
from app.models import *  # noqa: F401,F403  (register all mappers)

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_readonly_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _build_engine(url: str, *, readonly: bool = False) -> Engine:
    kwargs: dict = {"echo": settings.db_echo, "future": True, "pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs.update(pool_size=5, max_overflow=10, pool_recycle=1800)
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _connection_record):  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _build_engine(settings.resolved_database_url)
    return _engine


def get_readonly_engine() -> Engine:
    """Engine used by the Text-to-SQL executor.

    When ``MPK_DATABASE_READONLY_URL`` is configured we use a dedicated
    database role with SELECT-only grants.  Otherwise we reuse the main engine
    and enforce read-only at the transaction level.
    """
    global _readonly_engine
    if settings.database_readonly_url:
        if _readonly_engine is None:
            _readonly_engine = _build_engine(settings.database_readonly_url, readonly=True)
        return _readonly_engine
    return get_engine()


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(), autoflush=False, expire_on_commit=False, class_=Session
        )
    return _session_factory


def reset_engine_cache() -> None:
    """Testing helper: drop cached engine/session factories."""
    global _engine, _readonly_engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    if _readonly_engine is not None:
        _readonly_engine.dispose()
    _engine = None
    _readonly_engine = None
    _session_factory = None


def create_schema() -> None:
    logger.info("Ensuring database schema exists")
    Base.metadata.create_all(bind=get_engine())


def init_db() -> None:
    """Create tables (idempotent) and run one-time bootstrap seeding."""
    if settings.auto_create_schema:
        create_schema()
    from app.services.bootstrap import bootstrap_database

    factory = get_session_factory()
    with factory() as session:
        bootstrap_database(session)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, commit on success."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Standalone session for background jobs / scripts."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def read_only_session() -> Iterator[Session]:
    """Session that cannot write (used by the SQL executor).

    The connection is returned to the pool, so any connection-level read-only
    flag must be reset before release — otherwise the next writer reusing that
    pooled SQLite connection would fail with "attempt to write a readonly
    database".
    """
    engine = get_readonly_engine()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)
    session = factory()
    is_sqlite = engine.dialect.name == "sqlite"
    try:
        if is_sqlite:
            session.execute(text("PRAGMA query_only = ON"))
        else:
            session.execute(text("SET TRANSACTION READ ONLY"))
        yield session
    finally:
        try:
            if is_sqlite:
                session.execute(text("PRAGMA query_only = OFF"))
        except Exception:  # pragma: no cover - best effort cleanup
            logger.debug("Could not reset SQLite query_only flag", exc_info=True)
        session.rollback()
        session.close()


def db_health() -> dict:
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "dialect": engine.dialect.name}
    except Exception as exc:  # pragma: no cover - operational
        return {"status": "error", "error": str(exc)}
