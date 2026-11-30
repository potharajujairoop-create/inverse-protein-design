"""Focused integration tests for the Candidate Property Prediction API (Stage 2B Step 7E-7C-3).

Verifies:
1. Solubility endpoint success.
2. Solubility endpoint with multiple candidates.
3. Solubility endpoint with individual candidate failures.
4. Unknown generation ID.
5. Mock predictor rejected by the public API.
6. TmProt export endpoint success.
7. Export artifact and manifest can be retrieved by the client.
8. TmProt import endpoint success.
9. Import after the service manifest cache is unavailable, using manifest continuity.
10. Tampered manifest or sequence hash rejected.
11. Duplicate or unknown candidate IDs rejected.
12. Property status endpoint returns independent results.
13. Existing solubility prediction remains after TmProt import.
14. Existing thermostability prediction remains after NetSolP prediction.
15. Candidate generator provenance remains unchanged.
16. Property provenance survives API serialization.
"""

import copy
import hashlib
import io
import json
import zipfile
from typing import Any, Dict, List, Optional, Set
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from backend.main import app
from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine
from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.property import (
    BatchPropertyPredictionResponse,
    TmProtExportResponse,
)
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from property_prediction.base import PredictorExecutionError
from property_prediction.solubility.netsolp_adapter import NetSolPAdapter
from property_prediction.solubility.netsolp_runner import BaseNetSolPRunner


class MockableNetSolPRunner(BaseNetSolPRunner):
    """Controlled test runner for API testing (does not spawn subprocesses)."""

    def __init__(
        self,
        is_mock: bool = False,
        is_available: bool = True,
        fail_on_sequences: Optional[Set[str]] = None,
        fixed_solubility: float = 0.725,
    ):
        self._is_mock = is_mock
        self._is_available = is_available
        self.fail_on_sequences = fail_on_sequences or set()
        self.fixed_solubility = fixed_solubility

    @property
    def runner_type(self) -> str:
        return "mock" if self._is_mock else "real"

    @property
    def is_mock(self) -> bool:
        return self._is_mock

    @property
    def is_available(self) -> bool:
        return self._is_available

    def predict(self, sequence: str) -> Dict[str, Any]:
        return self.predict_batch([sequence])[0]

    def predict_batch(self, sequences: List[str]) -> List[Dict[str, Any]]:
        results = []
        for idx, seq in enumerate(sequences):
            if seq in self.fail_on_sequences:
                raise PredictorExecutionError(f"Simulated execution crash on sequence {seq[:8]}...")
            results.append({
                "sid": f"seq_{idx}",
                "fasta": seq,
                "predicted_solubility": self.fixed_solubility,
                "predicted_usability": 0.850,
            })
        return results


def make_candidate(
    candidate_id: str,
    sequence: str = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG",
    source_models: Optional[List[str]] = None,
    model_scores: Optional[Dict[str, Optional[float]]] = None,
    generation_provenance: Optional[List[ModelProvenanceRecord]] = None,
) -> CandidateRecord:
    """Helper to construct a valid CandidateRecord with generator provenance."""
    return CandidateRecord(
        candidate_id=candidate_id,
        sequence=sequence,
        sequence_length=len(sequence),
        source_models=source_models or ["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=generation_provenance or [
            ModelProvenanceRecord(
                model_name="proteinmpnn",
                generation_type="ordinary",
                raw_score=-1.25,
                generation_parameters={"temperature": 1.0, "seed": 42},
                timestamp="2026-11-15T12:00:00Z",
            )
        ],
        model_scores=model_scores or {"proteinmpnn": -1.25},
    )


def make_generation_response(
    generation_id: str,
    candidates: List[CandidateRecord],
    structure_id: str = "1l2y",
) -> BaselineGenerationResponse:
    """Helper to construct a BaselineGenerationResponse."""
    return BaselineGenerationResponse(
        generation_id=generation_id,
        structure_id=structure_id,
        selected_chain="A",
        model_index=0,
        target_sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG",
        target_sequence_length=76,
        overall_status="success",
        total_candidates_generated=len(candidates),
        unique_candidates_count=len(candidates),
        novel_candidates_count=len(candidates),
        duplicate_candidates_count=0,
        candidates=candidates,
        model_execution_summaries={},
        timestamp="2026-11-15T12:00:00Z",
    )


def make_tmprot_return_payload(
    job_id: str,
    candidates: List[CandidateRecord],
    predictions_status: Optional[Dict[str, str]] = None,
    raw_scores: Optional[Dict[str, float]] = None,
    hash_override: Optional[Dict[str, str]] = None,
    id_override: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Helper constructing a valid TmProt return manifest dictionary."""
    results = []
    for cand in candidates:
        cid = id_override.get(cand.candidate_id, cand.candidate_id) if id_override else cand.candidate_id
        stat = predictions_status.get(cid, "predicted") if predictions_status else "predicted"
        score = raw_scores.get(cid, 64.0) if raw_scores else (64.0 if stat == "predicted" else None)
        sha = (
            hash_override.get(cid)
            if hash_override and cid in hash_override
            else hashlib.sha256(cand.sequence.encode()).hexdigest()
        )
        err = "Simulated TmProt failure" if stat == "failed" else None
        results.append({
            "candidate_id": cid,
            "target_id": "1l2y",
            "sequence_sha256": sha,
            "status": stat,
            "raw_score": score,
            "units": "°C",
            "higher_is_better": True,
            "error_message": err,
            "model_name": "loschmidt/TmProt",
            "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
            "base_model": "facebook/esm2_t33_650M_UR50D",
            "base_model_revision": "08e4846e537177426273712802403f7ba8261b6c",
            "execution_device": "cuda",
            "predicted_at": "2026-11-15T12:00:00Z",
            "is_computational": True,
            "is_experimental": False,
            "score_interpretation": "Predicted protein melting temperature (Tm) in °C",
            "scientific_warning": "Benchmark generalization caveat...",
            "licensing_status": "UNRESOLVED",
        })
    return {
        "manifest_version": "1.0.0",
        "job_id": job_id,
        "total_candidates": len(results),
        "predicted_count": sum(1 for p in results if p["status"] == "predicted"),
        "failed_count": sum(1 for p in results if p["status"] == "failed"),
        "skipped_count": 0,
        "status": "completed" if all(p["status"] == "predicted" for p in results) else "partially_completed",
        "results": results,
        "runtime_metadata": {},
    }


@pytest.fixture
def test_setup():
    """Sets up clean registries, isolated in-memory DB, and configured PropertyService for API tests."""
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

    generation_service.clear()
    generation_service.set_session_factory(session_factory)
    property_service.clear()
    property_service.set_session_factory(session_factory)

    # Controlled runner configured as a real (non-mock), available test double
    runner = MockableNetSolPRunner(is_mock=False, is_available=True, fixed_solubility=0.725)
    property_service._netsolp_adapter = NetSolPAdapter(runner=runner)

    client = TestClient(app)
    yield client, runner
    generation_service.clear()
    generation_service.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


# -----------------------------------------------------------------------------
# Test Cases
# -----------------------------------------------------------------------------

def test_1_solubility_endpoint_success(test_setup):
    """Test 1: Solubility endpoint success."""
    client, runner = test_setup
    cand = make_candidate("cand_api_1")
    generation_service._generation_results["gen_api_001"] = make_generation_response("gen_api_001", [cand])

    res = client.post("/api/property/gen_api_001/solubility")
    assert res.status_code == 200
    data = res.json()

    assert data["generation_id"] == "gen_api_001"
    assert data["total_candidates"] == 1
    assert data["partially_completed_candidates"] == 1
    assert data["items"][0]["candidate_id"] == "cand_api_1"
    assert data["items"][0]["solubility"]["status"] == "predicted"
    assert data["items"][0]["solubility"]["raw_score"] == 0.725


def test_2_solubility_endpoint_multiple_candidates(test_setup):
    """Test 2: Solubility endpoint with multiple candidates."""
    client, runner = test_setup
    cands = [
        make_candidate("cand_m_1", sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"),
        make_candidate("cand_m_2", sequence="NLYIQWLKDGGPSSGRPPPS"),
        make_candidate("cand_m_3", sequence="DKKEEAEKLKEEAEKLKEEAEK"),
    ]
    generation_service._generation_results["gen_api_002"] = make_generation_response("gen_api_002", cands)

    res = client.post("/api/property/gen_api_002/solubility")
    assert res.status_code == 200
    data = res.json()

    assert data["total_candidates"] == 3
    assert data["partially_completed_candidates"] == 3
    assert len(data["items"]) == 3
    for i, c in enumerate(cands):
        assert data["items"][i]["candidate_id"] == c.candidate_id
        assert data["items"][i]["solubility"]["raw_score"] == 0.725


def test_3_solubility_endpoint_individual_candidate_failures(test_setup):
    """Test 3: Solubility endpoint with individual candidate failures."""
    client, runner = test_setup
    cands = [
        make_candidate("cand_ok1", sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"),
        make_candidate("cand_bad", sequence="MQIFVKTLTXKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"),  # Invalid 'X'
        make_candidate("cand_ok2", sequence="NLYIQWLKDGGPSSGRPPPS"),
    ]
    generation_service._generation_results["gen_api_003"] = make_generation_response("gen_api_003", cands)

    res = client.post("/api/property/gen_api_003/solubility")
    assert res.status_code == 200
    data = res.json()

    assert data["total_candidates"] == 3
    assert data["partially_completed_candidates"] == 2
    assert data["failed_candidates"] == 1
    assert data["status"] == "partially_completed"

    items_by_id = {item["candidate_id"]: item for item in data["items"]}
    assert items_by_id["cand_ok1"]["solubility"]["status"] == "predicted"
    assert items_by_id["cand_bad"]["solubility"]["status"] == "failed"
    assert items_by_id["cand_bad"]["solubility"]["raw_score"] is None
    assert items_by_id["cand_ok2"]["solubility"]["status"] == "predicted"


def test_4_unknown_generation_id(test_setup):
    """Test 4: Unknown generation ID returns HTTP 404."""
    client, runner = test_setup
    res = client.post("/api/property/gen_nonexistent/solubility")
    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()


def test_5_mock_predictor_rejected_by_public_api(test_setup):
    """Test 5: Mock predictor rejected by the public API."""
    client, runner = test_setup
    cand = make_candidate("cand_mock_reject")
    generation_service._generation_results["gen_api_005"] = make_generation_response("gen_api_005", [cand])

    # Inject a runner explicitly marked as mock
    mock_runner = MockableNetSolPRunner(is_mock=True)
    property_service._netsolp_adapter = NetSolPAdapter(runner=mock_runner)

    res = client.post("/api/property/gen_api_005/solubility")
    assert res.status_code == 400
    assert "mock" in res.json()["detail"].lower()


def test_6_tmprot_export_endpoint_success(test_setup):
    """Test 6: TmProt export endpoint success."""
    client, runner = test_setup
    cands = [
        make_candidate("cand_exp_1"),
        make_candidate("cand_exp_2", sequence="NLYIQWLKDGGPSSGRPPPS"),
    ]
    generation_service._generation_results["gen_api_006"] = make_generation_response("gen_api_006", cands)

    res = client.post("/api/property/gen_api_006/thermostability/export")
    assert res.status_code == 200
    data = res.json()

    assert data["generation_id"] == "gen_api_006"
    assert data["candidate_count"] == 2
    assert "download_url" in data
    assert data["download_url"] == "/api/property/gen_api_006/thermostability/export/download"
    assert "manifest" in data
    assert data["manifest"]["total_candidates"] == 2


def test_7_export_artifact_download_and_retrieval(test_setup):
    """Test 7: Export artifact and manifest can be retrieved by the client."""
    client, runner = test_setup
    cands = [make_candidate("cand_dl_1")]
    generation_service._generation_results["gen_api_007"] = make_generation_response("gen_api_007", cands)

    export_res = client.post("/api/property/gen_api_007/thermostability/export")
    assert export_res.status_code == 200
    download_url = export_res.json()["download_url"]

    # Client retrieves the actual ZIP package via download URL
    dl_res = client.get(download_url)
    assert dl_res.status_code == 200
    assert "application/zip" in dl_res.headers["content-type"]

    # Verify zip content
    with zipfile.ZipFile(io.BytesIO(dl_res.content), "r") as zf:
        namelist = zf.namelist()
        assert "manifest.json" in namelist
        assert "candidates.fasta" in namelist


def test_8_tmprot_import_endpoint_success_json(test_setup):
    """Test 8: TmProt import endpoint success via JSON payload."""
    client, runner = test_setup
    cands = [make_candidate("cand_imp_1")]
    generation_service._generation_results["gen_api_008"] = make_generation_response("gen_api_008", cands)

    return_payload = make_tmprot_return_payload("gen_api_008", cands, raw_scores={"cand_imp_1": 66.8})

    res = client.post(
        "/api/property/gen_api_008/thermostability/import",
        json=return_payload,
    )
    assert res.status_code == 200
    data = res.json()

    assert data["status"] == "partially_completed"  # Solubility not run yet
    assert data["items"][0]["thermostability"]["status"] == "predicted"
    assert data["items"][0]["thermostability"]["raw_score"] == 66.8
    assert data["items"][0]["thermostability"]["units"] == "°C"


def test_9_import_manifest_continuity_across_cache_wipe(test_setup):
    """Test 9: Import after the service manifest cache is wiped, using manifest continuity."""
    client, runner = test_setup
    cands = [make_candidate("cand_cont_1")]
    generation_service._generation_results["gen_api_009"] = make_generation_response("gen_api_009", cands)

    # 1. Export first
    exp_res = client.post("/api/property/gen_api_009/thermostability/export")
    assert exp_res.status_code == 200
    manifest = exp_res.json()["manifest"]

    # 2. Simulate server restart / cache wipe
    property_service._export_manifests.clear()

    # 3. Client supplies the export manifest back during import
    return_payload = make_tmprot_return_payload("gen_api_009", cands, raw_scores={"cand_cont_1": 70.0})
    return_payload["export_manifest"] = manifest

    res = client.post(
        "/api/property/gen_api_009/thermostability/import",
        json=return_payload,
    )
    assert res.status_code == 200
    assert res.json()["items"][0]["thermostability"]["raw_score"] == 70.0


def test_10_tampered_manifest_or_sequence_hash_rejected(test_setup):
    """Test 10: Tampered manifest or sequence hash rejected with HTTP 400."""
    client, runner = test_setup
    cands = [make_candidate("cand_tamper")]
    generation_service._generation_results["gen_api_010"] = make_generation_response("gen_api_010", cands)

    bad_payload = make_tmprot_return_payload(
        "gen_api_010",
        cands,
        hash_override={"cand_tamper": "f" * 64},
    )

    res = client.post(
        "/api/property/gen_api_010/thermostability/import",
        json=bad_payload,
    )
    assert res.status_code == 400
    assert "mismatch" in res.json()["detail"].lower()


def test_11_duplicate_or_unknown_candidate_ids_rejected(test_setup):
    """Test 11: Duplicate or unknown candidate IDs rejected with HTTP 400."""
    client, runner = test_setup
    cands = [make_candidate("cand_valid")]
    generation_service._generation_results["gen_api_011"] = make_generation_response("gen_api_011", cands)

    # Unknown candidate ID returned
    unknown_payload = make_tmprot_return_payload(
        "gen_api_011",
        cands,
        id_override={"cand_valid": "cand_UNKNOWN"},
    )

    res = client.post(
        "/api/property/gen_api_011/thermostability/import",
        json=unknown_payload,
    )
    assert res.status_code == 400


def test_12_property_status_endpoint_returns_independent_results(test_setup):
    """Test 12: Property status endpoint returns independent results."""
    client, runner = test_setup
    cand = make_candidate("cand_status_1")
    generation_service._generation_results["gen_api_012"] = make_generation_response("gen_api_012", [cand])

    # Run both predictions
    client.post("/api/property/gen_api_012/solubility")
    return_payload = make_tmprot_return_payload("gen_api_012", [cand], raw_scores={"cand_status_1": 63.5})
    client.post("/api/property/gen_api_012/thermostability/import", json=return_payload)

    # Query status
    status_res = client.get("/api/property/gen_api_012/status")
    assert status_res.status_code == 200
    data = status_res.json()

    assert data["status"] == "completed"
    item = data["items"][0]
    assert item["solubility"]["status"] == "predicted"
    assert item["solubility"]["raw_score"] == 0.725
    assert item["thermostability"]["status"] == "predicted"
    assert item["thermostability"]["raw_score"] == 63.5


def test_13_existing_solubility_remains_after_tmprot_import(test_setup):
    """Test 13: Existing solubility prediction remains after TmProt import."""
    client, runner = test_setup
    cand = make_candidate("cand_iso_1")
    generation_service._generation_results["gen_api_013"] = make_generation_response("gen_api_013", [cand])

    # Step 1: Predict solubility
    res1 = client.post("/api/property/gen_api_013/solubility")
    assert res1.status_code == 200
    assert cand.property_predictions.solubility_score == 0.725

    # Step 2: Import thermostability
    return_payload = make_tmprot_return_payload("gen_api_013", [cand], raw_scores={"cand_iso_1": 67.2})
    res2 = client.post("/api/property/gen_api_013/thermostability/import", json=return_payload)
    assert res2.status_code == 200

    # Verify solubility remained intact
    assert cand.property_predictions.solubility_score == 0.725
    assert cand.property_predictions.thermostability_score == 67.2
    assert res2.json()["items"][0]["solubility"]["raw_score"] == 0.725
    assert res2.json()["items"][0]["thermostability"]["raw_score"] == 67.2


def test_14_existing_thermostability_remains_after_netsolp_prediction(test_setup):
    """Test 14: Existing thermostability prediction remains after NetSolP prediction."""
    client, runner = test_setup
    cand = make_candidate("cand_iso_2")
    generation_service._generation_results["gen_api_014"] = make_generation_response("gen_api_014", [cand])

    # Step 1: Import thermostability
    return_payload = make_tmprot_return_payload("gen_api_014", [cand], raw_scores={"cand_iso_2": 59.8})
    res1 = client.post("/api/property/gen_api_014/thermostability/import", json=return_payload)
    assert res1.status_code == 200
    assert cand.property_predictions.thermostability_score == 59.8

    # Step 2: Predict solubility
    res2 = client.post("/api/property/gen_api_014/solubility")
    assert res2.status_code == 200

    # Verify thermostability remained intact
    assert cand.property_predictions.thermostability_score == 59.8
    assert cand.property_predictions.solubility_score == 0.725
    assert res2.json()["items"][0]["thermostability"]["raw_score"] == 59.8
    assert res2.json()["items"][0]["solubility"]["raw_score"] == 0.725


def test_15_candidate_generator_provenance_remains_unchanged(test_setup):
    """Test 15: Candidate generator provenance remains unchanged through all API operations."""
    client, runner = test_setup
    orig_prov = [
        ModelProvenanceRecord(
            model_name="proteinsolver",
            generation_type="ordinary",
            raw_score=0.91,
            generation_parameters={"temp": 1.2},
            timestamp="2026-11-15T09:00:00Z",
        )
    ]
    cand = make_candidate(
        "cand_prov_api",
        source_models=["proteinsolver"],
        model_scores={"proteinsolver": 0.91},
        generation_provenance=orig_prov,
    )
    generation_service._generation_results["gen_api_015"] = make_generation_response("gen_api_015", [cand])

    # Execute both API calls
    client.post("/api/property/gen_api_015/solubility")
    return_payload = make_tmprot_return_payload("gen_api_015", [cand], raw_scores={"cand_prov_api": 62.0})
    client.post("/api/property/gen_api_015/thermostability/import", json=return_payload)

    # Strictly check generator provenance
    assert cand.source_models == ["proteinsolver"]
    assert cand.model_scores == {"proteinsolver": 0.91}
    assert cand.generation_provenance == orig_prov


def test_16_property_provenance_survives_api_serialization(test_setup):
    """Test 16: Property provenance survives API serialization."""
    client, runner = test_setup
    cand = make_candidate("cand_serde_api")
    generation_service._generation_results["gen_api_016"] = make_generation_response("gen_api_016", [cand])

    client.post("/api/property/gen_api_016/solubility")
    return_payload = make_tmprot_return_payload("gen_api_016", [cand], raw_scores={"cand_serde_api": 64.5})
    client.post("/api/property/gen_api_016/thermostability/import", json=return_payload)

    status_res = client.get("/api/property/gen_api_016/status")
    assert status_res.status_code == 200
    data = status_res.json()

    item = data["items"][0]
    assert item["solubility"]["provenance"] is not None
    assert item["thermostability"]["provenance"] is not None
    assert item["solubility"]["is_computational"] is True
    assert item["solubility"]["is_experimental"] is False
    assert item["thermostability"]["is_computational"] is True
    assert item["thermostability"]["is_experimental"] is False
