"""Database session and connection engine management for IPDP-2."""

import sqlite3
from contextlib import contextmanager
from typing import Generator, Optional, Any
from sqlalchemy import create_engine, Engine, event
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.config import get_database_url, get_engine_kwargs

_DEFAULT_ENGINE: Optional[Engine] = None
_DEFAULT_SESSION_FACTORY: Optional[sessionmaker[Session]] = None


def configure_sqlite_engine(engine: Engine) -> None:
    """Enforce SQLite foreign key constraints and busy timeout on every new connection."""
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection: Any, connection_record: Any) -> None:
        if isinstance(dbapi_connection, sqlite3.Connection):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()


def create_database_engine(
    database_url: Optional[str] = None,
    echo: bool = False,
    **kwargs: Any,
) -> Engine:
    """
    Create a new SQLAlchemy Engine instance.
    
    Foreign-key enforcement is automatically attached for SQLite connections.
    Connections are lazily opened upon first checkout.
    """
    url = database_url or get_database_url()
    engine_kwargs = get_engine_kwargs(url)
    engine_kwargs.update(kwargs)
    if echo:
        engine_kwargs["echo"] = True

    engine = create_engine(url, **engine_kwargs)
    if url.startswith("sqlite"):
        configure_sqlite_engine(engine)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured session factory bound to the provided engine."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_engine() -> Engine:
    """Return or initialize the singleton application database engine."""
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None:
        _DEFAULT_ENGINE = create_database_engine()
    return _DEFAULT_ENGINE


def get_session_factory() -> sessionmaker[Session]:
    """Return or initialize the singleton application session factory."""
    global _DEFAULT_SESSION_FACTORY
    if _DEFAULT_SESSION_FACTORY is None:
        _DEFAULT_SESSION_FACTORY = create_session_factory(get_engine())
    return _DEFAULT_SESSION_FACTORY


@contextmanager
def session_scope(
    session_factory: Optional[sessionmaker[Session]] = None,
) -> Generator[Session, None, None]:
    """
    Context manager providing transactional boundaries for database operations.
    
    Commits on successful completion, rolls back on any unhandled exception,
    and unconditionally closes the session in finally block.
    """
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a managed database session."""
    factory = get_session_factory()
    session = factory()
    try:
        yield session
    finally:
        session.close()


def dispose_engine(engine: Optional[Engine] = None) -> None:
    """Dispose the provided engine or the global singleton engine."""
    global _DEFAULT_ENGINE, _DEFAULT_SESSION_FACTORY
    target = engine or _DEFAULT_ENGINE
    if target is not None:
        target.dispose()
    if engine is None or engine is _DEFAULT_ENGINE:
        _DEFAULT_ENGINE = None
        _DEFAULT_SESSION_FACTORY = None
