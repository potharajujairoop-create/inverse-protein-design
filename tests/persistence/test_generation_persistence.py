"""Comprehensive persistence tests for GenerationService, CandidateRepository, and GenerationRepository (Milestone 1C-E1).

Tests verify:
1. Durable persistence across all 3 baseline generators.
2. Lossless retrieval from same service instance and freshly recreated service instance (reconstructed from DB).
3. Exact candidate sequence, order, and multi-model provenance preservation.
4. Candidate deduplication across generations (reuse of CandidateModel rows).
5. Distinct sequence isolation.
6. Canonical 72-character candidate ID format in database and 17-character ID format in API layer.
7. Truncated candidate ID lookup and collision detection in CandidateRepository.
8. Atomicity and rollback semantics upon database error.
9. Multi-model provenance attempt tracking and raw metadata fidelity.
"""

import hashlib
import os
import uuid
from typing import Dict, List
from unittest.mock import MagicMock, patch
import pytest
from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import sessionmaker, Session

from backend.main import app
from backend.services.structure_service import structure_service
from backend.services.generation_service import GenerationService
from backend.schemas.generation import BaselineGenerationRequest
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator
from backend.persistence.models.generation import (
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.generation_repo import GenerationRepository

REAL_1L2Y_PATH = os.path.join("sample_data", "1L2Y.pdb")


@pytest.fixture
def session_factory(test_engine):
    """Provide a session factory bound to the in-memory test database."""
    return sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def _setup_structure(struct_id: str = "struct_test_1"):
    """Register and process a mock structure in structure_service."""
    structure_service.clear()
    
    mock_upload = MagicMock()
    mock_upload.structure_id = struct_id
    mock_upload.original_filename = "1L2Y.pdb"
    mock_upload.file_path = REAL_1L2Y_PATH
    structure_service._structures[struct_id] = mock_upload

    mock_processed = MagicMock()
    mock_processed.structure_id = struct_id
    mock_processed.validation_status = "PASSED"
    mock_processed.selected_chain = "A"
    mock_processed.model_id = 0
    mock_processed.extracted_sequence = "NLYIQWLKDGGPSSGRPPPS"
    mock_processed.sequence_length = 20
    mock_processed.proteinsolver_compatible = True
    mock_processed.proteinmpnn_compatible = True
    mock_processed.esmif1_compatible = True
    mock_processed.validation_errors = []
    structure_service._processed_results[struct_id] = mock_processed


def _build_test_orchestrator(
    ps_sequences: List[str] = None,
    mpnn_sequences: List[str] = None,
    esm_sequences: List[str] = None,
) -> UnifiedInverseFoldingOrchestrator:
    """Build orchestrator with mocked adapters producing specified sequence lists."""
    if ps_sequences is None:
        ps_sequences = ["NLYIQWLKDGGPSSGRPPPS"]  # Native match
    if mpnn_sequences is None:
        mpnn_sequences = ["NLYIQWLKDGGPSSGRPPPS"]  # Duplicate across PS and MPNN
    if esm_sequences is None:
        esm_sequences = ["ALYIQWLKDGGPSSGRPPPA"]  # Novel variant

    ps_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    ps_adapter.model_name = "proteinsolver"
    ps_adapter.is_loaded.return_value = True
    ps_adapter.is_compatible.return_value = True
    ps_adapter.generate_candidates.return_value = [
        CandidateRecord(
            candidate_id=f"cand_ps_{i}",
            sequence=seq,
            sequence_length=len(seq),
            source_models=["proteinsolver"],
            generation_types=["ordinary"],
            model_scores={"proteinsolver": 1.40 + i * 0.1},
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name="proteinsolver",
                    generation_type="ordinary",
                    raw_score=1.40 + i * 0.1,
                    generation_parameters={"temperature": 1.0, "seed": 42},
                    timestamp="2026-11-16T12:00:00Z",
                )
            ],
        )
        for i, seq in enumerate(ps_sequences)
    ]

    mpnn_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    mpnn_adapter.model_name = "proteinmpnn"
    mpnn_adapter.is_loaded.return_value = True
    mpnn_adapter.is_compatible.return_value = True
    mpnn_adapter.generate_candidates.return_value = [
        CandidateRecord(
            candidate_id=f"cand_mpnn_{i}",
            sequence=seq,
            sequence_length=len(seq),
            source_models=["proteinmpnn"],
            generation_types=["ordinary"],
            model_scores={"proteinmpnn": 0.85 + i * 0.05},
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name="proteinmpnn",
                    generation_type="ordinary",
                    raw_score=0.85 + i * 0.05,
                    generation_parameters={"temperature": 1.0, "seed": 42},
                    timestamp="2026-11-16T12:00:01Z",
                )
            ],
        )
        for i, seq in enumerate(mpnn_sequences)
    ]

    esm_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    esm_adapter.model_name = "esmif1"
    esm_adapter.is_loaded.return_value = True
    esm_adapter.is_compatible.return_value = True
    esm_adapter.generate_candidates.return_value = [
        CandidateRecord(
            candidate_id=f"cand_esm_{i}",
            sequence=seq,
            sequence_length=len(seq),
            source_models=["esmif1"],
            generation_types=["ordinary"],
            model_scores={"esmif1": -2.10 - i * 0.1},
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name="esmif1",
                    generation_type="ordinary",
                    raw_score=-2.10 - i * 0.1,
                    generation_parameters={"temperature": 1.0, "seed": 42},
                    timestamp="2026-11-16T12:00:02Z",
                )
            ],
        )
        for i, seq in enumerate(esm_sequences)
    ]

    orchestrator = UnifiedInverseFoldingOrchestrator(
        adapters={
            "proteinsolver": ps_adapter,
            "proteinmpnn": mpnn_adapter,
            "esmif1": esm_adapter,
        },
        device="cpu",
    )
    return orchestrator


# ==============================================================================
# 1. Generation Persistence & Lossless Reconstruction
# ==============================================================================

def test_generation_persistence_and_database_rows(session_factory):
    """Test that baseline generation atomically writes GenerationModel, CandidateModel, and GenerationCandidateModel rows."""
    _setup_structure("struct_1")
    orch = _build_test_orchestrator()
    service = GenerationService(orchestrator=orch, session_factory=session_factory)

    req = BaselineGenerationRequest(
        structure_id="struct_1",
        selected_chain_id="A",
        model_index=0,
        num_sequences_per_model=1,
        temperature=1.0,
        seed=42,
    )
    res = service.generate_baseline(req)

    assert res.generation_id.startswith("gen_")
    assert res.unique_candidates_count == 2  # 1 native (shared by PS+MPNN), 1 novel (ESM)
    assert res.total_candidates_generated == 3

    # Inspect SQLite database rows directly
    with session_factory() as session:
        # Check GenerationModel
        gen_row = session.get(GenerationModel, res.generation_id)
        assert gen_row is not None
        assert gen_row.generation_id == res.generation_id
        assert gen_row.status == "completed"
        assert gen_row.total_candidates == 2

        # Check CandidateModel count (exactly 2 unique sequences)
        cands = list(session.scalars(select(CandidateModel)).all())
        assert len(cands) == 2

        # Check GenerationCandidateModel count (3 total provenance occurrences)
        provs = list(session.scalars(select(GenerationCandidateModel)).all())
        assert len(provs) == 3


def test_retrieval_same_service_instance(session_factory):
    """Test that get_generation returns cached result when called on same service instance."""
    _setup_structure("struct_1")
    orch = _build_test_orchestrator()
    service = GenerationService(orchestrator=orch, session_factory=session_factory)

    req = BaselineGenerationRequest(structure_id="struct_1")
    res1 = service.generate_baseline(req)
    res2 = service.get_generation(res1.generation_id)

    assert res1 is res2  # Exact cached object


def test_retrieval_service_recreation_lossless_reconstruction(session_factory):
    """Test that a brand new GenerationService instance reconstructs generation results losslessly from SQLite."""
    _setup_structure("struct_1")
    orch = _build_test_orchestrator()
    service1 = GenerationService(orchestrator=orch, session_factory=session_factory)

    req = BaselineGenerationRequest(
        structure_id="struct_1",
        selected_chain_id="A",
        model_index=0,
        temperature=1.2,
        seed=999,
    )
    original_res = service1.generate_baseline(req)
    gen_id = original_res.generation_id

    # Create completely fresh service instance (simulating server restart)
    service2 = GenerationService(orchestrator=None, session_factory=session_factory)
    assert gen_id not in service2._generation_results

    reconstructed_res = service2.get_generation(gen_id)

    # Validate comprehensive equality
    assert reconstructed_res.generation_id == original_res.generation_id
    assert reconstructed_res.structure_id == original_res.structure_id
    assert reconstructed_res.selected_chain == original_res.selected_chain
    assert reconstructed_res.model_index == original_res.model_index
    assert reconstructed_res.target_sequence == original_res.target_sequence
    assert reconstructed_res.target_sequence_length == original_res.target_sequence_length
    assert reconstructed_res.overall_status == original_res.overall_status
    assert reconstructed_res.total_candidates_generated == original_res.total_candidates_generated
    assert reconstructed_res.unique_candidates_count == original_res.unique_candidates_count
    assert reconstructed_res.novel_candidates_count == original_res.novel_candidates_count
    assert reconstructed_res.duplicate_candidates_count == original_res.duplicate_candidates_count
    assert len(reconstructed_res.candidates) == len(original_res.candidates)

    # Validate candidate-level fidelity
    for orig_cand, recon_cand in zip(original_res.candidates, reconstructed_res.candidates):
        assert recon_cand.candidate_id == orig_cand.candidate_id
        assert recon_cand.sequence == orig_cand.sequence
        assert recon_cand.sequence_length == orig_cand.sequence_length
        assert recon_cand.source_models == orig_cand.source_models
        assert recon_cand.generation_types == orig_cand.generation_types
        assert recon_cand.identical_to_target == orig_cand.identical_to_target
        assert recon_cand.duplicate_status == orig_cand.duplicate_status
        assert recon_cand.occurrence_count == orig_cand.occurrence_count
        assert recon_cand.model_scores == orig_cand.model_scores
        assert len(recon_cand.generation_provenance) == len(orig_cand.generation_provenance)


def test_candidate_ordering_strictly_preserved(session_factory):
    """Test that the candidate order generated is preserved upon database reconstruction."""
    _setup_structure("struct_1")
    # Define 3 distinct sequences across the 3 models
    seq1 = "NLYIQWLKDGGPSSGRPPPS"
    seq2 = "ALYIQWLKDGGPSSGRPPPA"
    seq3 = "KLYIQWLKDGGPSSGRPPPK"

    orch = _build_test_orchestrator(
        ps_sequences=[seq1],
        mpnn_sequences=[seq2],
        esm_sequences=[seq3],
    )
    service = GenerationService(orchestrator=orch, session_factory=session_factory)
    res = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))

    expected_sequences = [c.sequence for c in res.candidates]
    gen_id = res.generation_id

    # Clear cache and retrieve from DB
    service.clear()
    reconstructed = service.get_generation(gen_id)
    actual_sequences = [c.sequence for c in reconstructed.candidates]

    assert actual_sequences == expected_sequences


def test_multimodel_provenance_and_attempt_tracking(session_factory):
    """Test that multi-model candidate duplicate occurrences record distinct provenance with correct attempt numbers."""
    _setup_structure("struct_1")
    seq_shared = "NLYIQWLKDGGPSSGRPPPS"
    orch = _build_test_orchestrator(
        ps_sequences=[seq_shared],
        mpnn_sequences=[seq_shared],
        esm_sequences=[seq_shared],
    )
    service = GenerationService(orchestrator=orch, session_factory=session_factory)
    res = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))

    assert res.unique_candidates_count == 1
    assert res.total_candidates_generated == 3

    cand = res.candidates[0]
    assert set(cand.source_models) == {"proteinsolver", "proteinmpnn", "esmif1"}
    assert len(cand.generation_provenance) == 3

    # Check database records
    with session_factory() as session:
        gen_repo = GenerationRepository(session)
        provs = gen_repo.get_provenance_records(res.generation_id)
        assert len(provs) == 3

        models = {p.model_name for p in provs}
        assert models == {"proteinsolver", "proteinmpnn", "esmif1"}
        for p in provs:
            assert p.attempt_number == 1
            assert p.score is not None


# ==============================================================================
# 2. Candidate Deduplication & Identity Compatibility
# ==============================================================================

def test_repeated_sequence_across_generations_shares_candidate_model(session_factory):
    """Test that generating the same sequence in multiple generation runs reuses CandidateModel without duplicate key error."""
    _setup_structure("struct_1")
    seq_common = "NLYIQWLKDGGPSSGRPPPS"
    orch = _build_test_orchestrator(
        ps_sequences=[seq_common],
        mpnn_sequences=[],
        esm_sequences=[],
    )
    service = GenerationService(orchestrator=orch, session_factory=session_factory)

    # First generation run
    res1 = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))
    # Second generation run with identical sequence
    res2 = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))

    assert res1.generation_id != res2.generation_id

    with session_factory() as session:
        # Exactly 1 candidate in candidates table
        cands = list(session.scalars(select(CandidateModel)).all())
        assert len(cands) == 1
        assert cands[0].sequence_text == seq_common

        # Exactly 2 generations
        gens = list(session.scalars(select(GenerationModel)).all())
        assert len(gens) == 2

        # 2 provenance records (one per generation run pointing to the same candidate_id)
        provs = list(session.scalars(select(GenerationCandidateModel)).all())
        assert len(provs) == 2
        assert provs[0].candidate_id == cands[0].candidate_id
        assert provs[1].candidate_id == cands[0].candidate_id


def test_canonical_69_char_candidate_id_and_17_char_display_id(session_factory):
    """Test that database candidate_id conforms to 69-char ('cand_' + 64 hex) constraint and response exposes 17-char ID."""
    _setup_structure("struct_1")
    seq = "NLYIQWLKDGGPSSGRPPPS"
    expected_sha256 = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    expected_db_id = f"cand_{expected_sha256}"
    expected_api_id = f"cand_{expected_sha256[:12]}"

    orch = _build_test_orchestrator(ps_sequences=[seq], mpnn_sequences=[], esm_sequences=[])
    service = GenerationService(orchestrator=orch, session_factory=session_factory)
    res = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))

    cand_resp = res.candidates[0]
    assert len(cand_resp.candidate_id) == 17
    assert cand_resp.candidate_id == expected_api_id

    with session_factory() as session:
        db_cand = session.get(CandidateModel, expected_db_id)
        assert db_cand is not None
        assert len(db_cand.candidate_id) == 69
        assert db_cand.candidate_id == expected_db_id
        assert db_cand.sequence_sha256 == expected_sha256


def test_candidate_repo_get_by_id_both_lengths(session_factory):
    """Test CandidateRepository.get_by_id resolves both 72-char canonical ID and 17-char truncated ID."""
    with session_factory() as session:
        cand_repo = CandidateRepository(session)
        seq = "NLYIQWLKDGGPSSGRPPPS"
        cand, created = cand_repo.create_or_get(seq)
        session.commit()

        canonical_id = cand.candidate_id
        truncated_id = f"cand_{cand.sequence_sha256[:12]}"

        # Lookup by 72-character canonical ID
        res_full = cand_repo.get_by_id(canonical_id)
        assert res_full is not None
        assert res_full.candidate_id == canonical_id

        # Lookup by 17-character truncated ID
        res_trunc = cand_repo.get_by_id(truncated_id)
        assert res_trunc is not None
        assert res_trunc.candidate_id == canonical_id

        # Non-existent ID
        assert cand_repo.get_by_id("cand_000000000000") is None


def test_candidate_repo_prefix_collision_raises_error(session_factory):
    """Test CandidateRepository.get_by_truncated_id raises CandidateSequenceCollisionError on ambiguous prefix."""
    with session_factory() as session:
        # Create two CandidateModel instances with artificially colliding prefixes
        # (simulating rare hash prefix collision)
        shared_prefix = "cand_aabbccddeeff"
        cand1 = CandidateModel(
            candidate_id=f"{shared_prefix}1111111111111111111111111111111111111111111111111111",
            sequence_sha256="aabbccddeeff1111111111111111111111111111111111111111111111111111",
            sequence_text="ACDEFGHIKLMNPQRSTVWY",
            sequence_length=20,
        )
        cand2 = CandidateModel(
            candidate_id=f"{shared_prefix}2222222222222222222222222222222222222222222222222222",
            sequence_sha256="aabbccddeeff2222222222222222222222222222222222222222222222222222",
            sequence_text="YWVTRSQPNMLKIHGFEDCA",
            sequence_length=20,
        )
        session.add(cand1)
        session.add(cand2)
        session.commit()

        cand_repo = CandidateRepository(session)
        with pytest.raises(CandidateSequenceCollisionError) as exc_info:
            cand_repo.get_by_id(shared_prefix)

        assert shared_prefix in str(exc_info.value)
        assert "Candidate collision detected" in str(exc_info.value)


def test_candidate_repo_mismatched_sequence_text_raises_error(session_factory):
    """Test CandidateRepository.create_or_get detects mismatch if an existing ID has different sequence text."""
    with session_factory() as session:
        cand_repo = CandidateRepository(session)
        seq = "NLYIQWLKDGGPSSGRPPPS"
        cand, _ = cand_repo.create_or_get(seq)
        session.commit()

        # Mutate the in-memory sequence of candidate model to simulate corrupted storage
        cand.sequence_text = "M" * 20
        session.flush()

        with pytest.raises(CandidateSequenceCollisionError):
            cand_repo.create_or_get(seq)


# ==============================================================================
# 3. Atomicity and Rollback Semantics
# ==============================================================================

def test_atomicity_and_rollback_on_persistence_failure(session_factory):
    """Test that any exception during database persistence rolls back the entire transaction without leaving orphan records."""
    _setup_structure("struct_1")
    orch = _build_test_orchestrator()
    service = GenerationService(orchestrator=orch, session_factory=session_factory)

    # Patch GenerationRepository.add_provenance to simulate a database failure mid-transaction
    with patch.object(GenerationRepository, "add_provenance", side_effect=RuntimeError("Simulated DB IO Failure")):
        with pytest.raises(HTTPException) as exc_info:
            service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))

        assert exc_info.value.status_code == 500
        assert "Failed to persist sequence generation results" in exc_info.value.detail

    # Verify zero partial records in database
    with session_factory() as session:
        gen_count = session.scalar(select(func.count(GenerationModel.generation_id)))
        prov_count = session.scalar(select(func.count(GenerationCandidateModel.provenance_id)))
        cand_count = session.scalar(select(func.count(CandidateModel.candidate_id)))

        assert gen_count == 0
        assert prov_count == 0
        assert cand_count == 0

    # Verify service memory cache is clean
    assert len(service._generation_results) == 0

    # Verify subsequent valid generation succeeds cleanly
    clean_res = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))
    assert clean_res.generation_id.startswith("gen_")
    with session_factory() as session:
        assert session.scalar(select(func.count(GenerationModel.generation_id))) == 1


# ==============================================================================
# 4. Error Handling & Edge Cases
# ==============================================================================

def test_get_generation_404_when_not_found(session_factory):
    """Test get_generation raises 404 for unknown generation_id."""
    service = GenerationService(session_factory=session_factory)
    with pytest.raises(HTTPException) as exc_info:
        service.get_generation("gen_nonexistent")
    assert exc_info.value.status_code == 404


def test_empty_candidates_persistence_and_reconstruction(session_factory):
    """Test Case B (successful models producing 0 candidates) persists cleanly and reconstructs correctly."""
    _setup_structure("struct_1")
    orch = _build_test_orchestrator(
        ps_sequences=[],
        mpnn_sequences=[],
        esm_sequences=[],
    )
    service = GenerationService(orchestrator=orch, session_factory=session_factory)
    res = service.generate_baseline(BaselineGenerationRequest(structure_id="struct_1"))

    assert res.overall_status == "no_candidates_produced"
    assert res.unique_candidates_count == 0
    assert len(res.candidates) == 0

    # Clear memory cache and reconstruct from database
    service.clear()
    reconstructed = service.get_generation(res.generation_id)
    assert reconstructed.overall_status == "no_candidates_produced"
    assert reconstructed.unique_candidates_count == 0
    assert len(reconstructed.candidates) == 0
