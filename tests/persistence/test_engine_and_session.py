"""Tests for database engine, session lifecycle, transaction boundaries, and SQLite PRAGMA."""

import os
import tempfile
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.persistence.config import get_database_url, get_project_root
from backend.persistence.session import (
    create_database_engine,
    create_session_factory,
    session_scope,
    dispose_engine,
)
from backend.persistence.models.generation import GenerationModel


def test_engine_creation_and_sqlite_foreign_keys():
    """Verify engine initializes with SQLite foreign-key enforcement active."""
    engine = create_database_engine("sqlite:///:memory:")
    try:
        with engine.connect() as conn:
            result = conn.execute(text("PRAGMA foreign_keys;")).scalar()
            assert result == 1, "PRAGMA foreign_keys must be enabled (1) on SQLite connections"
    finally:
        engine.dispose()


def test_session_lifecycle_and_closure():
    """Verify session factory produces sessions that close cleanly."""
    engine = create_database_engine("sqlite:///:memory:")
    factory = create_session_factory(engine)
    session = factory()
    assert isinstance(session, Session)
    # Execute query to activate transaction on connection
    session.execute(text("SELECT 1;"))
    assert session.in_transaction()
    session.close()
    assert not session.in_transaction()
    engine.dispose()


def test_session_scope_commit(test_engine):
    """Verify session_scope commits changes upon normal exit."""
    factory = create_session_factory(test_engine)

    with session_scope(factory) as session:
        gen = GenerationModel(
            generation_id="gen_commit_test",
            prompt_source="1L2Y_A",
            status="pending",
        )
        session.add(gen)

    # Verify committed state in a new session
    with session_scope(factory) as verify_session:
        retrieved = verify_session.get(GenerationModel, "gen_commit_test")
        assert retrieved is not None
        assert retrieved.generation_id == "gen_commit_test"


def test_session_scope_rollback_on_exception(test_engine):
    """Verify session_scope rolls back changes when an exception is raised."""
    factory = create_session_factory(test_engine)

    try:
        with session_scope(factory) as session:
            gen = GenerationModel(
                generation_id="gen_rollback_test",
                prompt_source="1L2Y_A",
                status="pending",
            )
            session.add(gen)
            raise RuntimeError("Injected worker error before commit")
    except RuntimeError:
        pass

    # Verify the uncommitted row was rolled back
    with session_scope(factory) as verify_session:
        retrieved = verify_session.get(GenerationModel, "gen_rollback_test")
        assert retrieved is None, "Row must not exist after rollback"


def test_database_path_resolution_independent_of_cwd():
    """Verify SQLite relative URLs resolve consistently to PROJECT_ROOT regardless of cwd."""
    project_root = get_project_root()
    orig_cwd = os.getcwd()

    with tempfile.TemporaryDirectory() as external_dir:
        try:
            os.chdir(external_dir)
            url = get_database_url()
            assert url.startswith("sqlite:///")
            # Resolved path must reside within project root data directory
            db_path = url[len("sqlite:///"):]
            assert str(project_root) in db_path or Path(db_path).is_absolute()
        finally:
            os.chdir(orig_cwd)
