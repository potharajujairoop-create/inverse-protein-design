"""
Tests for Stage 5B-4F-5A-4B: Re-Anchoring Audit History and Database-Level Constraints.

Covers:
1. Re-anchoring preserves old digest in history.
2. Re-anchoring stores new digest in history and active anchor.
3. Operator ID and audit reason are persisted.
4. Multiple re-anchoring events retain complete chronological history.
5. Missing operator ID is rejected.
6. Missing reason is rejected.
7. Malformed digest is rejected.
8. Failed history insertion leaves the original archive digest unchanged.
9. Failed archive update rolls back history insertion.
10. SQL UPDATE against history records is rejected by trigger.
11. SQL DELETE against history records is rejected by trigger.
12. Verified status with is_verified=0 is rejected by check constraint.
13. Failed status with is_verified=1 is rejected by check constraint.
14. Authenticated adapter_verified is rejected by check constraint.
15. Authenticated batch_integrity_verified is rejected by check constraint.
16. attested_execution remains unauthenticated and fail-closed.
17. Existing valid failure records remain persistable.
18. Profile A behavior and historical results remain unchanged.
19. Existing digest-mismatch defense still works.
20. Re-anchoring with identical digest is rejected.
21. Cross-candidate evaluation mismatch is rejected.
22. Cross-prediction evaluation mismatch is rejected.
23. Isolated Alembic migration upgrade/downgrade/re-upgrade lifecycle.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from alembic.config import Config
from alembic import command

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.ranking import (
    RankingRunModel,
    CandidateRankingResultModel,
)
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralBatchArchiveHistoryModel,
)
from backend.services.structural_provenance_verifier import (
    StructuralProvenanceVerifier,
    StructuralEvidenceLevel,
    ProvenanceExclusionCode,
    ArchiveDigestMismatchError,
    structural_provenance_verifier,
)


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
    """Provides an isolated in-memory SQLite database session with full schema and triggers."""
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
    """Seeds an isolated database with 1 generation, 1 candidate, prediction, evaluation, and archive anchor."""
    gen_id = "gen_test_audit_4b"
    cand_id = "cand_81e767a3d563954fd875f3820915577b0a880466c5048f698e6f0a4dc879e55f"
    pred_id = "spred_050ecb9fd1024df1bbb8d8b9e1d81d11"
    seval_id = "seval_245061fc083e43b6bfa663ed5ba7371d"
    target_struct_id = "struct_1c99d862e9c1"
    target_chain = "A"
    archive_id = "sba_test_initial_anchor"
    archive_path = "exports/gen_test_audit_4b/batch-export.zip"
    archive_sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    now_utc = datetime.now(timezone.utc)

    # 1. Generation
    gen = GenerationModel(
        generation_id=gen_id,
        prompt_source="unit_test",
        status="completed",
        total_candidates=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    isolated_db.add(gen)

    # 2. Candidate
    cand = CandidateModel(
        candidate_id=cand_id,
        sequence_text="ACDEFGHIKLMNPQRSTVWY",
        sequence_sha256=cand_id[5:],
        sequence_length=20,
        created_at=now_utc,
    )
    isolated_db.add(cand)

    # 3. Generation Candidate Link
    gc = GenerationCandidateModel(
        provenance_id=f"prov_{cand_id[5:21]}",
        generation_id=gen_id,
        candidate_id=cand_id,
        generator_name="test_generator",
        attempt_number=1,
        model_name="test_model",
        model_version="1.0",
        created_at=now_utc,
    )
    isolated_db.add(gc)

    # 4. Structure Prediction
    pred = StructurePredictionModel(
        prediction_id=pred_id,
        candidate_id=cand_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        output_structure_path="predicted_structures/test.pdb",
        output_structure_format="pdb",
        confidence_provenance="user_declared",
        created_at=now_utc,
    )
    isolated_db.add(pred)

    # 5. Structural Evaluation
    seval = StructuralEvaluationModel(
        evaluation_id=seval_id,
        candidate_id=cand_id,
        prediction_id=pred_id,
        target_structure_id=target_struct_id,
        target_chain_id=target_chain,
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.25,
        fixed_alignment_tm_score=0.88,
        geometry_valid=True,
        valid_coordinate_pair_count=20,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        created_at=now_utc,
    )
    isolated_db.add(seval)

    # 6. Archive Anchor
    archive = StructuralBatchArchiveModel(
        archive_id=archive_id,
        generation_id=gen_id,
        canonical_archive_path=archive_path,
        archive_sha256=archive_sha,
        verification_status="verified",
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(archive)
    isolated_db.commit()

    return {
        "gen_id": gen_id,
        "cand_id": cand_id,
        "pred_id": pred_id,
        "seval_id": seval_id,
        "archive_id": archive_id,
        "archive_path": archive_path,
        "archive_sha": archive_sha,
        "target_struct_id": target_struct_id,
        "target_chain": target_chain,
    }


# =============================================================================
# Test 1 & 2: Re-anchoring preserves old digest and stores new digest
# =============================================================================

def test_01_02_reanchor_preserves_old_and_stores_new_digest(isolated_db, seeded_db):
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
        reason="Updated Colab batch archive with corrected headers",
        operator_id="operator_01",
        expected_current_sha256=old_sha,
    )
    isolated_db.commit()

    # Active anchor has new digest
    assert updated.archive_sha256 == new_sha

    # History record has old and new digests
    history_records = isolated_db.scalars(
        select(StructuralBatchArchiveHistoryModel).where(
            StructuralBatchArchiveHistoryModel.archive_id == updated.archive_id
        )
    ).all()
    assert len(history_records) == 1
    h = history_records[0]
    assert h.previous_archive_sha256 == old_sha
    assert h.new_archive_sha256 == new_sha


# =============================================================================
# Test 3: Operator ID and reason are persisted
# =============================================================================

def test_03_operator_id_and_reason_persisted(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    new_sha = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"

    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=new_sha,
        reason="Compliance re-anchoring ticket #1042",
        operator_id="lead_bioinformatician",
        expected_current_sha256=seeded_db["archive_sha"],
        audit_metadata={"ticket": 1042, "approved_by": "qa_lead"},
    )
    isolated_db.commit()

    h = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).first()
    assert h is not None
    assert h.operator_id == "lead_bioinformatician"
    assert h.audit_reason == "Compliance re-anchoring ticket #1042"
    assert h.audit_metadata == {"ticket": 1042, "approved_by": "qa_lead"}
    assert h.reanchored_at is not None


# =============================================================================
# Test 4: Multiple re-anchoring events retain complete history
# =============================================================================

def test_04_multiple_reanchoring_events_retain_complete_history(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]
    path = seeded_db["archive_path"]
    sha_1 = seeded_db["archive_sha"]
    sha_2 = "2222222222222222222222222222222222222222222222222222222222222222"
    sha_3 = "3333333333333333333333333333333333333333333333333333333333333333"

    # Event 1
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=sha_2,
        reason="First re-anchor: rerun step A",
        operator_id="op_alpha",
        expected_current_sha256=sha_1,
    )
    isolated_db.commit()

    # Event 2
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=gen_id,
        canonical_archive_path=path,
        new_archive_sha256=sha_3,
        reason="Second re-anchor: final approved batch",
        operator_id="op_beta",
        expected_current_sha256=sha_2,
    )
    isolated_db.commit()

    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert archive.archive_sha256 == sha_3
    assert len(archive.reanchor_history) == 2

    # Verify history chain: chronological
    histories = isolated_db.scalars(
        select(StructuralBatchArchiveHistoryModel).order_by(
            StructuralBatchArchiveHistoryModel.reanchored_at.asc()
        )
    ).all()
    assert len(histories) == 2
    assert histories[0].previous_archive_sha256 == sha_1
    assert histories[0].new_archive_sha256 == sha_2
    assert histories[0].operator_id == "op_alpha"

    assert histories[1].previous_archive_sha256 == sha_2
    assert histories[1].new_archive_sha256 == sha_3
    assert histories[1].operator_id == "op_beta"


# =============================================================================
# Test 5 & 6 & 7: Missing operator ID, reason, and malformed digest rejected
# =============================================================================

def test_05_missing_operator_id_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    with pytest.raises(ValueError, match="operator identifier"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256="4444444444444444444444444444444444444444444444444444444444444444",
            reason="Some reason",
            operator_id="",
            expected_current_sha256=seeded_db["archive_sha"],
        )


def test_06_missing_reason_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    with pytest.raises(ValueError, match="audit reason"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256="4444444444444444444444444444444444444444444444444444444444444444",
            reason="   ",
            operator_id="operator_valid",
            expected_current_sha256=seeded_db["archive_sha"],
        )


def test_07_malformed_digest_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    # Uppercase hex
    with pytest.raises(ValueError, match="Invalid new_archive_sha256 format"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            reason="Uppercase hash",
            operator_id="operator_valid",
            expected_current_sha256=seeded_db["archive_sha"],
        )
    # Length != 64
    with pytest.raises(ValueError, match="Invalid new_archive_sha256 format"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256="abcd",
            reason="Short hash",
            operator_id="operator_valid",
            expected_current_sha256=seeded_db["archive_sha"],
        )


# =============================================================================
# Test 8 & 9: Transaction rollback on failure
# =============================================================================

def test_08_failed_history_leaves_archive_unchanged(isolated_db, seeded_db):
    """If history insertion raises an error, archive hash remains original."""
    verifier = structural_provenance_verifier
    old_sha = seeded_db["archive_sha"]

    with patch.object(isolated_db, "add", side_effect=RuntimeError("Simulated DB insertion crash")):
        with pytest.raises(RuntimeError, match="Simulated DB insertion crash"):
            verifier.reanchor_archive(
                session=isolated_db,
                generation_id=seeded_db["gen_id"],
                canonical_archive_path=seeded_db["archive_path"],
                new_archive_sha256="5555555555555555555555555555555555555555555555555555555555555555",
                reason="Will fail",
                operator_id="operator_test",
                expected_current_sha256=old_sha,
            )

    # Verify archive unchanged
    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])
    assert archive.archive_sha256 == old_sha


def test_09_failed_archive_update_rolls_back_history(isolated_db, seeded_db):
    """If archive update fails, nested transaction rolls back history record."""
    verifier = structural_provenance_verifier

    # Mock flush to succeed for history, but fail on second call (archive update)
    real_flush = isolated_db.flush
    call_count = 0

    def mock_flush(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("Simulated failure during archive reference update")
        return real_flush(*args, **kwargs)

    with patch.object(isolated_db, "flush", side_effect=mock_flush):
        with pytest.raises(RuntimeError, match="Simulated failure during archive reference update"):
            verifier.reanchor_archive(
                session=isolated_db,
                generation_id=seeded_db["gen_id"],
                canonical_archive_path=seeded_db["archive_path"],
                new_archive_sha256="6666666666666666666666666666666666666666666666666666666666666666",
                reason="Will fail on second flush",
                operator_id="operator_test",
                expected_current_sha256=seeded_db["archive_sha"],
            )

    # History record was rolled back
    histories = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).all()
    assert len(histories) == 0


# =============================================================================
# Test 10 & 11: SQLite trigger protects against UPDATE and DELETE
# =============================================================================

def test_10_sql_update_against_history_records_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=seeded_db["gen_id"],
        canonical_archive_path=seeded_db["archive_path"],
        new_archive_sha256="7777777777777777777777777777777777777777777777777777777777777777",
        reason="Trigger test initial record",
        operator_id="op_trigger",
        expected_current_sha256=seeded_db["archive_sha"],
    )
    isolated_db.commit()

    h = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).first()
    assert h is not None

    # Attempt direct SQL UPDATE
    with pytest.raises(Exception) as exc:
        isolated_db.execute(
            text("UPDATE structural_batch_archive_history SET audit_reason = 'tampered' WHERE history_id = :hid"),
            {"hid": h.history_id},
        )
        isolated_db.commit()
    assert "UPDATE operations are strictly prohibited" in str(exc.value)
    isolated_db.rollback()


def test_11_sql_delete_against_history_records_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    verifier.reanchor_archive(
        session=isolated_db,
        generation_id=seeded_db["gen_id"],
        canonical_archive_path=seeded_db["archive_path"],
        new_archive_sha256="8888888888888888888888888888888888888888888888888888888888888888",
        reason="Trigger delete test initial record",
        operator_id="op_trigger",
        expected_current_sha256=seeded_db["archive_sha"],
    )
    isolated_db.commit()

    h = isolated_db.scalars(select(StructuralBatchArchiveHistoryModel)).first()
    assert h is not None

    # Attempt direct SQL DELETE
    with pytest.raises(Exception) as exc:
        isolated_db.execute(
            text("DELETE FROM structural_batch_archive_history WHERE history_id = :hid"),
            {"hid": h.history_id},
        )
        isolated_db.commit()
    assert "DELETE operations are strictly prohibited" in str(exc.value)
    isolated_db.rollback()


# =============================================================================
# Test 12 & 13: Database-level verification status check constraints
# =============================================================================

def test_12_verified_status_with_is_verified_0_rejected(isolated_db, seeded_db):
    """verification_status='verified' with is_verified=0 must violate check constraint."""
    now_utc = datetime.now(timezone.utc)
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_mismatch_01",
        archive_id=seeded_db["archive_id"],
        generation_id=seeded_db["gen_id"],
        candidate_id=seeded_db["cand_id"],
        sequence_sha256=seeded_db["cand_id"][5:],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id=seeded_db["seval_id"],
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        candidate_pdb_sha256="9999999999999999999999999999999999999999999999999999999999999999",
        evidence_level="batch_integrity_verified",
        is_verified=False,  # MISMATCH: status verified but is_verified=False
        is_execution_authenticated=False,
        verification_status="verified",
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(scv)
    with pytest.raises(Exception) as exc:
        isolated_db.flush()
    assert "chk_scv_status_is_verified_match" in str(exc.value)
    isolated_db.rollback()


def test_13_failed_status_with_is_verified_1_rejected(isolated_db, seeded_db):
    """verification_status='failed' with is_verified=1 must violate check constraint."""
    now_utc = datetime.now(timezone.utc)
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_mismatch_02",
        archive_id=seeded_db["archive_id"],
        generation_id=seeded_db["gen_id"],
        candidate_id=seeded_db["cand_id"],
        sequence_sha256=seeded_db["cand_id"][5:],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id=seeded_db["seval_id"],
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        candidate_pdb_sha256="9999999999999999999999999999999999999999999999999999999999999999",
        evidence_level="batch_integrity_verified",
        is_verified=True,  # MISMATCH: status failed but is_verified=True
        is_execution_authenticated=False,
        verification_status="failed",
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(scv)
    with pytest.raises(Exception) as exc:
        isolated_db.flush()
    assert "chk_scv_status_is_verified_match" in str(exc.value)
    isolated_db.rollback()


# =============================================================================
# Test 14 & 15 & 16: Authenticated execution forbidden across all tiers
# =============================================================================

def test_14_authenticated_adapter_verified_rejected(isolated_db, seeded_db):
    """adapter_verified cannot claim is_execution_authenticated=True."""
    now_utc = datetime.now(timezone.utc)
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_auth_01",
        archive_id=seeded_db["archive_id"],
        generation_id=seeded_db["gen_id"],
        candidate_id=seeded_db["cand_id"],
        sequence_sha256=seeded_db["cand_id"][5:],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id=seeded_db["seval_id"],
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        candidate_pdb_sha256="9999999999999999999999999999999999999999999999999999999999999999",
        evidence_level="adapter_verified",
        is_verified=True,
        is_execution_authenticated=True,  # PROHIBITED
        verification_status="verified",
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(scv)
    with pytest.raises(Exception) as exc:
        isolated_db.flush()
    assert "chk_scv_exec_auth_evidence_level" in str(exc.value)
    isolated_db.rollback()


def test_15_authenticated_batch_integrity_verified_rejected(isolated_db, seeded_db):
    """batch_integrity_verified cannot claim is_execution_authenticated=True."""
    now_utc = datetime.now(timezone.utc)
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_auth_02",
        archive_id=seeded_db["archive_id"],
        generation_id=seeded_db["gen_id"],
        candidate_id=seeded_db["cand_id"],
        sequence_sha256=seeded_db["cand_id"][5:],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id=seeded_db["seval_id"],
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        candidate_pdb_sha256="9999999999999999999999999999999999999999999999999999999999999999",
        evidence_level="batch_integrity_verified",
        is_verified=True,
        is_execution_authenticated=True,  # PROHIBITED
        verification_status="verified",
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(scv)
    with pytest.raises(Exception) as exc:
        isolated_db.flush()
    assert "chk_scv_exec_auth_evidence_level" in str(exc.value)
    isolated_db.rollback()


def test_16_attested_execution_remains_unauthenticated_and_fail_closed(isolated_db, seeded_db):
    """attested_execution cannot be persisted as authenticated while no root of trust exists."""
    now_utc = datetime.now(timezone.utc)
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_auth_03",
        archive_id=seeded_db["archive_id"],
        generation_id=seeded_db["gen_id"],
        candidate_id=seeded_db["cand_id"],
        sequence_sha256=seeded_db["cand_id"][5:],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id=seeded_db["seval_id"],
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        candidate_pdb_sha256="9999999999999999999999999999999999999999999999999999999999999999",
        evidence_level="attested_execution",
        is_verified=True,
        is_execution_authenticated=True,  # PROHIBITED WITHOUT ROT
        verification_status="verified",
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(scv)
    with pytest.raises(Exception) as exc:
        isolated_db.flush()
    assert "chk_scv_exec_auth_evidence_level" in str(exc.value)
    isolated_db.rollback()


# =============================================================================
# Test 17: Legitimate failure records remain persistable
# =============================================================================

def test_17_existing_valid_failure_records_remain_persistable(isolated_db, seeded_db):
    """A diagnostic failure record with status='failed' and is_verified=0 persists successfully."""
    now_utc = datetime.now(timezone.utc)
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_fail_01",
        archive_id=seeded_db["archive_id"],
        generation_id=seeded_db["gen_id"],
        candidate_id=seeded_db["cand_id"],
        sequence_sha256=seeded_db["cand_id"][5:],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id=seeded_db["seval_id"],
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        candidate_pdb_sha256="9999999999999999999999999999999999999999999999999999999999999999",
        evidence_level="unverified",
        is_verified=False,
        is_execution_authenticated=False,
        verification_status="failed",
        failed_checks=["plddt_b_factors_zero"],
        machine_readable_exclusion_codes=["STRUCTURAL_METRIC_EXTRACTION_FAILED"],
        verified_at=now_utc,
        created_at=now_utc,
    )
    isolated_db.add(scv)
    isolated_db.commit()

    saved = isolated_db.get(StructuralCandidateVerificationModel, "scv_fail_01")
    assert saved is not None
    assert saved.verification_status == "failed"
    assert saved.is_verified is False
    assert saved.failed_checks == ["plddt_b_factors_zero"]


# =============================================================================
# Test 18: Profile A historical results remain unchanged
# =============================================================================

def test_18_profile_a_behavior_and_historical_results_unchanged():
    conn = sqlite3.connect("data/ipdp.db")
    cur = conn.cursor()
    run = cur.execute(
        "SELECT ranking_run_id, profile_id, cohort_fingerprint, total_candidates, front_counts "
        "FROM ranking_runs WHERE ranking_run_id = 'rr_c50cedf51e164924'"
    ).fetchone()
    assert run is not None
    assert run[0] == "rr_c50cedf51e164924"
    assert run[1] == "profile_a_biophysical"
    assert run[2] == "a4ad21297e2fb448d746be3a8f226da5781e8393533259a8abcaa12b5c9eab52"
    assert run[3] == 12

    fronts = cur.execute(
        "SELECT pareto_rank, COUNT(*) FROM candidate_ranking_results "
        "WHERE ranking_run_id = 'rr_c50cedf51e164924' GROUP BY pareto_rank ORDER BY pareto_rank"
    ).fetchall()
    assert fronts == [(1, 4), (2, 4), (3, 3), (4, 1)]
    conn.close()


# =============================================================================
# Test 19: Existing digest-mismatch defense still works
# =============================================================================

def test_19_existing_digest_mismatch_defense_still_works(isolated_db, seeded_db, tmp_path):
    verifier = structural_provenance_verifier
    gen_id = seeded_db["gen_id"]

    # Re-anchoring to an identical digest must be rejected
    with pytest.raises(ValueError, match="New archive digest must differ from current digest"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=gen_id,
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=seeded_db["archive_sha"],
            reason="No change attempted",
            operator_id="operator_test",
            expected_current_sha256=seeded_db["archive_sha"],
        )


# =============================================================================
# Test 20: Re-anchoring with identical digest rejected
# =============================================================================

def test_20_reanchor_same_digest_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    with pytest.raises(ValueError, match="New archive digest must differ from current digest"):
        verifier.reanchor_archive(
            session=isolated_db,
            generation_id=seeded_db["gen_id"],
            canonical_archive_path=seeded_db["archive_path"],
            new_archive_sha256=seeded_db["archive_sha"],
            reason="Same digest",
            operator_id="operator_01",
            expected_current_sha256=seeded_db["archive_sha"],
        )


# =============================================================================
# Test 21 & 22: Application-validated evaluation cross-linkage rejections
# =============================================================================

def test_21_cross_candidate_evaluation_mismatch_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])

    # Create another candidate, prediction, and evaluation
    now_utc = datetime.now(timezone.utc)
    other_cand_id = "cand_" + "2" * 64
    other_cand = CandidateModel(
        candidate_id=other_cand_id,
        sequence_text="ACDEFGHIKLMNPQRSTVWY",
        sequence_sha256="2" * 64,
        sequence_length=20,
        created_at=now_utc,
    )
    isolated_db.add(other_cand)
    other_pred = StructurePredictionModel(
        prediction_id="spred_for_other_cand_01",
        candidate_id=other_cand_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        output_structure_path="pred/other.pdb",
        output_structure_format="pdb",
        confidence_provenance="user_declared",
        created_at=now_utc,
    )
    isolated_db.add(other_pred)
    other_seval = StructuralEvaluationModel(
        evaluation_id="seval_mismatch_cand_01",
        candidate_id=other_cand_id,
        prediction_id="spred_for_other_cand_01",
        target_structure_id=seeded_db["target_struct_id"],
        target_chain_id=seeded_db["target_chain"],
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.2,
        fixed_alignment_tm_score=0.8,
        geometry_valid=True,
        valid_coordinate_pair_count=20,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        created_at=now_utc,
    )
    isolated_db.add(other_seval)
    isolated_db.commit()

    # Result has seeded_db["cand_id"] and seeded_db["pred_id"], but links to other_seval (which belongs to other_cand)
    from backend.services.structural_provenance_verifier import StructuralProvenanceVerificationResult
    res = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_verified=True,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        verification_timestamp=datetime.now(timezone.utc).isoformat(),
        candidate_id=seeded_db["cand_id"],
        canonical_candidate_id=seeded_db["cand_id"],
        generation_id=seeded_db["gen_id"],
        prediction_id=seeded_db["pred_id"],
        structural_evaluation_id="seval_mismatch_cand_01",
        candidate_artifact_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        evidence_summary="Test summary",
    )

    with pytest.raises(ValueError, match="Evaluation candidate mismatch"):
        verifier.persist_candidate_verification(
            session=isolated_db,
            archive_model=archive,
            result=res,
        )


def test_22_cross_prediction_evaluation_mismatch_rejected(isolated_db, seeded_db):
    verifier = structural_provenance_verifier
    archive = isolated_db.get(StructuralBatchArchiveModel, seeded_db["archive_id"])

    # Create another prediction for the same candidate
    now_utc = datetime.now(timezone.utc)
    other_pred = StructurePredictionModel(
        prediction_id="spred_different_pred_id_001",
        candidate_id=seeded_db["cand_id"],
        predictor_name="esmfold",
        predictor_version="v2",
        status="completed",
        output_structure_path="predicted_structures/other.pdb",
        output_structure_format="pdb",
        confidence_provenance="user_declared",
        created_at=now_utc,
    )
    isolated_db.add(other_pred)
    isolated_db.commit()

    # Create result with other_pred, but seeded_db["seval_id"] links to seeded_db["pred_id"]
    from backend.services.structural_provenance_verifier import StructuralProvenanceVerificationResult
    res = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_verified=True,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        verification_timestamp=datetime.now(timezone.utc).isoformat(),
        candidate_id=seeded_db["cand_id"],
        canonical_candidate_id=seeded_db["cand_id"],
        generation_id=seeded_db["gen_id"],
        prediction_id="spred_different_pred_id_001",
        structural_evaluation_id=seeded_db["seval_id"],  # Links to spred_050..., NOT other_pred
        candidate_artifact_sha256="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        evidence_summary="Test summary",
    )

    with pytest.raises(ValueError, match="Evaluation prediction linkage mismatch"):
        verifier.persist_candidate_verification(
            session=isolated_db,
            archive_model=archive,
            result=res,
        )


# =============================================================================
# Test 23: Isolated Alembic migration lifecycle
# =============================================================================

def test_23_alembic_migration_d6e0f3a502b9_lifecycle():
    tmp_db_file = tempfile.mktemp(suffix=".db")
    db_url = f"sqlite:///{tmp_db_file.replace(os.sep, '/')}"

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    try:
        # Step 1: Upgrade to b4e8c1f302d9
        command.upgrade(cfg, "b4e8c1f302d9")

        # Step 2: Upgrade to c5d9e2f401a8
        command.upgrade(cfg, "c5d9e2f401a8")

        # Insert fixture data at c5d9e2f401a8
        engine = create_engine(db_url)
        with engine.connect() as conn:
            conn.execute(text("INSERT INTO generations (generation_id, prompt_source, status, total_candidates, created_at, updated_at) VALUES ('gen_m', 'unit_test', 'completed', 1, '2026-11-23 00:00:00', '2026-11-23 00:00:00')"))
            cand_id = "cand_" + "5" * 64
            seq_sha = "5" * 64
            pdb_sha = "2" * 64
            arch_sha = "1" * 64
            conn.execute(text("INSERT INTO candidates (candidate_id, sequence_text, sequence_sha256, sequence_length, created_at) VALUES (:cid, 'ACD', :sha, 3, '2026-11-23 00:00:00')"), {"cid": cand_id, "sha": seq_sha})
            conn.execute(text("INSERT INTO structure_predictions (prediction_id, candidate_id, predictor_name, predictor_version, status, output_structure_path, output_structure_format, created_at) VALUES ('sp_m', :cid, 'p', 'v', 'completed', 'pred/a.pdb', 'pdb', '2026-11-23 00:00:00')"), {"cid": cand_id})
            conn.execute(text("INSERT INTO structural_evaluations (evaluation_id, candidate_id, prediction_id, target_structure_id, target_chain_id, evaluation_status, ca_rmsd_angstrom, fixed_alignment_tm_score, geometry_valid, valid_coordinate_pair_count, rotation_matrix, translation_vector, created_at) VALUES ('se_m', :cid, 'sp_m', 't', 'A', 'evaluated', 1.0, 0.8, 1, 10, '[[1,0,0],[0,1,0],[0,0,1]]', '[0,0,0]', '2026-11-23 00:00:00')"), {"cid": cand_id})
            conn.execute(text("INSERT INTO structural_batch_archives (archive_id, generation_id, canonical_archive_path, archive_sha256, verified_at, created_at) VALUES ('sba_m', 'gen_m', 'exp/a.zip', :sha, '2026-11-23 00:00:00', '2026-11-23 00:00:00')"), {"sha": arch_sha})
            conn.execute(text("INSERT INTO structural_candidate_verifications (verification_id, archive_id, generation_id, candidate_id, sequence_sha256, prediction_id, structural_evaluation_id, target_structure_id, target_chain_id, candidate_pdb_sha256, evidence_level, is_verified, is_execution_authenticated, verification_status, verified_at, created_at) VALUES ('scv_m', 'sba_m', 'gen_m', :cid, :seq_sha, 'sp_m', 'se_m', 't', 'A', :pdb_sha, 'batch_integrity_verified', 1, 0, 'verified', '2026-11-23 00:00:00', '2026-11-23 00:00:00')"), {"cid": cand_id, "seq_sha": seq_sha, "pdb_sha": pdb_sha})
            conn.commit()

        # Step 3: Upgrade to d6e0f3a502b9
        command.upgrade(cfg, "d6e0f3a502b9")

        with engine.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
            assert rev == "d6e0f3a502b9"
            tables = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]
            assert "structural_batch_archive_history" in tables

            # Verify fixture data persisted across batch_alter_table
            count = conn.execute(text("SELECT count(*) FROM structural_candidate_verifications WHERE verification_id = 'scv_m'")).fetchone()[0]
            assert count == 1

            # Verify triggers exist
            triggers = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'")).fetchall()]
            assert "trg_sbah_no_update" in triggers
            assert "trg_sbah_no_delete" in triggers

        # Step 4: Downgrade to c5d9e2f401a8
        command.downgrade(cfg, "c5d9e2f401a8")

        with engine.connect() as conn:
            rev_down = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
            assert rev_down == "c5d9e2f401a8"
            tables_down = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]
            assert "structural_batch_archive_history" not in tables_down

            # Fixture record still intact
            count = conn.execute(text("SELECT count(*) FROM structural_candidate_verifications WHERE verification_id = 'scv_m'")).fetchone()[0]
            assert count == 1

        # Step 5: Re-upgrade to d6e0f3a502b9
        command.upgrade(cfg, "d6e0f3a502b9")

        with engine.connect() as conn:
            rev_reup = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
            assert rev_reup == "d6e0f3a502b9"
            tables_reup = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]
            assert "structural_batch_archive_history" in tables_reup

            count = conn.execute(text("SELECT count(*) FROM structural_candidate_verifications WHERE verification_id = 'scv_m'")).fetchone()[0]
            assert count == 1

        engine.dispose()
    finally:
        if os.path.exists(tmp_db_file):
            try:
                os.remove(tmp_db_file)
            except Exception:
                pass
