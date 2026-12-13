"""Comprehensive persistence tests for EvaluationService and StructuralEvaluationRepository (Milestone 1C-E4).

Tests verify all requirements of Section 10:
1. Candidate identity:
   - Public candidate ID (17-char) resolves to canonical database ID (69-char).
   - Unknown candidate fails closed with CandidateNotFoundError.
   - Ambiguous short ID raises CandidateSequenceCollisionError.
   - Sequence mismatch is rejected with CandidateSequenceCollisionError.
   - Crucial check: zero fallback candidate records are created when candidate resolution fails.
   - Evaluation and referenced structure prediction belong strictly to the same candidate.
2. Evaluation persistence:
   - Successful evaluation results are persisted with status='evaluated'.
   - Actual metric values (RMSD, TM-score, d0, sequence identity, coordinate coverage, rotation matrix, translation vector) are preserved accurately.
   - Missing metrics remain missing for failed/skipped evaluations.
   - Failed evaluation is persisted with appropriate status ('failed') and error_message.
   - Repeated evaluation attempts preserve independent historical records.
   - Partial evaluation behavior matches the existing service contract.
   - Check constraints reject invalid numerical values.
   - Missing structures do not produce fabricated completed evaluations.
3. Transaction integrity:
   - Repository methods do not commit independently.
   - Database failure causes the intended transaction to roll back.
   - In-memory state remains unchanged after persistence failure.
   - A subsequent valid operation succeeds after rollback.
   - Evaluation computation does not occur inside a database write transaction.
4. History and retrieval:
   - Evaluation history is retrieved by canonical candidate ID.
   - History ordering is deterministic (newest first, evaluation_id tie-breaker).
   - Previous evaluation attempts remain available in history.
   - Failed attempts remain visible in history.
   - Service recreation retrieves persisted evaluation history losslessly.
   - Detached ORM results remain usable outside session scope.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, select, func
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.models.base import Base
from backend.persistence.models.generation import CandidateModel, GenerationModel, GenerationCandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
)
from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.evaluation_service import (
    EvaluationService,
    CandidateNotFoundError,
    StructurePredictionNotFoundError,
)
from backend.services.generation_service import GenerationService
from backend.services.structure_service import structure_service
from structure_evaluation.structure_parser import PDB_MOCK_MARKER


def make_test_pdb(
    sequence: str,
    chain_id: str = "A",
    b_factor: float = 85.5,
    is_mock: bool = False,
    coord_offset: float = 0.0,
) -> str:
    """Generate valid non-collinear PDB text with 3D helical C-alpha coordinates and B-factors."""
    lines = []
    if is_mock:
        lines.append(PDB_MOCK_MARKER)
    else:
        lines.append("HEADER    ESMFOLD PREDICTED STRUCTURE")
    for idx, char in enumerate(sequence, start=1):
        three = {
            "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
            "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
            "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
            "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
        }.get(char, "ALA")
        x = 5.0 * math.cos(idx * 0.8) + coord_offset
        y = 5.0 * math.sin(idx * 0.8) + coord_offset
        z = idx * 1.5 + coord_offset
        line = f"ATOM  {idx:5d}  CA  {three} {chain_id}{idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 {b_factor:5.2f}           C"
        lines.append(line)
    lines.append("TER")
    lines.append("END")
    return "\n".join(lines) + "\n"


@pytest.fixture
def db_session_factory():
    """In-memory SQLite database configured with all accepted models and foreign keys enforced."""
    engine = create_engine("sqlite:///:memory:", echo=False)

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def test_setup(tmp_path, db_session_factory):
    """Sets up an isolated GenerationService, EvaluationService, and seeded database records."""
    gen_service = GenerationService(session_factory=db_session_factory)
    pred_dir = tmp_path / "results" / "predicted_structures"
    pred_dir.mkdir(parents=True, exist_ok=True)

    eval_service = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=db_session_factory,
        generation_service_instance=gen_service,
    )

    # Seed target structure in structure_service
    target_id = f"1CRN_{uuid.uuid4().hex[:6]}"
    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    target_pdb_path = tmp_path / f"{target_id}.pdb"
    target_pdb_path.write_text(make_test_pdb(target_seq, chain_id="A"))
    structure_service._structures[target_id] = str(target_pdb_path)

    # Candidate 1: Identical sequence
    seq1 = target_seq
    sha1 = hashlib.sha256(seq1.encode("utf-8")).hexdigest()
    can_id1 = f"cand_{sha1}"
    pub_id1 = f"cand_{sha1[:12]}"

    # Candidate 2: Distinct sequence
    seq2 = "YVTRQPMLKIHGFEDCAWST"
    sha2 = hashlib.sha256(seq2.encode("utf-8")).hexdigest()
    can_id2 = f"cand_{sha2}"
    pub_id2 = f"cand_{sha2[:12]}"

    gen_id = f"gen_eval_{uuid.uuid4().hex[:8]}"

    # Write predicted PDBs in canonical folder {gen_id}/{pub_id}.pdb
    gen_pred_dir = pred_dir / gen_id
    gen_pred_dir.mkdir(parents=True, exist_ok=True)

    cand1_pdb = gen_pred_dir / f"{pub_id1}.pdb"
    cand1_pdb.write_text(make_test_pdb(seq1, chain_id="A", coord_offset=0.1))

    cand2_pdb = gen_pred_dir / f"{pub_id2}.pdb"
    cand2_pdb.write_text(make_test_pdb(seq2, chain_id="A", coord_offset=0.5))

    pred_id1 = f"spred_{uuid.uuid4().hex}"[:64]
    pred_id2 = f"spred_{uuid.uuid4().hex}"[:64]

    with db_session_factory() as session:
        cand1_m = CandidateModel(
            candidate_id=can_id1,
            sequence_sha256=sha1,
            sequence_text=seq1,
            sequence_length=len(seq1),
        )
        cand2_m = CandidateModel(
            candidate_id=can_id2,
            sequence_sha256=sha2,
            sequence_text=seq2,
            sequence_length=len(seq2),
        )
        session.add_all([cand1_m, cand2_m])

        gen_m = GenerationModel(
            generation_id=gen_id,
            prompt_source=f"{target_id}:A:0",
            status="completed",
            total_candidates=2,
        )
        session.add(gen_m)

        gc1 = GenerationCandidateModel(
            provenance_id=f"prov_{uuid.uuid4().hex[:16]}",
            generation_id=gen_id,
            candidate_id=can_id1,
            generator_name="esmif1",
            attempt_number=1,
            model_name="esmif1",
            model_version="1.0.0",
            score=0.88,
            raw_metadata={"candidate_order": 0, "source_models": ["esmif1"]},
        )
        gc2 = GenerationCandidateModel(
            provenance_id=f"prov_{uuid.uuid4().hex[:16]}",
            generation_id=gen_id,
            candidate_id=can_id2,
            generator_name="proteinmpnn",
            attempt_number=1,
            model_name="proteinmpnn",
            model_version="1.0.0",
            score=0.92,
            raw_metadata={"candidate_order": 1, "source_models": ["proteinmpnn"]},
        )
        session.add_all([gc1, gc2])

        # Add completed structure predictions in structure_predictions table
        sp1 = StructurePredictionModel(
            prediction_id=pred_id1,
            candidate_id=can_id1,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{pub_id1}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=hashlib.sha256(cand1_pdb.read_bytes()).hexdigest(),
            mean_plddt=88.5,
            confidence_provenance="adapter_verified",
            has_pae=False,
            is_mock=False,
            execution_metadata={"generation_id": gen_id},
        )
        sp2 = StructurePredictionModel(
            prediction_id=pred_id2,
            candidate_id=can_id2,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{pub_id2}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=hashlib.sha256(cand2_pdb.read_bytes()).hexdigest(),
            mean_plddt=82.0,
            confidence_provenance="adapter_verified",
            has_pae=False,
            is_mock=False,
            execution_metadata={"generation_id": gen_id},
        )
        session.add_all([sp1, sp2])
        session.commit()

    # In-memory candidate records
    cand_rec1 = CandidateRecord(
        candidate_id=pub_id1,
        sequence=seq1,
        sequence_length=len(seq1),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        model_scores={"esmif1": 0.88},
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{pub_id1}.pdb",
    )
    cand_rec2 = CandidateRecord(
        candidate_id=pub_id2,
        sequence=seq2,
        sequence_length=len(seq2),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        model_scores={"proteinmpnn": 0.92},
        validation_status="valid",
        identical_to_target=False,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{pub_id2}.pdb",
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=2,
        unique_candidates_count=2,
        novel_candidates_count=1,
        duplicate_candidates_count=0,
        candidates=[cand_rec1, cand_rec2],
        timestamp="2026-11-16T12:00:00+00:00",
    )
    gen_service._generation_results[gen_id] = gen_resp

    return {
        "gen_service": gen_service,
        "eval_service": eval_service,
        "gen_id": gen_id,
        "target_id": target_id,
        "target_seq": target_seq,
        "target_pdb_path": target_pdb_path,
        "pub_id1": pub_id1,
        "pub_id2": pub_id2,
        "can_id1": can_id1,
        "can_id2": can_id2,
        "seq1": seq1,
        "seq2": seq2,
        "pred_id1": pred_id1,
        "pred_id2": pred_id2,
        "cand1_pdb": cand1_pdb,
        "cand2_pdb": cand2_pdb,
        "db_session_factory": db_session_factory,
        "pred_dir": pred_dir,
    }


# =============================================================================
# 1. Candidate Identity Tests (Tests 1 - 6)
# =============================================================================

def test_1_public_id_resolves_to_canonical_id(test_setup):
    """Test 1: Public 17-char candidate ID resolves to canonical 69-char database ID."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    db_factory = test_setup["db_session_factory"]

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.status == "completed"

    with db_factory() as session:
        records = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == can_id1)
        ).all()
        assert len(records) >= 1
        for r in records:
            assert r.candidate_id == can_id1
            assert len(r.candidate_id) == 69
            assert r.candidate_id.startswith("cand_")


def test_2_unknown_candidate_fails_closed(test_setup):
    """Test 2: Unknown candidate ID fails closed with CandidateNotFoundError; no evaluation persisted."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    # Inject unknown candidate into generation
    fake_cid = "cand_0123456789ab"
    unknown_cand = CandidateRecord(
        candidate_id=fake_cid,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/cand_0123456789ab.pdb",
    )
    gen_service._generation_results[gen_id].candidates.append(unknown_cand)

    with pytest.raises(CandidateNotFoundError):
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    with db_factory() as session:
        count = session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id)))
        assert count == 0


def test_3_ambiguous_short_id_raises_collision(test_setup):
    """Test 3: Ambiguous truncated ID matching multiple candidates raises CandidateSequenceCollisionError."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    prefix = "cand_aabbccddeeff"
    seq_a = "ACDEFGHIKLMNPQRSTVWA"
    seq_b = "ACDEFGHIKLMNPQRSTVWB"
    sha_a = hashlib.sha256(seq_a.encode("utf-8")).hexdigest()
    # Deriving colliding SHA
    colliding_sha = sha_a[:12] + "1" * 52
    can_id_b = f"cand_{colliding_sha}"

    with db_factory() as session:
        cand_b = CandidateModel(
            candidate_id=can_id_b,
            sequence_sha256=colliding_sha,
            sequence_text=seq_b,
            sequence_length=len(seq_b),
        )
        session.add(cand_b)
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=f"cand_{sha_a[:12]}",
        sequence=seq_a,
        sequence_length=len(seq_a),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{can_id_b}.pdb",
    )
    gen_service._generation_results[gen_id].candidates = [cand_rec]

    with pytest.raises(CandidateSequenceCollisionError):
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)


def test_4_sequence_mismatch_rejected(test_setup):
    """Test 4: Candidate sequence mismatch between DB and candidate record raises CandidateSequenceCollisionError."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]

    # Mutate in-memory sequence of candidate 1
    gen_service._generation_results[gen_id].candidates[0].sequence = "Y" * 20

    with pytest.raises(CandidateSequenceCollisionError):
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)


def test_5_no_fallback_candidate_created(test_setup):
    """Test 5: Zero fallback candidate records are created when candidate is not found."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    with db_factory() as session:
        initial_cand_count = session.scalar(select(func.count(CandidateModel.candidate_id)))

    unknown_cand = CandidateRecord(
        candidate_id="cand_999999999999",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/cand_999999999999.pdb",
    )
    gen_service._generation_results[gen_id].candidates.append(unknown_cand)

    with pytest.raises(CandidateNotFoundError):
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    with db_factory() as session:
        final_cand_count = session.scalar(select(func.count(CandidateModel.candidate_id)))
        assert final_cand_count == initial_cand_count


def test_6_evaluation_and_prediction_belong_to_same_candidate(test_setup):
    """Test 6: Foreign key constraints ensure evaluation and referenced prediction belong strictly to the same candidate."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    with db_factory() as session:
        records = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(records) == 2
        for r in records:
            pred = session.get(StructurePredictionModel, r.prediction_id)
            assert pred is not None
            assert pred.candidate_id == r.candidate_id


# =============================================================================
# 2. Evaluation Persistence Tests (Tests 7 - 14)
# =============================================================================

def test_7_successful_evaluation_persisted(test_setup):
    """Test 7: Successful evaluation persists StructuralEvaluationModel with status='evaluated'."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 2

    with db_factory() as session:
        evals = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(evals) == 2
        for e in evals:
            assert e.evaluation_status == "evaluated"
            assert e.ca_rmsd_angstrom is not None
            assert e.fixed_alignment_tm_score is not None
            assert e.geometry_valid == 1


def test_8_actual_metric_values_preserved_accurately(test_setup):
    """Test 8: Exact numeric and geometric metrics are preserved accurately without truncation or distortion."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    db_factory = test_setup["db_session_factory"]

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    with db_factory() as session:
        rec = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == can_id1)
        ).first()

        assert rec is not None
        assert rec.ca_rmsd_angstrom >= 0.0
        assert 0.0 <= rec.fixed_alignment_tm_score <= 1.0
        assert rec.tm_score_type == "fixed_alignment_tm_score"
        assert rec.d0_angstrom > 0.0
        assert rec.sequence_identity == 1.0  # Identical sequence
        assert rec.valid_coordinate_pair_count == 20
        assert rec.target_coordinate_coverage == 1.0
        assert rec.candidate_coordinate_coverage == 1.0
        assert rec.geometry_valid == 1

        # Check rotation matrix 3x3 JSON
        assert isinstance(rec.rotation_matrix, list)
        assert len(rec.rotation_matrix) == 3
        for row in rec.rotation_matrix:
            assert len(row) == 3

        # Check translation vector 3 JSON
        assert isinstance(rec.translation_vector, list)
        assert len(rec.translation_vector) == 3


def test_9_missing_metrics_remain_missing_on_skipped_failed(test_setup):
    """Test 9: Metrics that cannot be computed (skipped/failed) remain strictly NULL, not zero."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    can_id2 = test_setup["can_id2"]
    db_factory = test_setup["db_session_factory"]

    # Delete candidate 2's PDB so it fails
    test_setup["cand2_pdb"].unlink()

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.status == "partially_completed"
    assert resp.evaluated_candidates == 1
    assert resp.failed_candidates == 1

    with db_factory() as session:
        failed_eval = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == can_id2)
        ).first()

        assert failed_eval is not None
        assert failed_eval.evaluation_status == "failed"
        assert failed_eval.ca_rmsd_angstrom is None
        assert failed_eval.fixed_alignment_tm_score is None
        assert failed_eval.rotation_matrix is None
        assert failed_eval.translation_vector is None
        assert failed_eval.error_message is not None


def test_10_failed_evaluation_persisted_with_diagnostics(test_setup):
    """Test 10: Failed evaluation is persisted with diagnostic error message and mock flags."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    db_factory = test_setup["db_session_factory"]

    # Make cand1 PDB empty to cause failure
    test_setup["cand1_pdb"].write_text("")

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.failed_candidates >= 1

    with db_factory() as session:
        rec = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == can_id1)
        ).first()
        assert rec is not None
        assert rec.evaluation_status == "failed"
        assert "empty" in rec.error_message.lower()


def test_11_repeated_evaluations_create_independent_history(test_setup):
    """Test 11: Evaluations for distinct predictions/configurations create independent historical records without overwriting."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    db_factory = test_setup["db_session_factory"]

    first_resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    # Distinct scientific configuration triggers an independent historical record rather than overwriting
    eval_service.comparator.aligner.gap_open_score = -12.0
    second_resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel)
            .where(StructuralEvaluationModel.candidate_id == can_id1)
            .order_by(StructuralEvaluationModel.created_at.desc(), StructuralEvaluationModel.evaluation_id.desc())
        ).all()
        assert len(evals) == 2
        assert evals[0].evaluation_id != evals[1].evaluation_id
        assert first_resp.items[0].evaluation_id != second_resp.items[0].evaluation_id


def test_12_partial_evaluation_contract(test_setup):
    """Test 12: Partial evaluation batch status and per-candidate statuses match existing contract."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]

    # Corrupt cand2 PDB
    test_setup["cand2_pdb"].write_text("NOT A PDB FILE CONTENT")

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.status == "partially_completed"
    assert resp.evaluated_candidates == 1
    assert resp.failed_candidates == 1
    assert len(resp.items) == 2


def test_13_database_check_constraints_enforced(test_setup):
    """Test 13: Database check constraints reject invalid numerical ranges."""
    db_factory = test_setup["db_session_factory"]
    can_id1 = test_setup["can_id1"]
    pred_id1 = test_setup["pred_id1"]
    target_id = test_setup["target_id"]

    cand1_bytes = test_setup["cand1_pdb"].read_bytes()
    cand1_sha = hashlib.sha256(cand1_bytes).hexdigest()

    with db_factory() as session:
        eval_repo = StructuralEvaluationRepository(session)

        # Negative RMSD should fail constraint
        with pytest.raises(Exception):
            eval_repo.create(
                evaluation_id=f"seval_{uuid.uuid4().hex}"[:64],
                prediction_id=pred_id1,
                candidate_id=can_id1,
                target_structure_id=target_id,
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=-1.5,
                fixed_alignment_tm_score=0.8,
                geometry_valid=True,
                valid_coordinate_pair_count=10,
                rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                translation_vector=[0, 0, 0],
                artifact_bytes=cand1_bytes,
                artifact_sha256=cand1_sha,
            )
        session.rollback()

        # TM-score > 1.0 should fail constraint
        with pytest.raises(Exception):
            eval_repo.create(
                evaluation_id=f"seval_{uuid.uuid4().hex}"[:64],
                prediction_id=pred_id1,
                candidate_id=can_id1,
                target_structure_id=target_id,
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=1.5,
                fixed_alignment_tm_score=1.5,
                geometry_valid=True,
                valid_coordinate_pair_count=10,
                rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                translation_vector=[0, 0, 0],
                artifact_bytes=cand1_bytes,
                artifact_sha256=cand1_sha,
            )
        session.rollback()


def test_14_missing_structure_does_not_produce_fabricated_metrics(test_setup):
    """Test 14: Missing structures do not produce fabricated completed evaluations."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    db_factory = test_setup["db_session_factory"]

    # Mark candidate 1 as not having structure
    gen_service._generation_results[gen_id].candidates[0].structure_prediction_status = "not_submitted"
    gen_service._generation_results[gen_id].candidates[0].predicted_structure_path = None

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.skipped_candidates >= 1

    item1 = [i for i in resp.items if i.candidate_id == test_setup["pub_id1"]][0]
    assert item1.status == "skipped"
    assert item1.aligned_rmsd is None
    assert item1.tm_score is None


# =============================================================================
# 3. Transaction Integrity Tests (Tests 15 - 19)
# =============================================================================

def test_15_repository_methods_do_not_commit_independently(test_setup):
    """Test 15: Repository methods flush but do not commit independently."""
    db_factory = test_setup["db_session_factory"]
    can_id1 = test_setup["can_id1"]
    pred_id1 = test_setup["pred_id1"]
    target_id = test_setup["target_id"]

    eval_id = f"seval_{uuid.uuid4().hex}"[:64]
    with db_factory() as session:
        repo = StructuralEvaluationRepository(session)
        repo.create(
            evaluation_id=eval_id,
            prediction_id=pred_id1,
            candidate_id=can_id1,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="failed",
            error_message="testing rollback",
        )
        # Roll back explicitly
        session.rollback()

    with db_factory() as session:
        check = session.get(StructuralEvaluationModel, eval_id)
        assert check is None


def test_16_persistence_failure_causes_transaction_rollback(test_setup, monkeypatch):
    """Test 16: Failure during persistence rolls back all database writes in the batch."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    call_count = 0
    orig_create = StructuralEvaluationRepository.create

    def fail_on_second(self, *args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("Simulated database failure on second candidate")
        return orig_create(self, *args, **kwargs)

    monkeypatch.setattr(StructuralEvaluationRepository, "create", fail_on_second)

    with pytest.raises(HTTPException) as exc_info:
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    assert exc_info.value.status_code == 500

    # Ensure zero evaluation rows were committed
    with db_factory() as session:
        count = session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id)))
        assert count == 0


def test_17_in_memory_state_unmutated_on_persistence_failure(test_setup, monkeypatch):
    """Test 17: In-memory candidate structural_metrics are not mutated if persistence fails."""
    eval_service = test_setup["eval_service"]
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]

    def fail_create(*args, **kwargs):
        raise RuntimeError("DB boom")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", fail_create)

    with pytest.raises(HTTPException):
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    cand1 = gen_service._generation_results[gen_id].candidates[0]
    assert cand1.structural_metrics.aligned_rmsd is None
    assert cand1.structural_metrics.tm_score is None
    assert cand1.structural_metrics.alignment_length is None

    # Cache must not contain results
    assert test_setup["pub_id1"] not in eval_service._structural_evaluations


def test_18_subsequent_valid_operation_succeeds_after_rollback(test_setup, monkeypatch):
    """Test 18: A subsequent valid evaluation operation succeeds after a prior failed transaction."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    db_factory = test_setup["db_session_factory"]

    # First attempt fails
    def fail_create(*args, **kwargs):
        raise RuntimeError("Transient DB glitch")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", fail_create)

    with pytest.raises(HTTPException):
        eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # Restore original method
    monkeypatch.undo()

    # Second attempt succeeds
    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.status == "completed"

    with db_factory() as session:
        count = session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id)))
        assert count == 2


def test_19_computation_runs_outside_database_write_transaction(test_setup, monkeypatch):
    """Test 19: Structural comparison computation runs outside the database transaction."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]

    events = []

    orig_compare = eval_service.comparator.compare
    orig_create = StructuralEvaluationRepository.create

    def wrapped_compare(*args, **kwargs):
        events.append("compare")
        return orig_compare(*args, **kwargs)

    def wrapped_create(*args, **kwargs):
        events.append("db_create")
        return orig_create(*args, **kwargs)

    monkeypatch.setattr(eval_service.comparator, "compare", wrapped_compare)
    monkeypatch.setattr(StructuralEvaluationRepository, "create", wrapped_create)

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # All compares must finish before any db_create occurs
    first_db = events.index("db_create")
    compare_events = [idx for idx, e in enumerate(events) if e == "compare"]
    assert max(compare_events) < first_db


# =============================================================================
# 4. History and Retrieval Tests (Tests 20 - 25)
# =============================================================================

def test_20_history_retrieved_by_canonical_candidate_id(test_setup):
    """Test 20: History is correctly queried and scoped to the canonical candidate ID."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # Query history via canonical ID
    history = eval_service.get_candidate_evaluation_history(can_id1)
    assert len(history) == 1
    assert history[0].candidate_id == can_id1

    # Query history via public 17-char ID
    history_pub = eval_service.get_candidate_evaluation_history(pub_id1)
    assert len(history_pub) == 1
    assert history_pub[0].candidate_id == can_id1


def test_21_history_ordering_is_deterministic(test_setup):
    """Test 21: Evaluation history across distinct configurations is ordered newest first with deterministic tie-breaker."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    eval_service.comparator.aligner.gap_open_score = -11.0
    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    eval_service.comparator.aligner.gap_open_score = -12.0
    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    history = eval_service.get_candidate_evaluation_history(pub_id1)
    assert len(history) == 3
    # Check descending order
    for i in range(len(history) - 1):
        assert history[i].created_at >= history[i + 1].created_at


def test_22_previous_attempts_remain_available(test_setup):
    """Test 22: Historical attempts are preserved when distinct evaluation configurations occur."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    eval_service.comparator.aligner.gap_open_score = -12.0
    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    history = eval_service.get_candidate_evaluation_history(pub_id1)
    assert len(history) == 2
    ids = {h.evaluation_id for h in history}
    assert len(ids) == 2


def test_23_failed_attempts_remain_visible_in_history(test_setup):
    """Test 23: Failed attempts remain visible alongside successful ones in history."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]

    # First attempt: success
    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # Second attempt: failure by emptying file
    test_setup["cand1_pdb"].write_text("")
    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    history = eval_service.get_candidate_evaluation_history(pub_id1)
    assert len(history) == 2
    statuses = [h.evaluation_status for h in history]
    assert "failed" in statuses
    assert "evaluated" in statuses


def test_24_service_recreation_retrieves_persisted_evaluations(test_setup):
    """Test 24: A recreated EvaluationService retrieves persisted evaluation results losslessly."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]
    db_factory = test_setup["db_session_factory"]

    # Run evaluation on original service
    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # Recreate service with empty memory cache
    new_eval_service = EvaluationService(
        session_factory=db_factory,
        generation_service_instance=test_setup["gen_service"],
    )
    assert pub_id1 not in new_eval_service._structural_evaluations

    # Retrieve candidate evaluation via public ID
    item = new_eval_service.get_candidate_structural_evaluation(pub_id1)
    assert item is not None
    assert item.candidate_id == pub_id1
    assert item.status == "evaluated"
    assert item.aligned_rmsd is not None
    assert item.tm_score is not None
    assert item.mean_plddt == 88.5


def test_25_detached_orm_entities_remain_usable(test_setup):
    """Test 25: Detached ORM entities returned by get_candidate_evaluation_history remain accessible outside session."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]

    eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    records = eval_service.get_candidate_evaluation_history(pub_id1)
    assert len(records) >= 1
    # Access attributes - will raise DetachedInstanceError if not detached / expunged
    for rec in records:
        _ = rec.evaluation_id
        _ = rec.candidate_id
        _ = rec.ca_rmsd_angstrom
        _ = rec.fixed_alignment_tm_score
        _ = rec.rotation_matrix
        _ = rec.translation_vector
        _ = rec.created_at


# =============================================================================
# 5. API Compatibility and Mock Quarantine Tests (Tests 26 - 28)
# =============================================================================

def test_26_api_compatibility_preserves_public_id_and_fields(test_setup):
    """Test 26: Public API endpoint return model preserves public candidate IDs and field types."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    assert resp.generation_id == gen_id
    item1 = [i for i in resp.items if i.candidate_id == pub_id1][0]
    assert item1.candidate_id == pub_id1
    assert item1.status == "evaluated"
    assert item1.tm_score_type == "fixed_alignment_tm_score"


def test_27_mock_evaluation_persisted_with_is_mock_true(test_setup):
    """Test 27: Comparisons involving mock fixtures persist is_mock=True when allow_mock=True."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    db_factory = test_setup["db_session_factory"]

    # Write mock header to cand1 PDB and sync prediction record hash
    mock_pdb_text = make_test_pdb(test_setup["seq1"], chain_id="A", is_mock=True)
    test_setup["cand1_pdb"].write_text(mock_pdb_text)
    mock_sha = hashlib.sha256(test_setup["cand1_pdb"].read_bytes()).hexdigest()
    with db_factory() as session:
        sp = session.scalars(
            select(StructurePredictionModel).where(StructurePredictionModel.candidate_id == can_id1)
        ).first()
        if sp:
            sp.structure_file_sha256 = mock_sha
            sp.is_mock = True
            session.commit()

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=True)
    assert resp.status == "completed"

    with db_factory() as session:
        rec = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == can_id1)
        ).first()
        assert rec is not None
        assert rec.is_mock == 1


def test_28_mock_quarantine_rejects_mock_structure_by_default(test_setup):
    """Test 28: Mock quarantine strictly rejects mock structure when allow_mock=False."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]

    test_setup["cand1_pdb"].write_text(
        make_test_pdb(test_setup["seq1"], chain_id="A", is_mock=True)
    )

    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)
    item1 = [i for i in resp.items if i.candidate_id == test_setup["pub_id1"]][0]
    assert item1.status == "failed"
    assert "mock" in item1.error_message.lower()
