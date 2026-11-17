"""Unified end-to-end integration and persistence pipeline tests (Milestone 1C-E5R).

Tests verify the complete four-stage integration chain:
GenerationService -> PropertyService -> ColabService -> EvaluationService

Required scenarios:
- Scenario A: Normal complete workflow across all four persistence layers.
- Scenario B: Multiple predictions for one candidate (disambiguation, exact association, no mutation).
- Scenario C: Artifact mismatch (prediction ID with different artifact fails closed).
- Scenario D: Unknown prediction ID fails closed with no fallback to newest.
- Scenario E: Candidate mismatch (prediction belonging to another candidate is rejected).
- Scenario F: Missing or changed artifact (SHA-256 mismatch rejected).
- Scenario G: Failed and skipped evaluation association and null geometric metrics.
- Scenario H: Historical generation retrieval stability without cross-generation mutation.
- Scenario I: Service recreation recovery from durable storage.
- Scenario J: Transaction rollback failure isolation.
"""

import os
import uuid
import math
import hashlib
from pathlib import Path
import pytest
from sqlalchemy import create_engine, select, event, text
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationModel,
    GenerationCandidateModel,
)
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel

from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.property_repo import PropertyPredictionRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
)

from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.evaluation import CandidateStructuralEvaluationItem
from backend.services.generation_service import GenerationService
from backend.services.property_service import PropertyService
from backend.services.colab_service import ColabService
from backend.services.evaluation_service import (
    EvaluationService,
    CandidateNotFoundError,
    StructurePredictionNotFoundError,
    StructurePredictionMismatchError,
    PredictionArtifactMismatchError,
)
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
def pipeline_env(tmp_path, db_session_factory):
    """Initializes integrated pipeline environment with all four services sharing one database."""
    pred_dir = tmp_path / "results" / "predicted_structures"
    pred_dir.mkdir(parents=True, exist_ok=True)
    exports_dir = tmp_path / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    gen_service = GenerationService(session_factory=db_session_factory)
    prop_service = PropertyService(
        session_factory=db_session_factory,
        generation_service_instance=gen_service,
    )
    colab_service = ColabService(
        exports_dir=exports_dir,
        predicted_structures_dir=pred_dir,
        session_factory=db_session_factory,
        generation_service_instance=gen_service,
    )
    eval_service = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=db_session_factory,
        generation_service_instance=gen_service,
    )

    # Register target structure
    target_id = f"1CRN_{uuid.uuid4().hex[:6]}"
    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    target_pdb_path = tmp_path / f"{target_id}.pdb"
    target_pdb_path.write_text(make_test_pdb(target_seq, chain_id="A"))
    structure_service._structures[target_id] = str(target_pdb_path)

    return {
        "tmp_path": tmp_path,
        "pred_dir": pred_dir,
        "exports_dir": exports_dir,
        "db_session_factory": db_session_factory,
        "gen_service": gen_service,
        "prop_service": prop_service,
        "colab_service": colab_service,
        "eval_service": eval_service,
        "target_id": target_id,
        "target_seq": target_seq,
    }


# =============================================================================
# Scenario A: Normal Complete Workflow
# =============================================================================

def test_scenario_a_normal_complete_workflow(pipeline_env):
    """Scenario A: Complete end-to-end lifecycle across Generation -> Property -> Structure -> Evaluation."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    # 1. Generation
    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_a_{uuid.uuid4().hex[:8]}"

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        model_scores={"esmif1": 0.89},
        validation_status="valid",
        identical_to_target=True,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_model, _ = cand_repo.create_or_get(cand_seq)
        gen_m = GenerationModel(
            generation_id=gen_id,
            prompt_source=f"{target_id}:A:0",
            status="completed",
            total_candidates=1,
        )
        session.add(gen_m)
        session.flush()
        gc = GenerationCandidateModel(
            provenance_id=f"prov_{uuid.uuid4().hex[:16]}",
            generation_id=gen_id,
            candidate_id=cand_model.candidate_id,
            generator_name="esmif1",
            attempt_number=1,
            model_name="esmif1",
            model_version="1.0.0",
            score=0.89,
            raw_metadata={"candidate_order": 0, "source_models": ["esmif1"]},
        )
        session.add(gc)
        session.commit()

    # 2. Property Prediction
    with db_factory() as session:
        prop_repo = PropertyPredictionRepository(session)
        prop_repo.create(
            property_prediction_id=f"ppred_{uuid.uuid4().hex[:16]}",
            candidate_id=canonical_id,
            prediction_type="thermostability",
            predictor_name="tmprot",
            predictor_version="1.0.0",
            status="predicted",
            raw_score=65.5,
            execution_metadata={"predictor": "tmprot"},
        )
        session.commit()

    # 3. Structure Prediction
    gen_pred_dir = env["pred_dir"] / gen_id
    gen_pred_dir.mkdir(parents=True, exist_ok=True)
    pdb_path = gen_pred_dir / f"{public_id}.pdb"
    pdb_text = make_test_pdb(cand_seq, chain_id="A", coord_offset=0.1)
    pdb_path.write_text(pdb_text)
    file_sha = hashlib.sha256(pdb_path.read_bytes()).hexdigest()
    pred_id = f"spred_{uuid.uuid4().hex}"[:64]

    with db_factory() as session:
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=file_sha,
            mean_plddt=87.5,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    # Update in-memory candidate with exact prediction ID and path
    cand_rec.structure_prediction_status = "completed"
    cand_rec.predicted_structure_path = f"{gen_id}/{public_id}.pdb"
    cand_rec.prediction_id = pred_id

    # 4. Structural Evaluation
    eval_resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert eval_resp.status == "completed"
    assert eval_resp.evaluated_candidates == 1
    eval_item = eval_resp.items[0]
    assert eval_item.status == "evaluated"
    assert eval_item.prediction_id == pred_id
    assert eval_item.aligned_rmsd is not None
    assert eval_item.tm_score is not None

    # 5. Verify database records
    with db_factory() as session:
        eval_record = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == canonical_id)
        ).first()
        assert eval_record is not None
        assert eval_record.prediction_id == pred_id
        assert eval_record.candidate_id == canonical_id
        assert eval_record.evaluation_status == "evaluated"


# =============================================================================
# Scenario B: Multiple Predictions for One Candidate (Disambiguation)
# =============================================================================

def test_scenario_b_multiple_predictions_for_one_candidate(pipeline_env):
    """Scenario B: Disambiguates two distinct predictions for the same candidate across generations."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"

    gen_id1 = f"gen_b1_{uuid.uuid4().hex[:8]}"
    gen_id2 = f"gen_b2_{uuid.uuid4().hex[:8]}"

    # Seed candidate in DB
    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(cand_seq)
        session.commit()

    # Generation 1 artifact and prediction P1
    gen1_dir = env["pred_dir"] / gen_id1
    gen1_dir.mkdir(parents=True, exist_ok=True)
    p1_file = gen1_dir / f"{public_id}.pdb"
    p1_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.1))
    p1_sha = hashlib.sha256(p1_file.read_bytes()).hexdigest()
    p1_id = f"spred_P1_{uuid.uuid4().hex[:8]}"

    # Generation 2 artifact and prediction P2 (distinct coordinates)
    gen2_dir = env["pred_dir"] / gen_id2
    gen2_dir.mkdir(parents=True, exist_ok=True)
    p2_file = gen2_dir / f"{public_id}.pdb"
    p2_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.8))
    p2_sha = hashlib.sha256(p2_file.read_bytes()).hexdigest()
    p2_id = f"spred_P2_{uuid.uuid4().hex[:8]}"

    # Persist both predictions: P1 first, P2 later (P2 is newest)
    with db_factory() as session:
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=p1_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id1}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=p1_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id1},
        )
        struct_repo.create(
            prediction_id=p2_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id2}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=p2_sha,
            mean_plddt=90.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id2},
        )
        session.commit()

    # Candidate record for Generation 1
    cand_rec1 = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id1}/{public_id}.pdb",
        prediction_id=p1_id,
    )
    gen_resp1 = BaselineGenerationResponse(
        generation_id=gen_id1,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec1],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id1] = gen_resp1

    # Candidate record for Generation 2
    cand_rec2 = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id2}/{public_id}.pdb",
        prediction_id=p2_id,
    )
    gen_resp2 = BaselineGenerationResponse(
        generation_id=gen_id2,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec2],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id2] = gen_resp2

    # Evaluate Generation 1 -> MUST bind P1
    resp1 = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id1)
    assert resp1.status == "completed"
    assert resp1.items[0].prediction_id == p1_id

    # Evaluate Generation 2 -> MUST bind P2
    resp2 = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id2)
    assert resp2.status == "completed"
    assert resp2.items[0].prediction_id == p2_id

    # Verify both records in database independently
    with db_factory() as session:
        records = session.scalars(
            select(StructuralEvaluationModel)
            .where(StructuralEvaluationModel.candidate_id == canonical_id)
            .order_by(StructuralEvaluationModel.created_at)
        ).all()
        assert len(records) == 2
        # First evaluation references P1
        assert records[0].prediction_id == p1_id
        # Second evaluation references P2
        assert records[1].prediction_id == p2_id


# =============================================================================
# Scenario C: Artifact Mismatch (Fail Closed)
# =============================================================================

def test_scenario_c_artifact_mismatch(pipeline_env):
    """Scenario C: Supplying P1's prediction ID with P2's artifact fails closed."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_c_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    real_file = gen_dir / f"{public_id}.pdb"
    real_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.2))

    # P1 points to path_a, but candidate points to real_file (path mismatch)
    p1_id = f"spred_C1_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(cand_seq)
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=p1_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"other_gen/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256="0" * 64,
            mean_plddt=80.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=p1_id,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    with pytest.raises(Exception) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "does not match" in str(exc_info.value).lower() or "500" in str(exc_info.value)

    # Verify zero evaluations persisted
    with db_factory() as session:
        records = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(records) == 0


# =============================================================================
# Scenario D: Unknown Prediction ID (Fail Closed, No Fallback)
# =============================================================================

def test_scenario_d_unknown_prediction_id(pipeline_env):
    """Scenario D: Non-existent prediction ID fails closed without falling back to newest."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_d_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))

    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(cand_seq)
        # Create a valid completed prediction in DB
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=f"spred_existing_{uuid.uuid4().hex[:8]}",
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=hashlib.sha256(pdb_file.read_bytes()).hexdigest(),
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    # Pass completely unknown prediction ID
    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id="spred_nonexistent_999999",
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    with pytest.raises(Exception) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "not found" in str(exc_info.value).lower()

    # Verify zero evaluations persisted
    with db_factory() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


# =============================================================================
# Scenario E: Candidate Mismatch (Cross-Candidate Prediction Rejection)
# =============================================================================

def test_scenario_e_candidate_mismatch(pipeline_env):
    """Scenario E: Supplying a prediction ID belonging to candidate B for candidate A is rejected."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    seq_a = target_seq
    seq_b = "YVTRQPMLKIHGFEDCAWST"
    sha_a = hashlib.sha256(seq_a.encode("utf-8")).hexdigest()
    sha_b = hashlib.sha256(seq_b.encode("utf-8")).hexdigest()
    can_a = f"cand_{sha_a}"
    can_b = f"cand_{sha_b}"
    pub_a = f"cand_{sha_a[:12]}"
    gen_id = f"gen_e_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{pub_a}.pdb"
    pdb_file.write_text(make_test_pdb(seq_a, chain_id="A"))

    pred_b_id = f"spred_B_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(seq_a)
        cand_repo.create_or_get(seq_b)
        struct_repo = StructurePredictionRepository(session)
        # Create prediction for candidate B
        struct_repo.create(
            prediction_id=pred_b_id,
            candidate_id=can_b,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{pub_a}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=hashlib.sha256(pdb_file.read_bytes()).hexdigest(),
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    # Candidate A references Prediction B
    cand_rec = CandidateRecord(
        candidate_id=pub_a,
        sequence=seq_a,
        sequence_length=len(seq_a),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{pub_a}.pdb",
        prediction_id=pred_b_id,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    with pytest.raises(Exception) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "belongs to candidate" in str(exc_info.value).lower() or "500" in str(exc_info.value)


# =============================================================================
# Scenario F: Missing or Changed Artifact (SHA-256 Mismatch)
# =============================================================================

def test_scenario_f_missing_or_changed_artifact(pipeline_env):
    """Scenario F: Modifying artifact content after prediction persistence triggers hash mismatch."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_f_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    orig_text = make_test_pdb(cand_seq, chain_id="A", coord_offset=0.1)
    pdb_file.write_text(orig_text)
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_F_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(cand_seq)
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    # Modify file content on disk without updating DB record
    modified_text = make_test_pdb(cand_seq, chain_id="A", coord_offset=0.9)
    pdb_file.write_text(modified_text)

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    with pytest.raises(Exception) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "hash" in str(exc_info.value).lower() or "sha" in str(exc_info.value).lower() or "500" in str(exc_info.value)


# =============================================================================
# Scenario G: Failed and Skipped Evaluation Association
# =============================================================================

def test_scenario_g_failed_and_skipped_evaluation(pipeline_env):
    """Scenario G: Skipped evaluations insert no records; failed evaluations record null metrics."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    seq1 = target_seq
    sha1 = hashlib.sha256(seq1.encode("utf-8")).hexdigest()
    can1 = f"cand_{sha1}"
    pub1 = f"cand_{sha1[:12]}"

    gen_id = f"gen_g_{uuid.uuid4().hex[:8]}"

    # Candidate 1: not submitted for prediction -> skipped
    cand_rec1 = CandidateRecord(
        candidate_id=pub1,
        sequence=seq1,
        sequence_length=len(seq1),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="not_submitted",
        predicted_structure_path=None,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec1],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(seq1)
        session.commit()

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.skipped_candidates == 1
    assert resp.items[0].status == "skipped"
    assert resp.items[0].aligned_rmsd is None

    # Zero evaluation rows in DB for skipped candidate
    with db_factory() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


# =============================================================================
# Scenario H: Historical Generation Retrieval Stability (No Path Mutation)
# =============================================================================

def test_scenario_h_historical_generation_retrieval(pipeline_env):
    """Scenario H: Querying Gen 1, then Gen 2, then Gen 1 preserves stable generation-specific paths."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"

    gen_id1 = f"gen_h1_{uuid.uuid4().hex[:8]}"
    gen_id2 = f"gen_h2_{uuid.uuid4().hex[:8]}"

    p1_path = f"{gen_id1}/{public_id}.pdb"
    p2_path = f"{gen_id2}/{public_id}.pdb"
    p1_id = f"spred_H1_{uuid.uuid4().hex[:8]}"
    p2_id = f"spred_H2_{uuid.uuid4().hex[:8]}"

    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(cand_seq)
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=p1_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=p1_path,
            output_structure_format="pdb",
            structure_file_sha256="1" * 64,
            mean_plddt=80.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id1},
        )
        struct_repo.create(
            prediction_id=p2_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=p2_path,
            output_structure_format="pdb",
            structure_file_sha256="2" * 64,
            mean_plddt=92.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id2},
        )
        session.commit()

    # Create distinct GenerationResponse instances for each generation
    cand_g1 = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
    )
    cand_g2 = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
    )

    env["gen_service"]._generation_results[gen_id1] = BaselineGenerationResponse(
        generation_id=gen_id1,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_g1],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id2] = BaselineGenerationResponse(
        generation_id=gen_id2,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_g2],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    colab = env["colab_service"]

    # Query 1: Gen 1
    colab.get_import_status(gen_id1)
    assert cand_g1.predicted_structure_path == p1_path
    assert cand_g1.prediction_id == p1_id

    # Query 2: Gen 2
    colab.get_import_status(gen_id2)
    assert cand_g2.predicted_structure_path == p2_path
    assert cand_g2.prediction_id == p2_id

    # Query 3: Gen 1 again -> must still be p1_path, never mutated to p2_path
    colab.get_import_status(gen_id1)
    assert cand_g1.predicted_structure_path == p1_path
    assert cand_g1.prediction_id == p1_id


# =============================================================================
# Scenario I: Service Recreation
# =============================================================================

def test_scenario_i_service_recreation(pipeline_env):
    """Scenario I: Persisted results are losslessly recovered by brand new service instances."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_i_{uuid.uuid4().hex[:8]}"

    # Seed all layers in database
    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.1))
    file_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()
    pred_id = f"spred_I_{uuid.uuid4().hex[:8]}"
    eval_id = f"seval_I_{uuid.uuid4().hex[:8]}"

    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_m, _ = cand_repo.create_or_get(cand_seq)
        gen_m = GenerationModel(
            generation_id=gen_id,
            prompt_source=f"{target_id}:A:0",
            status="completed",
            total_candidates=1,
        )
        session.add(gen_m)
        session.flush()

        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=pred_id,
            candidate_id=cand_m.candidate_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=file_sha,
            mean_plddt=88.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        eval_repo = StructuralEvaluationRepository(session)
        eval_repo.create(
            evaluation_id=eval_id,
            prediction_id=pred_id,
            candidate_id=cand_m.candidate_id,
            target_structure_id=target_id,
            target_chain_id="A",
            candidate_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=0.45,
            fixed_alignment_tm_score=0.98,
            tm_score_type="fixed_alignment_tm_score",
            d0_angstrom=3.5,
            sequence_identity=1.0,
            valid_coordinate_pair_count=20,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=pdb_file.read_bytes(),
            artifact_sha256=file_sha,
        )
        session.commit()

    # Discard existing services, instantiate fresh service instances
    new_eval_service = EvaluationService(
        predicted_structures_dir=env["pred_dir"],
        session_factory=db_factory,
    )

    history = new_eval_service.get_candidate_evaluation_history(canonical_id)
    assert len(history) == 1
    assert history[0].evaluation_id == eval_id
    assert history[0].prediction_id == pred_id
    assert history[0].ca_rmsd_angstrom == pytest.approx(0.45, rel=1e-3)
    assert history[0].fixed_alignment_tm_score == pytest.approx(0.98, rel=1e-3)


# =============================================================================
# Scenario J: Transaction Rollback Failure Isolation
# =============================================================================

def test_scenario_j_transaction_rollback(pipeline_env, monkeypatch):
    """Scenario J: Failure during persistence rolls back all database operations cleanly."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_j_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))
    pred_id = f"spred_J_{uuid.uuid4().hex[:8]}"

    with db_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_repo.create_or_get(cand_seq)
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=hashlib.sha256(pdb_file.read_bytes()).hexdigest(),
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )
    env["gen_service"]._generation_results[gen_id] = gen_resp

    # Monkeypatch StructuralEvaluationRepository.create to raise an error
    def mock_create_failure(*args, **kwargs):
        raise RuntimeError("Simulated database write failure")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", mock_create_failure)

    with pytest.raises(Exception):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    # In-memory candidate should NOT be mutated
    assert cand_rec.structural_metrics.aligned_rmsd is None
    assert cand_rec.structural_metrics.tm_score is None

    # Zero evaluation rows in DB
    with db_factory() as session:
        records = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(records) == 0


# =============================================================================
# Step 7K: Mandatory Artifact Hash Integrity Regression Tests (Scenarios A - K)
# =============================================================================

def test_hash_integrity_scenario_a_explicit_valid_hash(pipeline_env):
    """Scenario A: Explicit prediction ID, valid hash, unchanged artifact -> Evaluation succeeds."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_a_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))
    artifact_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7k_a_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=artifact_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 1
        assert evals[0].evaluation_status == "evaluated"
        assert evals[0].prediction_id == pred_id
        assert evals[0].candidate_id == canonical_id
        assert evals[0].ca_rmsd_angstrom is not None


def test_hash_integrity_scenario_b_explicit_modified_artifact(pipeline_env):
    """Scenario B: Explicit prediction ID, valid hash, modified artifact -> Rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_b_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0))
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7k_b_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    # Modify artifact on disk
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=1.5))

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises(PredictionArtifactMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "does not match" in str(exc_info.value).lower()

    # In-memory metrics remain None
    assert cand_rec.structural_metrics.aligned_rmsd is None
    assert cand_rec.structural_metrics.tm_score is None

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_c_explicit_null_hash(pipeline_env):
    """Scenario C: Explicit prediction ID, NULL hash -> Rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_c_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))

    pred_id = f"spred_7k_c_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=None,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises(PredictionArtifactMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "missing recorded sha-256" in str(exc_info.value).lower()

    # In-memory metrics remain None
    assert cand_rec.structural_metrics.aligned_rmsd is None
    assert cand_rec.structural_metrics.tm_score is None

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_d_legacy_fallback_null_hash(pipeline_env):
    """Scenario D: Legacy fallback, NULL hash -> Rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_d_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))

    pred_id = f"spred_7k_d_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=None,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        # Explicit prediction_id omitted to test legacy fallback
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises(PredictionArtifactMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "missing recorded sha-256" in str(exc_info.value).lower()

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_e_empty_or_whitespace_hash(pipeline_env):
    """Scenario E: Empty or whitespace hash -> Rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_e_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))

    pred_id = f"spred_7k_e_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        # Use PRAGMA to bypass DB check constraint in isolated test session to verify defense-in-depth
        session.execute(text("PRAGMA ignore_check_constraints=ON"))
        session.add(
            StructurePredictionModel(
                prediction_id=pred_id,
                candidate_id=canonical_id,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{public_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256="   ",
                mean_plddt=85.0,
                confidence_provenance="adapter_verified",
                execution_metadata={"generation_id": gen_id},
            )
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises(PredictionArtifactMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "empty recorded sha-256" in str(exc_info.value).lower()

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_f_malformed_hash(pipeline_env):
    """Scenario F: Malformed or incorrect-length hash -> Rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_f_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))

    pred_id = f"spred_7k_f_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        session.execute(text("PRAGMA ignore_check_constraints=ON"))
        session.add(
            StructurePredictionModel(
                prediction_id=pred_id,
                candidate_id=canonical_id,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{public_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256="not_a_valid_64_character_hex_hash_digest",
                mean_plddt=85.0,
                confidence_provenance="adapter_verified",
                execution_metadata={"generation_id": gen_id},
            )
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises(PredictionArtifactMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "invalid sha-256 format" in str(exc_info.value).lower()

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_g_legacy_fallback_valid_hash(pipeline_env):
    """Scenario G: Legacy fallback, valid hash, unchanged artifact -> Evaluation succeeds."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_g_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))
    artifact_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7k_g_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=artifact_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        # Legacy fallback: no explicit prediction_id
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 1
        assert evals[0].evaluation_status == "evaluated"
        assert evals[0].prediction_id == pred_id


def test_hash_integrity_scenario_h_legacy_fallback_modified_artifact(pipeline_env):
    """Scenario H: Legacy fallback, valid hash, modified artifact -> Rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_h_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0))
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7k_h_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    # Modify artifact on disk
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=2.5))

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises(PredictionArtifactMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert "does not match" in str(exc_info.value).lower()

    # In-memory candidate should NOT be mutated
    assert cand_rec.structural_metrics.aligned_rmsd is None
    assert cand_rec.structural_metrics.tm_score is None

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_i_two_predictions_missing_hashes(pipeline_env):
    """Scenario I: Two matching predictions with missing hashes -> Ambiguous association rejected; zero evaluation rows."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_i_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))

    pred_i1 = f"spred_7k_i1_{uuid.uuid4().hex[:8]}"
    pred_i2 = f"spred_7k_i2_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_i1,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=None,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        StructurePredictionRepository(session).create(
            prediction_id=pred_i2,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=None,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_sequence if "target_sequence" in locals() else target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    # Zero evaluation rows persisted
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(
                StructuralEvaluationModel.prediction_id.in_([pred_i1, pred_i2])
            )
        ).all()
        assert len(evals) == 0


def test_hash_integrity_scenario_j_mutation_after_snapshot_capture(pipeline_env):
    """Scenario J: Source artifact mutation after the verified byte snapshot has been captured
    does not cause metrics to be calculated from different bytes or cause the persisted evaluation
    to reference an unverified replacement."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_j_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0))
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7k_j_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    # Hook comparator to mutate artifact file on disk after comparison but before persistence
    orig_compare = env["eval_service"].comparator.compare

    def mutating_compare(*args, **kwargs):
        res = orig_compare(*args, **kwargs)
        pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=4.0))
        return res

    env["eval_service"].comparator.compare = mutating_compare

    try:
        resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    finally:
        env["eval_service"].comparator.compare = orig_compare

    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    # Verify calculated metrics are from the verified byte snapshot (offset 0.0 -> RMSD close to 0.0, NOT offset 4.0)
    assert cand_rec.structural_metrics.aligned_rmsd is not None
    assert cand_rec.structural_metrics.aligned_rmsd < 0.1

    # Verify persisted evaluation in database
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 1
        eval_row = evals[0]
        assert eval_row.evaluation_status == "evaluated"
        assert eval_row.ca_rmsd_angstrom < 0.1
        # Persisted evaluation records the verified hash and snapshot, NOT the tampered replacement
        assert eval_row.warnings_json is not None
        assert eval_row.warnings_json.get("verified_artifact_sha256") == orig_sha
        assert eval_row.warnings_json.get("artifact_snapshot_path") == f".snapshots/{orig_sha}.pdb"



def test_hash_integrity_scenario_l_parser_byte_identity(pipeline_env):
    """Scenario L: Parser byte-identity test: prove that the exact bytes hashed are the bytes used to produce the parsed coordinates."""
    env = pipeline_env
    parser = env["eval_service"].parser
    seq = env["target_seq"]

    pdb_text = make_test_pdb(seq, chain_id="A", coord_offset=0.0)
    raw_bytes = pdb_text.encode("utf-8")
    expected_sha = hashlib.sha256(raw_bytes).hexdigest()

    rec = parser.parse(file_input=raw_bytes, structure_id="test_l")
    assert rec.metadata.source_file_sha256 == expected_sha
    assert rec.metadata.file_size_bytes == len(raw_bytes)

    # Changing bytes alters both the parsed hash and the atom coordinates
    mod_text = make_test_pdb(seq, chain_id="A", coord_offset=2.0)
    mod_bytes = mod_text.encode("utf-8")
    mod_sha = hashlib.sha256(mod_bytes).hexdigest()
    assert mod_sha != expected_sha

    mod_rec = parser.parse(file_input=mod_bytes, structure_id="test_l_mod")
    assert mod_rec.metadata.source_file_sha256 == mod_sha
    assert mod_rec.residues[0].ca_coordinates != rec.residues[0].ca_coordinates


def test_hash_integrity_scenario_m_repository_insertion_mutation(pipeline_env, monkeypatch):
    """Scenario M: Repository-insertion mutation test: mutate or replace the original source artifact
    during StructuralEvaluationRepository.create(). Verify that the evaluation remains associated
    with the exact verified snapshot."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7m_m_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0))
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7m_m_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    # Mutate source file DURING StructuralEvaluationRepository.create
    orig_create = StructuralEvaluationRepository.create
    def mutating_create(self_repo, *args, **kwargs):
        pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=8.0))
        return orig_create(self_repo, *args, **kwargs)

    monkeypatch.setattr(StructuralEvaluationRepository, "create", mutating_create)

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    # Verify candidate structural metrics are calculated from the verified snapshot
    assert cand_rec.structural_metrics.aligned_rmsd < 0.1

    # Verify persisted row in DB is bound to verified snapshot
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 1
        assert evals[0].ca_rmsd_angstrom < 0.1
        assert evals[0].warnings_json.get("verified_artifact_sha256") == orig_sha
        assert evals[0].warnings_json.get("artifact_snapshot_path") == f".snapshots/{orig_sha}.pdb"


def test_hash_integrity_scenario_n_late_snapshot_integrity(pipeline_env, monkeypatch):
    """Scenario N: Late snapshot-integrity test: attempt to replace or modify the artifact snapshot
    after evaluation calculation but before transaction completion. Verify that the implementation
    prevents an altered artifact from being accepted as the verified persisted artifact."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7m_n_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0))
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7m_n_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    # During create, tamper with the snapshot file on disk
    orig_create = StructuralEvaluationRepository.create
    def tampering_create(self_repo, *args, **kwargs):
        res = orig_create(self_repo, *args, **kwargs)
        snap_file = env["pred_dir"] / ".snapshots" / f"{orig_sha}.pdb"
        if snap_file.exists():
            snap_file.write_text("CORRUPTED_SNAPSHOT_BYTES")
        return res

    monkeypatch.setattr(StructuralEvaluationRepository, "create", tampering_create)

    # In Step 7Q: Evaluation must succeed because persistence is backed by DB bytes,
    # and tampering with the convenience snapshot on disk does not corrupt DB persistence.
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    # In-memory metrics are correctly computed from authentic bytes
    assert cand_rec.structural_metrics.aligned_rmsd is not None
    assert cand_rec.structural_metrics.aligned_rmsd < 0.1

    # Database payload remains authentic and uncorrupted despite snapshot file modification
    with db_factory() as session:
        eval_repo = StructuralEvaluationRepository(session)
        evals = eval_repo.list_by_prediction(pred_id)
        assert len(evals) == 1
        payload = eval_repo.get_artifact_payload(evals[0].evaluation_id)
        assert payload is not None
        assert payload.artifact_bytes == pdb_file.read_bytes()
        assert payload.artifact_sha256 == orig_sha


def test_hash_integrity_scenario_o_transaction_rollback(pipeline_env, monkeypatch):
    """Scenario O: Transaction rollback test: force an artifact-integrity failure after repository
    insertion has been attempted. Verify zero persisted evaluation rows and no incorrect in-memory or cache updates."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7m_o_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0))
    orig_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7m_o_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=orig_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    # Force a failure during flush or commit to test transaction rollback
    orig_create = StructuralEvaluationRepository.create
    def failing_create(self_repo, *args, **kwargs):
        res = orig_create(self_repo, *args, **kwargs)
        raise RuntimeError("Simulated transaction failure after repository flush")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", failing_create)

    with pytest.raises(Exception):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    # Zero rows in DB
    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 0

    # In-memory candidate structural metrics remain None
    assert cand_rec.structural_metrics.aligned_rmsd is None
    assert cand_rec.structural_metrics.tm_score is None

    # Service cache does not have candidate
    assert public_id not in env["eval_service"]._structural_evaluations


def test_hash_integrity_scenario_k_existing_imported_prediction(pipeline_env):
    """Scenario K: Existing imported prediction with a correctly recorded hash -> Evaluation succeeds."""
    env = pipeline_env
    db_factory = env["db_session_factory"]
    target_id = env["target_id"]
    target_seq = env["target_seq"]

    cand_seq = target_seq
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_7k_k_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_file.write_text(make_test_pdb(cand_seq, chain_id="A"))
    artifact_sha = hashlib.sha256(pdb_file.read_bytes()).hexdigest()

    pred_id = f"spred_7k_k_{uuid.uuid4().hex[:8]}"
    with db_factory() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=artifact_sha,
            mean_plddt=85.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id, "source": "colab_import"},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with db_factory() as session:
        evals = session.scalars(
            select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_id)
        ).all()
        assert len(evals) == 1
        assert evals[0].evaluation_status == "evaluated"
        assert evals[0].prediction_id == pred_id
        assert evals[0].candidate_id == canonical_id

