"""Focused integration tests for baseline sequence generation API (Stage 2B Step 3).

Tests verify request/response schemas, 3-generator orchestration, candidate deduplication,
provenance preservation, native target sequence identification, partial/full failure isolation,
error sanitization, score preservation, and retrieval.
Mocked test doubles are clearly designated to avoid expensive neural network inference.
"""

import os
from unittest.mock import MagicMock
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from backend.main import app
from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine
from backend.services.structure_service import structure_service
from backend.services.generation_service import generation_service, GenerationService
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.exceptions import (
    CandidateGenerationError,
    ModelLoadingError,
    ModelCompatibilityError,
)
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator


REAL_1L2Y_PATH = os.path.join("sample_data", "1L2Y.pdb")


@pytest.fixture(autouse=True)
def reset_registries():
    """Ensure in-memory structure and generation registries are pristine before each test, with an isolated in-memory test database."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    structure_service.clear()
    generation_service.clear()
    generation_service.set_session_factory(session_factory)
    generation_service._orchestrator = None
    yield
    structure_service.clear()
    generation_service.clear()
    generation_service.set_session_factory(None)
    generation_service._orchestrator = None
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def client():
    """FastAPI TestClient fixture."""
    return TestClient(app)


def _upload_and_process_1l2y(client: TestClient) -> str:
    """Helper to upload and preprocess authentic 1L2Y.pdb, returning structure_id."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    assert upload_res.status_code == 201
    struct_id = upload_res.json()["structure_id"]

    process_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": 0},
    )
    assert process_res.status_code == 200
    return struct_id


def _build_mock_adapters(
    fail_ps: bool = False,
    fail_mpnn: bool = False,
    fail_esmif1: bool = False,
    empty_outputs: bool = False,
    raw_error_leak: bool = False,
):
    """
    Constructs controlled mock adapters for the three canonical baseline models.
    Designated as controlled test doubles (mocked tests, not real pretrained inference).
    """
    seq_target = "NLYIQWLKDGGPSSGRPPPS"
    seq_variant = "ALYIQWLKDGGPSSGRPPPA"

    # ProteinSolver mock
    ps_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    ps_adapter.model_name = "proteinsolver"
    ps_adapter.is_loaded.return_value = True
    ps_adapter.is_compatible.return_value = True
    if fail_ps:
        err_msg = "Failed loading D:\\IPDP-2\\checkpoints\\proteinsolver\\model.pt" if raw_error_leak else "Internal graph error"
        ps_adapter.generate_candidates.side_effect = CandidateGenerationError(err_msg)
    elif empty_outputs:
        ps_adapter.generate_candidates.return_value = []
    else:
        ps_adapter.generate_candidates.return_value = [
            CandidateRecord(
                candidate_id="cand_mock_ps",
                sequence=seq_target,
                sequence_length=20,
                source_models=["proteinsolver"],
                generation_types=["ordinary"],
                model_scores={"proteinsolver": 1.42},
                generation_provenance=[
                    ModelProvenanceRecord(
                        model_name="proteinsolver",
                        generation_type="ordinary",
                        raw_score=1.42,
                        generation_parameters={"temperature": 1.0, "seed": 42},
                        timestamp="2026-11-11T00:00:00Z",
                    )
                ],
            )
        ]

    # ProteinMPNN mock (generates same sequence as ProteinSolver to test deduplication & native match)
    mpnn_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    mpnn_adapter.model_name = "proteinmpnn"
    mpnn_adapter.is_loaded.return_value = True
    mpnn_adapter.is_compatible.return_value = True
    if fail_mpnn:
        err_msg = "Corrupted checkpoint at D:\\IPDP-2\\checkpoints\\proteinmpnn\\weights.pt" if raw_error_leak else "Sampling error"
        mpnn_adapter.generate_candidates.side_effect = CandidateGenerationError(err_msg)
    elif empty_outputs:
        mpnn_adapter.generate_candidates.return_value = []
    else:
        mpnn_adapter.generate_candidates.return_value = [
            CandidateRecord(
                candidate_id="cand_mock_mpnn",
                sequence=seq_target,
                sequence_length=20,
                source_models=["proteinmpnn"],
                generation_types=["ordinary"],
                model_scores={"proteinmpnn": 0.88},
                generation_provenance=[
                    ModelProvenanceRecord(
                        model_name="proteinmpnn",
                        generation_type="ordinary",
                        raw_score=0.88,
                        generation_parameters={"temperature": 1.0, "seed": 42},
                        timestamp="2026-11-11T00:00:01Z",
                    )
                ],
            )
        ]

    # ESM-IF1 mock (generates distinct novel sequence)
    esm_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    esm_adapter.model_name = "esmif1"
    esm_adapter.is_loaded.return_value = True
    esm_adapter.is_compatible.return_value = True
    if fail_esmif1:
        err_msg = "Weight file missing: D:\\IPDP-2\\checkpoints\\esmif1\\esm_if1_gvp4_t16_142M_UR50.pt" if raw_error_leak else "Coordinate error"
        esm_adapter.generate_candidates.side_effect = CandidateGenerationError(err_msg)
    elif empty_outputs:
        esm_adapter.generate_candidates.return_value = []
    else:
        esm_adapter.generate_candidates.return_value = [
            CandidateRecord(
                candidate_id="cand_mock_esm",
                sequence=seq_variant,
                sequence_length=20,
                source_models=["esmif1"],
                generation_types=["ordinary"],
                model_scores={"esmif1": -1.15},
                generation_provenance=[
                    ModelProvenanceRecord(
                        model_name="esmif1",
                        generation_type="ordinary",
                        raw_score=-1.15,
                        generation_parameters={"temperature": 1.0, "seed": 42},
                        timestamp="2026-11-11T00:00:02Z",
                    )
                ],
            )
        ]

    return {
        "proteinsolver": ps_adapter,
        "proteinmpnn": mpnn_adapter,
        "esmif1": esm_adapter,
    }


def test_generation_request_schema_validation(client):
    """Verifies that invalid generation request parameters return HTTP 422."""
    res1 = client.post(
        "/api/generation/baseline",
        json={"structure_id": "struct_dummy", "num_sequences_per_model": 0},
    )
    assert res1.status_code == 422

    res2 = client.post(
        "/api/generation/baseline",
        json={"structure_id": "struct_dummy", "temperature": 0.0},
    )
    assert res2.status_code == 422

    res3 = client.post(
        "/api/generation/baseline",
        json={"temperature": 1.0},
    )
    assert res3.status_code == 422


def test_generation_unknown_structure_id_returns_404(client):
    """Verifies that generation with unknown structure ID returns HTTP 404."""
    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": "struct_unknown_99999"},
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_generation_structure_not_processed_returns_400(client):
    """Verifies that generation for an unprocessed structure returns HTTP 400."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    struct_id = upload_res.json()["structure_id"]

    gen_res = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert gen_res.status_code == 400
    assert "has not been processed yet" in gen_res.json()["detail"].lower()


def test_generation_structure_failed_validation_returns_400(client):
    """Verifies that generation is blocked with HTTP 400 if structure failed backbone validation."""
    fragmented_pdb_text = (
        "HEADER    FRAGMENTED PDB                          01-JAN-26   XXXX              \n"
        "ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  \n"
        "ATOM      2  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  \n"
        "ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  \n"
        "TER       4      MET A   1                                                      \n"
        "END\n"
    )
    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("frag.pdb", fragmented_pdb_text.encode("utf-8"), "application/octet-stream")},
    )
    struct_id = upload_res.json()["structure_id"]

    proc_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": 0},
    )
    assert proc_res.status_code == 200
    assert proc_res.json()["validation_status"] == "FAILED"

    gen_res = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert gen_res.status_code == 400
    assert "failed structural validation" in gen_res.json()["detail"].lower()


def test_generation_invalid_chain_or_model_selection_returns_400(client):
    """Verifies that selecting a non-matching chain or model returns HTTP 400."""
    struct_id = _upload_and_process_1l2y(client)

    res_chain = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id, "selected_chain_id": "B"},
    )
    assert res_chain.status_code == 400
    assert "does not match preprocessed chain" in res_chain.json()["detail"].lower()

    res_model = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id, "model_index": 5},
    )
    assert res_model.status_code == 400
    assert "does not match preprocessed model_id" in res_model.json()["detail"].lower()


def test_generation_successful_all_three_generators_mocked(client):
    """Verifies successful generation across all 3 models with native target identification."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters()
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={
            "structure_id": struct_id,
            "num_sequences_per_model": 1,
            "temperature": 1.0,
            "seed": 42,
        },
    )
    assert response.status_code == 200
    data = response.json()

    assert data["structure_id"] == struct_id
    assert data["selected_chain"] == "A"
    assert data["model_index"] == 0
    assert data["target_sequence"] == "NLYIQWLKDGGPSSGRPPPS"
    assert data["target_sequence_length"] == 20
    assert data["overall_status"] == "success"
    assert data["total_candidates_generated"] == 3
    assert data["unique_candidates_count"] == 2
    assert data["novel_candidates_count"] == 1
    assert data["duplicate_candidates_count"] == 1

    # Candidate 1 is native-identical
    native_cand = next(c for c in data["candidates"] if c["sequence"] == "NLYIQWLKDGGPSSGRPPPS")
    assert native_cand["identical_to_target"] is True
    assert native_cand["duplicate_status"] is True
    assert native_cand["occurrence_count"] == 2

    # Candidate 2 is novel
    novel_cand = next(c for c in data["candidates"] if c["sequence"] == "ALYIQWLKDGGPSSGRPPPA")
    assert novel_cand["identical_to_target"] is False
    assert novel_cand["duplicate_status"] is False
    assert novel_cand["occurrence_count"] == 1

    # Verify per-model execution summaries
    summaries = data["model_execution_summaries"]
    assert set(summaries.keys()) == {"proteinsolver", "proteinmpnn", "esmif1"}
    for m in ["proteinsolver", "proteinmpnn", "esmif1"]:
        assert summaries[m]["status"] == "success"
        assert summaries[m]["is_compatible"] is True
        assert summaries[m]["num_candidates_generated"] == 1
        assert summaries[m]["device_used"] == "cpu"
        assert len(summaries[m]["native_score_names"]) > 0


def test_generation_one_generator_failing_partial_success_error_safety(client):
    """Verifies partial success fault isolation and error sanitization (no path leaks)."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters(fail_esmif1=True, raw_error_leak=True)
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["overall_status"] == "partial_success"
    assert data["total_candidates_generated"] == 2
    assert data["unique_candidates_count"] == 1

    summaries = data["model_execution_summaries"]
    assert summaries["proteinsolver"]["status"] == "success"
    assert summaries["proteinmpnn"]["status"] == "success"
    assert summaries["esmif1"]["status"] == "failed"
    assert summaries["esmif1"]["error_type"] == "CandidateGenerationError"

    # Verify sanitized error description: no Windows drive letter, no checkpoints, no raw path
    err_desc = summaries["esmif1"]["error_message"]
    assert err_desc == "Candidate sequence generation failed during sampling."
    assert ":\\" not in err_desc
    assert "checkpoints" not in err_desc
    assert ".pt" not in err_desc


def test_generation_all_generators_failing_returns_500_sanitized(client):
    """Verifies that all-model failure returns HTTP 500 with sanitized message (no path leaks)."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters(fail_ps=True, fail_mpnn=True, fail_esmif1=True, raw_error_leak=True)
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert response.status_code == 500
    data = response.json()
    detail = data["detail"]

    # Client-facing error must be clean and safe
    assert detail == "All baseline sequence generators failed. No candidates were produced."
    assert ":\\" not in detail
    assert "checkpoints" not in detail
    assert ".pt" not in detail
    assert "traceback" not in detail.lower()


def test_generation_successful_models_zero_candidates_case_b(client):
    """Verifies Case B: Models execute successfully with 0 usable candidates without HTTP 500."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters(empty_outputs=True)
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["overall_status"] == "no_candidates_produced"
    assert data["total_candidates_generated"] == 0
    assert data["unique_candidates_count"] == 0
    assert data["novel_candidates_count"] == 0
    assert data["candidates"] == []

    # Model execution summaries show models ran successfully without error
    for m in ["proteinsolver", "proteinmpnn", "esmif1"]:
        assert data["model_execution_summaries"][m]["status"] == "success"
        assert data["model_execution_summaries"][m]["num_candidates_generated"] == 0


def test_generation_deduplication_and_provenance_preservation_mocked(client):
    """Verifies exact-sequence deduplication while preserving distinct multi-generator provenance."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters()
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert response.status_code == 200
    candidates = response.json()["candidates"]

    target_candidate = next(c for c in candidates if c["sequence"] == "NLYIQWLKDGGPSSGRPPPS")
    assert target_candidate["duplicate_status"] is True
    assert target_candidate["occurrence_count"] == 2
    assert set(target_candidate["source_models"]) == {"proteinsolver", "proteinmpnn"}
    assert len(target_candidate["generation_provenance"]) == 2

    prov_models = [p["model_name"] for p in target_candidate["generation_provenance"]]
    assert "proteinsolver" in prov_models
    assert "proteinmpnn" in prov_models


def test_model_specific_scores_preserved_without_cross_model_averaging_mocked(client):
    """Verifies model-specific scores are preserved natively without unified scores or averaging."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters()
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert response.status_code == 200
    candidates = response.json()["candidates"]

    shared_cand = next(c for c in candidates if c["sequence"] == "NLYIQWLKDGGPSSGRPPPS")
    assert shared_cand["model_scores"]["proteinsolver"] == 1.42
    assert shared_cand["model_scores"]["proteinmpnn"] == 0.88
    assert "unified_score" not in shared_cand["model_scores"]
    assert "average_score" not in shared_cand["model_scores"]

    esm_cand = next(c for c in candidates if c["sequence"] == "ALYIQWLKDGGPSSGRPPPA")
    assert esm_cand["model_scores"]["esmif1"] == -1.15


def test_candidate_sequence_and_id_consistency_mocked(client):
    """Verifies that candidate IDs follow deterministic cand_<sha12> formatting."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters()
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    response = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert response.status_code == 200
    candidates = response.json()["candidates"]

    for cand in candidates:
        assert cand["candidate_id"].startswith("cand_")
        assert len(cand["candidate_id"]) == 17
        assert cand["sequence_length"] == len(cand["sequence"])
        assert cand["validation_status"] == "valid"


def test_generation_result_retrieval_get_endpoint_mocked(client):
    """Verifies GET /api/generation/{generation_id} retrieves a completed generation run."""
    struct_id = _upload_and_process_1l2y(client)
    adapters = _build_mock_adapters()
    mock_orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    generation_service._orchestrator = mock_orchestrator

    post_res = client.post(
        "/api/generation/baseline",
        json={"structure_id": struct_id},
    )
    assert post_res.status_code == 200
    gen_id = post_res.json()["generation_id"]

    get_res = client.get(f"/api/generation/{gen_id}")
    assert get_res.status_code == 200
    get_data = get_res.json()
    assert get_data["generation_id"] == gen_id
    assert get_data["structure_id"] == struct_id
    assert len(get_data["candidates"]) == 2
    assert get_data["novel_candidates_count"] == 1

    get_unknown = client.get("/api/generation/gen_unknown_99999")
    assert get_unknown.status_code == 404
    assert "not found" in get_unknown.json()["detail"].lower()


def test_generation_safe_api_error_responses(client):
    """Verifies that API error responses do not leak stack traces or absolute server paths."""
    res_404 = client.post(
        "/api/generation/baseline",
        json={"structure_id": "nonexistent_id"},
    )
    detail_404 = res_404.json()["detail"]
    assert "traceback" not in detail_404.lower()
    assert ":\\" not in detail_404

    res_422 = client.post(
        "/api/generation/baseline",
        json={"structure_id": 12345},
    )
    assert res_422.status_code == 422
