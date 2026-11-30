"""Unit tests for multi-objective Pareto ranking persistence and Alembic migrations."""

import os
import tempfile
import uuid
from pathlib import Path
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from alembic import command
from alembic.config import Config
from backend.persistence.models.base import Base
from backend.persistence.models.generation import GenerationModel, CandidateModel
from backend.persistence.models.ranking import (
    RankingRunModel,
    CandidateRankingResultModel,
)
from backend.persistence.repositories.ranking_repo import RankingRepository


@pytest.fixture
def sqlite_engine():
    """Isolated in-memory SQLite engine with PRAGMA foreign_keys enabled."""
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys = ON;"))
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def session_factory(sqlite_engine):
    """Session factory bound to in-memory SQLite engine."""
    return sessionmaker(bind=sqlite_engine, autoflush=False, autocommit=False, expire_on_commit=False)


@pytest.fixture
def seeded_session(session_factory):
    """Session seeded with standard GenerationModel and CandidateModel records."""
    session = session_factory()
    try:
        # Create generation
        gen = GenerationModel(
            generation_id="gen_persistence_test_01",
            prompt_source="1L2Y:A",
            status="completed",
            total_candidates=2,
        )
        session.add(gen)

        # Create two candidates
        c1 = CandidateModel(
            candidate_id="cand_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            sequence_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            sequence_text="ACDEFGHIKLMNPQRSTVWY",
            sequence_length=20,
        )
        c2 = CandidateModel(
            candidate_id="cand_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            sequence_sha256="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            sequence_text="MKLLVVAADEFGHIKLMNPQ",
            sequence_length=20,
        )
        session.add_all([c1, c2])
        session.commit()
        yield session
    finally:
        session.close()


# =============================================================================
# 1. Ranking Run and Candidate Result Persistence
# =============================================================================

def test_ranking_run_persistence_success(seeded_session):
    """Verify successful persistence of a complete ranking run and candidate results."""
    repo = RankingRepository(seeded_session)

    run = repo.create_run(
        ranking_run_id="rr_001",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A: Biophysical Dual-Objective",
        status="completed",
        total_candidates=2,
        unique_sequences=2,
        eligible_candidates=1,
        ineligible_candidates=1,
        total_fronts=1,
        front_counts={"1": 1},
        allow_mock=False,
    )
    assert run.ranking_run_id == "rr_001"

    # Add eligible candidate
    res1 = repo.add_candidate_result(
        ranking_result_id="cr_001",
        ranking_run_id="rr_001",
        generation_id="gen_persistence_test_01",
        candidate_id="cand_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        sequence_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        sequence_length=20,
        pareto_rank=1,
        pareto_status="pareto_optimal",
        eligibility_status="eligible",
        solubility_score=0.88,
        melting_temperature_score=68.5,
        raw_objectives={"solubility": 0.88, "melting_temperature": 68.5},
    )

    # Add ineligible candidate (missing tmprot)
    res2 = repo.add_candidate_result(
        ranking_result_id="cr_002",
        ranking_run_id="rr_001",
        generation_id="gen_persistence_test_01",
        candidate_id="cand_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        sequence_sha256="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        sequence_length=20,
        pareto_rank=None,
        pareto_status="unranked",
        eligibility_status="ineligible",
        exclusion_reason="Objective 'melting_temperature' prediction is missing",
        solubility_score=0.75,
        melting_temperature_score=None,
        raw_objectives={"solubility": 0.75, "melting_temperature": None},
        missing_objectives=["melting_temperature"],
    )

    seeded_session.commit()

    # Query back
    fetched_run = repo.get_run_by_id("rr_001")
    assert fetched_run is not None
    assert fetched_run.total_candidates == 2
    assert fetched_run.eligible_candidates == 1
    assert len(fetched_run.results) == 2

    # Check unranked candidate preserved nulls
    unranked = next(r for r in fetched_run.results if r.eligibility_status == "ineligible")
    assert unranked.pareto_rank is None
    assert unranked.pareto_status == "unranked"
    assert unranked.melting_temperature_score is None
    assert unranked.exclusion_reason is not None


def test_multiple_ranking_runs_historical_preservation(seeded_session):
    """Verify that multiple ranking executions for the same generation are both preserved."""
    repo = RankingRepository(seeded_session)

    run1 = repo.create_run(
        ranking_run_id="rr_hist_01",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
        eligible_candidates=1,
    )
    run2 = repo.create_run(
        ranking_run_id="rr_hist_02",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
        eligible_candidates=2,
    )
    seeded_session.commit()

    runs = repo.list_runs_for_generation("gen_persistence_test_01")
    assert len(runs) == 2
    # Newest first
    assert runs[0].ranking_run_id == "rr_hist_02"
    assert runs[1].ranking_run_id == "rr_hist_01"

    latest = repo.get_latest_run_for_generation("gen_persistence_test_01")
    assert latest.ranking_run_id == "rr_hist_02"


# =============================================================================
# 2. Check Constraints & Foreign Key Integrity
# =============================================================================

def test_foreign_key_invalid_generation_fails(seeded_session):
    """Creating a ranking run for a non-existent generation fails FK check."""
    repo = RankingRepository(seeded_session)
    with pytest.raises(IntegrityError):
        repo.create_run(
            ranking_run_id="rr_bad_gen",
            generation_id="gen_non_existent",
            profile_id="profile_a_biophysical",
            profile_name="Profile A",
        )
        seeded_session.commit()
    seeded_session.rollback()


def test_cascade_delete_ranking_run_removes_results(seeded_session):
    """Deleting a ranking_run cascades and deletes its candidate_ranking_results."""
    repo = RankingRepository(seeded_session)

    repo.create_run(
        ranking_run_id="rr_cascade_test",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
    )
    repo.add_candidate_result(
        ranking_result_id="cr_casc_01",
        ranking_run_id="rr_cascade_test",
        generation_id="gen_persistence_test_01",
        candidate_id="cand_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        sequence_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        sequence_length=20,
        pareto_rank=1,
        pareto_status="pareto_optimal",
        eligibility_status="eligible",
    )
    seeded_session.commit()

    # Delete run
    run = repo.get_run_by_id("rr_cascade_test")
    seeded_session.delete(run)
    seeded_session.commit()

    # Verify results also deleted
    results = repo.get_results_for_run("rr_cascade_test")
    assert len(results) == 0


def test_check_constraint_eligibility_rank_consistency(seeded_session):
    """Eligible candidate must have non-null pareto_rank; ineligible must have null pareto_rank."""
    repo = RankingRepository(seeded_session)
    repo.create_run(
        ranking_run_id="rr_constraint_test",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
    )

    # Ineligible with non-null rank must fail constraint
    with pytest.raises(IntegrityError):
        repo.add_candidate_result(
            ranking_result_id="cr_bad_01",
            ranking_run_id="rr_constraint_test",
            generation_id="gen_persistence_test_01",
            candidate_id="cand_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            sequence_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            sequence_length=20,
            pareto_rank=1,  # Inconsistent with ineligible!
            pareto_status="unranked",
            eligibility_status="ineligible",
        )
        seeded_session.commit()
    seeded_session.rollback()


def test_transaction_rollback_leaves_clean_state(seeded_session):
    """Simulated failure inside transaction rolls back completely."""
    repo = RankingRepository(seeded_session)
    try:
        repo.create_run(
            ranking_run_id="rr_rollback_test",
            generation_id="gen_persistence_test_01",
            profile_id="profile_a_biophysical",
            profile_name="Profile A",
        )
        # Raise artificial error before commit
        raise RuntimeError("Simulated mid-operation transaction failure")
    except RuntimeError:
        seeded_session.rollback()

    assert repo.get_run_by_id("rr_rollback_test") is None


# =============================================================================
# 3. Alembic Migration Upgrade and Downgrade Verification
# =============================================================================

def test_alembic_migration_upgrade_and_downgrade():
    """
    Tests Alembic migrations against an isolated temporary SQLite database file.
    Verifies full upgrade to head (including d6e0f3a502b9) and downgrade back.
    Ensures production database data/ipdp.db is NEVER touched.
    """
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        temp_db_path = Path(tmp.name)

    temp_engine = None
    try:
        # Create Alembic configuration pointing to temp db
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{temp_db_path.as_posix()}")

        # 1. Upgrade from scratch to head
        command.upgrade(alembic_cfg, "head")

        # Verify tables exist in temp db
        temp_engine = create_engine(f"sqlite:///{temp_db_path.as_posix()}")
        with temp_engine.connect() as conn:
            tables = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
            table_names = {t[0] for t in tables}
            assert "ranking_runs" in table_names
            assert "candidate_ranking_results" in table_names
            assert "generations" in table_names
            assert "candidates" in table_names

            # Check alembic_version
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == "d6e0f3a502b9"

            # Check that cohort_fingerprint column exists on ranking_runs
            columns = conn.execute(text("PRAGMA table_info(ranking_runs)")).fetchall()
            col_names = {c[1] for c in columns}
            assert "cohort_fingerprint" in col_names

            # Check that structural provenance tables exist in upgraded state
            assert "structural_batch_archives" in table_names
            assert "structural_candidate_verifications" in table_names
            assert "structural_batch_archive_history" in table_names

        temp_engine.dispose()

        # 2. Downgrade by 1 revision (back to a3f9e2b104c8)
        command.downgrade(alembic_cfg, "a3f9e2b104c8")

        temp_engine = create_engine(f"sqlite:///{temp_db_path.as_posix()}")
        with temp_engine.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == "a3f9e2b104c8"
            columns = conn.execute(text("PRAGMA table_info(ranking_runs)")).fetchall()
            col_names = {c[1] for c in columns}
            assert "cohort_fingerprint" not in col_names

        temp_engine.dispose()

        # 3. Downgrade to baseline f7a281c901e4
        command.downgrade(alembic_cfg, "f7a281c901e4")

        temp_engine = create_engine(f"sqlite:///{temp_db_path.as_posix()}")
        with temp_engine.connect() as conn:
            tables = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
            table_names = {t[0] for t in tables}
            assert "ranking_runs" not in table_names
            assert "candidate_ranking_results" not in table_names
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == "f7a281c901e4"

        temp_engine.dispose()

        # 4. Upgrade back to head (d6e0f3a502b9)
        command.upgrade(alembic_cfg, "head")
        temp_engine = create_engine(f"sqlite:///{temp_db_path.as_posix()}")
        with temp_engine.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            assert rev == "d6e0f3a502b9"
            tables = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()
            table_names = {t[0] for t in tables}
            assert "structural_batch_archives" in table_names
            assert "structural_candidate_verifications" in table_names
            assert "structural_batch_archive_history" in table_names

        temp_engine.dispose()

    finally:
        if temp_engine is not None:
            temp_engine.dispose()
        if temp_db_path.exists():
            try:
                temp_db_path.unlink(missing_ok=True)
            except Exception:
                pass


def test_composite_foreign_key_enforcement_mismatched_generation_rejected(seeded_session):
    """
    Verifies that inserting a CandidateRankingResultModel with mismatched generation_id
    relative to its parent RankingRunModel is strictly rejected by SQLite foreign key enforcement.
    """
    repo = RankingRepository(seeded_session)
    run = repo.create_run(
        ranking_run_id="rr_composite_fk_test",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
        cohort_fingerprint="test_fingerprint_abc123",
    )
    seeded_session.commit()

    # Second generation in database
    gen2 = GenerationModel(
        generation_id="gen_persistence_test_02",
        prompt_source="test_source_2",
        status="completed",
        total_candidates=1,
    )
    seeded_session.add(gen2)
    seeded_session.commit()

    # Intentionally mismatched generation_id ('gen_persistence_test_02' != parent run's 'gen_persistence_test_01')
    with pytest.raises(IntegrityError):
        repo.add_candidate_result(
            ranking_result_id="cr_mismatched_gen_01",
            ranking_run_id="rr_composite_fk_test",
            generation_id="gen_persistence_test_02",  # MISMATCH!
            candidate_id="cand_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            sequence_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            sequence_length=20,
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            solubility_score=0.85,
            melting_temperature_score=65.0,
        )
        seeded_session.commit()
    seeded_session.rollback()


def test_composite_foreign_key_matching_generation_accepted(seeded_session):
    """
    Verifies that inserting a CandidateRankingResultModel with matching generation_id
    relative to its parent RankingRunModel succeeds without foreign key violation.
    """
    repo = RankingRepository(seeded_session)
    run = repo.create_run(
        ranking_run_id="rr_composite_fk_pass",
        generation_id="gen_persistence_test_01",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
        cohort_fingerprint="test_fingerprint_matching",
    )
    seeded_session.commit()

    result = repo.add_candidate_result(
        ranking_result_id="cr_matching_gen_01",
        ranking_run_id="rr_composite_fk_pass",
        generation_id="gen_persistence_test_01",  # MATCH!
        candidate_id="cand_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        sequence_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        sequence_length=20,
        pareto_rank=1,
        pareto_status="pareto_optimal",
        eligibility_status="eligible",
        solubility_score=0.85,
        melting_temperature_score=65.0,
    )
    seeded_session.commit()

    fetched = repo.get_results_for_run("rr_composite_fk_pass")
    assert len(fetched) == 1
    assert fetched[0].ranking_result_id == "cr_matching_gen_01"
    assert fetched[0].generation_id == "gen_persistence_test_01"
