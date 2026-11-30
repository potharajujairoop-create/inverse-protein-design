"""
tests/ranking/test_database_isolation_enforcement.py

Regression test suite validating the global pytest production database
isolation safeguard for all ranking tests.

Verifies:
1. Unconfigured RankingService cannot fall back to production persistence.
2. Explicitly production-bound SQLite session factory is rejected at initialization and injection.
3. In-memory SQLite session factory remains fully functional.
4. Existing isolated persistence patterns continue to work.
5. Safeguard is automatically active across tests without explicit fixture invocation.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import RankingService
from tests.ranking.conftest import ProductionDatabaseAccessError
from tests.ranking.test_ranking_service_integration import _seed_generation_with_predictions


def _setup_in_memory_db():
    """Helper to initialize an isolated in-memory SQLite schema for ranking tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return engine, factory


def test_unconfigured_ranking_service_cannot_persist_to_production():
    """
    Requirement 1: An unconfigured RankingService() cannot silently fall back to
    production persistence during ranking tests.
    """
    service = RankingService()
    assert service._session_factory is None

    # Attempting to rank and persist must be blocked immediately before database checkout
    with pytest.raises(ProductionDatabaseAccessError) as exc_info_persist:
        service.rank_and_persist_generation(
            generation_id="gen_4cb21ac2da85",
            profile_id="profile_b_structural",
        )
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info_persist.value)
    assert "RankingService._session_factory is None" in str(exc_info_persist.value)

    # Attempting to fetch by run ID on unconfigured service must also be blocked
    with pytest.raises(ProductionDatabaseAccessError) as exc_info_get_run:
        service.get_ranking_run_by_id("rr_b1e3e22dbc8348d6")
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info_get_run.value)

    # Attempting to fetch latest on unconfigured service must also be blocked
    with pytest.raises(ProductionDatabaseAccessError) as exc_info_get_latest:
        service.get_latest_ranking_for_generation("gen_4cb21ac2da85")
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info_get_latest.value)


def test_production_bound_session_factory_rejected():
    """
    Requirement 2: An explicitly production-bound SQLite session factory is rejected.
    """
    prod_engine = create_engine("sqlite:///data/ipdp.db")
    prod_factory = sessionmaker(bind=prod_engine)

    # Initializing RankingService with production session factory must fail
    with pytest.raises(ProductionDatabaseAccessError) as exc_info_init:
        RankingService(session_factory=prod_factory)
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info_init.value)
    assert "data/ipdp.db" in str(exc_info_init.value)

    # Setting production session factory via setter must also fail
    service = RankingService()
    with pytest.raises(ProductionDatabaseAccessError) as exc_info_set:
        service.set_session_factory(prod_factory)
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info_set.value)
    assert "data/ipdp.db" in str(exc_info_set.value)


def test_in_memory_session_factory_functional():
    """
    Requirement 3: An in-memory SQLite session factory remains functional.
    """
    engine, mem_factory = _setup_in_memory_db()

    generation_service.clear()
    generation_service.set_session_factory(mem_factory)
    property_service.clear()
    property_service.set_session_factory(mem_factory)

    try:
        candidates_data = [
            {"sequence": "MKTIIALSYIFCLVFA", "solubility": 0.85, "melting_temperature": 65.0},
            {"sequence": "MKTIIALSYIFCLVFB", "solubility": 0.75, "melting_temperature": 72.0},
        ]
        _seed_generation_with_predictions(mem_factory, "gen_iso_mem", candidates_data)

        service = RankingService(session_factory=mem_factory)
        assert service._session_factory is mem_factory

        # Persistence must succeed without raising ProductionDatabaseAccessError
        response = service.rank_and_persist_generation(
            generation_id="gen_iso_mem",
            profile_id="profile_a_biophysical",
        )
        assert response is not None
        assert response.generation_id == "gen_iso_mem"
        assert response.profile_id == "profile_a_biophysical"
        assert response.ranking_run_id.startswith("rr_")
        assert response.total_input_candidates == 2
        assert response.total_fronts >= 1

        # Retrieval from in-memory DB must succeed
        retrieved = service.get_ranking_run_by_id(response.ranking_run_id)
        assert retrieved.ranking_run_id == response.ranking_run_id
        assert retrieved.generation_id == "gen_iso_mem"
    finally:
        generation_service.clear()
        generation_service.set_session_factory(None)
        property_service.clear()
        property_service.set_session_factory(None)
        engine.dispose()


def test_existing_isolated_fixtures_work():
    """
    Requirement 4: Existing isolated persistence tests continue to work.
    """
    engine, mem_factory = _setup_in_memory_db()

    generation_service.clear()
    generation_service.set_session_factory(mem_factory)
    property_service.clear()
    property_service.set_session_factory(mem_factory)

    try:
        candidates_data = [
            {"sequence": "MKTIIALSYIFCLVFA", "solubility": 0.85, "melting_temperature": 65.0},
            {"sequence": "MKTIIALSYIFCLVFB", "solubility": 0.75, "melting_temperature": 72.0},
        ]
        _seed_generation_with_predictions(mem_factory, "gen_iso_fixture", candidates_data)

        # Emulate existing isolated test fixture pattern (set_session_factory)
        service = RankingService()
        service.set_session_factory(mem_factory)

        response = service.rank_and_persist_generation(
            generation_id="gen_iso_fixture",
            profile_id="profile_a_biophysical",
        )
        assert response.total_input_candidates == 2
        assert response.status == "completed"

        # Reset to None in cleanup (as done by isolated fixtures)
        service.set_session_factory(None)
        assert service._session_factory is None
    finally:
        generation_service.clear()
        generation_service.set_session_factory(None)
        property_service.clear()
        property_service.set_session_factory(None)
        engine.dispose()


def test_safeguard_automatically_active_without_explicit_invocation():
    """
    Requirement 5: The safeguard is automatically active without explicit invocation.
    Proves that this test, without requesting any fixture explicitly, is fully protected.
    """
    # Plain instantiation without fixtures or manual interceptors
    plain_service = RankingService()

    # Attempting to fetch latest ranking for existing cohort gen_4cb21ac2da85
    # must trigger the safeguard when plain_service enters session_scope
    with pytest.raises(ProductionDatabaseAccessError) as exc_info:
        plain_service.get_latest_ranking_for_generation("gen_4cb21ac2da85")
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info.value)
    assert "RankingService._session_factory is None" in str(exc_info.value)

    # Attempting to persist for existing cohort gen_4cb21ac2da85
    # must also trigger the safeguard before writing anything to production DB
    with pytest.raises(ProductionDatabaseAccessError) as exc_info_persist:
        plain_service.rank_and_persist_generation(
            generation_id="gen_4cb21ac2da85",
            profile_id="profile_b_structural",
        )
    assert "PRODUCTION DATABASE ACCESS BLOCKED" in str(exc_info_persist.value)
    assert "RankingService._session_factory is None" in str(exc_info_persist.value)
