"""Focused unit and integration tests for PropertyService.

Verifies:
1. NetSolP prediction for one candidate.
2. NetSolP prediction for multiple candidates.
3. Correct mapping when duplicate sequences belong to different candidate IDs.
4. One NetSolP failure among successful candidates.
5. TmProt export for a generation.
6. TmProt import and candidate mapping.
7. Invalid TmProt sequence/hash correspondence rejection.
8. TmProt update preserving existing solubility results.
9. NetSolP update preserving existing thermostability results.
10. Both predictors succeeding independently.
11. Both predictors failing independently without corrupting candidate records.
12. Generator provenance remaining unchanged.
13. Prediction provenance surviving schema serialization and retrieval.
14. Repeated prediction calls preserving unrelated existing fields.
"""

import copy
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import pytest
from fastapi import HTTPException

from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
    PropertyPredictionMetrics,
)
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.property import (
    BatchPropertyPredictionResponse,
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
)
from backend.services.generation_service import GenerationService
from backend.services.property_service import PropertyService
from property_prediction.base import PredictorExecutionError
from property_prediction.solubility.netsolp_adapter import NetSolPAdapter
from property_prediction.solubility.netsolp_config import NetSolPConfig
from property_prediction.solubility.netsolp_runner import BaseNetSolPRunner
from property_prediction.thermostability.batch_exporter import TmProtBatchExporter
from property_prediction.thermostability.batch_importer import TmProtBatchImporter
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine
import backend.persistence.session as session_module


@pytest.fixture(autouse=True)
def isolate_test_database():
    """Ensure tests execute against an isolated in-memory SQLite database."""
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
    orig_factory = session_module._DEFAULT_SESSION_FACTORY
    orig_engine = session_module._DEFAULT_ENGINE
    session_module._DEFAULT_SESSION_FACTORY = session_factory
    session_module._DEFAULT_ENGINE = engine
    yield session_factory
    session_module._DEFAULT_SESSION_FACTORY = orig_factory
    session_module._DEFAULT_ENGINE = orig_engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


class ControlledNetSolPRunner(BaseNetSolPRunner):
    """Controlled test double runner adhering strictly to the upstream NetSolP contract."""

    def __init__(
        self,
        is_mock: bool = True,
        fail_on_sequences: Optional[Set[str]] = None,
        fixed_solubility: float = 0.654,
    ):
        self._is_mock = is_mock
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
        return True

    def predict(self, sequence: str) -> Dict[str, Any]:
        return self.predict_batch([sequence])[0]

    def predict_batch(self, sequences: List[str]) -> List[Dict[str, Any]]:
        results = []
        for idx, seq in enumerate(sequences):
            if seq in self.fail_on_sequences:
                raise PredictorExecutionError(f"Simulated execution error on sequence {seq[:8]}...")
            results.append({
                "sid": f"seq_{idx}",
                "fasta": seq,
                "predicted_solubility": self.fixed_solubility,
                "predicted_usability": 0.812,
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


def make_tmprot_return_dict(
    job_id: str,
    candidates: List[CandidateRecord],
    predictions_status: Optional[Dict[str, str]] = None,
    raw_scores: Optional[Dict[str, float]] = None,
    hash_override: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Helper constructing a valid TmProt return manifest dictionary."""
    preds = []
    for cand in candidates:
        cid = cand.candidate_id
        stat = predictions_status.get(cid, "predicted") if predictions_status else "predicted"
        score = raw_scores.get(cid, 62.5) if raw_scores else (62.5 if stat == "predicted" else None)
        sha = (
            hash_override.get(cid)
            if hash_override and cid in hash_override
            else hashlib.sha256(cand.sequence.encode()).hexdigest()
        )
        err = "Simulated TmProt failure" if stat == "failed" else None
        preds.append({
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
            "score_interpretation": "Predicted Tm in °C",
            "scientific_warning": "Warning...",
            "licensing_status": "UNRESOLVED",
        })
    return {
        "manifest_version": "1.0.0",
        "job_id": job_id,
        "total_candidates": len(preds),
        "predicted_count": sum(1 for p in preds if p["status"] == "predicted"),
        "failed_count": sum(1 for p in preds if p["status"] == "failed"),
        "skipped_count": 0,
        "status": "completed" if all(p["status"] == "predicted" for p in preds) else "partially_completed",
        "results": preds,
        "runtime_metadata": {},
    }


@pytest.fixture
def isolated_service():
    """Provides an isolated PropertyService instance with a fresh GenerationService."""
    gen_service = GenerationService()
    runner = ControlledNetSolPRunner(is_mock=True, fixed_solubility=0.654)
    netsolp_adapter = NetSolPAdapter(runner=runner)
    exporter = TmProtBatchExporter()
    importer = TmProtBatchImporter()
    service = PropertyService(
        netsolp_adapter=netsolp_adapter,
        tmprot_exporter=exporter,
        tmprot_importer=importer,
        generation_service_instance=gen_service,
    )
    return service, gen_service, runner


# -----------------------------------------------------------------------------
# Test Cases
# -----------------------------------------------------------------------------

def test_1_netsolp_prediction_single_candidate(isolated_service):
    """Test 1: NetSolP prediction for one candidate."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_001")
    gen_resp = make_generation_response("gen_test_001", [cand])
    gen_service._generation_results["gen_test_001"] = gen_resp

    batch_resp = service.predict_generation_solubility("gen_test_001", allow_mock=True)

    assert batch_resp.status == "partially_completed"  # TmProt not evaluated yet
    assert batch_resp.total_candidates == 1
    assert batch_resp.completed_candidates == 0
    assert batch_resp.partially_completed_candidates == 1
    assert len(batch_resp.items) == 1

    item = batch_resp.items[0]
    assert item.candidate_id == "cand_001"
    assert item.solubility is not None
    assert item.solubility.status == "predicted"
    assert item.solubility.raw_score == 0.654
    assert item.thermostability is None

    # Check candidate metrics directly
    metrics = cand.property_predictions
    assert metrics.solubility_score == 0.654
    assert metrics.solubility_predictor.startswith("NetSolP:")
    assert metrics.solubility_provenance is not None
    assert metrics.is_mock is True
    assert metrics.thermostability_score is None


def test_2_netsolp_prediction_multiple_candidates(isolated_service):
    """Test 2: NetSolP prediction for multiple candidates."""
    service, gen_service, runner = isolated_service
    seq1 = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
    seq2 = "NLYIQWLKDGGPSSGRPPPS"
    seq3 = "DKKEEAEKLKEEAEKLKEEAEK"
    cands = [
        make_candidate("cand_001", sequence=seq1),
        make_candidate("cand_002", sequence=seq2),
        make_candidate("cand_003", sequence=seq3),
    ]
    gen_service._generation_results["gen_test_002"] = make_generation_response("gen_test_002", cands)

    batch_resp = service.predict_generation_solubility("gen_test_002", allow_mock=True)

    assert batch_resp.total_candidates == 3
    assert batch_resp.partially_completed_candidates == 3
    assert len(batch_resp.items) == 3
    for i, c in enumerate(cands):
        assert c.property_predictions.solubility_score == 0.654
        assert batch_resp.items[i].candidate_id == c.candidate_id


def test_3_duplicate_sequence_disambiguation(isolated_service):
    """Test 3: Correct mapping when duplicate sequences belong to different candidate IDs."""
    service, gen_service, runner = isolated_service
    identical_seq = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
    c1 = make_candidate("cand_dup_A", sequence=identical_seq, source_models=["proteinmpnn"])
    c2 = make_candidate("cand_dup_B", sequence=identical_seq, source_models=["esmif1"])
    gen_service._generation_results["gen_test_003"] = make_generation_response("gen_test_003", [c1, c2])

    batch_resp = service.predict_generation_solubility("gen_test_003", allow_mock=True)

    assert batch_resp.total_candidates == 2
    assert batch_resp.items[0].candidate_id == "cand_dup_A"
    assert batch_resp.items[1].candidate_id == "cand_dup_B"
    assert c1.property_predictions.solubility_score == 0.654
    assert c2.property_predictions.solubility_score == 0.654
    assert c1.source_models == ["proteinmpnn"]
    assert c2.source_models == ["esmif1"]


def test_4_one_netsolp_failure_among_successful(isolated_service):
    """Test 4: One NetSolP failure among successful candidates."""
    service, gen_service, runner = isolated_service
    seq_ok1 = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
    seq_fail = "MQIFVKTLTXKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"  # Non-canonical 'X'
    seq_ok2 = "NLYIQWLKDGGPSSGRPPPS"

    cands = [
        make_candidate("cand_ok1", sequence=seq_ok1),
        make_candidate("cand_bad", sequence=seq_fail),
        make_candidate("cand_ok2", sequence=seq_ok2),
    ]
    gen_service._generation_results["gen_test_004"] = make_generation_response("gen_test_004", cands)

    batch_resp = service.predict_generation_solubility("gen_test_004", allow_mock=True)

    assert batch_resp.total_candidates == 3
    assert batch_resp.partially_completed_candidates == 2
    assert batch_resp.failed_candidates == 1
    assert batch_resp.status == "partially_completed"

    # Verify cand_ok1 and cand_ok2 succeeded
    assert cands[0].property_predictions.solubility_score == 0.654
    assert cands[2].property_predictions.solubility_score == 0.654

    # Verify cand_bad failed gracefully
    assert cands[1].property_predictions.solubility_score is None
    prov = cands[1].property_predictions.solubility_provenance or {}
    err_text = str(prov.get("metadata", {}).get("error") or prov.get("error_message") or prov.get("error") or "")
    assert "non-canonical" in err_text.lower()


def test_5_tmprot_batch_export(isolated_service, tmp_path):
    """Test 5: TmProt export for a generation."""
    service, gen_service, runner = isolated_service
    cands = [
        make_candidate("cand_exp_1", sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"),
        make_candidate("cand_exp_2", sequence="NLYIQWLKDGGPSSGRPPPS"),
    ]
    gen_service._generation_results["gen_test_005"] = make_generation_response("gen_test_005", cands, structure_id="1l2y")

    export_res = service.export_generation_thermostability(
        generation_id="gen_test_005",
        output_dir=tmp_path,
        create_zip=True,
    )

    assert export_res["job_id"] == "gen_test_005"
    assert export_res["candidate_count"] == 2
    assert Path(export_res["fasta_path"]).is_file()
    assert Path(export_res["manifest_path"]).is_file()
    assert Path(export_res["zip_path"]).is_file()

    manifest = export_res["manifest"]
    assert manifest.total_candidates == 2
    assert manifest.candidates[0].candidate_id == "cand_exp_1"
    assert manifest.candidates[0].target_id == "1l2y"
    assert manifest.candidates[1].candidate_id == "cand_exp_2"


def test_6_tmprot_result_import_and_candidate_mapping(isolated_service):
    """Test 6: TmProt import and candidate mapping."""
    service, gen_service, runner = isolated_service
    cands = [
        make_candidate("cand_tm_1"),
        make_candidate("cand_tm_2", sequence="NLYIQWLKDGGPSSGRPPPS"),
    ]
    gen_service._generation_results["gen_test_006"] = make_generation_response("gen_test_006", cands)

    return_dict = make_tmprot_return_dict(
        job_id="gen_test_006",
        candidates=cands,
        raw_scores={"cand_tm_1": 68.4, "cand_tm_2": 45.2},
    )

    batch_resp = service.import_generation_thermostability(
        generation_id="gen_test_006",
        source=return_dict,
        allow_mock=True,
    )

    assert batch_resp.total_candidates == 2
    assert batch_resp.status == "partially_completed"  # Solubility not run yet
    assert cands[0].property_predictions.thermostability_score == 68.4
    assert cands[0].property_predictions.thermostability_predictor.startswith("loschmidt/TmProt:")
    assert cands[1].property_predictions.thermostability_score == 45.2


def test_7_invalid_tmprot_sequence_hash_rejection(isolated_service):
    """Test 7: Invalid TmProt sequence/hash correspondence rejection."""
    service, gen_service, runner = isolated_service
    cands = [make_candidate("cand_tamper")]
    gen_service._generation_results["gen_test_007"] = make_generation_response("gen_test_007", cands)

    # Return artifact with corrupted sequence_sha256
    bad_return_dict = make_tmprot_return_dict(
        job_id="gen_test_007",
        candidates=cands,
        hash_override={"cand_tamper": "0" * 64},
    )

    with pytest.raises(HTTPException) as exc_info:
        service.import_generation_thermostability(
            generation_id="gen_test_007",
            source=bad_return_dict,
            allow_mock=True,
        )
    assert exc_info.value.status_code == 400
    assert "mismatch" in str(exc_info.value.detail).lower()


def test_8_tmprot_update_preserves_existing_solubility(isolated_service):
    """Test 8: TmProt update preserving existing solubility results."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_multi_1")
    gen_service._generation_results["gen_test_008"] = make_generation_response("gen_test_008", [cand])

    # Step A: Predict solubility
    service.predict_generation_solubility("gen_test_008", allow_mock=True)
    sol_score = cand.property_predictions.solubility_score
    sol_prov = copy.deepcopy(cand.property_predictions.solubility_provenance)
    assert sol_score == 0.654

    # Step B: Import thermostability
    return_dict = make_tmprot_return_dict("gen_test_008", [cand], raw_scores={"cand_multi_1": 71.5})
    batch_resp = service.import_generation_thermostability("gen_test_008", source=return_dict, allow_mock=True)

    # Verify both exist and overall status is now completed
    assert batch_resp.status == "completed"
    assert cand.property_predictions.solubility_score == sol_score
    assert cand.property_predictions.solubility_provenance == sol_prov
    assert cand.property_predictions.thermostability_score == 71.5


def test_9_netsolp_update_preserves_existing_thermostability(isolated_service):
    """Test 9: NetSolP update preserving existing thermostability results."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_multi_2")
    gen_service._generation_results["gen_test_009"] = make_generation_response("gen_test_009", [cand])

    # Step A: Import thermostability
    return_dict = make_tmprot_return_dict("gen_test_009", [cand], raw_scores={"cand_multi_2": 58.0})
    service.import_generation_thermostability("gen_test_009", source=return_dict, allow_mock=True)
    tm_score = cand.property_predictions.thermostability_score
    tm_prov = copy.deepcopy(cand.property_predictions.thermostability_provenance)
    assert tm_score == 58.0

    # Step B: Predict solubility
    batch_resp = service.predict_generation_solubility("gen_test_009", allow_mock=True)

    # Verify both exist and overall status is completed
    assert batch_resp.status == "completed"
    assert cand.property_predictions.thermostability_score == tm_score
    assert cand.property_predictions.thermostability_provenance == tm_prov
    assert cand.property_predictions.solubility_score == 0.654


def test_10_both_predictors_succeed_independently(isolated_service):
    """Test 10: Both predictors succeeding independently."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_both_ok")
    gen_service._generation_results["gen_test_010"] = make_generation_response("gen_test_010", [cand])

    service.predict_generation_solubility("gen_test_010", allow_mock=True)
    return_dict = make_tmprot_return_dict("gen_test_010", [cand], raw_scores={"cand_both_ok": 65.0})
    service.import_generation_thermostability("gen_test_010", source=return_dict, allow_mock=True)

    status_resp = service.get_generation_property_status("gen_test_010")
    assert status_resp.status == "completed"
    assert status_resp.completed_candidates == 1
    assert status_resp.items[0].overall_status == "completed"
    assert status_resp.items[0].thermostability.raw_score == 65.0
    assert status_resp.items[0].solubility.raw_score == 0.654


def test_11_both_predictors_fail_independently(isolated_service):
    """Test 11: Both predictors failing independently without corrupting candidate records."""
    service, gen_service, runner = isolated_service
    seq = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
    cand = make_candidate("cand_both_fail", sequence=seq)
    gen_service._generation_results["gen_test_011"] = make_generation_response("gen_test_011", [cand])

    # Configure runner to fail on this sequence
    runner.fail_on_sequences.add(seq)

    # Run NetSolP (fails via runner execution error)
    service.predict_generation_solubility("gen_test_011", allow_mock=True)

    # Import TmProt with failed status
    return_dict = make_tmprot_return_dict(
        "gen_test_011",
        [cand],
        predictions_status={"cand_both_fail": "failed"},
    )
    batch_resp = service.import_generation_thermostability("gen_test_011", source=return_dict, allow_mock=True)

    assert batch_resp.status == "failed"
    assert batch_resp.failed_candidates == 1
    assert cand.property_predictions.solubility_score is None
    assert cand.property_predictions.thermostability_score is None
    assert cand.candidate_id == "cand_both_fail"
    assert cand.sequence_length == len(cand.sequence)


def test_12_generator_provenance_immutability(isolated_service):
    """Test 12: Generator provenance remaining unchanged through property prediction."""
    service, gen_service, runner = isolated_service
    orig_prov = [
        ModelProvenanceRecord(
            model_name="esmif1",
            generation_type="ordinary",
            raw_score=0.88,
            generation_parameters={"temp": 0.8},
            timestamp="2026-11-15T10:00:00Z",
        )
    ]
    cand = make_candidate(
        "cand_prov_check",
        source_models=["esmif1"],
        model_scores={"esmif1": 0.88},
        generation_provenance=orig_prov,
    )
    gen_service._generation_results["gen_test_012"] = make_generation_response("gen_test_012", [cand])

    service.predict_generation_solubility("gen_test_012", allow_mock=True)
    return_dict = make_tmprot_return_dict("gen_test_012", [cand], raw_scores={"cand_prov_check": 60.0})
    service.import_generation_thermostability("gen_test_012", source=return_dict, allow_mock=True)

    # Strictly check generator provenance fields
    assert cand.source_models == ["esmif1"]
    assert cand.model_scores == {"esmif1": 0.88}
    assert cand.generation_provenance == orig_prov


def test_13_prediction_provenance_serialization_and_retrieval(isolated_service):
    """Test 13: Prediction provenance surviving schema serialization and retrieval."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_serde")
    gen_service._generation_results["gen_test_013"] = make_generation_response("gen_test_013", [cand])

    service.predict_generation_solubility("gen_test_013", allow_mock=True)
    return_dict = make_tmprot_return_dict("gen_test_013", [cand], raw_scores={"cand_serde": 55.4})
    service.import_generation_thermostability("gen_test_013", source=return_dict, allow_mock=True)

    status_resp = service.get_generation_property_status("gen_test_013")

    # Serialize to dictionary / JSON and re-validate
    dumped = status_resp.model_dump()
    revalidated = BatchPropertyPredictionResponse.model_validate(dumped)

    assert revalidated.status == "completed"
    item = revalidated.items[0]
    assert item.thermostability.raw_score == 55.4
    assert item.solubility.raw_score == 0.654
    assert item.thermostability.units == "°C"
    assert item.solubility.units == "dimensionless"

    # Also check CandidateRecord serialization
    cand_dumped = cand.model_dump()
    cand_revalidated = CandidateRecord.model_validate(cand_dumped)
    assert cand_revalidated.property_predictions.thermostability_score == 55.4
    assert cand_revalidated.property_predictions.solubility_score == 0.654


def test_14_repeated_prediction_preserves_unrelated_fields(isolated_service):
    """Test 14: Repeated prediction calls preserving unrelated existing fields."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_repeat")
    gen_service._generation_results["gen_test_014"] = make_generation_response("gen_test_014", [cand])

    # Run TmProt first
    return_dict1 = make_tmprot_return_dict("gen_test_014", [cand], raw_scores={"cand_repeat": 61.2})
    service.import_generation_thermostability("gen_test_014", source=return_dict1, allow_mock=True)
    assert cand.property_predictions.thermostability_score == 61.2

    # Run NetSolP
    service.predict_generation_solubility("gen_test_014", allow_mock=True)
    assert cand.property_predictions.solubility_score == 0.654
    assert cand.property_predictions.thermostability_score == 61.2

    # Change runner output score and re-run NetSolP
    runner.fixed_solubility = 0.777
    service.predict_generation_solubility("gen_test_014", allow_mock=True)

    # Solubility updated to new score, thermostability remains 61.2
    assert cand.property_predictions.solubility_score == 0.777
    assert cand.property_predictions.thermostability_score == 61.2


def test_mock_quarantine_enforcement(isolated_service):
    """Verify that mock prediction is strictly rejected when allow_mock=False."""
    service, gen_service, runner = isolated_service
    cand = make_candidate("cand_quarantine")
    gen_service._generation_results["gen_test_quarantine"] = make_generation_response("gen_test_quarantine", [cand])

    # allow_mock=False must raise HTTPException(400) because runner.is_mock == True
    with pytest.raises(HTTPException) as exc_info:
        service.predict_generation_solubility("gen_test_quarantine", allow_mock=False)
    assert exc_info.value.status_code == 400
    assert "mock" in str(exc_info.value.detail).lower()
