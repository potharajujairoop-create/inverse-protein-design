"""Focused persistence tests for StructuralEvaluationModel and StructuralEvaluationRepository."""

import hashlib
import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.persistence.models.generation import CandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
)

# Deterministic valid test PDB bytes and matching SHA-256 for test fixtures
DUMMY_PDB_BYTES = (
    b"HEADER    TEST HELICAL STRUCTURE\n"
    b"ATOM      1  CA  ALA A   1       5.000   0.000   1.500  1.00 85.00           C\n"
    b"ATOM      2  CA  CYS A   2       3.483   3.587   3.000  1.00 85.00           C\n"
    b"ATOM      3  CA  ASP A   3      -0.812   4.934   4.500  1.00 85.00           C\n"
    b"TER\nEND\n"
)
DUMMY_PDB_SHA256 = hashlib.sha256(DUMMY_PDB_BYTES).hexdigest()


def _setup_candidate_and_prediction(
    session: Session,
    seq: str = "ACDEFGHIKLMNPQRSTVWY",
    prediction_id: str = "spred_test_001",
) -> tuple[CandidateModel, StructurePredictionModel]:
    """Helper to create and commit a candidate and structure prediction pair."""
    cand_repo = CandidateRepository(session)
    cand, _ = cand_repo.create_or_get(seq)

    pred_repo = StructurePredictionRepository(session)
    pred = pred_repo.create(
        prediction_id=prediction_id,
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="completed",
        output_structure_path=f"data/structures/{prediction_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=DUMMY_PDB_SHA256,
        mean_plddt=88.5,
    )
    session.commit()
    return cand, pred


# ==============================================================================
# 1. Model & Relationship Tests
# ==============================================================================

def test_1_valid_evaluated_record(test_session: Session):
    """Verify persisting a valid evaluated structural evaluation record."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    eval_rec = repo.create(
        evaluation_id="seval_001",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        candidate_chain_id="A",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.45,
        fixed_alignment_tm_score=0.825,
        tm_score_type="fixed_alignment_tm_score",
        d0_angstrom=5.0,
        sequence_identity=0.95,
        valid_coordinate_pair_count=20,
        target_coordinate_coverage=1.0,
        candidate_coordinate_coverage=1.0,
        geometry_valid=True,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        is_mock=False,
        warnings_json=["Minor clash resolved"],
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )
    test_session.commit()

    retrieved = repo.get_by_id("seval_001")
    assert retrieved is not None
    assert retrieved.evaluation_id == "seval_001"
    assert retrieved.candidate_id == cand.candidate_id
    assert retrieved.prediction_id == pred.prediction_id
    assert retrieved.evaluation_status == "evaluated"
    assert retrieved.ca_rmsd_angstrom == 1.45
    assert retrieved.fixed_alignment_tm_score == 0.825
    assert retrieved.tm_score_type == "fixed_alignment_tm_score"
    assert retrieved.geometry_valid is True
    assert retrieved.valid_coordinate_pair_count == 20
    assert retrieved.rotation_matrix == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    assert retrieved.translation_vector == [0.0, 0.0, 0.0]


def test_2_valid_failed_record(test_session: Session):
    """Verify persisting a failed structural evaluation record with NULL metrics."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    eval_rec = repo.create(
        evaluation_id="seval_failed_001",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="failed",
        ca_rmsd_angstrom=None,
        fixed_alignment_tm_score=None,
        valid_coordinate_pair_count=1,
        geometry_valid=False,
        rotation_matrix=None,
        translation_vector=None,
        error_message="Insufficient mutually resolved coordinate pairs (N=1 < 3)",
    )
    test_session.commit()

    retrieved = repo.get_by_id("seval_failed_001")
    assert retrieved is not None
    assert retrieved.evaluation_status == "failed"
    assert retrieved.ca_rmsd_angstrom is None
    assert retrieved.fixed_alignment_tm_score is None
    assert retrieved.rotation_matrix is None
    assert retrieved.translation_vector is None
    assert retrieved.geometry_valid is False
    assert "Insufficient" in retrieved.error_message


def test_3_valid_skipped_record(test_session: Session):
    """Verify persisting a skipped structural evaluation record."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    eval_rec = repo.create(
        evaluation_id="seval_skipped_001",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="skipped",
        ca_rmsd_angstrom=None,
        fixed_alignment_tm_score=None,
        rotation_matrix=None,
        translation_vector=None,
        skip_reason="Predicted structure file missing on disk",
    )
    test_session.commit()

    retrieved = repo.get_by_id("seval_skipped_001")
    assert retrieved is not None
    assert retrieved.evaluation_status == "skipped"
    assert retrieved.ca_rmsd_angstrom is None
    assert retrieved.skip_reason == "Predicted structure file missing on disk"


def test_4_multiple_evaluations_for_same_candidate_and_prediction(test_session: Session):
    """Verify candidate/prediction can have multiple evaluation history records without overwrite."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    t1 = datetime(2026, 11, 16, 10, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 16, 11, 0, 0, tzinfo=timezone.utc)

    repo.create(
        evaluation_id="seval_mult_001",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=2.1,
        fixed_alignment_tm_score=0.71,
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        created_at=t1,
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )
    repo.create(
        evaluation_id="seval_mult_002",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_2",  # Evaluated against another target
        target_chain_id="B",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.2,
        fixed_alignment_tm_score=0.89,
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        created_at=t2,
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )
    test_session.commit()

    history = repo.list_by_candidate(cand.candidate_id)
    assert len(history) == 2
    assert [h.evaluation_id for h in history] == ["seval_mult_001", "seval_mult_002"]


def test_5_direct_candidate_and_prediction_orm_navigation(test_session: Session):
    """Verify bidirectional ORM navigation between Candidate, Prediction, and Evaluations."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    eval_rec = repo.create(
        evaluation_id="seval_nav_001",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.8,
        fixed_alignment_tm_score=0.78,
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )
    test_session.commit()

    # Clear identity map to force SQL select
    test_session.expire_all()

    loaded_cand = test_session.get(CandidateModel, cand.candidate_id)
    assert loaded_cand is not None
    assert len(loaded_cand.structural_evaluations) == 1
    assert loaded_cand.structural_evaluations[0].evaluation_id == "seval_nav_001"

    loaded_pred = test_session.get(StructurePredictionModel, pred.prediction_id)
    assert loaded_pred is not None
    assert len(loaded_pred.structural_evaluations) == 1
    assert loaded_pred.structural_evaluations[0].evaluation_id == "seval_nav_001"

    loaded_eval = test_session.get(StructuralEvaluationModel, "seval_nav_001")
    assert loaded_eval.candidate.candidate_id == cand.candidate_id
    assert loaded_eval.prediction.prediction_id == pred.prediction_id


def test_6_cross_candidate_composite_foreign_key_rejection(test_session: Session):
    """Verify that pairing prediction_id with mismatched candidate_id is rejected by composite FK."""
    cand1, pred1 = _setup_candidate_and_prediction(test_session, seq="ACDEFGHIKLMNPQRSTVWY", prediction_id="pred_cand1")
    cand2, pred2 = _setup_candidate_and_prediction(test_session, seq="ACDEFGHIKLMNPQRSTVWA", prediction_id="pred_cand2")

    repo = StructuralEvaluationRepository(test_session)

    # Attempt to pair pred1 (belongs to cand1) with cand2
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(
            evaluation_id="seval_mismatch",
            prediction_id=pred1.prediction_id,
            candidate_id=cand2.candidate_id,  # MISMATCH!
            target_structure_id="target_pdb_1",
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=1.5,
            fixed_alignment_tm_score=0.8,
            valid_coordinate_pair_count=20,
            geometry_valid=True,
            rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            translation_vector=[0, 0, 0],
            artifact_bytes=DUMMY_PDB_BYTES,
            artifact_sha256=DUMMY_PDB_SHA256,
        )
    test_session.rollback()
    assert "FOREIGN KEY constraint failed" in str(exc_info.value)


def test_7_candidate_deletion_restriction(test_session: Session):
    """Verify that deleting a candidate referenced by structural evaluations is RESTRICTED."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    repo.create(
        evaluation_id="seval_del_cand",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.5,
        fixed_alignment_tm_score=0.8,
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )
    test_session.commit()

    test_session.delete(cand)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.commit()
    test_session.rollback()
    assert "FOREIGN KEY constraint failed" in str(exc_info.value)


def test_8_prediction_deletion_restriction(test_session: Session):
    """Verify that deleting a prediction referenced by structural evaluations is RESTRICTED."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    repo.create(
        evaluation_id="seval_del_pred",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.5,
        fixed_alignment_tm_score=0.8,
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )
    test_session.commit()

    test_session.delete(pred)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.commit()
    test_session.rollback()
    assert "FOREIGN KEY constraint failed" in str(exc_info.value)


# ==============================================================================
# 2. Database Constraint Tests
# ==============================================================================

def test_9_status_domain_and_not_null(test_session: Session):
    """Verify evaluation_status domain CHECK and NOT NULL enforcement."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    # Invalid status
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(
            evaluation_id="seval_bad_stat",
            prediction_id=pred.prediction_id,
            candidate_id=cand.candidate_id,
            target_structure_id="target_pdb_1",
            target_chain_id="A",
            evaluation_status="pending",  # Invalid!
        )
    test_session.rollback()
    assert "chk_seval_status" in str(exc_info.value)

    # NULL status
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(
            evaluation_id="seval_null_stat",
            prediction_id=pred.prediction_id,
            candidate_id=cand.candidate_id,
            target_structure_id="target_pdb_1",
            target_chain_id="A",
            evaluation_status=None,  # NOT NULL violation!
        )
    test_session.rollback()
    assert "NOT NULL constraint failed" in str(exc_info.value)


def test_10_evaluated_metrics_constraints(test_session: Session):
    """Verify evaluated records require RMSD, TM-score, count>=3, rot, trans, and geom_valid=1."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    base_args = dict(
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="evaluated",
        ca_rmsd_angstrom=1.5,
        fixed_alignment_tm_score=0.8,
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )

    # Missing RMSD
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_no_rmsd", **{**base_args, "ca_rmsd_angstrom": None})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # Missing TM-score
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_no_tm", **{**base_args, "fixed_alignment_tm_score": None})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # Missing coordinate count
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_no_count", **{**base_args, "valid_coordinate_pair_count": None})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # Coordinate count < 3
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_low_count", **{**base_args, "valid_coordinate_pair_count": 2})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # Missing geometry_valid (NULL)
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_null_geom", **{**base_args, "geometry_valid": None})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # geometry_valid = False
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_false_geom", **{**base_args, "geometry_valid": False})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # Missing rotation matrix
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_no_rot", **{**base_args, "rotation_matrix": None})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)

    # Missing translation vector
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="e_no_trans", **{**base_args, "translation_vector": None})
    test_session.rollback()
    assert "chk_seval_evaluated_metrics" in str(exc_info.value)


def test_11_failed_and_skipped_metrics_null_enforcement(test_session: Session):
    """Verify failed/skipped records strictly require RMSD, TM-score, rot, and trans to be NULL."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    # Failed with RMSD provided
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(
            evaluation_id="f_with_rmsd",
            prediction_id=pred.prediction_id,
            candidate_id=cand.candidate_id,
            target_structure_id="target_pdb_1",
            target_chain_id="A",
            evaluation_status="failed",
            ca_rmsd_angstrom=1.5,
        )
    test_session.rollback()
    assert "chk_seval_failed_metrics" in str(exc_info.value)

    # Failed with rotation matrix provided
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(
            evaluation_id="f_with_rot",
            prediction_id=pred.prediction_id,
            candidate_id=cand.candidate_id,
            target_structure_id="target_pdb_1",
            target_chain_id="A",
            evaluation_status="failed",
            rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        )
    test_session.rollback()
    assert "chk_seval_failed_metrics" in str(exc_info.value)

    # Skipped with translation vector provided
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(
            evaluation_id="s_with_trans",
            prediction_id=pred.prediction_id,
            candidate_id=cand.candidate_id,
            target_structure_id="target_pdb_1",
            target_chain_id="A",
            evaluation_status="skipped",
            translation_vector=[0, 0, 0],
        )
    test_session.rollback()
    assert "chk_seval_failed_metrics" in str(exc_info.value)


def test_12_range_and_domain_constraints(test_session: Session):
    """Verify range constraints on RMSD, TM-score, sequence identity, coverage, and d0."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    base = dict(
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_pdb_1",
        target_chain_id="A",
        evaluation_status="evaluated",
        valid_coordinate_pair_count=20,
        geometry_valid=True,
        rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
        translation_vector=[0, 0, 0],
        artifact_bytes=DUMMY_PDB_BYTES,
        artifact_sha256=DUMMY_PDB_SHA256,
    )

    # Negative RMSD
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="r_neg_rmsd", ca_rmsd_angstrom=-0.1, fixed_alignment_tm_score=0.8, **base)
    test_session.rollback()
    assert "chk_seval_rmsd_range" in str(exc_info.value)

    # TM score > 1.0
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="r_high_tm", ca_rmsd_angstrom=1.0, fixed_alignment_tm_score=1.05, **base)
    test_session.rollback()
    assert "chk_seval_tm_range" in str(exc_info.value)

    # Sequence identity > 1.0
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="r_high_seq_id", ca_rmsd_angstrom=1.0, fixed_alignment_tm_score=0.8, sequence_identity=1.5, **base)
    test_session.rollback()
    assert "chk_seval_seq_id_range" in str(exc_info.value)

    # Target coverage < 0.0
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="r_neg_cov", ca_rmsd_angstrom=1.0, fixed_alignment_tm_score=0.8, target_coordinate_coverage=-0.2, **base)
    test_session.rollback()
    assert "chk_seval_target_cov" in str(exc_info.value)

    # d0 <= 0.0
    with pytest.raises(IntegrityError) as exc_info:
        repo.create(evaluation_id="r_zero_d0", ca_rmsd_angstrom=1.0, fixed_alignment_tm_score=0.8, d0_angstrom=0.0, **base)
    test_session.rollback()
    assert "chk_seval_d0_range" in str(exc_info.value)


def test_13_boolean_domain_check_rejects_arbitrary_integers(test_session: Session):
    """Verify geometry_valid is constrained to boolean domain {0, 1, NULL} and rejects integers like 2."""
    cand, pred = _setup_candidate_and_prediction(test_session)

    # Execute raw SQL insert to attempt injecting integer 2 into geometry_valid
    stmt = text("""
        INSERT INTO structural_evaluations (
            evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id,
            evaluation_status, tm_score_type, geometry_valid, is_mock, created_at
        ) VALUES (
            'geom_int_2', :pred_id, :cand_id, 'target_1', 'A', 'failed', 'fixed_alignment_tm_score', 2, 0, CURRENT_TIMESTAMP
        )
    """)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.execute(stmt, {"pred_id": pred.prediction_id, "cand_id": cand.candidate_id})
        test_session.flush()
    test_session.rollback()
    assert "chk_seval_geom_bool" in str(exc_info.value)


def test_14_json_validity_and_null_semantics(test_session: Session):
    """Verify JSON validity enforcement on all three columns and distinction between SQL NULL and JSON null."""
    cand, pred = _setup_candidate_and_prediction(test_session)

    # Malformed rotation_matrix
    stmt_rot = text("""
        INSERT INTO structural_evaluations (
            evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id,
            evaluation_status, tm_score_type, rotation_matrix, is_mock, created_at
        ) VALUES ('bad_rot', :p, :c, 't1', 'A', 'failed', 'fixed_alignment_tm_score', '{bad_json', 0, CURRENT_TIMESTAMP)
    """)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.execute(stmt_rot, {"p": pred.prediction_id, "c": cand.candidate_id})
        test_session.flush()
    test_session.rollback()
    assert "chk_seval_rot_json" in str(exc_info.value)

    # Malformed translation_vector
    stmt_trans = text("""
        INSERT INTO structural_evaluations (
            evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id,
            evaluation_status, tm_score_type, translation_vector, is_mock, created_at
        ) VALUES ('bad_trans', :p, :c, 't1', 'A', 'failed', 'fixed_alignment_tm_score', '[1.0,', 0, CURRENT_TIMESTAMP)
    """)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.execute(stmt_trans, {"p": pred.prediction_id, "c": cand.candidate_id})
        test_session.flush()
    test_session.rollback()
    assert "chk_seval_trans_json" in str(exc_info.value)

    # Malformed warnings_json
    stmt_warn = text("""
        INSERT INTO structural_evaluations (
            evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id,
            evaluation_status, tm_score_type, warnings_json, is_mock, created_at
        ) VALUES ('bad_warn', :p, :c, 't1', 'A', 'failed', 'fixed_alignment_tm_score', '{not_valid', 0, CURRENT_TIMESTAMP)
    """)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.execute(stmt_warn, {"p": pred.prediction_id, "c": cand.candidate_id})
        test_session.flush()
    test_session.rollback()
    assert "chk_seval_warn_json" in str(exc_info.value)

    # Distinction between JSON literal 'null' and SQL NULL on failed record
    stmt_json_null = text("""
        INSERT INTO structural_evaluations (
            evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id,
            evaluation_status, tm_score_type, rotation_matrix, is_mock, created_at
        ) VALUES ('json_null_rot', :p, :c, 't1', 'A', 'failed', 'fixed_alignment_tm_score', 'null', 0, CURRENT_TIMESTAMP)
    """)
    with pytest.raises(IntegrityError) as exc_info:
        test_session.execute(stmt_json_null, {"p": pred.prediction_id, "c": cand.candidate_id})
        test_session.flush()
    test_session.rollback()
    # 'null' is not SQL NULL, so chk_seval_failed_metrics triggers!
    assert "chk_seval_failed_metrics" in str(exc_info.value)


# ==============================================================================
# 3. Repository Tests
# ==============================================================================

def test_15_repository_deterministic_ordering_and_tie_breaking(test_session: Session):
    """Verify repository ordering by created_at and evaluation_id tie-breaker."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    fixed_time = datetime(2026, 11, 16, 12, 0, 0, tzinfo=timezone.utc)

    # Insert 3 records with identical timestamps but differing evaluation_ids
    repo.create(
        evaluation_id="eval_c",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_1",
        target_chain_id="A",
        evaluation_status="skipped",
        created_at=fixed_time,
    )
    repo.create(
        evaluation_id="eval_a",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_1",
        target_chain_id="A",
        evaluation_status="skipped",
        created_at=fixed_time,
    )
    repo.create(
        evaluation_id="eval_b",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_1",
        target_chain_id="A",
        evaluation_status="skipped",
        created_at=fixed_time,
    )
    test_session.commit()

    # list_by_candidate uses ascending order with evaluation_id tie-breaker
    cand_list = repo.list_by_candidate(cand.candidate_id)
    assert [r.evaluation_id for r in cand_list] == ["eval_a", "eval_b", "eval_c"]

    # list_by_prediction uses ascending order with evaluation_id tie-breaker
    pred_list = repo.list_by_prediction(pred.prediction_id)
    assert [r.evaluation_id for r in pred_list] == ["eval_a", "eval_b", "eval_c"]

    # list_history uses descending order with evaluation_id tie-breaker
    hist_list = repo.list_history(cand.candidate_id)
    assert [r.evaluation_id for r in hist_list] == ["eval_c", "eval_b", "eval_a"]


def test_16_repository_flush_only_no_implicit_commit(test_session: Session):
    """Verify repository create flushes changes without committing."""
    cand, pred = _setup_candidate_and_prediction(test_session)
    repo = StructuralEvaluationRepository(test_session)

    eval_rec = repo.create(
        evaluation_id="seval_flush_only",
        prediction_id=pred.prediction_id,
        candidate_id=cand.candidate_id,
        target_structure_id="target_1",
        target_chain_id="A",
        evaluation_status="skipped",
    )

    # In session, row is visible before commit
    assert repo.get_by_id("seval_flush_only") is not None

    # Rollback should cleanly undo since repo did not prematurely commit
    test_session.rollback()
    assert repo.get_by_id("seval_flush_only") is None


def test_17_no_repository_update_or_delete_methods():
    """Verify repository contract exposes no update or delete methods that would undermine history."""
    repo_methods = dir(StructuralEvaluationRepository)
    assert "update" not in repo_methods
    assert "delete" not in repo_methods
    assert "delete_by_id" not in repo_methods
    assert "save_or_update" not in repo_methods
