"""Regression test suite for Stage 2B - Step 7U-R: Authoritative Generation Identity and Legacy Record Correction.

Verifies:
- Group A: Explicit prediction_id validation
  - A1: Matching authoritative generation_id in execution_metadata -> succeeds and persists.
  - A2: Mismatched generation_id in execution_metadata -> fails closed with StructurePredictionMismatchError.
  - A3: Missing/None execution_metadata (even with canonical path) -> fails closed with StructurePredictionMismatchError.
  - A4: Missing/None execution_metadata with foreign/unrelated path -> fails closed with StructurePredictionMismatchError.
  - A5: Invalid execution_metadata type (not a dict) -> fails closed with StructurePredictionMismatchError.
  - A6: Invalid generation_id in execution_metadata (empty or whitespace) -> fails closed with StructurePredictionMismatchError.
  - A7: Matching generation_id in execution_metadata but path partitioned under different generation -> fails closed.
  - A8: Execution_metadata dictionary missing 'generation_id' key -> fails closed with StructurePredictionMismatchError.
  - A9: Prediction status incomplete (e.g. pending/running) -> fails closed with StructurePredictionMismatchError.
  - A10: Prediction belongs to different candidate -> fails closed with StructurePredictionMismatchError.
- Group B: Fallback (implicit) prediction resolution
  - B1: Unique matching prediction with matching generation_id -> succeeds.
  - B2: Unique matching prediction with mismatched generation_id -> fails closed with StructurePredictionMismatchError.
  - B3: Unique matching prediction with missing metadata (even on canonical path) -> fails closed with StructurePredictionMismatchError.
  - B4: Multiple matching predictions disambiguated by generation_id -> succeeds with matching prediction.
  - B5: Multiple matching predictions without matching generation_id -> fails closed with StructurePredictionMismatchError.
  - B6: No matching prediction found -> fails closed with StructurePredictionNotFoundError.
- Group C: Step 7T collision regression & invariant verification
  - Replicates Step 7T Experiments A through F.
  - Exp A: Gen Alpha baseline succeeds.
  - Exp B: Candidate mismatch fails closed.
  - Exp C: CRITICAL STEP 7T DEFECT CASE: valid artifact & SHA, candidate matches, but alien generation_id in metadata -> fails closed (0 rows).
  - Exp D: Fallback path resolution under collision fails closed.
  - Exp E: Ambiguous collision disambiguation succeeds when authoritative identity matches.
  - Exp F: Full database table isolation assertion (0 rows).
  - Exp G: Missing generation identity with canonical-looking path fails closed (proves filesystem location cannot substitute).
  - Exp H: Reverse association (Gen Beta evaluation with Beta prediction) succeeds.
  - Exp I: Artifact content divergence fails closed with PredictionArtifactMismatchError.
- Group D: Persistence and transaction integrity
  - D1: Rollback leaves 0 rows in structural_evaluations and 0 payload bytes.
  - D2: Candidate in-memory metrics remain None.
  - D3: Evaluation service cache remains clean.
  - D4: Subsequent valid evaluation succeeds after failure, asserting exact attributes.
- Group E: Production metadata writer verification
  - E1: ColabService production workflow creates valid pending & completed records with authoritative generation_id.
  - E2: Production metadata survives database persistence, session closure, and retrieval.
  - E3: Verification that ColabService is the production writer and evaluation requires its authoritative metadata.
"""

import hashlib
import math
import uuid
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
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
    EvaluationArtifactPayload,
    PredictionArtifactMismatchError,
)
from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.evaluation import CandidateStructuralEvaluationItem
from backend.services.generation_service import GenerationService
from backend.services.evaluation_service import (
    EvaluationService,
    CandidateNotFoundError,
    StructurePredictionNotFoundError,
    StructurePredictionMismatchError,
)
from backend.services.colab_service import ColabService
from backend.services.structure_service import structure_service
from structure_evaluation.structure_parser import StructureParser, PDB_MOCK_MARKER


def make_test_pdb(
    sequence: str,
    chain_id: str = "A",
    b_factor: float = 85.5,
    is_mock: bool = False,
    coord_offset: float = 0.0,
    z_step: float = 1.5,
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
        z = idx * z_step + coord_offset
        line = f"ATOM  {idx:5d}  CA  {three} {chain_id}{idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 {b_factor:5.2f}           C"
        lines.append(line)
    lines.append("TER")
    lines.append("END")
    return "\n".join(lines) + "\n"


@pytest.fixture
def env(tmp_path):
    """Isolated test environment with SQLite and in-memory databases."""
    engine = create_engine("sqlite:///:memory:", echo=False)

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    pred_dir = tmp_path / "results" / "predicted_structures"
    pred_dir.mkdir(parents=True, exist_ok=True)

    gen_service = GenerationService(session_factory=session_factory)
    eval_service = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=session_factory,
        generation_service_instance=gen_service,
    )
    colab_service = ColabService(
        predicted_structures_dir=pred_dir,
        session_factory=session_factory,
        generation_service_instance=gen_service,
    )

    target_id = f"1CRN_{uuid.uuid4().hex[:6]}"
    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    target_pdb_path = tmp_path / f"{target_id}.pdb"
    target_pdb_path.write_text(make_test_pdb(target_seq, chain_id="A"))
    structure_service._structures[target_id] = str(target_pdb_path)

    yield {
        "tmp_path": tmp_path,
        "engine": engine,
        "session_factory": session_factory,
        "pred_dir": pred_dir,
        "gen_service": gen_service,
        "eval_service": eval_service,
        "colab_service": colab_service,
        "target_id": target_id,
        "target_seq": target_seq,
    }
    engine.dispose()


def _setup_candidate(env, gen_id, cand_seq=None, coord_offset=0.0):
    """Helper to create candidate and on-disk artifact within a generation folder."""
    if cand_seq is None:
        cand_seq = env["target_seq"]
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_content = make_test_pdb(cand_seq, chain_id="A", coord_offset=coord_offset)
    pdb_file.write_text(pdb_content)
    artifact_bytes = pdb_file.read_bytes()
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()

    with env["session_factory"]() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        session.commit()

    return {
        "canonical_id": canonical_id,
        "public_id": public_id,
        "sequence": cand_seq,
        "artifact_bytes": artifact_bytes,
        "artifact_sha": artifact_sha,
        "rel_path": f"{gen_id}/{public_id}.pdb",
        "full_path": pdb_file,
    }


def _seed_prediction(
    env,
    candidate_id,
    artifact_path,
    artifact_sha,
    execution_metadata=None,
    status="completed",
    prediction_id=None,
):
    """Helper to persist a StructurePredictionModel record."""
    pid = prediction_id or f"spred_{uuid.uuid4().hex[:8]}"
    with env["session_factory"]() as session:
        StructurePredictionRepository(session).create(
            prediction_id=pid,
            candidate_id=candidate_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status=status,
            output_structure_path=artifact_path,
            output_structure_format="pdb",
            structure_file_sha256=artifact_sha,
            mean_plddt=88.0,
            confidence_provenance="adapter_verified",
            execution_metadata=execution_metadata,
        )
        session.commit()
    return pid


def _register_generation(env, gen_id, candidates):
    """Register baseline generation response with candidate records."""
    cand_records = []
    for c in candidates:
        cand_records.append(
            CandidateRecord(
                candidate_id=c["public_id"],
                sequence=c["sequence"],
                sequence_length=len(c["sequence"]),
                source_models=["esmif1"],
                generation_types=["ordinary"],
                validation_status="valid",
                identical_to_target=(c["sequence"] == env["target_seq"]),
                structure_prediction_status="completed",
                predicted_structure_path=c.get("pred_path", c["rel_path"]),
                prediction_id=c.get("prediction_id"),
            )
        )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=env["target_id"],
        selected_chain="A",
        model_index=0,
        target_sequence=env["target_seq"],
        target_sequence_length=len(env["target_seq"]),
        overall_status="success",
        total_candidates_generated=len(candidates),
        unique_candidates_count=len(candidates),
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=cand_records,
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )


# =========================================================================
# Group A: Explicit prediction_id validation
# =========================================================================

def test_group_a1_explicit_matching_generation_metadata_succeeds(env):
    """A1: Explicit prediction_id with execution_metadata matching requested generation succeeds."""
    gen_id = "gen_a1_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": gen_id, "model": "esmfold"},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        assert rows[0].prediction_id == pred_id
        assert rows[0].evaluation_status == "evaluated"
        assert rows[0].artifact_bytes == cand_info["artifact_bytes"]


def test_group_a2_explicit_mismatched_generation_metadata_fails_closed(env):
    """A2: Explicit prediction with alien generation_id in metadata fails closed."""
    gen_id = "gen_a2_requested"
    alien_gen_id = "gen_a2_alien"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": alien_gen_id},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert alien_gen_id in str(exc_info.value)
    assert gen_id in str(exc_info.value)

    # Invariant: 0 evaluation rows persisted
    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 0


def test_group_a3_explicit_missing_metadata_canonical_path_fails_closed(env):
    """A3: Step 7U-R Core Invariant: Prediction without execution_metadata FAILS CLOSED even if path is canonical.
    Filesystem path CANNOT substitute for missing authoritative generation identity.
    """
    gen_id = "gen_a3_legacy"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata=None,
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "lacks authoritative generation metadata" in str(exc_info.value)

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 0


def test_group_a4_explicit_missing_metadata_unrelated_path_fails_closed(env):
    """A4: Prediction without metadata on unrelated/foreign path fails closed."""
    gen_id = "gen_a4_requested"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=f"other_gen/{cand_info['public_id']}.pdb",
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata=None,
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 0


def test_group_a5_explicit_invalid_metadata_type_fails_closed(env):
    """A5: Prediction with non-dict execution_metadata fails closed."""
    gen_id = "gen_a5_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata="not_a_valid_dict",  # type: ignore
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "execution_metadata" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_a6_explicit_empty_metadata_generation_id_fails_closed(env):
    """A6: Prediction with empty or whitespace generation_id in execution_metadata fails closed."""
    gen_id = "gen_a6_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "   "},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "invalid generation_id" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_a7_explicit_metadata_matches_but_path_conflicts_fails_closed(env):
    """A7: Prediction with matching execution_metadata generation_id but path partitioned under different generation fails closed."""
    gen_id = "gen_a7_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=f"conflicting_gen/{cand_info['public_id']}.pdb",
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": gen_id},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_a8_explicit_metadata_lacks_generation_id_key_fails_closed(env):
    """A8: Prediction with execution_metadata dict that lacks 'generation_id' key fails closed."""
    gen_id = "gen_a8_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"batch_id": "batch_123", "model": "esmfold"},  # missing generation_id
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "lacks mandatory 'generation_id' field" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_a9_explicit_incomplete_prediction_fails_closed(env):
    """A9: Prediction with status 'pending' fails closed."""
    gen_id = "gen_a9_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=None,
        artifact_sha=None,
        execution_metadata={"generation_id": gen_id},
        status="pending",
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "expected 'completed'" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_a10_explicit_wrong_candidate_fails_closed(env):
    """A10: Prediction belonging to another candidate fails closed."""
    gen_id = "gen_a10_test"
    cand_info = _setup_candidate(env, gen_id)

    other_seq = "ACDEFGHIKLMNPQRSTVWA"
    other_sha = hashlib.sha256(other_seq.encode("utf-8")).hexdigest()
    other_can_id = f"cand_{other_sha}"
    with env["session_factory"]() as session:
        CandidateRepository(session).create_or_get(other_seq)
        session.commit()

    pred_id = _seed_prediction(
        env,
        candidate_id=other_can_id,
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": gen_id},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "belongs to candidate" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


# =========================================================================
# Group B: Fallback (implicit) prediction resolution
# =========================================================================

def test_group_b1_fallback_unique_matching_metadata_succeeds(env):
    """B1: Fallback path resolution with unique matching execution_metadata succeeds."""
    gen_id = "gen_b1_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": gen_id},
    )
    cand_info["prediction_id"] = None
    _register_generation(env, gen_id, [cand_info])

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        assert rows[0].prediction_id == pred_id


def test_group_b2_fallback_unique_mismatched_metadata_fails_closed(env):
    """B2: Fallback path resolution with single match having mismatched generation_id fails closed."""
    gen_id = "gen_b2_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "alien_gen_b2"},
    )
    cand_info["prediction_id"] = None
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "alien_gen_b2" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_b3_fallback_missing_metadata_fails_closed(env):
    """B3: Step 7U-R Invariant: Fallback prediction without execution_metadata FAILS CLOSED even if path is canonical."""
    gen_id = "gen_b3_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata=None,
    )
    cand_info["prediction_id"] = None
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "lacks authoritative generation metadata" in str(exc_info.value)
    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_b4_fallback_multiple_matches_disambiguated_by_generation_id(env):
    """B4: Multiple predictions match path; disambiguates via execution_metadata generation_id."""
    gen_id = "gen_b4_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id_alien = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "gen_b4_other"},
        prediction_id="spred_b4_alien",
    )
    pred_id_target = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": gen_id},
        prediction_id="spred_b4_target",
    )
    cand_info["prediction_id"] = None
    _register_generation(env, gen_id, [cand_info])

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        assert rows[0].prediction_id == pred_id_target


def test_group_b5_fallback_multiple_matches_none_matching_generation_fails_closed(env):
    """B5: Multiple predictions match path but none match requested generation_id fails closed."""
    gen_id = "gen_b5_test"
    cand_info = _setup_candidate(env, gen_id)
    _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "gen_b5_other_1"},
        prediction_id="spred_b5_1",
    )
    _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "gen_b5_other_2"},
        prediction_id="spred_b5_2",
    )
    cand_info["prediction_id"] = None
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_b6_fallback_no_matching_prediction_fails_closed(env):
    """B6: Fallback when candidate has no completed structure predictions raises StructurePredictionNotFoundError."""
    gen_id = "gen_b6_test"
    cand_info = _setup_candidate(env, gen_id)
    cand_info["prediction_id"] = None
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionNotFoundError):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


# =========================================================================
# Group C: Step 7T Experiments Replication & Collision Invariants
# =========================================================================

class TestStep7TExperimentsReplication:
    """Full replication of Step 7T Experiments A through I under authoritative identity rules."""

    def test_experiment_a_generation_alpha_baseline(self, env):
        """Exp A: Standard generation alpha evaluation succeeds."""
        gen_a = "gen_alpha_001"
        cand_a = _setup_candidate(env, gen_a)
        pred_a = _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_a},
            prediction_id="pred_alpha_001",
        )
        cand_a["prediction_id"] = pred_a
        _register_generation(env, gen_a, [cand_a])

        resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)
        assert resp.status == "completed"
        assert resp.evaluated_candidates == 1

        with env["session_factory"]() as session:
            rows = session.scalars(select(StructuralEvaluationModel)).all()
            assert len(rows) == 1
            assert rows[0].prediction_id == pred_a

    def test_experiment_b_cross_generation_candidate_mismatch(self, env):
        """Exp B: Candidate belongs to Alpha, but prediction belongs to Beta candidate -> fails closed."""
        gen_a = "gen_alpha_001"
        cand_a = _setup_candidate(env, gen_a)

        cand_b_seq = "ACDEFGHIKLMNPQRSTVWA"
        cand_b_sha = hashlib.sha256(cand_b_seq.encode("utf-8")).hexdigest()
        cand_b_canonical = f"cand_{cand_b_sha}"
        with env["session_factory"]() as session:
            CandidateRepository(session).create_or_get(cand_b_seq)
            session.commit()

        pred_beta = _seed_prediction(
            env,
            candidate_id=cand_b_canonical,
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_a},
            prediction_id="pred_beta_cross",
        )
        cand_a["prediction_id"] = pred_beta
        _register_generation(env, gen_a, [cand_a])

        with pytest.raises(StructurePredictionMismatchError) as exc_info:
            env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)

        assert "belongs to candidate" in str(exc_info.value)
        with env["session_factory"]() as session:
            assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0

    def test_experiment_c_step_7t_defect_case_rejection(self, env):
        """Exp C: THE CRITICAL STEP 7T DEFECT CASE:
        - Requested generation: gen_alpha_001
        - Candidate belongs to: gen_alpha_001
        - Prediction candidate_id: cand_alpha (matches candidate)
        - Prediction status: completed
        - Prediction artifact path: valid and inside gen_alpha_001 directory
        - Artifact SHA-256: valid
        - Prediction execution_metadata: {"generation_id": "gen_beta_002"} (ALIEN GENERATION!)

        In Step 7T, this defectively succeeded and committed 1 row.
        Now it MUST fail closed with StructurePredictionMismatchError and commit 0 rows.
        """
        gen_a = "gen_alpha_001"
        gen_b = "gen_beta_002"
        cand_a = _setup_candidate(env, gen_a)

        pred_alien = _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_b, "model": "esmfold"},
            prediction_id="pred_beta_alien",
        )
        cand_a["prediction_id"] = pred_alien
        _register_generation(env, gen_a, [cand_a])

        with pytest.raises(StructurePredictionMismatchError) as exc_info:
            env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)

        assert f"Prediction '{pred_alien}' recorded generation '{gen_b}' does not match requested evaluation generation '{gen_a}'" in str(exc_info.value)

        with env["session_factory"]() as session:
            rows = session.scalars(select(StructuralEvaluationModel)).all()
            assert len(rows) == 0, f"Expected 0 persisted evaluation rows, found {len(rows)}"

    def test_experiment_d_fallback_path_resolution_under_collision(self, env):
        """Exp D: Fallback path resolution when prediction has alien generation metadata fails closed."""
        gen_a = "gen_alpha_001"
        gen_b = "gen_beta_002"
        cand_a = _setup_candidate(env, gen_a)

        _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_b},
            prediction_id="pred_fallback_alien",
        )
        cand_a["prediction_id"] = None
        _register_generation(env, gen_a, [cand_a])

        with pytest.raises(StructurePredictionMismatchError):
            env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)

        with env["session_factory"]() as session:
            assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0

    def test_experiment_e_ambiguous_collision_disambiguation(self, env):
        """Exp E: Two predictions share path, one belongs to Gen A, one to Gen B -> disambiguates to Gen A."""
        gen_a = "gen_alpha_001"
        gen_b = "gen_beta_002"
        cand_a = _setup_candidate(env, gen_a)

        _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_b},
            prediction_id="pred_collision_b",
        )
        pred_a = _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_a},
            prediction_id="pred_collision_a",
        )
        cand_a["prediction_id"] = None
        _register_generation(env, gen_a, [cand_a])

        resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)
        assert resp.status == "completed"
        assert resp.evaluated_candidates == 1

        with env["session_factory"]() as session:
            rows = session.scalars(select(StructuralEvaluationModel)).all()
            assert len(rows) == 1
            assert rows[0].prediction_id == pred_a

    def test_experiment_f_full_database_isolation_assertion(self, env):
        """Exp F: Full database assertion verifying table remains completely clean on mismatch."""
        gen_a = "gen_alpha_001"
        cand_a = _setup_candidate(env, gen_a)
        pred_alien = _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": "alien_gen"},
            prediction_id="pred_exp_f",
        )
        cand_a["prediction_id"] = pred_alien
        _register_generation(env, gen_a, [cand_a])

        with pytest.raises(StructurePredictionMismatchError):
            env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)

        with env["session_factory"]() as session:
            count = session.scalar(select(text("COUNT(*)")).select_from(StructuralEvaluationModel))
            assert count == 0

    def test_experiment_g_missing_generation_identity_canonical_path_fails_closed(self, env):
        """Exp G: Missing generation identity with canonical-looking path fails closed.
        Proves that filesystem path does NOT substitute for missing generation identity.
        """
        gen_a = "gen_alpha_001"
        cand_a = _setup_candidate(env, gen_a)
        pred_no_meta = _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],  # gen_alpha_001/cand.pdb
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata=None,  # missing metadata
            prediction_id="pred_exp_g_no_meta",
        )
        cand_a["prediction_id"] = pred_no_meta
        _register_generation(env, gen_a, [cand_a])

        with pytest.raises(StructurePredictionMismatchError) as exc_info:
            env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)

        assert "lacks authoritative generation metadata" in str(exc_info.value)
        with env["session_factory"]() as session:
            assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0

    def test_experiment_h_reverse_association_succeeds(self, env):
        """Exp H: Reverse association - Gen Beta candidate and prediction with Gen Beta metadata succeeds."""
        gen_b = "gen_beta_002"
        cand_b = _setup_candidate(env, gen_b)
        pred_b = _seed_prediction(
            env,
            candidate_id=cand_b["canonical_id"],
            artifact_path=cand_b["rel_path"],
            artifact_sha=cand_b["artifact_sha"],
            execution_metadata={"generation_id": gen_b},
            prediction_id="pred_beta_valid",
        )
        cand_b["prediction_id"] = pred_b
        _register_generation(env, gen_b, [cand_b])

        resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_b)
        assert resp.status == "completed"
        assert resp.evaluated_candidates == 1

        with env["session_factory"]() as session:
            rows = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == pred_b)).all()
            assert len(rows) == 1
            assert rows[0].prediction_id == pred_b

    def test_experiment_i_artifact_content_mismatch_fails_closed(self, env):
        """Exp I: Prediction metadata valid, but on-disk artifact content modified -> fails closed."""
        gen_a = "gen_alpha_001"
        cand_a = _setup_candidate(env, gen_a)
        pred_a = _seed_prediction(
            env,
            candidate_id=cand_a["canonical_id"],
            artifact_path=cand_a["rel_path"],
            artifact_sha=cand_a["artifact_sha"],
            execution_metadata={"generation_id": gen_a},
            prediction_id="pred_alpha_tampered",
        )
        # Tamper disk artifact
        cand_a["full_path"].write_text(make_test_pdb(cand_a["sequence"], chain_id="A", coord_offset=2.5))
        cand_a["prediction_id"] = pred_a
        _register_generation(env, gen_a, [cand_a])

        with pytest.raises(PredictionArtifactMismatchError) as exc_info:
            env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_a)

        assert "does not match" in str(exc_info.value).lower()
        with env["session_factory"]() as session:
            assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


# =========================================================================
# Group D: Persistence and transaction integrity
# =========================================================================

def test_group_d1_database_rollback_on_generation_mismatch(env):
    """D1: Transaction rollback on generation mismatch leaves 0 database records."""
    gen_id = "gen_d1_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "other_gen_d1"},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    with env["session_factory"]() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0


def test_group_d2_in_memory_metrics_unmutated_on_rejection(env):
    """D2: Candidate record in-memory metrics remain None after generation identity rejection."""
    gen_id = "gen_d2_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "other_gen_d2"},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    cand_ref = env["gen_service"]._generation_results[gen_id].candidates[0]
    assert cand_ref.structural_metrics.aligned_rmsd is None
    assert cand_ref.structural_metrics.tm_score is None
    assert cand_ref.structural_metrics.alignment_length is None


def test_group_d3_service_cache_remains_unpopulated_on_rejection(env):
    """D3: Service internal cache does not record evaluation on rejection."""
    gen_id = "gen_d3_test"
    cand_info = _setup_candidate(env, gen_id)
    pred_id = _seed_prediction(
        env,
        candidate_id=cand_info["canonical_id"],
        artifact_path=cand_info["rel_path"],
        artifact_sha=cand_info["artifact_sha"],
        execution_metadata={"generation_id": "other_gen_d3"},
    )
    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises((StructurePredictionMismatchError, PredictionArtifactMismatchError)):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert cand_info["public_id"] not in env["eval_service"]._structural_evaluations
    assert cand_info["canonical_id"] not in env["eval_service"]._structural_evaluations


def test_group_d4_subsequent_valid_evaluation_succeeds_after_rollback(env):
    """D4: Following a rejected mismatched operation, a valid evaluation succeeds cleanly asserting all exact fields."""
    # First: rejected operation
    gen_bad = "gen_d4_bad"
    cand_bad = _setup_candidate(env, gen_bad)
    pred_bad = _seed_prediction(
        env,
        candidate_id=cand_bad["canonical_id"],
        artifact_path=cand_bad["rel_path"],
        artifact_sha=cand_bad["artifact_sha"],
        execution_metadata={"generation_id": "mismatched_gen"},
    )
    cand_bad["prediction_id"] = pred_bad
    _register_generation(env, gen_bad, [cand_bad])

    with pytest.raises(StructurePredictionMismatchError):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_bad)

    # Second: valid operation on same service and database
    gen_good = "gen_d4_good"
    cand_good = _setup_candidate(env, gen_good)
    pred_good = _seed_prediction(
        env,
        candidate_id=cand_good["canonical_id"],
        artifact_path=cand_good["rel_path"],
        artifact_sha=cand_good["artifact_sha"],
        execution_metadata={"generation_id": gen_good},
    )
    cand_good["prediction_id"] = pred_good
    _register_generation(env, gen_good, [cand_good])

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_good)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        eval_row = rows[0]
        # Assert exact verified fields
        assert eval_row.prediction_id == pred_good
        assert eval_row.candidate_id == cand_good["canonical_id"]
        assert eval_row.evaluation_status == "evaluated"
        assert eval_row.artifact_bytes == cand_good["artifact_bytes"]
        assert eval_row.artifact_sha256 == cand_good["artifact_sha"]
        assert hashlib.sha256(eval_row.artifact_bytes).hexdigest().lower() == eval_row.artifact_sha256.lower()
        assert eval_row.ca_rmsd_angstrom is not None
        assert eval_row.fixed_alignment_tm_score is not None


# =========================================================================
# Group E: Production Metadata Writer Verification
# =========================================================================

def test_group_e1_production_colab_workflow_e2e_evaluation(env):
    """E1: Verify that ColabService (production prediction writer) consistently writes
    authoritative execution_metadata['generation_id'], and that EvaluationService successfully
    validates and evaluates production-created predictions end-to-end.
    """
    colab = env["colab_service"]
    eval_service = env["eval_service"]
    gen_id = "gen_e1_colab_prod"

    cand_seq = env["target_seq"]
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    can_id = f"cand_{sha}"
    pub_id = f"cand_{sha[:12]}"

    with env["session_factory"]() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=pub_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=True,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=env["target_id"],
        selected_chain="A",
        model_index=0,
        target_sequence=cand_seq,
        target_sequence_length=len(cand_seq),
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

    # 1. Production export: Creates pending prediction with execution_metadata["generation_id"]
    export_resp = colab.export_candidates_for_colab(generation_id=gen_id)
    assert export_resp.exported_candidates_count == 1
    batch_id = export_resp.batch_id

    with env["session_factory"]() as session:
        preds = StructurePredictionRepository(session).list_history(can_id, "esmfold")
        assert len(preds) == 1
        pending_pred = preds[0]
        assert pending_pred.status == "pending"
        # Assert authoritative generation_id written by production writer
        assert pending_pred.execution_metadata is not None
        assert pending_pred.execution_metadata["generation_id"] == gen_id
        assert pending_pred.execution_metadata["batch_id"] == batch_id

    # 2. Production import: Creates/updates completed prediction preserving execution_metadata
    pdb_content = make_test_pdb(cand_seq, chain_id="A", coord_offset=0.0)
    pdb_bytes = pdb_content.encode("utf-8")
    pdb_sha = hashlib.sha256(pdb_bytes).hexdigest()

    # Create dummy import zip payload
    import zipfile, json, io
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        zf.writestr(f"structures/{pub_id}.pdb", pdb_bytes)
        manifest = {
            "batch_id": batch_id,
            "generation_id": gen_id,
            "candidates": [{
                "candidate_id": pub_id,
                "sequence": cand_seq,
                "sequence_sha256": sha,
                "structure_file": f"structures/{pub_id}.pdb",
                "mean_plddt": 89.5,
                "status": "completed",
            }],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
    zip_bytes = zip_buffer.getvalue()

    import_resp = colab.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes, archive_filename="import.zip")
    assert import_resp.imported_count == 1

    with env["session_factory"]() as session:
        preds = StructurePredictionRepository(session).list_history(can_id, "esmfold")
        completed_pred = [p for p in preds if p.status == "completed"][0]
        # Verify production metadata survived and contains authoritative generation_id
        assert completed_pred.execution_metadata is not None
        assert completed_pred.execution_metadata["generation_id"] == gen_id
        prod_pred_id = completed_pred.prediction_id

    # 3. Production evaluation: EvaluationService accepts and verifies production prediction
    eval_resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id)
    assert eval_resp.status == "completed"
    assert eval_resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        eval_rows = StructuralEvaluationRepository(session).list_by_prediction(prod_pred_id)
        assert len(eval_rows) == 1
        eval_row = eval_rows[0]
        assert eval_row.prediction_id == prod_pred_id
        assert eval_row.candidate_id == can_id
        assert eval_row.evaluation_status == "evaluated"
        assert eval_row.artifact_bytes == pdb_bytes
        assert eval_row.artifact_sha256 == pdb_sha


def test_group_e2_production_metadata_survives_persistence_and_retrieval(env):
    """E2: Verify that execution_metadata['generation_id'] survives database session closure,
    retrieval across new sessions, and unambiguously identifies generation ownership.
    """
    session_factory = env["session_factory"]
    gen_id = "gen_e2_persistence_test"
    cand_info = _setup_candidate(env, gen_id)

    pred_id = f"spred_e2_{uuid.uuid4().hex[:8]}"
    # Seed through direct repository write simulating production writer
    with session_factory() as session:
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=cand_info["canonical_id"],
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=cand_info["rel_path"],
            output_structure_format="pdb",
            structure_file_sha256=cand_info["artifact_sha"],
            mean_plddt=91.0,
            confidence_provenance="adapter_verified",
            execution_metadata={
                "generation_id": gen_id,
                "batch_id": "batch_e2",
                "producer": "colab_esmfold_batch",
            },
        )
        session.commit()

    # Open completely new session to verify persistence and retrieval
    with session_factory() as new_session:
        retrieved = StructurePredictionRepository(new_session).get_by_id(pred_id)
        assert retrieved is not None
        assert retrieved.execution_metadata is not None
        assert isinstance(retrieved.execution_metadata, dict)
        assert retrieved.execution_metadata.get("generation_id") == gen_id

    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1


def test_group_e3_uninstrumented_legacy_writer_fails_closed(env):
    """E3: Verify that if an uninstrumented legacy writer creates a prediction without
    execution_metadata, EvaluationService strictly fails closed, demonstrating the
    legacy record compatibility policy (Category 3 fails closed).
    """
    session_factory = env["session_factory"]
    gen_id = "gen_e3_legacy_uninstrumented"
    cand_info = _setup_candidate(env, gen_id)

    pred_id = f"spred_e3_{uuid.uuid4().hex[:8]}"
    # Legacy write without execution_metadata
    with session_factory() as session:
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=cand_info["canonical_id"],
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=cand_info["rel_path"],
            output_structure_format="pdb",
            structure_file_sha256=cand_info["artifact_sha"],
            mean_plddt=80.0,
            confidence_provenance="adapter_verified",
            execution_metadata=None,
        )
        session.commit()

    cand_info["prediction_id"] = pred_id
    _register_generation(env, gen_id, [cand_info])

    with pytest.raises(StructurePredictionMismatchError) as exc_info:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=gen_id)

    assert "lacks authoritative generation metadata" in str(exc_info.value)
    with session_factory() as session:
        assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0
