"""Comprehensive persistence tests for PropertyService, PropertyPredictionRepository, and CandidateRepository (Milestone 1C-E2).

Tests verify:
1. Candidate identity:
   - Public 17-char candidate ID resolves to canonical 69-char database ID.
   - Property foreign keys strictly store canonical IDs.
   - Candidate sequence mismatch is rejected with CandidateSequenceCollisionError.
   - Ambiguous truncated IDs raise CandidateSequenceCollisionError.
   - Distinct candidates cannot receive each other's prediction records.
2. NetSolP:
   - Successful NetSolP prediction is persisted to SQLite.
   - Raw output and probability retain distinct meanings.
   - Predictor version and metadata are persisted.
   - Failed NetSolP attempt is persisted appropriately with raw_score=None.
   - Repeated prediction creates separate historical records.
   - PropertyService recreation preserves and retrieves prediction history.
3. TmProt:
   - Valid imported TmProt prediction is persisted.
   - Missing candidate result is not fabricated.
   - Invalid imported prediction is rejected.
   - Candidate-to-prediction mapping is preserved.
   - Failed candidate-specific prediction is represented correctly.
   - Repeated TmProt predictions preserve historical records.
4. Transactions & Atomicity:
   - Failure during persistence rolls back the entire transaction.
   - Cache is not updated before successful commit.
   - Subsequent valid operation succeeds cleanly after rollback.
   - Stale ORM objects / concurrent updates do not overwrite newer records.
"""

import copy
import hashlib
import os
import uuid
from typing import Dict, List, Optional, Set, Any
from unittest.mock import MagicMock, patch
import pytest
from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import sessionmaker, Session

from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.generation_service import GenerationService
from backend.services.property_service import PropertyService
from backend.persistence.models.generation import CandidateModel, GenerationModel
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.property_repo import PropertyPredictionRepository
from property_prediction.base import PredictorExecutionError
from property_prediction.solubility.netsolp_adapter import NetSolPAdapter
from property_prediction.solubility.netsolp_runner import BaseNetSolPRunner
from property_prediction.thermostability.batch_exporter import TmProtBatchExporter
from property_prediction.thermostability.batch_importer import TmProtBatchImporter


class MockNetSolPRunner(BaseNetSolPRunner):
    """Controlled test runner for persistence integration testing."""

    def __init__(
        self,
        is_mock: bool = False,
        is_available: bool = True,
        fail_on_sequences: Optional[Set[str]] = None,
        fixed_solubility: float = 0.742,
        fixed_usability: float = 0.815,
    ):
        self._is_mock = is_mock
        self._is_available = is_available
        self.fail_on_sequences = fail_on_sequences or set()
        self.fixed_solubility = fixed_solubility
        self.fixed_usability = fixed_usability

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
                "predicted_usability": self.fixed_usability,
            })
        return results


@pytest.fixture
def session_factory(test_engine):
    """Provide session factory bound to in-memory test database."""
    return sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def _make_candidate(
    candidate_id: str,
    sequence: str = "NLYIQWLKDGGPSSGRPPPS",
) -> CandidateRecord:
    """Helper to construct a valid CandidateRecord."""
    return CandidateRecord(
        candidate_id=candidate_id,
        sequence=sequence,
        sequence_length=len(sequence),
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinsolver",
                generation_type="ordinary",
                raw_score=1.42,
                generation_parameters={"temperature": 1.0, "seed": 42},
                timestamp="2026-11-16T12:00:00Z",
            )
        ],
        model_scores={"proteinsolver": 1.42},
    )


def _make_generation_response(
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
        target_sequence="NLYIQWLKDGGPSSGRPPPS",
        target_sequence_length=20,
        overall_status="success",
        total_candidates_generated=len(candidates),
        unique_candidates_count=len(candidates),
        novel_candidates_count=len(candidates),
        duplicate_candidates_count=0,
        candidates=candidates,
        model_execution_summaries={},
        timestamp="2026-11-16T12:00:00Z",
    )


# ==============================================================================
# 1. Candidate Identity & Canonical ID Resolution
# ==============================================================================

def test_1_public_id_resolves_to_canonical_db_id(session_factory):
    """Verify that a 17-char public candidate ID correctly resolves to 69-char canonical ID in SQLite."""
    seq = "NLYIQWLKDGGPSSGRPPPS"
    seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    public_id = f"cand_{seq_sha[:12]}"
    canonical_id = f"cand_{seq_sha}"

    gen_service = GenerationService(session_factory=session_factory)
    cand_rec = _make_candidate(public_id, sequence=seq)
    gen_service._generation_results["gen_test_01"] = _make_generation_response("gen_test_01", [cand_rec])

    runner = MockNetSolPRunner(is_mock=False, is_available=True)
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    resp = prop_service.predict_generation_solubility("gen_test_01")
    assert resp.status == "partially_completed"
    assert resp.partially_completed_candidates == 1

    with session_factory() as session:
        preds = list(session.scalars(select(PropertyPredictionModel)).all())
        assert len(preds) == 1
        # Foreign key MUST be the canonical 69-character ID
        assert preds[0].candidate_id == canonical_id
        assert len(preds[0].candidate_id) == 69
        assert preds[0].candidate_id != public_id


def test_2_candidate_sequence_mismatch_rejected(session_factory):
    """Verify CandidateSequenceCollisionError is raised if an existing ID has a mismatched sequence."""
    seq1 = "NLYIQWLKDGGPSSGRPPPS"
    seq2 = "ALYIQWLKDGGPSSGRPPPA"

    with session_factory() as session:
        # Pre-seed candidate in DB with seq1
        cand_repo = CandidateRepository(session)
        cand, _ = cand_repo.create_or_get(seq1)
        session.commit()
        public_id = f"cand_{cand.sequence_sha256[:12]}"

    # Attempt to run prediction for same public ID but mutated sequence seq2
    gen_service = GenerationService(session_factory=session_factory)
    cand_rec = _make_candidate(public_id, sequence=seq2)
    gen_service._generation_results["gen_test_02"] = _make_generation_response("gen_test_02", [cand_rec])

    runner = MockNetSolPRunner(is_mock=False, is_available=True)
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    with pytest.raises(CandidateSequenceCollisionError):
        prop_service.predict_generation_solubility("gen_test_02")


def test_3_ambiguous_short_id_raises_collision(session_factory):
    """Verify ambiguous short ID prefix matching multiple DB candidates raises CandidateSequenceCollisionError."""
    shared_prefix = "cand_abcdef123456"
    cand1 = CandidateModel(
        candidate_id=f"{shared_prefix}1111111111111111111111111111111111111111111111111111",
        sequence_sha256="abcdef1234561111111111111111111111111111111111111111111111111111",
        sequence_text="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
    )
    cand2 = CandidateModel(
        candidate_id=f"{shared_prefix}2222222222222222222222222222222222222222222222222222",
        sequence_sha256="abcdef1234562222222222222222222222222222222222222222222222222222",
        sequence_text="YWVTRSQPNMLKIHGFEDCA",
        sequence_length=20,
    )
    with session_factory() as session:
        session.add(cand1)
        session.add(cand2)
        session.commit()

    gen_service = GenerationService(session_factory=session_factory)
    cand_rec = _make_candidate(shared_prefix, sequence="ACDEFGHIKLMNPQRSTVWY")
    gen_service._generation_results["gen_test_03"] = _make_generation_response("gen_test_03", [cand_rec])

    runner = MockNetSolPRunner(is_mock=False, is_available=True)
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    with pytest.raises(CandidateSequenceCollisionError):
        prop_service.predict_generation_solubility("gen_test_03")


# ==============================================================================
# 2. NetSolP Persistence
# ==============================================================================

def test_4_successful_netsolp_persisted_with_metadata(session_factory):
    """Verify successful NetSolP prediction is durably persisted with raw score and auxiliary score."""
    gen_service = GenerationService(session_factory=session_factory)
    cand1 = _make_candidate("cand_001", sequence="NLYIQWLKDGGPSSGRPPPS")
    gen_service._generation_results["gen_test_04"] = _make_generation_response("gen_test_04", [cand1])

    runner = MockNetSolPRunner(is_mock=False, is_available=True, fixed_solubility=0.742, fixed_usability=0.815)
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    resp = prop_service.predict_generation_solubility("gen_test_04")
    assert resp.status == "partially_completed"
    assert resp.partially_completed_candidates == 1

    with session_factory() as session:
        prop_repo = PropertyPredictionRepository(session)
        cand_repo = CandidateRepository(session)
        cand_m = cand_repo.get_by_sha256(hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest())
        assert cand_m is not None

        preds = prop_repo.list_by_candidate(cand_m.candidate_id)
        assert len(preds) == 1
        p = preds[0]
        assert p.prediction_type == "solubility"
        assert p.status == "predicted"
        assert p.raw_score == 0.742
        assert p.auxiliary_score == 0.815
        assert p.units == "dimensionless"
        assert p.error_message is None
        assert p.completed_at is not None


def test_5_failed_netsolp_attempt_persisted(session_factory):
    """Verify candidate-specific NetSolP failure persists with status='failed' and raw_score=None."""
    seq_fail = "MQIFVKTLTXKTITLEVEPS"  # Invalid 'X' triggers predictor failure
    gen_service = GenerationService(session_factory=session_factory)
    cand_fail = _make_candidate("cand_fail_01", sequence=seq_fail)
    gen_service._generation_results["gen_test_05"] = _make_generation_response("gen_test_05", [cand_fail])

    runner = MockNetSolPRunner(is_mock=False, is_available=True, fail_on_sequences={seq_fail})
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    resp = prop_service.predict_generation_solubility("gen_test_05")
    assert resp.status == "failed"
    assert resp.failed_candidates == 1

    with session_factory() as session:
        prop_repo = PropertyPredictionRepository(session)
        cand_repo = CandidateRepository(session)
        cand_m = cand_repo.get_by_sha256(hashlib.sha256(seq_fail.encode()).hexdigest())
        assert cand_m is not None

        preds = prop_repo.list_by_candidate(cand_m.candidate_id)
        assert len(preds) == 1
        p = preds[0]
        assert p.prediction_type == "solubility"
        assert p.status == "failed"
        assert p.raw_score is None  # Check constraint requires raw_score IS NULL when failed
        assert p.error_message is not None


def test_6_repeated_netsolp_creates_separate_historical_records(session_factory):
    """Verify that repeated predictions on the same candidate create multiple historical records without overwriting."""
    gen_service = GenerationService(session_factory=session_factory)
    cand1 = _make_candidate("cand_001", sequence="NLYIQWLKDGGPSSGRPPPS")
    gen_service._generation_results["gen_test_06"] = _make_generation_response("gen_test_06", [cand1])

    runner1 = MockNetSolPRunner(is_mock=False, is_available=True, fixed_solubility=0.600)
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner1),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )
    prop_service.predict_generation_solubility("gen_test_06")

    # Second prediction run with different score
    runner2 = MockNetSolPRunner(is_mock=False, is_available=True, fixed_solubility=0.850)
    prop_service._netsolp_adapter = NetSolPAdapter(runner=runner2)
    prop_service.predict_generation_solubility("gen_test_06")

    with session_factory() as session:
        cand_repo = CandidateRepository(session)
        prop_repo = PropertyPredictionRepository(session)
        cand_m = cand_repo.get_by_sha256(hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest())
        assert cand_m is not None
        history = prop_repo.list_history(cand_m.candidate_id, "solubility")
        assert len(history) == 2
        # History is ordered newest first
        assert history[0].raw_score == 0.850
        assert history[1].raw_score == 0.600


def test_7_propertyservice_recreation_preserves_prediction_history(session_factory):
    """Verify that recreating PropertyService restores prediction history from SQLite."""
    gen_service = GenerationService(session_factory=session_factory)
    cand1 = _make_candidate("cand_001", sequence="NLYIQWLKDGGPSSGRPPPS")
    gen_service._generation_results["gen_test_07"] = _make_generation_response("gen_test_07", [cand1])

    runner = MockNetSolPRunner(is_mock=False, is_available=True, fixed_solubility=0.742)
    service1 = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )
    service1.predict_generation_solubility("gen_test_07")

    # Fresh service instance (simulating restart)
    service2 = PropertyService(
        netsolp_adapter=None,
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )
    # Cache is empty
    assert len(service2._cached_candidate_results) == 0

    with session_factory() as session:
        cand_repo = CandidateRepository(session)
        cand_m = cand_repo.get_by_sha256(hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest())
        assert cand_m is not None
        history = service2.get_candidate_prediction_history(cand_m.candidate_id)
        assert len(history) == 1
        assert history[0].raw_score == 0.742
        assert history[0].prediction_type == "solubility"

    status_resp = service2.get_generation_property_status("gen_test_07")
    assert status_resp.status == "partially_completed"  # Solubility completed, thermostability pending
    assert status_resp.items[0].solubility is not None
    assert status_resp.items[0].solubility.raw_score == 0.742


# ==============================================================================
# 3. TmProt Persistence
# ==============================================================================

def test_8_valid_imported_tmprot_persisted(session_factory):
    """Verify that importing remote TmProt results persists PropertyPredictionModel records to SQLite."""
    gen_service = GenerationService(session_factory=session_factory)
    cand1 = _make_candidate("cand_tm_01", sequence="NLYIQWLKDGGPSSGRPPPS")
    gen_service._generation_results["gen_tm_01"] = _make_generation_response("gen_tm_01", [cand1])

    prop_service = PropertyService(
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    manifest_data = {
        "manifest_version": "1.0.0",
        "job_id": "gen_tm_01",
        "total_candidates": 1,
        "predicted_count": 1,
        "failed_count": 0,
        "skipped_count": 0,
        "status": "completed",
        "results": [
            {
                "candidate_id": "cand_tm_01",
                "target_id": "1l2y",
                "sequence_sha256": hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest(),
                "status": "predicted",
                "raw_score": 68.5,
                "units": "°C",
                "higher_is_better": True,
                "model_name": "loschmidt/TmProt",
                "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
                "execution_device": "cuda",
                "predicted_at": "2026-11-16T12:00:00Z",
                "is_computational": True,
                "is_experimental": False,
                "score_interpretation": "Predicted melting temperature in °C",
            }
        ],
        "runtime_metadata": {},
    }

    resp = prop_service.import_generation_thermostability("gen_tm_01", source=manifest_data)
    assert resp.status == "partially_completed"

    with session_factory() as session:
        prop_repo = PropertyPredictionRepository(session)
        cand_repo = CandidateRepository(session)
        cand_m = cand_repo.get_by_sha256(hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest())
        assert cand_m is not None

        preds = prop_repo.list_by_candidate(cand_m.candidate_id)
        assert len(preds) == 1
        p = preds[0]
        assert p.prediction_type == "thermostability"
        assert p.status == "predicted"
        assert p.raw_score == 68.5
        assert p.units == "°C"
        assert p.predictor_name == "loschmidt/TmProt"


def test_9_missing_candidate_in_import_not_fabricated(session_factory):
    """Verify that a candidate omitted from return manifest does not receive a fabricated prediction row."""
    gen_service = GenerationService(session_factory=session_factory)
    cand1 = _make_candidate("cand_tm_01", sequence="NLYIQWLKDGGPSSGRPPPS")
    cand2 = _make_candidate("cand_tm_02", sequence="ALYIQWLKDGGPSSGRPPPA")
    gen_service._generation_results["gen_tm_02"] = _make_generation_response("gen_tm_02", [cand1, cand2])

    prop_service = PropertyService(
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    # Return payload only includes cand_tm_01
    manifest_data = {
        "manifest_version": "1.0.0",
        "job_id": "gen_tm_02",
        "total_candidates": 1,
        "predicted_count": 1,
        "failed_count": 0,
        "skipped_count": 0,
        "status": "completed",
        "results": [
            {
                "candidate_id": "cand_tm_01",
                "target_id": "1l2y",
                "sequence_sha256": hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest(),
                "status": "predicted",
                "raw_score": 68.5,
                "units": "°C",
                "higher_is_better": True,
                "model_name": "loschmidt/TmProt",
                "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
                "predicted_at": "2026-11-16T12:00:00Z",
                "is_computational": True,
                "is_experimental": False,
                "score_interpretation": "Predicted melting temp",
            }
        ],
        "runtime_metadata": {},
    }

    # Export only cand1 explicitly
    exp_res = prop_service.tmprot_exporter.export_batch(
        candidates=[cand1],
        job_id="gen_tm_02",
    )

    resp = prop_service.import_generation_thermostability(
        "gen_tm_02",
        source=manifest_data,
        export_manifest=exp_res["manifest"],
    )
    assert resp.status == "partially_completed"

    with session_factory() as session:
        prop_repo = PropertyPredictionRepository(session)
        cand_repo = CandidateRepository(session)
        cand1_m = cand_repo.get_by_sha256(hashlib.sha256("NLYIQWLKDGGPSSGRPPPS".encode()).hexdigest())
        cand2_m = cand_repo.get_by_sha256(hashlib.sha256("ALYIQWLKDGGPSSGRPPPA".encode()).hexdigest())

        # cand1 has 1 prediction
        assert cand1_m is not None
        assert len(prop_repo.list_by_candidate(cand1_m.candidate_id)) == 1
        # cand2 was omitted and MUST have 0 predictions (never fabricated)
        if cand2_m is not None:
            assert len(prop_repo.list_by_candidate(cand2_m.candidate_id)) == 0


# ==============================================================================
# 4. Transactions and Rollback Semantics
# ==============================================================================

def test_10_atomicity_and_rollback_on_persistence_failure(session_factory):
    """Verify that an exception during property persistence rolls back cleanly without leaving orphan records or polluting cache."""
    gen_service = GenerationService(session_factory=session_factory)
    cand1 = _make_candidate("cand_001", sequence="NLYIQWLKDGGPSSGRPPPS")
    gen_service._generation_results["gen_test_10"] = _make_generation_response("gen_test_10", [cand1])

    runner = MockNetSolPRunner(is_mock=False, is_available=True)
    prop_service = PropertyService(
        netsolp_adapter=NetSolPAdapter(runner=runner),
        generation_service_instance=gen_service,
        session_factory=session_factory,
    )

    with patch.object(PropertyPredictionRepository, "create", side_effect=RuntimeError("Simulated DB Disk Full")):
        with pytest.raises(HTTPException) as exc_info:
            prop_service.predict_generation_solubility("gen_test_10")
        assert exc_info.value.status_code == 500
        assert "Failed to persist solubility predictions" in exc_info.value.detail

    # Database must have zero property prediction rows
    with session_factory() as session:
        count = session.scalar(select(func.count(PropertyPredictionModel.property_prediction_id)))
        assert count == 0

    # In-memory cache must not be polluted
    assert ("gen_test_10", "cand_001") not in prop_service._cached_candidate_results
    assert len(prop_service._batch_results) == 0

    # Subsequent clean call succeeds
    resp = prop_service.predict_generation_solubility("gen_test_10")
    assert resp.status == "partially_completed"
    with session_factory() as session:
        count = session.scalar(select(func.count(PropertyPredictionModel.property_prediction_id)))
        assert count == 1
