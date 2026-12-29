"""Database engine, session factory and FastAPI dependency.

The application supports PostgreSQL (production, the client's laptop) and
SQLite (zero-config demo / unit tests).  All models are written to stay
portable across both dialects.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, inspect, text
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


def ensure_schema_upgrades(engine: Engine | None = None) -> None:
    """Idempotently add columns/indexes introduced after the initial schema.

    The app uses ``create_all`` rather than Alembic.  Existing SQLite/PostgreSQL
    databases therefore still need the newer property-photo metadata columns;
    this helper is safe to run on every boot and never drops or rewrites data.
    """
    engine = engine or get_engine()
    inspector = inspect(engine)
    if "property_media" not in set(inspector.get_table_names()):
        return
    existing = {column["name"] for column in inspector.get_columns("property_media")}
    is_postgres = engine.dialect.name.startswith("postgres")
    bool_default = "false" if is_postgres else "0"
    columns = {
        "source": "VARCHAR(20) NOT NULL DEFAULT 'manual'",
        "source_message_id": "INTEGER"
        + (" REFERENCES messages(id) ON DELETE SET NULL" if is_postgres else ""),
        "source_contact_id": "INTEGER"
        + (" REFERENCES contacts(id) ON DELETE SET NULL" if is_postgres else ""),
        "is_cover": f"BOOLEAN NOT NULL DEFAULT {bool_default}",
        "sort_order": "INTEGER NOT NULL DEFAULT 0",
        "sha256": "VARCHAR(64)",
        "auto_attached": f"BOOLEAN NOT NULL DEFAULT {bool_default}",
    }
    missing = [name for name in columns if name not in existing]
    indexes = {
        "ix_property_media_source_message_id": "source_message_id",
        "ix_property_media_source_contact_id": "source_contact_id",
        "ix_property_media_sha256": "sha256",
    }
    with engine.begin() as connection:
        for name in missing:
            connection.execute(
                text(f"ALTER TABLE property_media ADD COLUMN {name} {columns[name]}")
            )
        for index_name, column in indexes.items():
            connection.execute(
                text(f"CREATE INDEX IF NOT EXISTS {index_name} ON property_media ({column})")
            )
        # Ensure every property that already has media gets one cover photo.
        rows = connection.execute(
            text("SELECT id, property_id, is_cover FROM property_media ORDER BY id")
        ).all()
        covered = {int(row[1]) for row in rows if bool(row[2])}
        for row in rows:
            property_id = int(row[1])
            if property_id in covered:
                continue
            connection.execute(
                text("UPDATE property_media SET is_cover = :cover WHERE id = :id"),
                {"cover": True, "id": int(row[0])},
            )
            covered.add(property_id)
    if missing:
        logger.info("Schema upgrade: property_media added columns %s", ", ".join(missing))


def create_schema() -> None:
    logger.info("Ensuring database schema exists")
    Base.metadata.create_all(bind=get_engine())
    ensure_schema_upgrades()


def init_db() -> None:
    """Create tables (idempotent) and run one-time bootstrap seeding."""
    if settings.auto_create_schema:
        create_schema()
    else:
        ensure_schema_upgrades()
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
