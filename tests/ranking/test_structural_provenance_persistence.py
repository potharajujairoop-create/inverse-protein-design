"""
Tests for durable structural provenance persistence (Stage 5B-4F-5A-4).

Validates:
1. Correct persistence of archive digest and canonical path.
2. Correct generation-to-archive association.
3. Correct candidate-to-archive verification association.
4. Correct prediction and structural evaluation linkage.
5. Re-verification of an unchanged archive.
6. Detection of a changed archive at the same canonical path.
7. Rejection of a digest mismatch (ArchiveDigestMismatchError).
8. Rejection of cross-generation candidate or prediction linkage.
9. Rejection of malformed SHA-256 values.
10. Transaction rollback when candidate-level persistence fails.
11. Prevention of silent digest replacement and explicit administrative re-anchoring.
12. Preservation of confidence_provenance="user_declared" in SQLite.
13. Preservation of is_execution_authenticated=False.
14. Fail-closed behavior for attested_execution.
15. Profile A behavior remaining unchanged.
16. Alembic migration upgrade and downgrade verification on isolated temporary database.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import zipfile
from datetime import datetime, timezone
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
)
from backend.services.structural_provenance_verifier import (
    StructuralProvenanceVerifier,
    StructuralEvidenceLevel,
    ProvenanceExclusionCode,
    ArchiveDigestMismatchError,
    structural_provenance_verifier,
)


@pytest.fixture
def isolated_persistence_db():
    """Provides an isolated in-memory SQLite database session with full schema."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def isolated_env(tmp_path):
    """Sets up isolated directories and verifier instance."""
    pred_dir = tmp_path / "predicted_structures"
    exports_dir = tmp_path / "exports"
    targets_dir = tmp_path / "target_structures"

    pred_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)
    targets_dir.mkdir(parents=True, exist_ok=True)

    verifier = StructuralProvenanceVerifier(
        predicted_structures_dir=str(pred_dir),
        exports_dir=str(exports_dir),
        target_structures_dir=str(targets_dir),
    )
    return {
        "verifier": verifier,
        "pred_dir": str(pred_dir),
        "exports_dir": str(exports_dir),
        "targets_dir": str(targets_dir),
    }


def _create_synthetic_candidate(session, gen_id="gen_test_01", seq="ACDEFGHIKLMNPQRSTVWY"):
    seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    cid = f"cand_{seq_sha}"
    now = datetime.now(timezone.utc)

    # 1. Generation
    gen = session.get(GenerationModel, gen_id)
    if not gen:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="unit_test",
            status="completed",
            total_candidates=1,
            created_at=now,
            updated_at=now,
        )
        session.add(gen)

    # 2. Candidate
    cand = session.get(CandidateModel, cid)
    if not cand:
        cand = CandidateModel(
            candidate_id=cid,
            sequence_text=seq,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            created_at=now,
        )
        session.add(cand)

    # 3. Generation Candidate
    gc_stmt = select(GenerationCandidateModel).where(
        GenerationCandidateModel.generation_id == gen_id,
        GenerationCandidateModel.candidate_id == cid,
    )
    gc = session.scalars(gc_stmt).first()
    if not gc:
        gc = GenerationCandidateModel(
            provenance_id=f"prov_{seq_sha[:16]}",
            generation_id=gen_id,
            candidate_id=cid,
            generator_name="test_generator",
            attempt_number=1,
            model_name="test_model",
            model_version="1.0",
            created_at=now,
        )
        session.add(gc)

    # 4. Structure Prediction
    pred_id = f"spred_{seq_sha[:16]}"
    pred = session.get(StructurePredictionModel, pred_id)
    if not pred:
        pred = StructurePredictionModel(
            prediction_id=pred_id,
            candidate_id=cid,
            predictor_name="esmfold",
            predictor_version="v1",
            checkpoint_version="esmfold_v1",
            status="completed",
            output_structure_path=f"{gen_id}/{cid[:17]}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=seq_sha,  # dummy for test
            mean_plddt=88.5,
            confidence_provenance="user_declared",
            is_mock=False,
            execution_metadata={"generation_id": gen_id, "batch_id": f"batch-{gen_id}"},
            created_at=now,
        )
        session.add(pred)

    # 5. Structural Evaluation
    eval_id = f"seval_{seq_sha[:16]}"
    seval = session.get(StructuralEvaluationModel, eval_id)
    if not seval:
        seval = StructuralEvaluationModel(
            evaluation_id=eval_id,
            prediction_id=pred_id,
            candidate_id=cid,
            target_structure_id="struct_target_01",
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=1.25,
            fixed_alignment_tm_score=0.88,
            geometry_valid=True,
            valid_coordinate_pair_count=len(seq),
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_sha256=seq_sha,
            artifact_bytes=b"HEADER    DUMMY PDB\nATOM      1  CA  ALA A   1       0.0   0.0   0.0  1.00 88.50           C\nEND\n",
            created_at=now,
        )
        session.add(seval)

    session.flush()
    return cid, pred_id, eval_id, seq_sha


# =============================================================================
# Test 1: Correct Persistence of Archive Digest and Canonical Path
# =============================================================================

def test_01_persist_archive_record_success(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_test_01"
    canon_path = "exports/gen_test_01/batch-export-gen_test_01_colab_results_v2.zip"
    valid_sha = "a" * 64

    # Initial anchor
    archive_model = verifier.persist_archive_record(
        session=session,
        generation_id=gen_id,
        canonical_archive_path=canon_path,
        archive_sha256=valid_sha,
        archive_size_bytes=10240,
        candidate_count=1,
    )

    assert archive_model.archive_id.startswith("sba_")
    assert archive_model.generation_id == gen_id
    assert archive_model.canonical_archive_path == canon_path
    assert archive_model.archive_sha256 == valid_sha
    assert archive_model.verification_status == "verified"
    assert archive_model.candidate_count == 1


# =============================================================================
# Test 2: Correct Generation-to-Archive Association
# =============================================================================

def test_02_generation_to_archive_association(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    _create_synthetic_candidate(session, gen_id="gen_assoc_01")

    canon_path = "exports/gen_assoc_01/batch-export-gen_assoc_01_colab_results_v2.zip"
    valid_sha = "b" * 64

    archive = verifier.persist_archive_record(
        session=session,
        generation_id="gen_assoc_01",
        canonical_archive_path=canon_path,
        archive_sha256=valid_sha,
    )

    stmt = select(StructuralBatchArchiveModel).where(StructuralBatchArchiveModel.generation_id == "gen_assoc_01")
    stored = session.scalars(stmt).first()
    assert stored is not None
    assert stored.archive_id == archive.archive_id
    assert stored.generation_id == "gen_assoc_01"


# =============================================================================
# Test 3 & 4: Candidate-to-Archive Verification & Linkage
# =============================================================================

def test_03_04_candidate_verification_linkage(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_cand_link_01"
    cid, pred_id, eval_id, seq_sha = _create_synthetic_candidate(session, gen_id=gen_id)

    canon_path = f"exports/{gen_id}/batch-export-{gen_id}_colab_results_v2.zip"
    archive = verifier.persist_archive_record(
        session=session,
        generation_id=gen_id,
        canonical_archive_path=canon_path,
        archive_sha256="c" * 64,
    )

    from backend.services.structural_provenance_verifier import StructuralProvenanceVerificationResult
    res = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_verified=True,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        verification_timestamp=datetime.now(timezone.utc).isoformat(),
        candidate_id=cid,
        canonical_candidate_id=cid,
        generation_id=gen_id,
        prediction_id=pred_id,
        structural_evaluation_id=eval_id,
        target_structure_id="struct_target_01",
        target_chain="A",
        candidate_artifact_sha256="d" * 64,
        target_artifact_sha256="e" * 64,
        batch_archive_path=canon_path,
        batch_archive_sha256="c" * 64,
        is_execution_authenticated=False,
        evidence_summary="Verified",
    )

    cv = verifier.persist_candidate_verification(session, archive, res)
    assert cv.verification_id.startswith("scv_")
    assert cv.archive_id == archive.archive_id
    assert cv.candidate_id == cid
    assert cv.prediction_id == pred_id
    assert cv.structural_evaluation_id == eval_id
    assert cv.target_structure_id == "struct_target_01"
    assert cv.is_execution_authenticated is False
    assert cv.verification_status == "verified"


# =============================================================================
# Test 5: Re-Verification of an Unchanged Archive (Idempotence)
# =============================================================================

def test_05_reverification_unchanged_archive(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_reverify_01"
    canon_path = f"exports/{gen_id}/batch-export-{gen_id}_colab_results_v2.zip"
    valid_sha = "1" * 64

    # First anchor
    a1 = verifier.persist_archive_record(session, gen_id, canon_path, valid_sha)
    # Second verification with same SHA
    a2 = verifier.persist_archive_record(session, gen_id, canon_path, valid_sha)

    assert a1.archive_id == a2.archive_id
    assert a2.archive_sha256 == valid_sha


# =============================================================================
# Test 6 & 7: Detection and Rejection of Digest Mismatch
# =============================================================================

def test_06_07_digest_mismatch_rejection(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_tamper_01"
    canon_path = f"exports/{gen_id}/batch-export-{gen_id}_colab_results_v2.zip"
    original_sha = "2" * 64
    altered_sha = "3" * 64

    # Anchor original
    verifier.persist_archive_record(session, gen_id, canon_path, original_sha)

    # Attempt to persist altered archive at same path
    with pytest.raises(ArchiveDigestMismatchError) as exc_info:
        verifier.persist_archive_record(session, gen_id, canon_path, altered_sha)

    assert "ARCHIVE_DIGEST_MISMATCH" in str(exc_info.value)
    assert "Archive replacement or tampering detected" in str(exc_info.value)

    # Verify original anchor was NOT overwritten
    anchor = session.scalars(select(StructuralBatchArchiveModel).where(
        StructuralBatchArchiveModel.generation_id == gen_id
    )).first()
    assert anchor.archive_sha256 == original_sha


# =============================================================================
# Test 8: Rejection of Cross-Generation Linkage
# =============================================================================

def test_08_cross_generation_linkage_rejection(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_cross_01"
    cid, pred_id, eval_id, seq_sha = _create_synthetic_candidate(session, gen_id=gen_id)

    # Archive belonging to DIFFERENT generation
    other_archive = verifier.persist_archive_record(
        session, "gen_other_99", "exports/gen_other_99/batch.zip", "4" * 64
    )

    from backend.services.structural_provenance_verifier import StructuralProvenanceVerificationResult
    res = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_verified=True,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        verification_timestamp=datetime.now(timezone.utc).isoformat(),
        candidate_id=cid,
        canonical_candidate_id=cid,
        generation_id="gen_cross_01",
        prediction_id="spred_nonexistent_id",  # Invalid prediction linkage
        structural_evaluation_id=eval_id,
        target_structure_id="struct_target_01",
        target_chain="A",
        candidate_artifact_sha256="d" * 64,
        target_artifact_sha256="e" * 64,
        evidence_summary="Cross test",
    )

    with pytest.raises(ValueError) as exc:
        verifier.persist_candidate_verification(session, other_archive, res)
    assert "not found" in str(exc.value)


# =============================================================================
# Test 9: Rejection of Malformed SHA-256 Values
# =============================================================================

def test_09_malformed_sha256_rejection(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_sha_test"
    canon_path = "exports/gen_sha_test/batch.zip"

    # Too short
    with pytest.raises(ValueError):
        verifier.persist_archive_record(session, gen_id, canon_path, "abc123")

    # Non-hex characters
    with pytest.raises(ValueError):
        verifier.persist_archive_record(session, gen_id, canon_path, "z" * 64)

    # Uppercase hex rejected by strict lowercase rule
    with pytest.raises(ValueError):
        verifier.persist_archive_record(session, gen_id, canon_path, "A" * 64)


# =============================================================================
# Test 10: Transaction Rollback on Failure
# =============================================================================

def test_10_transaction_rollback_on_candidate_failure(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_rollback_01"
    cid, pred_id, eval_id, seq_sha = _create_synthetic_candidate(session, gen_id=gen_id)

    canon_path = f"exports/{gen_id}/batch-export-{gen_id}_colab_results_v2.zip"
    archive = verifier.persist_archive_record(session, gen_id, canon_path, "5" * 64)

    from backend.services.structural_provenance_verifier import StructuralProvenanceVerificationResult
    res_bad = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_verified=True,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        verification_timestamp=datetime.now(timezone.utc).isoformat(),
        candidate_id=cid,
        canonical_candidate_id=cid,
        generation_id=gen_id,
        prediction_id=pred_id,
        structural_evaluation_id=eval_id,
        target_structure_id="struct_target_01",
        target_chain="A",
        candidate_artifact_sha256="bad_hash",  # Bad hash causes failure
        target_artifact_sha256="e" * 64,
        evidence_summary="Bad hash test",
    )

    try:
        with session.begin_nested():
            verifier.persist_candidate_verification(session, archive, res_bad)
    except ValueError:
        pass

    # Verify no candidate record was committed
    cv_count = session.scalars(select(StructuralCandidateVerificationModel)).all()
    assert len(cv_count) == 0


# =============================================================================
# Test 11: Prevention of Silent Replacement & Deliberate Re-Anchoring
# =============================================================================

def test_11_deliberate_reanchoring_workflow(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_reanchor_01"
    canon_path = f"exports/{gen_id}/batch.zip"
    old_sha = "6" * 64
    new_sha = "7" * 64

    # Initial anchor
    verifier.persist_archive_record(session, gen_id, canon_path, old_sha)

    # Automatic / silent update is blocked
    with pytest.raises(ArchiveDigestMismatchError):
        verifier.persist_archive_record(session, gen_id, canon_path, new_sha)

    # Deliberate administrative re-anchoring requires operator_id and reason
    with pytest.raises(ValueError) as exc1:
        verifier.reanchor_archive(session, gen_id, canon_path, new_sha, reason="", operator_id="admin", expected_current_sha256=old_sha)
    assert "audit reason" in str(exc1.value)

    with pytest.raises(ValueError) as exc2:
        verifier.reanchor_archive(session, gen_id, canon_path, new_sha, reason="Authorized fix", operator_id="", expected_current_sha256=old_sha)
    assert "operator identifier" in str(exc2.value)

    # Valid deliberate re-anchoring succeeds
    updated = verifier.reanchor_archive(
        session=session,
        generation_id=gen_id,
        canonical_archive_path=canon_path,
        new_archive_sha256=new_sha,
        reason="Official regenerated batch from Colab run v2.1",
        operator_id="operator_esmif1",
        expected_current_sha256=old_sha,
    )
    assert updated.archive_sha256 == new_sha


# =============================================================================
# Test 12: Preservation of confidence_provenance="user_declared" in SQLite
# =============================================================================

def test_12_user_declared_provenance_preserved():
    """Verify production database records remain user_declared without mutations."""
    engine = create_engine("sqlite:///data/ipdp.db")
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        all_preds = session.scalars(select(StructurePredictionModel)).all()
        gen_preds = [
            p for p in all_preds
            if isinstance(p.execution_metadata, dict) and p.execution_metadata.get("generation_id") == "gen_4cb21ac2da85"
        ]
        assert len(gen_preds) == 12
        for p in gen_preds:
            assert p.confidence_provenance == "user_declared"
    finally:
        session.close()


# =============================================================================
# Test 13: Preservation of is_execution_authenticated=False
# =============================================================================

def test_13_is_execution_authenticated_false_in_persistence(isolated_persistence_db, isolated_env):
    session = isolated_persistence_db
    verifier = isolated_env["verifier"]
    gen_id = "gen_exec_auth_01"
    cid, pred_id, eval_id, seq_sha = _create_synthetic_candidate(session, gen_id=gen_id)

    canon_path = f"exports/{gen_id}/batch.zip"
    archive = verifier.persist_archive_record(session, gen_id, canon_path, "8" * 64)

    from backend.services.structural_provenance_verifier import StructuralProvenanceVerificationResult
    res = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_verified=True,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        verification_timestamp=datetime.now(timezone.utc).isoformat(),
        candidate_id=cid,
        canonical_candidate_id=cid,
        generation_id=gen_id,
        prediction_id=pred_id,
        structural_evaluation_id=eval_id,
        target_structure_id="struct_target_01",
        target_chain="A",
        candidate_artifact_sha256="9" * 64,
        target_artifact_sha256="0" * 64,
        is_execution_authenticated=False,
        evidence_summary="Verified",
    )

    cv = verifier.persist_candidate_verification(session, archive, res)
    assert cv.is_execution_authenticated is False


# =============================================================================
# Test 14: Fail-Closed Behavior for Attested Execution
# =============================================================================

def test_14_attested_execution_fail_closed():
    is_attested, err = structural_provenance_verifier.verify_attestation(None)
    assert is_attested is False
    assert "No cryptographic attestation provided" in err

    from backend.services.structural_provenance_verifier import AttestationEvidence
    dummy_att = AttestationEvidence(
        attestation_type="hardware_enclave_quote",
        issuer="fake_ca",
        signature="deadbeef",
    )
    is_attested_dummy, err_dummy = structural_provenance_verifier.verify_attestation(dummy_att)
    assert is_attested_dummy is False
    assert "No trusted root of trust configured" in err_dummy


# =============================================================================
# Test 15: Profile A Behavior Invariant
# =============================================================================

def test_15_profile_a_invariance_persisted():
    engine = create_engine("sqlite:///data/ipdp.db")
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        run = session.get(RankingRunModel, "rr_c50cedf51e164924")
        assert run is not None
        assert run.profile_id == "profile_a_biophysical"
        assert run.cohort_fingerprint == "a4ad21297e2fb448d746be3a8f226da5781e8393533259a8abcaa12b5c9eab52"
        assert run.total_candidates == 12
        assert run.total_fronts == 4
    finally:
        session.close()


# =============================================================================
# Test 16: Alembic Migration Verification on Isolated Temporary Database
# =============================================================================

def test_16_alembic_migration_isolated_db():
    tmp_db_file = tempfile.mktemp(suffix=".db")
    db_url = f"sqlite:///{tmp_db_file.replace(os.sep, '/')}"

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    try:
        # Upgrade to c5d9e2f401a8
        command.upgrade(cfg, "c5d9e2f401a8")

        test_engine = create_engine(db_url)
        with test_engine.connect() as conn:
            tables = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]
            assert "structural_batch_archives" in tables
            assert "structural_candidate_verifications" in tables

            rev = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
            assert rev == "c5d9e2f401a8"

        # Downgrade to b4e8c1f302d9
        command.downgrade(cfg, "b4e8c1f302d9")

        with test_engine.connect() as conn:
            tables_after = [r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()]
            assert "structural_batch_archives" not in tables_after
            assert "structural_candidate_verifications" not in tables_after

            rev_after = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
            assert rev_after == "b4e8c1f302d9"

        # Re-upgrade to c5d9e2f401a8
        command.upgrade(cfg, "c5d9e2f401a8")

        with test_engine.connect() as conn:
            rev_final = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
            assert rev_final == "c5d9e2f401a8"

        test_engine.dispose()
    finally:
        if os.path.exists(tmp_db_file):
            try:
                os.remove(tmp_db_file)
            except Exception:
                pass
