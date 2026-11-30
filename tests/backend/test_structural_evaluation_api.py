"""Integration tests for candidate 3D structural evaluation, target comparison, and path containment (Stage 2B Step 6/6B).

Tests verify:
1. Evaluation of one valid predicted candidate.
2. Evaluation of multiple valid candidates.
3. Candidate without a predicted structure (skipped).
4. Missing predicted PDB file (candidate marked failed).
5. Corrupt predicted PDB (candidate marked failed).
6. Candidate with mismatched sequence (candidate marked failed).
7. Invalid generation ID (404 Not Found).
8. Unknown candidate ID on retrieval (404 Not Found).
9. Partial success when one candidate fails.
10. No candidates eligible for evaluation.
11. Correct storage and retrieval of structural metrics via GET endpoint.
12. Preservation of generation provenance, native model scores, and prediction metadata.
13. Residue correspondence and missing-residue handling.
14. Correct interpretation and explicit labeling of the TM-score implementation.
15. No fabricated metrics when comparison cannot be performed (N < 3).
16. Path containment: valid candidate path inside generation directory accepted.
17. Path containment: parent directory traversal (..) escaping generation directory rejected.
18. Path containment: absolute path outside generation directory rejected.
19. Path containment: symlink escaping generation directory rejected.
20. Path containment: path pointing into another generation directory rejected.
21. Path containment: path pointing to a directory instead of a regular file rejected.
22. Path containment: partial success when one candidate path is rejected.
23. Mock access: default public API request rejects synthetic mock structures.
24. Mock access: supplying allow_mock=true cannot bypass public API quarantine.
25. Mock access: internal test-level service call allows mock evaluation with warnings.
26. Real candidate evaluation succeeds without mock quarantine warnings.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional
import uuid
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.main import app
from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine, get_session_factory as get_default_session_factory
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.schemas.generation import BaselineGenerationResponse, ModelExecutionSummary
from backend.services.colab_service import colab_service
from backend.services.evaluation_service import evaluation_service
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service
from backend.services.structure_service import structure_service
from input_processing.models import ProcessedStructureResult, ModelCompatibilityStatus

SEQ_TARGET = "NLYIQWLKDGGPSSGRPPPS"  # Authentic 20-residue sequence from 1L2Y
SEQ_NOVEL_1 = "ALYIQWLKDGGPSSGRPPPA"
SEQ_NOVEL_2 = "ELYIQWLKDGGPSSGRPPPE"

THREE_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}
ONE_TO_THREE = {v: k for k, v in THREE_TO_ONE.items()}


@pytest.fixture(autouse=True)
def reset_registries():
    """Ensure in-memory structure, generation, colab, and evaluation registries are clean."""
    structure_service.clear()
    generation_service.clear()
    colab_service.clear()
    evaluation_service.clear()
    yield
    structure_service.clear()
    generation_service.clear()
    colab_service.clear()
    evaluation_service.clear()


@pytest.fixture
def isolated_db(tmp_path):
    """Provides an isolated SQLite database file on disk with foreign keys enabled."""
    db_file = tmp_path / f"test_{uuid.uuid4().hex[:8]}.db"
    engine = create_engine(f"sqlite:///{db_file}", echo=False)
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory, db_file
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def client(isolated_db, monkeypatch):
    """FastAPI TestClient fixture bound to isolated temporary database."""
    factory, db_file = isolated_db

    # Preserve original service session factories to prevent state leakage
    orig_colab = colab_service._session_factory
    orig_gen = generation_service._session_factory
    orig_eval = evaluation_service._session_factory
    orig_prop = property_service._session_factory
    orig_rank = ranking_service._session_factory

    # Monkeypatch get_session_factory in backend.main so lifespan binds to isolated_db
    monkeypatch.setattr("backend.main.get_session_factory", lambda: factory)

    with TestClient(app) as test_client:
        # Assert lifespan properly wired services to isolated database and NOT default production DB
        default_factory = get_default_session_factory()
        assert factory is not default_factory
        assert colab_service._session_factory is factory
        assert generation_service._session_factory is factory
        assert property_service._session_factory is factory
        assert ranking_service._session_factory is factory

        # Stage 2B Step 6 in-memory evaluation tests operate against in-memory doubles
        evaluation_service.set_session_factory(None)
        colab_service.set_session_factory(None)
        yield test_client

    # Restore service session factories
    colab_service.set_session_factory(orig_colab)
    generation_service.set_session_factory(orig_gen)
    evaluation_service.set_session_factory(orig_eval)
    property_service.set_session_factory(orig_prop)
    ranking_service.set_session_factory(orig_rank)


def _setup_test_paths(tmp_path: Path, generation_id: str) -> Path:
    """Configures isolated prediction directory for a generation and points evaluation service to it."""
    pred_dir = tmp_path / "results" / "predicted_structures"
    gen_dir = pred_dir / generation_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    evaluation_service.predicted_structures_dir = pred_dir
    return gen_dir


def _build_test_pdb_file(
    file_path: Path,
    sequence: str,
    chain_id: str = "A",
    mean_plddt: float = 88.0,
    is_mock: bool = False,
    truncate_residues: Optional[int] = None,
) -> Path:
    """Writes a valid single-model PDB ATOM stream for testing."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if is_mock:
        lines.append("REMARK 999 SYNTHETIC TEST FIXTURE\n")
    else:
        lines.append("HEADER    ESMFOLD PREDICTED STRUCTURE\n")

    eval_seq = sequence[:truncate_residues] if truncate_residues is not None else sequence
    atom_idx = 1
    for res_idx, aa in enumerate(eval_seq, start=1):
        res_3 = ONE_TO_THREE.get(aa, "ALA")
        x = float(res_idx * 1.5)
        y = float(res_idx * 0.8)
        z = float(res_idx * 0.2)
        plddt = min(100.0, max(0.0, mean_plddt + (res_idx % 3) - 1.0))
        lines.append(
            f"ATOM  {atom_idx:5d}  CA  {res_3:3s} {chain_id}{res_idx:4d}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00{plddt:6.2f}           C\n"
        )
        atom_idx += 1

    lines.append("TER\nEND\n")
    file_path.write_text("".join(lines), encoding="utf-8")
    return file_path


def _seed_generation_job(
    generation_id: str = "gen_eval_test_001",
    candidates: Optional[List[CandidateRecord]] = None,
) -> BaselineGenerationResponse:
    """Registers a target structure and generation job in service stores."""
    struct_id = "struct_1l2y_eval"
    target_pdb_path = Path("sample_data/1L2Y.pdb").resolve()

    mock_processed = ProcessedStructureResult(
        input_filename=str(target_pdb_path),
        structure_id=struct_id,
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        backbone_coordinates={},
        residue_mappings=[],
        missing_atoms={},
        missing_residues=[],
        chain_breaks=[],
        validation_errors=[],
        validation_warnings=[],
        informational_messages=[],
        validation_status="PASSED",
        proteinsolver_compatible=True,
        proteinsolver_status=ModelCompatibilityStatus(compatible=True),
        proteinmpnn_compatible=True,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=True),
        esmif1_compatible=True,
        esmif1_status=ModelCompatibilityStatus(compatible=True),
    )

    structure_service._structures[struct_id] = str(target_pdb_path)
    structure_service._processed_results[struct_id] = mock_processed

    if candidates is None:
        cand1 = CandidateRecord(
            candidate_id="cand_native_001",
            sequence=SEQ_TARGET,
            sequence_length=len(SEQ_TARGET),
            source_models=["proteinsolver", "proteinmpnn"],
            generation_types=["ordinary"],
            model_scores={"proteinsolver": 1.15, "proteinmpnn": 1.25},
            validation_status="valid",
            duplicate_status=True,
            occurrence_count=2,
            identical_to_target=True,
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name="proteinsolver",
                    generation_type="ordinary",
                    raw_score=1.15,
                    generation_parameters={"mean_log_prob": -0.14},
                    timestamp="2026-11-12T00:00:00Z",
                ),
            ],
        )
        candidates = [cand1]

    response = BaselineGenerationResponse(
        generation_id=generation_id,
        structure_id=struct_id,
        selected_chain="A",
        model_index=0,
        target_sequence=SEQ_TARGET,
        target_sequence_length=len(SEQ_TARGET),
        overall_status="success",
        total_candidates_generated=len(candidates),
        unique_candidates_count=len(candidates),
        novel_candidates_count=sum(1 for c in candidates if not c.identical_to_target),
        duplicate_candidates_count=0,
        candidates=candidates,
        model_execution_summaries={},
        timestamp="2026-11-12T00:00:00Z",
    )
    generation_service._generation_results[generation_id] = response
    return response


# =============================================================================
# 1. Evaluation of One Valid Candidate
# =============================================================================

def test_evaluate_single_valid_candidate(client, tmp_path):
    """1. Verifies structural evaluation of one valid imported candidate prediction."""
    gen_id = "gen_eval_single_001"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    cand_pdb = _build_test_pdb_file(gen_dir / "cand_native_001.pdb", SEQ_TARGET, mean_plddt=92.5)

    cand = CandidateRecord(
        candidate_id="cand_native_001",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        model_scores={"proteinmpnn": 1.20},
        validation_status="valid",
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/cand_native_001.pdb",
    )
    cand.structural_metrics.mean_plddt = 92.5
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["generation_id"] == gen_id
    assert data["target_structure_id"] == "struct_1l2y_eval"
    assert data["selected_chain"] == "A"
    assert data["status"] == "completed"
    assert data["total_candidates"] == 1
    assert data["evaluated_candidates"] == 1
    assert data["skipped_candidates"] == 0
    assert data["failed_candidates"] == 0

    item = data["items"][0]
    assert item["candidate_id"] == "cand_native_001"
    assert item["status"] == "evaluated"
    assert item["aligned_rmsd"] is not None
    assert item["aligned_rmsd"] >= 0.0
    assert item["tm_score"] is not None
    assert 0.0 <= item["tm_score"] <= 1.0
    assert item["tm_score_type"] == "fixed_alignment_tm_score"
    assert item["d0_angstrom"] is not None
    assert item["d0_angstrom"] > 0.0
    assert item["alignment_length"] == 20
    assert item["sequence_identity"] == 1.0
    assert item["mean_plddt"] == 92.5
    assert item["is_mock"] is False
    assert item["error_message"] is None


# =============================================================================
# 2. Evaluation of Multiple Valid Candidates
# =============================================================================

def test_evaluate_multiple_valid_candidates(client, tmp_path):
    """2. Verifies structural evaluation of multiple valid candidates in one generation."""
    gen_id = "gen_eval_multi_002"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    pdb1 = _build_test_pdb_file(gen_dir / "cand_1.pdb", SEQ_TARGET, mean_plddt=90.0)
    pdb2 = _build_test_pdb_file(gen_dir / "cand_2.pdb", SEQ_NOVEL_1, mean_plddt=85.0)

    cand1 = CandidateRecord(
        candidate_id="cand_1",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/cand_1.pdb",
    )
    cand1.structural_metrics.mean_plddt = 90.0

    cand2 = CandidateRecord(
        candidate_id="cand_2",
        sequence=SEQ_NOVEL_1,
        sequence_length=len(SEQ_NOVEL_1),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/cand_2.pdb",
    )
    cand2.structural_metrics.mean_plddt = 85.0

    _seed_generation_job(generation_id=gen_id, candidates=[cand1, cand2])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "completed"
    assert data["total_candidates"] == 2
    assert data["evaluated_candidates"] == 2
    assert data["failed_candidates"] == 0
    assert data["skipped_candidates"] == 0
    assert len(data["items"]) == 2
    assert {it["candidate_id"] for it in data["items"]} == {"cand_1", "cand_2"}


# =============================================================================
# 3. Candidate Without Predicted Structure (Skipped)
# =============================================================================

def test_candidate_without_predicted_structure_is_skipped(client, tmp_path):
    """3. Verifies that candidates without completed predictions are safely skipped."""
    gen_id = "gen_eval_skip_003"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    pdb1 = _build_test_pdb_file(gen_dir / "cand_comp.pdb", SEQ_TARGET)

    cand_comp = CandidateRecord(
        candidate_id="cand_completed",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(pdb1),
    )

    cand_not_sub = CandidateRecord(
        candidate_id="cand_unpredicted",
        sequence=SEQ_NOVEL_1,
        sequence_length=len(SEQ_NOVEL_1),
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        structure_prediction_status="not_submitted",
        predicted_structure_path=None,
    )

    _seed_generation_job(generation_id=gen_id, candidates=[cand_comp, cand_not_sub])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "partially_completed"
    assert data["total_candidates"] == 2
    assert data["evaluated_candidates"] == 1
    assert data["skipped_candidates"] == 1
    assert data["failed_candidates"] == 0
    assert data["not_evaluated_candidates"] == 0

    skipped_item = next(it for it in data["items"] if it["candidate_id"] == "cand_unpredicted")
    assert skipped_item["status"] == "skipped"
    assert "Candidate does not have a completed 3D structure prediction" in skipped_item["skip_reason"]
    assert skipped_item["aligned_rmsd"] is None
    assert skipped_item["tm_score"] is None


# =============================================================================
# 4. Missing Predicted PDB File
# =============================================================================

def test_missing_predicted_pdb_file_is_marked_failed(client, tmp_path):
    """4. Verifies that candidates with missing PDB files fail explicitly without crashing batch."""
    gen_id = "gen_eval_missing_004"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    missing_file = gen_dir / "never_existed.pdb"

    cand_missing = CandidateRecord(
        candidate_id="cand_missing_file",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(missing_file),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand_missing])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["total_candidates"] == 1
    assert data["failed_candidates"] == 1
    assert data["evaluated_candidates"] == 0

    item = data["items"][0]
    assert item["status"] == "failed"
    assert "Predicted structure file not found on disk" in item["error_message"]
    assert item["aligned_rmsd"] is None


# =============================================================================
# 5. Corrupt Predicted PDB
# =============================================================================

def test_corrupt_predicted_pdb_is_marked_failed(client, tmp_path):
    """5. Verifies that corrupt or empty PDB structures are marked failed with sanitized errors."""
    gen_id = "gen_eval_corrupt_005"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    empty_file = gen_dir / "empty.pdb"
    empty_file.write_bytes(b"")

    cand_empty = CandidateRecord(
        candidate_id="cand_empty_pdb",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(empty_file),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand_empty])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    item = data["items"][0]
    assert item["status"] == "failed"
    assert "empty (0 bytes)" in item["error_message"]


# =============================================================================
# 6. Candidate With Mismatched Sequence
# =============================================================================

def test_candidate_with_mismatched_sequence_is_marked_failed(client, tmp_path):
    """6. Verifies that PDB structure with sequence differing from declared candidate sequence fails."""
    gen_id = "gen_eval_seq_mismatch_006"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    wrong_seq = "ACDEFGHIKLMN"
    cand_pdb = _build_test_pdb_file(gen_dir / "mismatch.pdb", wrong_seq)

    cand = CandidateRecord(
        candidate_id="cand_mismatch",
        sequence=SEQ_TARGET,  # 20 aa expected
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(cand_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    item = data["items"][0]
    assert item["status"] == "failed"
    assert "sequence does not match candidate sequence" in item["error_message"]


# =============================================================================
# 7. Invalid Generation ID (404)
# =============================================================================

def test_invalid_generation_id_returns_404(client):
    """7. Verifies that POST /api/evaluation/structural/generation/{id} returns 404 for unknown job."""
    resp = client.post("/api/evaluation/structural/generation/gen_completely_unknown_999")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


# =============================================================================
# 8. Unknown Candidate ID (404)
# =============================================================================

def test_unknown_candidate_id_returns_404(client):
    """8. Verifies that GET /api/evaluation/structural/candidate/{id} returns 404 for unknown candidate."""
    resp = client.get("/api/evaluation/structural/candidate/cand_unknown_999")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


# =============================================================================
# 9. Partial Success When One Candidate Fails
# =============================================================================

def test_partial_success_when_one_candidate_fails(client, tmp_path):
    """9. Verifies batch evaluation handles a mix of successful and failed candidates gracefully."""
    gen_id = "gen_eval_partial_009"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    pdb_valid = _build_test_pdb_file(gen_dir / "valid.pdb", SEQ_TARGET)
    corrupt_file = gen_dir / "corrupt.pdb"
    corrupt_file.write_text("INVALID_PDB_ATOM_CONTENT_NO_CA\n", encoding="utf-8")

    cand_valid = CandidateRecord(
        candidate_id="cand_valid_01",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(pdb_valid),
    )
    cand_corrupt = CandidateRecord(
        candidate_id="cand_corrupt_02",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(corrupt_file),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand_valid, cand_corrupt])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "partially_completed"
    assert data["total_candidates"] == 2
    assert data["evaluated_candidates"] == 1
    assert data["failed_candidates"] == 1
    assert data["skipped_candidates"] == 0

    items_by_id = {it["candidate_id"]: it for it in data["items"]}
    assert items_by_id["cand_valid_01"]["status"] == "evaluated"
    assert items_by_id["cand_corrupt_02"]["status"] == "failed"


# =============================================================================
# 10. No Candidates Eligible For Evaluation
# =============================================================================

def test_no_candidates_eligible_for_evaluation(client):
    """10. Verifies status reporting when no candidates have completed predictions."""
    gen_id = "gen_eval_no_eligible_010"
    cand1 = CandidateRecord(
        candidate_id="cand_unpred_1",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="not_submitted",
    )
    cand2 = CandidateRecord(
        candidate_id="cand_unpred_2",
        sequence=SEQ_NOVEL_1,
        sequence_length=len(SEQ_NOVEL_1),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="pending",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand1, cand2])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "no_eligible_candidates"
    assert data["total_candidates"] == 2
    assert data["evaluated_candidates"] == 0
    assert data["skipped_candidates"] == 2
    assert data["failed_candidates"] == 0


# =============================================================================
# 11. Correct Storage and Retrieval via GET
# =============================================================================

def test_correct_storage_and_retrieval_of_structural_metrics(client, tmp_path):
    """11. Verifies that GET /api/evaluation/structural/candidate/{id} returns cached metrics."""
    gen_id = "gen_eval_storage_011"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    cand_pdb = _build_test_pdb_file(gen_dir / "cand_store.pdb", SEQ_TARGET, mean_plddt=95.2)

    cand = CandidateRecord(
        candidate_id="cand_store_test",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(cand_pdb),
    )
    cand.structural_metrics.mean_plddt = 95.2
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    # Execute evaluation
    resp_post = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp_post.status_code == 200
    post_item = resp_post.json()["items"][0]

    # Retrieve stored metrics
    resp_get = client.get("/api/evaluation/structural/candidate/cand_store_test")
    assert resp_get.status_code == 200
    get_item = resp_get.json()

    assert get_item["candidate_id"] == "cand_store_test"
    assert get_item["status"] == "evaluated"
    assert get_item["aligned_rmsd"] == post_item["aligned_rmsd"]
    assert get_item["tm_score"] == post_item["tm_score"]
    assert get_item["tm_score_type"] == "fixed_alignment_tm_score"
    assert get_item["alignment_length"] == post_item["alignment_length"]
    assert get_item["mean_plddt"] == 95.2


# =============================================================================
# 12. Preservation of Generation Provenance and Model Scores
# =============================================================================

def test_preservation_of_generation_provenance_and_prediction_metadata(client, tmp_path):
    """12. Verifies that structural evaluation never mutates model scores or generation provenance."""
    gen_id = "gen_eval_preservation_012"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    cand_pdb = _build_test_pdb_file(gen_dir / "cand_pres.pdb", SEQ_TARGET, mean_plddt=89.0)

    provenance_entry = ModelProvenanceRecord(
        model_name="proteinsolver",
        generation_type="ordinary",
        raw_score=0.985,
        generation_parameters={"sample_temp": 0.8},
        timestamp="2026-11-12T12:00:00Z",
    )
    cand = CandidateRecord(
        candidate_id="cand_preservation_01",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        generation_provenance=[provenance_entry],
        model_scores={"proteinsolver": 0.985},
        structure_prediction_status="completed",
        predicted_structure_path=str(cand_pdb),
    )
    cand.structural_metrics.mean_plddt = 89.0
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    # Run evaluation
    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200

    # Verify candidate in generation store
    gen_after = generation_service.get_generation(gen_id)
    cand_after = gen_after.candidates[0]

    assert len(cand_after.generation_provenance) == 1
    assert cand_after.generation_provenance[0].model_name == "proteinsolver"
    assert cand_after.generation_provenance[0].raw_score == 0.985
    assert cand_after.model_scores == {"proteinsolver": 0.985}
    assert cand_after.predicted_structure_path == str(cand_pdb)
    assert cand_after.structural_metrics.mean_plddt == 89.0
    assert cand_after.structural_metrics.aligned_rmsd is not None
    assert cand_after.structural_metrics.tm_score is not None
    assert cand_after.structural_metrics.alignment_length == 20


# =============================================================================
# 13. Residue Correspondence and Missing-Residue Handling
# =============================================================================

def test_residue_correspondence_and_missing_residue_handling(client, tmp_path):
    """13. Verifies that pairwise alignment and superposition handle residue length differences without zero coordinates."""
    gen_id = "gen_eval_residues_013"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    # Target is 20 aa; candidate is a 18 aa truncated variant
    short_seq = SEQ_TARGET[:18]
    cand_pdb = _build_test_pdb_file(gen_dir / "short.pdb", short_seq)

    cand = CandidateRecord(
        candidate_id="cand_truncated",
        sequence=short_seq,
        sequence_length=len(short_seq),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(cand_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    item = resp.json()["items"][0]

    assert item["status"] == "evaluated"
    assert item["alignment_length"] == 18
    assert item["aligned_rmsd"] is not None
    assert item["tm_score"] is not None


# =============================================================================
# 14. TM-score Labeling and Methodological Warnings
# =============================================================================

def test_tm_score_implementation_labeling_and_warnings(client, tmp_path):
    """14. Verifies explicit labeling as 'fixed_alignment_tm_score' with methodological warnings."""
    gen_id = "gen_eval_tm_label_014"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    cand_pdb = _build_test_pdb_file(gen_dir / "cand_tm.pdb", SEQ_TARGET)

    cand = CandidateRecord(
        candidate_id="cand_tm_test",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(cand_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    item = resp.json()["items"][0]

    assert item["tm_score_type"] == "fixed_alignment_tm_score"
    assert any("fixed_alignment_tm_score" in w for w in item["comparison_warnings"])
    assert any("not equivalent to standard iterative TM-align" in w for w in item["comparison_warnings"])


# =============================================================================
# 15. No Fabricated Metrics When Comparison Cannot Be Performed (N < 3)
# =============================================================================

def test_no_fabricated_metrics_when_comparison_cannot_be_performed(client, tmp_path):
    """15. Verifies that when mutually resolved coordinates are fewer than 3, metrics are None, never 0.0."""
    gen_id = "gen_eval_n_lt_3_015"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    short_seq = "NL"
    cand_pdb = _build_test_pdb_file(gen_dir / "cand_two_aa.pdb", short_seq)

    cand = CandidateRecord(
        candidate_id="cand_two_aa",
        sequence=short_seq,
        sequence_length=len(short_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(cand_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    item = data["items"][0]
    assert item["status"] == "failed"
    assert item["aligned_rmsd"] is None  # Must NOT be fabricated as 0.0
    assert item["tm_score"] is None      # Must NOT be fabricated as 0.0
    assert item["alignment_length"] == 2
    assert "Insufficient mutually resolved C-alpha pairs" in item["error_message"]


# =============================================================================
# 16-22. Generation-Directory & Candidate PDB Path Containment Tests (Stage 2B Step 6B/6D)
# =============================================================================

def test_path_containment_valid_path_accepted(client, tmp_path):
    """16. Candidate path with canonical relative format {gen_id}/{candidate_id}.pdb is accepted."""
    gen_id = "gen_contain_valid_016"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    _build_test_pdb_file(gen_dir / "valid_cand.pdb", SEQ_TARGET)

    cand = CandidateRecord(
        candidate_id="valid_cand",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/valid_cand.pdb",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"
    assert resp.json()["evaluated_candidates"] == 1


def test_generation_id_traversal_rejected_400(client, tmp_path):
    """16A. Generation ID containing parent traversal (..) is rejected with 400 Bad Request."""
    _setup_test_paths(tmp_path, "gen_normal")
    # Test via HTTP endpoint
    resp = client.post("/api/evaluation/structural/generation/gen..traversal")
    assert resp.status_code == 400
    assert "unsafe path traversal" in resp.json()["detail"]

    resp2 = client.post("/api/evaluation/structural/generation/..escaped")
    assert resp2.status_code == 400
    assert "unsafe path traversal" in resp2.json()["detail"]

    # Test via direct service invocation
    with pytest.raises(Exception) as exc_info:
        evaluation_service.evaluate_generation_candidate_structures("../escaped")
    assert getattr(exc_info.value, "status_code", None) == 400


def test_generation_id_absolute_path_rejected_400(client, tmp_path):
    """16B. Generation ID containing path separators or absolute components is rejected with 400 Bad Request."""
    _setup_test_paths(tmp_path, "gen_normal")
    # Direct service call with path separators and drive letters
    with pytest.raises(Exception) as exc_info:
        evaluation_service.evaluate_generation_candidate_structures("/etc/passwd")
    assert getattr(exc_info.value, "status_code", None) == 400
    assert "unsafe path traversal" in str(exc_info.value.detail)

    with pytest.raises(Exception) as exc_info2:
        evaluation_service.evaluate_generation_candidate_structures("C:\\Windows\\system32")
    assert getattr(exc_info2.value, "status_code", None) == 400
    assert "unsafe path traversal" in str(exc_info2.value.detail)


def test_generation_id_dot_names_rejected_400(client, tmp_path):
    """16C. Generation ID equal to '.' or '..' is rejected with 400 Bad Request."""
    _setup_test_paths(tmp_path, "gen_normal")
    with pytest.raises(Exception) as exc_info:
        evaluation_service.evaluate_generation_candidate_structures("..")
    assert getattr(exc_info.value, "status_code", None) == 400

    with pytest.raises(Exception) as exc_info2:
        evaluation_service.evaluate_generation_candidate_structures(".")
    assert getattr(exc_info2.value, "status_code", None) == 400


def test_generation_dir_symlink_escape_rejected_400(client, tmp_path):
    """16D. Generation directory symlink escaping canonical prediction root is rejected with 400."""
    pred_dir = tmp_path / "results" / "predicted_structures"
    pred_dir.mkdir(parents=True, exist_ok=True)
    evaluation_service.predicted_structures_dir = pred_dir

    outside_dir = tmp_path / "outside_pred_root"
    outside_dir.mkdir(parents=True, exist_ok=True)
    symlink_gen_dir = pred_dir / "gen_symlink_escape"

    try:
        symlink_gen_dir.symlink_to(outside_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlink creation requires elevated privileges in this environment")

    # Seed generation job in store
    _seed_generation_job(generation_id="gen_symlink_escape", candidates=[])

    resp = client.post("/api/evaluation/structural/generation/gen_symlink_escape")
    assert resp.status_code == 400
    assert "escapes canonical prediction root" in resp.json()["detail"]


def test_path_containment_legacy_prefix_compatibility(client, tmp_path):
    """16E. Explicit legacy path format 'results/predicted_structures/{gen_id}/{cid}.pdb' is supported."""
    gen_id = "gen_legacy_compat_016e"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    _build_test_pdb_file(gen_dir / "cand_legacy.pdb", SEQ_TARGET)

    cand = CandidateRecord(
        candidate_id="cand_legacy",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"results/predicted_structures/{gen_id}/cand_legacy.pdb",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "completed"
    assert data["evaluated_candidates"] == 1
    assert data["items"][0]["status"] == "evaluated"


def test_path_containment_bare_filename_rejected(client, tmp_path):
    """16F. Bare filename without generation_id component does not match generation directory and is rejected."""
    gen_id = "gen_bare_filename_016f"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    _build_test_pdb_file(gen_dir / "bare.pdb", SEQ_TARGET)

    cand = CandidateRecord(
        candidate_id="cand_bare",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path="bare.pdb",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "outside permitted generation prediction directory" in data["items"][0]["error_message"]


def test_path_containment_parent_traversal_rejected(client, tmp_path):
    """17. Candidate path containing traversal (..) escaping generation directory is rejected."""
    gen_id = "gen_contain_traversal_017"
    gen_dir = _setup_test_paths(tmp_path, gen_id)

    # Place file outside the generation directory
    outside_file = tmp_path / "outside.pdb"
    outside_file.write_text("HEADER ESCAPED\n", encoding="utf-8")

    # Relative traversal escaping out of gen_dir into outside_file
    traversal_path = f"{gen_id}/../../outside.pdb"

    cand = CandidateRecord(
        candidate_id="cand_traversal",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=traversal_path,
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "outside permitted generation prediction directory" in data["items"][0]["error_message"]


def test_path_containment_absolute_path_outside_rejected(client, tmp_path):
    """18. Absolute candidate path outside permitted generation directory is rejected."""
    gen_id = "gen_contain_abs_018"
    _setup_test_paths(tmp_path, gen_id)

    # File completely outside the prediction tree
    outside_file = tmp_path / "system_file.pdb"
    outside_file.write_text("HEADER OUTSIDE\n", encoding="utf-8")

    cand = CandidateRecord(
        candidate_id="cand_abs_outside",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(outside_file.resolve()),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "outside permitted generation prediction directory" in data["items"][0]["error_message"]


def test_path_containment_symlink_escape_rejected(client, tmp_path):
    """19. Symlink located in generation directory pointing outside is resolved and rejected."""
    gen_id = "gen_contain_symlink_019"
    gen_dir = _setup_test_paths(tmp_path, gen_id)

    outside_file = tmp_path / "target_outside.pdb"
    outside_file.write_text("HEADER OUTSIDE PDB\n", encoding="utf-8")
    symlink_path = gen_dir / "symlink_escape.pdb"

    try:
        symlink_path.symlink_to(outside_file)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires elevated privileges in this environment")

    cand = CandidateRecord(
        candidate_id="cand_symlink",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/symlink_escape.pdb",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "outside permitted generation prediction directory" in data["items"][0]["error_message"]


def test_path_containment_other_generation_directory_rejected(client, tmp_path):
    """20. Candidate path pointing into another generation directory is rejected."""
    gen_target = "gen_contain_target_020"
    gen_other = "gen_contain_other_020"

    _setup_test_paths(tmp_path, gen_target)
    pred_root = evaluation_service.predicted_structures_dir
    gen_other_dir = pred_root / gen_other
    gen_other_dir.mkdir(parents=True, exist_ok=True)

    _build_test_pdb_file(gen_other_dir / "other.pdb", SEQ_TARGET)

    # Candidate in gen_target points to other generation's PDB via relative path
    cand = CandidateRecord(
        candidate_id="cand_other_gen",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_other}/other.pdb",
    )
    _seed_generation_job(generation_id=gen_target, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_target}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "outside permitted generation prediction directory" in data["items"][0]["error_message"]


def test_path_containment_directory_path_rejected(client, tmp_path):
    """21. Candidate path pointing to a directory rather than a regular file is rejected."""
    gen_id = "gen_contain_dir_021"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    sub_dir = gen_dir / "not_a_file"
    sub_dir.mkdir()

    cand = CandidateRecord(
        candidate_id="cand_dir",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/not_a_file",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "is a directory, not a regular file" in data["items"][0]["error_message"]


def test_path_containment_partial_success(client, tmp_path):
    """22. Partial success when one candidate path is contained and one escapes."""
    gen_id = "gen_contain_partial_022"
    gen_dir = _setup_test_paths(tmp_path, gen_id)

    _build_test_pdb_file(gen_dir / "good_cand.pdb", SEQ_TARGET)
    outside_file = tmp_path / "bad_cand.pdb"
    outside_file.write_text("HEADER OUTSIDE\n", encoding="utf-8")

    cand_good = CandidateRecord(
        candidate_id="cand_good",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/good_cand.pdb",
    )
    cand_bad = CandidateRecord(
        candidate_id="cand_bad",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/../../outside.pdb",
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand_good, cand_bad])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "partially_completed"
    assert data["total_candidates"] == 2
    assert data["evaluated_candidates"] == 1
    assert data["failed_candidates"] == 1

    items_map = {it["candidate_id"]: it for it in data["items"]}
    assert items_map["cand_good"]["status"] == "evaluated"
    assert items_map["cand_bad"]["status"] == "failed"
    assert "outside permitted generation prediction directory" in items_map["cand_bad"]["error_message"]


def test_colab_import_to_evaluation_e2e_canonical_path(client, tmp_path):
    """22B. End-to-end integration: Colab importer stores canonical relative path, evaluation consumes it."""
    import io
    import json
    import zipfile
    from backend.services.colab_service import compute_sequence_sha256

    gen_id = "gen_colab_e2e_022b"
    cand_id = "cand_colab_001"

    # Setup directories
    colab_dir = tmp_path / "results" / "predicted_structures"
    colab_dir.mkdir(parents=True, exist_ok=True)
    colab_service.predicted_structures_dir = colab_dir
    evaluation_service.predicted_structures_dir = colab_dir

    cand = CandidateRecord(
        candidate_id=cand_id,
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    # Build PDB content
    pdb_path = tmp_path / "temp.pdb"
    _build_test_pdb_file(pdb_path, SEQ_TARGET, mean_plddt=94.0)
    pdb_bytes = pdb_path.read_bytes()

    # Build Colab results ZIP
    manifest = {
        "generation_id": gen_id,
        "batch_id": f"batch-{gen_id}",
        "candidates": [
            {
                "candidate_id": cand_id,
                "sequence": SEQ_TARGET,
                "sequence_sha256": compute_sequence_sha256(SEQ_TARGET),
                "structure_file": f"{cand_id}.pdb",
                "mean_plddt": 94.0,
                "is_mock": False,
            }
        ],
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"{cand_id}.pdb", pdb_bytes)

    # 1. Run Colab import
    import_resp = colab_service.import_colab_results(gen_id, zip_buf.getvalue())
    assert import_resp.status == "completed"
    assert import_resp.imported_count == 1

    # Verify candidate in generation store received canonical relative path: {gen_id}/{cand_id}.pdb
    gen_rec = generation_service.get_generation(gen_id)
    cand_updated = gen_rec.candidates[0]
    assert cand_updated.structure_prediction_status == "completed"
    assert cand_updated.predicted_structure_path == f"{gen_id}/{cand_id}.pdb"

    # 2. Run Structural Evaluation
    eval_resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert eval_resp.status_code == 200
    data = eval_resp.json()
    assert data["status"] == "completed"
    assert data["evaluated_candidates"] == 1
    assert data["items"][0]["status"] == "evaluated"
    assert data["items"][0]["alignment_length"] == 20
    assert data["items"][0]["aligned_rmsd"] is not None
    assert data["items"][0]["tm_score"] is not None


# =============================================================================
# 23-26. Mock Access and Hardening Tests (Stage 2B Step 6B)
# =============================================================================

def test_mock_quarantine_default_public_api_rejects(client, tmp_path):
    """23. Default public API request rejects synthetic mock structures."""
    gen_id = "gen_mock_default_023"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    mock_pdb = _build_test_pdb_file(gen_dir / "mock_cand.pdb", SEQ_TARGET, is_mock=True)

    cand = CandidateRecord(
        candidate_id="cand_mock",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(mock_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    assert "Candidate structure rejected by scientific mock quarantine policy." in data["items"][0]["error_message"]


def test_mock_quarantine_cannot_be_bypassed_via_query_parameter(client, tmp_path):
    """24. Public API caller supplying allow_mock=true cannot bypass quarantine."""
    gen_id = "gen_mock_query_bypass_024"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    mock_pdb = _build_test_pdb_file(gen_dir / "mock_cand_bypass.pdb", SEQ_TARGET, is_mock=True)

    cand = CandidateRecord(
        candidate_id="cand_mock_bypass",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(mock_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    # Attempt bypass via query parameter
    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}?allow_mock=true")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "failed"
    assert data["failed_candidates"] == 1
    # Must still be rejected!
    assert "Candidate structure rejected by scientific mock quarantine policy." in data["items"][0]["error_message"]


def test_mock_evaluation_internal_service_allowed(client, tmp_path):
    """25. Internal service-level call allows mock evaluation with warnings when explicitly requested."""
    gen_id = "gen_mock_internal_025"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    mock_pdb = _build_test_pdb_file(gen_dir / "mock_internal.pdb", SEQ_TARGET, is_mock=True)

    cand = CandidateRecord(
        candidate_id="cand_mock_internal",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(mock_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    # Direct service call with explicit allow_mock=True
    result = evaluation_service.evaluate_generation_candidate_structures(
        generation_id=gen_id,
        allow_mock=True,
    )

    assert result.status == "completed"
    assert result.evaluated_candidates == 1
    item = result.items[0]
    assert item.status == "evaluated"
    assert item.is_mock is True
    assert any("QUARANTINE WARNING" in w for w in item.comparison_warnings)


def test_real_candidate_evaluation_succeeds_without_warnings(client, tmp_path):
    """26. Real (non-mock) candidates evaluate cleanly without quarantine warnings."""
    gen_id = "gen_real_clean_026"
    gen_dir = _setup_test_paths(tmp_path, gen_id)
    real_pdb = _build_test_pdb_file(gen_dir / "real_clean.pdb", SEQ_TARGET, is_mock=False)

    cand = CandidateRecord(
        candidate_id="cand_real_clean",
        sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="completed",
        predicted_structure_path=str(real_pdb),
    )
    _seed_generation_job(generation_id=gen_id, candidates=[cand])

    resp = client.post(f"/api/evaluation/structural/generation/{gen_id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "completed"
    item = data["items"][0]
    assert item["status"] == "evaluated"
    assert item["is_mock"] is False
    assert not any("QUARANTINE WARNING" in w for w in item["comparison_warnings"])
