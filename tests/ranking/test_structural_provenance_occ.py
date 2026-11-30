"""
Optimistic Concurrency Control (OCC) for Structural Batch Archive Re-Anchoring.

Stage 5B-4F-5A-5A:
Validates atomic conditional update semantics and concurrency protection:
- `expected_current_sha256` parameter validation (64 lowercase hex, non-empty, non-whitespace).
- Same-digest re-anchoring prevention (`new_archive_sha256 != expected_current_sha256`).
- Atomic conditional SQL update (`archive_sha256 == expected_current_sha256`).
- OCC failure handling (`rowcount == 0` raises `ConcurrentReanchorConflictError`).
- Transaction atomicity: nested transaction savepoint rolls back newly inserted history record on conflict.
- ORM identity map synchronization via `session.refresh(existing)` preventing stale overwrite.
- Multi-session concurrency tests: winning vs losing session, prevention of branching history.
- Linear history chain preservation (A -> B -> C).
- Invariance of triggers, constraints, and Profile A Pareto ranking.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from typing import Dict, Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.models.generation import (
    Base,
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralBatchArchiveHistoryModel,
)
from backend.services.structural_provenance_verifier import (
    structural_provenance_verifier,
    ConcurrentReanchorConflictError,
    ReanchorSessionNotCleanError,
    ArchiveDigestMismatchError,
)
from backend.services.ranking_service import RankingService, ObjectiveProfile


TRIGGER_SBAH_NO_UPDATE = """
CREATE TRIGGER IF NOT EXISTS trg_sbah_no_update
BEFORE UPDATE ON structural_batch_archive_history
BEGIN
    SELECT RAISE(ABORT, 'structural_batch_archive_history is append-only: UPDATE operations are strictly prohibited');
END;
"""

TRIGGER_SBAH_NO_DELETE = """
CREATE TRIGGER IF NOT EXISTS trg_sbah_no_delete
BEFORE DELETE ON structural_batch_archive_history
BEGIN
    SELECT RAISE(ABORT, 'structural_batch_archive_history is append-only: DELETE operations are strictly prohibited');
END;
"""


@pytest.fixture
def isolated_db():
    """Provides an isolated in-memory SQLite session with full schema and triggers."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(text(TRIGGER_SBAH_NO_UPDATE))
        conn.execute(text(TRIGGER_SBAH_NO_DELETE))
        conn.commit()
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def seeded_db(isolated_db):
    """Seeds an isolated database with 1 generation and an initial active archive anchor."""
    gen_id = "gen_test_occ_5a"
    archive_path = "exports/gen_test_occ_5a/batch-export.zip"
    archive_sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    now_utc = datetime.now(timezone.utc)

    gen = GenerationModel(
        generation_id=gen_id,
        prompt_source="unit_test",
        status="completed",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    isolated_db.add(gen)
    isolated_db.commit()

    archive = structural_provenance_verifier.persist_archive_record(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=archive_path,
        archive_sha256=archive_sha,
        candidate_count=1,
    )
    isolated_db.commit()

    return {
        "gen_id": gen_id,
        "archive_id": archive.archive_id,
        "archive_path": archive_path,
        "archive_sha": archive_sha,
    }


# =============================================================================
# Test 1: Correct expected digest permits re-anchoring
# =============================================================================

def test_01_correct_expected_digest_permits_reanchor(isolated_db, seeded_db):
    """Providing the exact matching expected_current_sha256 permits re-anchoring."""
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    updated = verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=new_sha,
        reason="Authorized batch correction v2",
        operator_id="operator_qa",
        expected_current_sha256=old_sha,
    )
    isolated_db.commit()

    assert updated.archive_sha256 == new_sha

    # Verify history record
    histories = isolated_db.scalars(
        select(StructuralBatchArchiveHistoryModel).where(
            StructuralBatchArchiveHistoryModel.archive_id == updated.archive_id
        )
    ).all()
    assert len(histories) == 1
    assert histories[0].previous_archive_sha256 == old_sha
    assert histories[0].new_archive_sha256 == new_sha
    assert histories[0].operator_id == "operator_qa"
    assert histories[0].audit_reason == "Authorized batch correction v2"


# =============================================================================
# Test 2: Incorrect expected digest raises ConcurrentReanchorConflictError
# =============================================================================

def test_02_incorrect_expected_digest_raises_conflict_error(isolated_db, seeded_db):
    """Mismatched expected_current_sha256 raises ConcurrentReanchorConflictError."""
    verifier = structural_provenance_verifier
    wrong_expected = "9999999999999999999999999999999999999999999999999999999999999999"
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    with pytest.raises(ConcurrentReanchorConflictError) as exc_info:
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Will fail on mismatch",
            operator_id="operator_qa",
            expected_current_sha256=wrong_expected,
        )

    assert "CONCURRENT_REANCHOR_CONFLICT" in str(exc_info.value)
    assert wrong_expected in str(exc_info.value)

    # Database remains unchanged
    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert archive.archive_sha256 == seeded_db["archive_sha"]


# =============================================================================
# Test 3: Missing or whitespace expected digest raises ValueError
# =============================================================================

def test_03_missing_expected_digest_raises_value_error(isolated_db, seeded_db):
    """Empty or whitespace expected_current_sha256 raises ValueError."""
    verifier = structural_provenance_verifier
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    for invalid in ["", "   ", None]:
        with pytest.raises(ValueError, match="expected_current_sha256"):
            verifier.reanchor_archive(
                session=isolated_db,
                generation_id=seeded_db["gen_id"],
                canonical_archive_path=seeded_db["archive_path"],
                new_archive_sha256=new_sha,
                reason="Will fail on missing expected sha",
                operator_id="operator_qa",
                expected_current_sha256=invalid,
            )


# =============================================================================
# Test 4: Malformed expected digest raises ValueError
# =============================================================================

def test_04_malformed_expected_digest_raises_value_error(isolated_db, seeded_db):
    """Malformed expected_current_sha256 (uppercase, non-hex, invalid length) raises ValueError."""
    verifier = structural_provenance_verifier
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    # Uppercase hex
    with pytest.raises(ValueError, match="Invalid expected_current_sha256 format"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Uppercase",
            operator_id="operator_qa",
            expected_current_sha256="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        )

    # Length != 64
    with pytest.raises(ValueError, match="Invalid expected_current_sha256 format"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Short",
            operator_id="operator_qa",
            expected_current_sha256="abcdef1234",
        )

    # Non-hex characters
    with pytest.raises(ValueError, match="Invalid expected_current_sha256 format"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Non-hex",
            operator_id="operator_qa",
            expected_current_sha256="g" * 64,
        )


# =============================================================================
# Test 5: Same-digest re-anchoring rejected
# =============================================================================

def test_05_same_digest_reanchoring_rejected(isolated_db, seeded_db):
    """Attempting to re-anchor to the same digest as expected_current_sha256 is strictly rejected."""
    verifier = structural_provenance_verifier
    sha = seeded_db["archive_sha"]

    with pytest.raises(ValueError, match="New archive digest must differ from current digest"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=sha,
            reason="Same digest attempt",
            operator_id="operator_qa",
            expected_current_sha256=sha,
        )


# =============================================================================
# Test 6: Successful re-anchoring preserves complete audit history
# =============================================================================

def test_06_successful_reanchor_preserves_complete_audit_history(isolated_db, seeded_db):
    """Linear sequence of re-anchors preserves complete history chain without breaks."""
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    sha_0 = seeded_db["archive_sha"]
    sha_1 = "1111111111111111111111111111111111111111111111111111111111111111"
    sha_2 = "2222222222222222222222222222222222222222222222222222222222222222"
    sha_3 = "3333333333333333333333333333333333333333333333333333333333333333"

    # Step 1: sha_0 -> sha_1
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=sha_1,
        reason="First re-anchor: revision 1",
        operator_id="op_alpha",
        expected_current_sha256=sha_0,
    )
    isolated_db.commit()

    # Step 2: sha_1 -> sha_2
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=sha_2,
        reason="Second re-anchor: revision 2",
        operator_id="op_beta",
        expected_current_sha256=sha_1,
    )
    isolated_db.commit()

    # Step 3: sha_2 -> sha_3
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=sha_3,
        reason="Third re-anchor: revision 3",
        operator_id="op_gamma",
        expected_current_sha256=sha_2,
    )
    isolated_db.commit()

    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert archive.archive_sha256 == sha_3

    histories = isolated_db.scalars(
        select(StructuralBatchArchiveHistoryModel)
        .where(StructuralBatchArchiveHistoryModel.archive_id == archive.archive_id)
        .order_by(StructuralBatchArchiveHistoryModel.reanchored_at.asc())
    ).all()

    assert len(histories) == 3
    assert histories[0].previous_archive_sha256 == sha_0
    assert histories[0].new_archive_sha256 == sha_1
    assert histories[0].operator_id == "op_alpha"

    assert histories[1].previous_archive_sha256 == sha_1
    assert histories[1].new_archive_sha256 == sha_2
    assert histories[1].operator_id == "op_beta"

    assert histories[2].previous_archive_sha256 == sha_2
    assert histories[2].new_archive_sha256 == sha_3
    assert histories[2].operator_id == "op_gamma"


# =============================================================================
# Test 7: Failed conditional update rolls back newly inserted history record
# =============================================================================

def test_07_failed_conditional_update_rolls_back_history(isolated_db, seeded_db):
    """When the conditional update affects 0 rows, the savepoint rolls back the history row."""
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    initial_sha = seeded_db["archive_sha"]
    new_sha = "4444444444444444444444444444444444444444444444444444444444444444"

    # Pre-check: 0 history rows
    histories_pre = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).all()
    assert len(histories_pre) == 0

    # Simulate underlying DB modification by directly modifying the row behind the service's back
    # but keeping the in-memory object having initial_sha
    isolated_db.execute(
        text("UPDATE structural_batch_archives SET archive_sha256 = '5555555555555555555555555555555555555555555555555555555555555555' WHERE archive_id = :aid"),
        {"aid": seeded_db["archive_id"]},
    )
    isolated_db.commit()

    # Now attempt reanchor passing initial_sha.
    # The Python check will see the newly queried database value or conditional update will affect 0 rows
    with pytest.raises(ConcurrentReanchorConflictError):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=gen_id,
            canonical_archive_path=path,
            new_archive_sha256=new_sha,
            reason="Conflict test",
            operator_id="op_test",
            expected_current_sha256=initial_sha,
        )

    # Verify that the history record was rolled back and none exists
    histories_post = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).all()
    assert len(histories_post) == 0


# =============================================================================
# Test 8: Two independent sessions attempting A->B and A->C concurrently
# =============================================================================

def test_08_two_independent_sessions_prevent_branching(tmp_path):
    """
    Two independent database connections/sessions attempting A->B and A->C.
    Session 1 wins and commits. Session 2 encounters ConcurrentReanchorConflictError.
    History remains strictly linear with exactly one record; no branching occurs.
    """
    db_file = tmp_path / "test_concurrency.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"timeout": 15})
    Base.metadata.create_all(engine)

    with engine.connect() as conn:
        conn.execute(text(TRIGGER_SBAH_NO_UPDATE))
        conn.execute(text(TRIGGER_SBAH_NO_DELETE))
        conn.commit()

    SessionMaker = sessionmaker(bind=engine)
    now_utc = datetime.now(timezone.utc)

    # Setup generation and initial archive
    s_setup = SessionMaker()
    gen = GenerationModel(
        generation_id="gen_concurrency",
        prompt_source="unit_test",
        status="completed",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    s_setup.add(gen)
    s_setup.commit()

    sha_a = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    sha_b = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    sha_c = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
    path = "exports/concurrency/batch.zip"

    arc = structural_provenance_verifier.persist_archive_record(
        session=s_setup,
        generation_id="gen_concurrency",
        canonical_archive_path=path,
        archive_sha256=sha_a,
    )
    archive_id = arc.archive_id
    s_setup.commit()
    s_setup.close()

    # Create two independent sessions
    s1 = SessionMaker()
    s2 = SessionMaker()

    # Pre-fetch archive in both sessions while DB is at sha_a
    arc1 = s1.scalars(select(StructuralBatchArchiveModel).where(StructuralBatchArchiveModel.archive_id == archive_id)).first()
    arc2 = s2.scalars(select(StructuralBatchArchiveModel).where(StructuralBatchArchiveModel.archive_id == archive_id)).first()
    assert arc1.archive_sha256 == sha_a
    assert arc2.archive_sha256 == sha_a

    # Session 1 wins: reanchors A -> B and commits
    structural_provenance_verifier.reanchor_archive(
        session=s1,
        generation_id="gen_concurrency",
        canonical_archive_path=path,
        new_archive_sha256=sha_b,
        reason="Session 1 winning reanchor",
        operator_id="operator_s1",
        expected_current_sha256=sha_a,
    )
    s1.commit()

    # Session 2 tries: reanchors A -> C with expected_current_sha256 = sha_a
    # Must fail with ConcurrentReanchorConflictError because DB is now at sha_b
    with pytest.raises(ConcurrentReanchorConflictError) as exc_info:
        structural_provenance_verifier.reanchor_archive(
            session=s2,
            generation_id="gen_concurrency",
            canonical_archive_path=path,
            new_archive_sha256=sha_c,
            reason="Session 2 losing reanchor",
            operator_id="operator_s2",
            expected_current_sha256=sha_a,
        )
    s2.rollback()

    assert "CONCURRENT_REANCHOR_CONFLICT" in str(exc_info.value)

    # Independent verification session
    s_verify = SessionMaker()
    db_arc = s_verify.get(StructuralBatchArchiveModel, archive_id)
    assert db_arc.archive_sha256 == sha_b

    histories = s_verify.scalars(select(StructuralBatchArchiveHistoryModel)).all()
    assert len(histories) == 1
    assert histories[0].previous_archive_sha256 == sha_a
    assert histories[0].new_archive_sha256 == sha_b
    assert histories[0].operator_id == "operator_s1"

    s1.close()
    s2.close()
    s_verify.close()
    engine.dispose()


# =============================================================================
# Test 9: ORM identity map synchronization
# =============================================================================

def test_09_orm_identity_map_synchronized_after_reanchor(isolated_db, seeded_db):
    """
    After reanchor_archive(), the existing ORM instance in the session's identity
    map reflects the updated archive_sha256 and verified_at, preventing stale writes.
    """
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "6666666666666666666666666666666666666666666666666666666666666666"

    # Pre-load instance into session
    existing_instance = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert existing_instance.archive_sha256 == old_sha

    # Perform re-anchoring
    updated_instance = verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=new_sha,
        reason="Identity map sync check",
        operator_id="operator_sync",
        expected_current_sha256=old_sha,
    )

    # Both references point to the exact same in-memory object (identity map)
    assert existing_instance is updated_instance
    assert existing_instance.archive_sha256 == new_sha

    # A subsequent flush or commit does not re-dirty with stale old_sha
    isolated_db.commit()

    # Re-querying confirms database has new_sha
    refreshed = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert refreshed.archive_sha256 == new_sha


# =============================================================================
# Test 10: Multi-threaded concurrent re-anchoring race condition
# =============================================================================

def test_10_concurrent_threads_occ_winning_and_losing(tmp_path):
    """
    Simultaneously execute re-anchoring in two OS threads against the same database.
    Exactly one thread succeeds; the losing thread encounters ConcurrentReanchorConflictError
    or a SQLite database lock exception.
    """
    db_file = tmp_path / "test_threads.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"timeout": 20})
    Base.metadata.create_all(engine)

    with engine.connect() as conn:
        conn.execute(text(TRIGGER_SBAH_NO_UPDATE))
        conn.execute(text(TRIGGER_SBAH_NO_DELETE))
        conn.commit()

    SessionMaker = sessionmaker(bind=engine)
    now_utc = datetime.now(timezone.utc)

    s_setup = SessionMaker()
    gen = GenerationModel(
        generation_id="gen_threads",
        prompt_source="unit_test",
        status="completed",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    s_setup.add(gen)
    s_setup.commit()

    sha_initial = "7777777777777777777777777777777777777777777777777777777777777777"
    sha_t1 = "8888888888888888888888888888888888888888888888888888888888888888"
    sha_t2 = "9999999999999999999999999999999999999999999999999999999999999999"
    path = "exports/threads/batch.zip"

    arc = structural_provenance_verifier.persist_archive_record(
        session=s_setup,
        generation_id="gen_threads",
        canonical_archive_path=path,
        archive_sha256=sha_initial,
    )
    s_setup.commit()
    s_setup.close()

    results: Dict[str, Any] = {}
    barrier = threading.Barrier(2)

    def worker(worker_name: str, new_sha: str):
        session = SessionMaker()
        try:
            barrier.wait()  # Synchronize threads to hit reanchor at the same instant
            structural_provenance_verifier.reanchor_archive(
                session=session,
                generation_id="gen_threads",
                canonical_archive_path=path,
                new_archive_sha256=new_sha,
                reason=f"Concurrent worker {worker_name}",
                operator_id=f"op_{worker_name}",
                expected_current_sha256=sha_initial,
            )
            session.commit()
            results[worker_name] = "SUCCESS"
        except Exception as e:
            session.rollback()
            results[worker_name] = type(e).__name__
        finally:
            session.close()

    t1 = threading.Thread(target=worker, args=("T1", sha_t1))
    t2 = threading.Thread(target=worker, args=("T2", sha_t2))

    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Exactly one thread succeeds
    success_count = list(results.values()).count("SUCCESS")
    assert success_count == 1, f"Expected exactly 1 success, got: {results}"

    # The other thread failed with an OCC conflict or database locking error
    loser = "T2" if results["T1"] == "SUCCESS" else "T1"
    assert results[loser] in ("ConcurrentReanchorConflictError", "OperationalError"), f"Unexpected loser error: {results[loser]}"

    # Verify history in database has exactly 1 record
    s_check = SessionMaker()
    histories = s_check.scalars(select(StructuralBatchArchiveHistoryModel)).all()
    assert len(histories) == 1
    s_check.close()
    engine.dispose()


# =============================================================================
# Test 11: Append-only triggers and constraints remain effective
# =============================================================================

def test_11_triggers_and_constraints_remain_effective(isolated_db, seeded_db):
    """
    Triggers prohibiting UPDATE and DELETE on structural_batch_archive_history
    remain active and effective alongside OCC.
    """
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=new_sha,
        reason="Trigger validation",
        operator_id="op_trigger",
        expected_current_sha256=old_sha,
    )
    isolated_db.commit()

    h = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).first()
    assert h is not None

    # Test UPDATE trigger
    with pytest.raises(Exception) as exc_upd:
        isolated_db.execute(
            text("UPDATE structural_batch_archive_history SET audit_reason = 'corrupted' WHERE history_id = :hid"),
            {"hid": h.history_id},
        )
        isolated_db.commit()
    assert "UPDATE operations are strictly prohibited" in str(exc_upd.value)
    isolated_db.rollback()

    # Test DELETE trigger
    with pytest.raises(Exception) as exc_del:
        isolated_db.execute(
            text("DELETE FROM structural_batch_archive_history WHERE history_id = :hid"),
            {"hid": h.history_id},
        )
        isolated_db.commit()
    assert "DELETE operations are strictly prohibited" in str(exc_del.value)
    isolated_db.rollback()


# =============================================================================
# Test 12: Profile A behavior and historical results unchanged
# =============================================================================

def test_12_profile_a_behavior_and_historical_results_unchanged():
    """
    Confirms that the production database `data/ipdp.db` historical Profile A ranking run
    `rr_c50cedf51e164924` reproduces the exact Pareto front counts [(1, 4), (2, 4), (3, 3), (4, 1)].
    """
    import sqlite3
    db_path = "data/ipdp.db"
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    run = cur.execute(
        "SELECT ranking_run_id, profile_id, cohort_fingerprint, total_candidates "
        "FROM ranking_runs WHERE ranking_run_id = 'rr_c50cedf51e164924'"
    ).fetchone()
    assert run is not None
    assert run[0] == "rr_c50cedf51e164924"
    assert run[1] == "profile_a_biophysical"
    assert run[2] == "a4ad21297e2fb448d746be3a8f226da5781e8393533259a8abcaa12b5c9eab52"
    assert run[3] == 12

    fronts = cur.execute("""
        SELECT pareto_rank, COUNT(*)
        FROM candidate_ranking_results
        WHERE ranking_run_id = 'rr_c50cedf51e164924'
        GROUP BY pareto_rank
        ORDER BY pareto_rank;
    """).fetchall()
    conn.close()

    assert fronts == [(1, 4), (2, 4), (3, 3), (4, 1)]


# =============================================================================
# Test 13: Dirty session rejection on modified persistent ORM object
# =============================================================================

def test_13_dirty_session_rejection_modified_persistent_object(isolated_db, seeded_db):
    """
    A session containing a modified persistent ORM object (session.dirty) is strictly
    rejected with ReanchorSessionNotCleanError before any query or savepoint.
    """
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

    # Query persistent object and modify it to dirty the session
    gen = isolated_db.get(GenerationModel, gen_id)
    assert gen is not None
    gen.prompt_source = "mutated_source_dirty"
    assert len(isolated_db.dirty) == 1

    with pytest.raises(ReanchorSessionNotCleanError) as exc_info:
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=gen_id,
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Attempt reanchor with dirty session",
            operator_id="op_test",
            expected_current_sha256=old_sha,
        )

    assert "REANCHOR_SESSION_NOT_CLEAN" in str(exc_info.value)
    assert "1 dirty" in str(exc_info.value)

    # Use no_autoflush to query database state without flushing the test's dirty object
    with isolated_db.no_autoflush:
        archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
        assert archive.archive_sha256 == old_sha
        histories = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).all()
        assert len(histories) == 0

    # The caller's dirty object remains dirty in the session (not flushed or discarded)
    assert len(isolated_db.dirty) == 1
    isolated_db.rollback()


# =============================================================================
# Test 14: New object rejection on pending new ORM model
# =============================================================================

def test_14_new_object_rejection_pending_new_model(isolated_db, seeded_db):
    """
    A session containing a pending new ORM object (session.new) is strictly
    rejected with ReanchorSessionNotCleanError before any query or savepoint.
    """
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    now_utc = datetime.now(timezone.utc)

    # Add an unrelated pending object to the session
    unrelated_gen = GenerationModel(
        generation_id="gen_unrelated_pending_new",
        prompt_source="unit_test",
        status="pending",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    isolated_db.add(unrelated_gen)
    assert len(isolated_db.new) == 1

    with pytest.raises(ReanchorSessionNotCleanError) as exc_info:
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=gen_id,
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Attempt reanchor with new object",
            operator_id="op_test",
            expected_current_sha256=old_sha,
        )

    assert "REANCHOR_SESSION_NOT_CLEAN" in str(exc_info.value)
    assert "1 new" in str(exc_info.value)

    # Use no_autoflush to query database state without flushing the test's new object
    with isolated_db.no_autoflush:
        archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
        assert archive.archive_sha256 == old_sha
        histories = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).all()
        assert len(histories) == 0

    # Unrelated new object is still pending in session
    assert len(isolated_db.new) == 1
    isolated_db.rollback()


# =============================================================================
# Test 15: Deleted object rejection on pending deletion
# =============================================================================

def test_15_deleted_object_rejection_pending_deletion(isolated_db, seeded_db):
    """
    A session containing a pending deletion (session.deleted) is strictly
    rejected with ReanchorSessionNotCleanError before any query or savepoint.
    """
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    now_utc = datetime.now(timezone.utc)

    # Create and commit an unrelated generation to be marked for deletion
    disposable_gen = GenerationModel(
        generation_id="gen_disposable_for_del",
        prompt_source="unit_test",
        status="completed",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    isolated_db.add(disposable_gen)
    isolated_db.commit()

    # Mark for deletion
    isolated_db.delete(disposable_gen)
    assert len(isolated_db.deleted) == 1

    with pytest.raises(ReanchorSessionNotCleanError) as exc_info:
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=gen_id,
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=new_sha,
            reason="Attempt reanchor with deleted object",
            operator_id="op_test",
            expected_current_sha256=old_sha,
        )

    assert "REANCHOR_SESSION_NOT_CLEAN" in str(exc_info.value)
    assert "1 deleted" in str(exc_info.value)

    # Use no_autoflush to query database state without flushing the pending deletion
    with isolated_db.no_autoflush:
        archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
        assert archive.archive_sha256 == old_sha
        histories = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).all()
        assert len(histories) == 0

    # Pending deletion remains in session.deleted
    assert len(isolated_db.deleted) == 1
    isolated_db.rollback()


# =============================================================================
# Test 16: No pre-savepoint flush and outer transaction ownership
# =============================================================================

def test_16_no_presavepoint_flush_and_outer_transaction_ownership(tmp_path):
    """
    Confirms that rejection on an unclean session does not flush unrelated pending changes
    to the underlying database. The caller retains transaction ownership and can explicitly
    roll back the unrelated work.
    """
    db_file = tmp_path / "test_presavepoint_flush.db"
    engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    SessionMaker = sessionmaker(bind=engine)
    now_utc = datetime.now(timezone.utc)

    # Initial setup
    s_setup = SessionMaker()
    gen = GenerationModel(
        generation_id="gen_ownership_test",
        prompt_source="unit_test",
        status="completed",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    s_setup.add(gen)
    s_setup.commit()

    sha_initial = "1111111111111111111111111111111111111111111111111111111111111111"
    sha_target = "2222222222222222222222222222222222222222222222222222222222222222"
    path = "exports/ownership/batch.zip"

    arc = structural_provenance_verifier.persist_archive_record(
        session=s_setup,
        generation_id="gen_ownership_test",
        canonical_archive_path=path,
        archive_sha256=sha_initial,
    )
    archive_id = arc.archive_id
    s_setup.commit()
    s_setup.close()

    # Session 1: Adds unrelated pending object
    s1 = SessionMaker()
    uncommitted_gen = GenerationModel(
        generation_id="gen_uncommitted_probe",
        prompt_source="unit_test",
        status="in_memory_only",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    s1.add(uncommitted_gen)
    assert len(s1.new) == 1

    # Call reanchor_archive: must be rejected without flushing
    with pytest.raises(ReanchorSessionNotCleanError):
        structural_provenance_verifier.reanchor_archive(
            session=s1,
            generation_id="gen_ownership_test",
            canonical_archive_path=path,
            new_archive_sha256=sha_target,
            reason="Should fail before autoflush",
            operator_id="op_test",
            expected_current_sha256=sha_initial,
        )

    # Session 2 (independent connection) inspects database:
    # uncommitted_gen must NOT exist in the database table (no flush occurred)
    s2 = SessionMaker()
    db_gen = s2.get(GenerationModel, "gen_uncommitted_probe")
    assert db_gen is None, "Pending object was prematurely flushed to the database!"

    # In Session 1, the object remains pending in session.new
    assert len(s1.new) == 1
    assert uncommitted_gen in s1.new

    # Caller rolls back Session 1
    s1.rollback()
    assert len(s1.new) == 0

    # Verify database remains completely clean
    db_gen_after = s2.get(GenerationModel, "gen_uncommitted_probe")
    assert db_gen_after is None

    s1.close()
    s2.close()
    engine.dispose()


# =============================================================================
# Test 17: Clean active outer transaction succeeds
# =============================================================================

def test_17_clean_active_outer_transaction_succeeds(isolated_db, seeded_db):
    """
    An active outer transaction is fully supported as long as the session has no
    pending uncommitted changes (session.new, session.dirty, session.deleted are empty).
    """
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    old_sha = seeded_db["archive_sha"]
    new_sha = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
    path = seeded_db["archive_path"]

    # Ensure active outer transaction
    if not isolated_db.in_transaction():
        isolated_db.begin()
    assert isolated_db.in_transaction()
    assert len(isolated_db.new) == 0
    assert len(isolated_db.dirty) == 0
    assert len(isolated_db.deleted) == 0

    # Re-anchoring succeeds within clean active transaction
    updated = verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=new_sha,
        reason="Clean active outer transaction re-anchor",
        operator_id="op_clean_tx",
        expected_current_sha256=old_sha,
    )

    # Caller commits the outer transaction
    isolated_db.commit()

    # Verify changes persisted
    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert archive.archive_sha256 == new_sha

    histories = isolated_db.scalars(
        select(StructuralBatchArchiveHistoryModel).where(
            StructuralBatchArchiveHistoryModel.archive_id == archive.archive_id
        )
    ).all()
    assert len(histories) == 1
    assert histories[0].new_archive_sha256 == new_sha
    assert histories[0].operator_id == "op_clean_tx"


# =============================================================================
# Test 18: Combined dirty and new counts reported in error message
# =============================================================================

def test_18_combined_dirty_and_new_counts_in_error_message(isolated_db, seeded_db):
    """
    When multiple pending changes exist simultaneously (e.g. 1 new, 1 dirty),
    ReanchorSessionNotCleanError aggregates all categories in the diagnostic message.
    """
    verifier = structural_provenance_verifier
    now_utc = datetime.now(timezone.utc)

    # 1 dirty
    gen = isolated_db.get(GenerationModel, seeded_db["gen_id"])
    gen.status = "dirty_combined"

    # 1 new
    new_cand = CandidateModel(
        candidate_id="cand_new_combined_test_sha256_format_valid_64_chars_length_1234",
        sequence_text="ACDEFGHIKLMNPQRSTVWY",
        sequence_sha256="new_combined_test_sha256_format_valid_64_chars_length_1234"[5:],
        sequence_length=20,
        created_at=now_utc,
    )
    isolated_db.add(new_cand)

    assert len(isolated_db.dirty) == 1
    assert len(isolated_db.new) == 1

    with pytest.raises(ReanchorSessionNotCleanError) as exc_info:
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256="dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
            reason="Combined dirty session test",
            operator_id="op_combined",
            expected_current_sha256=seeded_db["archive_sha"],
        )

    msg = str(exc_info.value)
    assert "1 new" in msg
    assert "1 dirty" in msg
    assert "REANCHOR_SESSION_NOT_CLEAN" in msg

    isolated_db.rollback()
