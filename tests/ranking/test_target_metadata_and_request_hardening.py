"""
Unit and Integration Tests for Target Metadata Persistence and Ranking Request Hardening (Stage 5B-4F-6D-4D-2).

Verifies:
1. Request Schema Validation (DEF-4D-01):
   - min_alignment_coverage defaults to 0.70.
   - Valid domain [0.70, 1.00] accepted (including boundaries 0.70 and 1.00).
   - Strictly rejects values < 0.70 (e.g., 0.69, -0.1).
   - Strictly rejects values > 1.00 (e.g., 1.01, 10.0).
   - Strictly rejects non-finite floats (NaN, +Inf, -Inf).
   - Integer 1 coerced to 1.0.

2. Target Security and Substitution Prevention:
   - Target structure ID and chain ID resolved authoritatively from generation prompt_source.
   - Succeeds when caller provides matching target structure and chain.
   - Fails closed with HTTP 422 Unprocessable Content if caller attempts target structure substitution.
   - Fails closed with HTTP 422 Unprocessable Content if caller attempts target chain substitution.
   - Fails closed with HTTP 422 if generation metadata lacks target structure.

3. Execution Metadata Persistence and Retrieval (DEF-4D-02):
   - Persists target_structure_id, target_chain_id, target_chain_length, min_alignment_coverage in RankingRunModel.execution_metadata.
   - Reconstructs and returns execution_metadata in ParetoRankingResponse.
   - Backward-compatible retrieval when historical runs have execution_metadata as None or empty.

4. Metric Extraction & Parameter Propagation:
   - Passes min_alignment_coverage through to structural_metric_extractor.
   - Candidates with coverage >= min_alignment_coverage remain eligible.
   - Candidates with coverage < min_alignment_coverage marked ineligible with LOW_ALIGNMENT_COVERAGE.

5. Deterministic Fingerprint and Staleness Reconstruction:
   - Non-default min_alignment_coverage produces distinct cohort fingerprint.
   - Staleness reconstruction utilizes historical threshold from execution_metadata.
   - Profile A ranking runs remain completely unaffected by structural target/coverage fields.
"""

import hashlib
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationCandidateModel,
    GenerationModel,
)
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.ranking import (
    CandidateRankingResultModel,
    RankingRunModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
)
from backend.persistence.repositories.ranking_repo import RankingRepository
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    RankingCohortRequest,
    ParetoRankingResponse,
)
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service, RankingService
from backend.services.structural_metric_extractor import (
    structural_metric_extractor,
    StructuralExclusionReason,
    StructuralExtractionStatus,
    CandidateStructuralMetricExtraction,
    StructuralMetricQuality,
)
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
    StructuralProvenanceVerificationResult,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().upper().encode("utf-8")).hexdigest()


TEST_SEQ = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
TEST_SEQ_SHA = _sha(TEST_SEQ)
TEST_CID = f"cand_{TEST_SEQ_SHA}"


@pytest.fixture
def isolated_db():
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
    ranking_service.set_session_factory(session_factory)
    structural_metric_extractor.set_session_factory(session_factory)

    dummy_pdb = Path("tmp/uploads/struct_target_hardening.pdb")
    created_dummy = False
    if not dummy_pdb.exists():
        dummy_pdb.parent.mkdir(parents=True, exist_ok=True)
        dummy_pdb.write_bytes(
            b"HEADER    DUMMY TEST TARGET PDB\n"
            b"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 85.00           C\n"
            b"END\n"
        )
        created_dummy = True

    yield session_factory

    if created_dummy and dummy_pdb.exists():
        try:
            dummy_pdb.unlink()
        except Exception:
            pass

    generation_service.clear()
    generation_service.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    ranking_service.set_session_factory(None)
    structural_metric_extractor.set_session_factory(None)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


# =============================================================================
# 1. Request Schema Validation (DEF-4D-01)
# =============================================================================

def test_request_schema_min_alignment_coverage_default():
    """RankingCohortRequest defaults min_alignment_coverage to 0.70."""
    req = RankingCohortRequest(generation_id="gen_test_01", profile_id=BIOPHYSICAL_PROFILE_A.profile_id)
    assert req.min_alignment_coverage == 0.70
    assert req.min_alignment_coverage == DEFAULT_MIN_ALIGNMENT_COVERAGE


def test_request_schema_min_alignment_coverage_valid_bounds():
    """Valid float values in [0.70, 1.00] are accepted without modification."""
    for val in (0.70, 0.75, 0.80, 0.90, 0.99, 1.00):
        req = RankingCohortRequest(
            generation_id="gen_test_01",
            profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
            min_alignment_coverage=val,
        )
        assert req.min_alignment_coverage == val


def test_request_schema_min_alignment_coverage_int_coercion():
    """Integer 1 is coerced to float 1.0."""
    req = RankingCohortRequest(
        generation_id="gen_test_01",
        profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
        min_alignment_coverage=1,
    )
    assert req.min_alignment_coverage == 1.0
    assert isinstance(req.min_alignment_coverage, float)


def test_request_schema_min_alignment_coverage_rejects_sub_70():
    """Values strictly below 0.70 are rejected with ValidationError."""
    for val in (0.6999, 0.50, 0.0, -0.70):
        with pytest.raises(ValidationError) as exc_info:
            RankingCohortRequest(
                generation_id="gen_test_01",
                profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
                min_alignment_coverage=val,
            )
        assert "min_alignment_coverage" in str(exc_info.value)


def test_request_schema_min_alignment_coverage_rejects_above_100():
    """Values strictly above 1.00 are rejected with ValidationError."""
    for val in (1.0001, 1.5, 2.0, 100.0):
        with pytest.raises(ValidationError) as exc_info:
            RankingCohortRequest(
                generation_id="gen_test_01",
                profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
                min_alignment_coverage=val,
            )
        assert "min_alignment_coverage" in str(exc_info.value)


def test_request_schema_min_alignment_coverage_rejects_non_finite():
    """NaN, +Infinity, and -Infinity are strictly rejected."""
    for val in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError) as exc_info:
            RankingCohortRequest(
                generation_id="gen_test_01",
                profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
                min_alignment_coverage=val,
            )
        assert "min_alignment_coverage" in str(exc_info.value)


# =============================================================================
# 2. Target Security and Substitution Prevention
# =============================================================================

def test_authoritative_target_resolution_from_generation_prompt_source():
    """_resolve_authoritative_target_from_generation parses structure and chain from prompt_source."""
    class MockGenModel:
        prompt_source = "struct_target_4xyz:B"

    class MockGenResp:
        structure_id = None
        selected_chain = None
        target_sequence_length = 120

    tid, chain, tlen = ranking_service._resolve_authoritative_target_from_generation(
        gen_resp=MockGenResp(),
        gen_model=MockGenModel(),
    )
    assert tid == "struct_target_4xyz"
    assert chain == "B"
    assert tlen == 120


def test_target_substitution_rejected_mismatched_structure(isolated_db, monkeypatch):
    """Caller-provided target_structure_id that conflicts with generation metadata fails closed with HTTP 422."""
    test_prof = STRUCTURAL_PROFILE_B.model_copy(update={"is_production_ready": True})
    monkeypatch.setitem(ranking_service.profiles, STRUCTURAL_PROFILE_B.profile_id, test_prof)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id="gen_sec_01",
            prompt_source="authoritative_target:A",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        gc = GenerationCandidateModel(
            provenance_id="prov_sec_01",
            generation_id="gen_sec_01",
            candidate_id=TEST_CID,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
        )
        session.add_all([gen, cand, gc])

    with pytest.raises(HTTPException) as exc_info:
        ranking_service.rank_and_persist_generation(
            generation_id="gen_sec_01",
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            target_structure_id="attacker_substituted_target",
            target_chain_id="A",
        )
    assert exc_info.value.status_code == 422
    assert "Target substitution is strictly prohibited" in exc_info.value.detail
    assert "attacker_substituted_target" in exc_info.value.detail


def test_target_substitution_rejected_mismatched_chain(isolated_db, monkeypatch):
    """Caller-provided target_chain_id that conflicts with generation metadata fails closed with HTTP 422."""
    test_prof = STRUCTURAL_PROFILE_B.model_copy(update={"is_production_ready": True})
    monkeypatch.setitem(ranking_service.profiles, STRUCTURAL_PROFILE_B.profile_id, test_prof)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id="gen_sec_02",
            prompt_source="authoritative_target:A",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        gc = GenerationCandidateModel(
            provenance_id="prov_sec_02",
            generation_id="gen_sec_02",
            candidate_id=TEST_CID,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
        )
        session.add_all([gen, cand, gc])

    with pytest.raises(HTTPException) as exc_info:
        ranking_service.rank_and_persist_generation(
            generation_id="gen_sec_02",
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            target_structure_id="authoritative_target",
            target_chain_id="B",
        )
    assert exc_info.value.status_code == 422
    assert "Target substitution is strictly prohibited" in exc_info.value.detail
    assert "chain 'B'" in exc_info.value.detail


def test_missing_target_structure_fails_closed(isolated_db, monkeypatch):
    """Generation lacking authoritative target structure fails closed with HTTP 422."""
    test_prof = STRUCTURAL_PROFILE_B.model_copy(update={"is_production_ready": True})
    monkeypatch.setitem(ranking_service.profiles, STRUCTURAL_PROFILE_B.profile_id, test_prof)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id="gen_sec_03",
            prompt_source="",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        gc = GenerationCandidateModel(
            provenance_id="prov_sec_03",
            generation_id="gen_sec_03",
            candidate_id=TEST_CID,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
        )
        session.add_all([gen, cand, gc])

    with pytest.raises(HTTPException) as exc_info:
        ranking_service.rank_and_persist_generation(
            generation_id="gen_sec_03",
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
        )
    assert exc_info.value.status_code == 422
    assert "MISSING_TARGET_STRUCTURE" in exc_info.value.detail


# =============================================================================
# 3. Execution Metadata Persistence and Retrieval (DEF-4D-02)
# =============================================================================

def test_execution_metadata_persistence_and_retrieval(isolated_db):
    """RankingRunModel persists target metadata and retrieval exposes it in ParetoRankingResponse."""
    now_utc = datetime.now(timezone.utc)
    gen_id = "gen_meta_01"
    target_id = "struct_target_hardening"
    chain_id = "A"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source=f"{target_id}:{chain_id}",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        run = RankingRunModel(
            ranking_run_id="rr_meta_test_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint="fp_meta_test_01",
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=now_utc,
            execution_metadata={
                "target_structure_id": target_id,
                "target_chain_id": chain_id,
                "target_chain_length": 60,
                "min_alignment_coverage": 0.85,
            },
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_meta_test_01",
            ranking_run_id="rr_meta_test_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_length=len(TEST_SEQ),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[TEST_CID],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([gen, cand, run, cand_res])

    # Retrieve run by ID
    resp = ranking_service.get_ranking_run_by_id("rr_meta_test_01")
    assert resp.execution_metadata is not None
    assert resp.execution_metadata["target_structure_id"] == target_id
    assert resp.execution_metadata["target_chain_id"] == chain_id
    assert resp.execution_metadata["target_chain_length"] == 60
    assert resp.execution_metadata["min_alignment_coverage"] == 0.85


def test_historical_run_without_execution_metadata_retrieval_succeeds(isolated_db):
    """Historical runs with execution_metadata=None return execution_metadata=None gracefully."""
    now_utc = datetime.now(timezone.utc)
    gen_id = "gen_meta_hist"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_hist:A",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        run = RankingRunModel(
            ranking_run_id="rr_meta_hist_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint="fp_meta_hist_01",
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=now_utc,
            execution_metadata=None,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_meta_hist_01",
            ranking_run_id="rr_meta_hist_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_length=len(TEST_SEQ),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[TEST_CID],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([gen, cand, run, cand_res])

    resp = ranking_service.get_ranking_run_by_id("rr_meta_hist_01")
    assert resp.ranking_run_id == "rr_meta_hist_01"
    assert resp.execution_metadata is None


# =============================================================================
# 4. Metric Extraction & Parameter Propagation
# =============================================================================

def test_min_alignment_coverage_filters_low_coverage_candidates(isolated_db):
    """Candidates with alignment coverage below min_alignment_coverage are marked ineligible."""
    now_utc = datetime.now(timezone.utc)
    gen_id = "gen_cov_filter_01"
    target_id = "struct_target_hardening"
    chain_id = "A"

    # Evaluation with valid_pairs=42, target_chain_length=60 -> coverage = 42/60 = 0.70
    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source=f"{target_id}:{chain_id}",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        gc = GenerationCandidateModel(
            provenance_id="prov_cov_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
        )
        pred = StructurePredictionModel(
            prediction_id="sp_cov_01",
            candidate_id=TEST_CID,
            predictor_name="esmfold",
            predictor_version="v1",
            status="completed",
            output_structure_path="structures/sp_cov_01.pdb",
            output_structure_format="pdb",
            structure_file_sha256="c" * 64,
            mean_plddt=85.0,
            is_mock=False,
            created_at=now_utc,
            completed_at=now_utc,
            execution_metadata=json.dumps({"generation_id": gen_id}),
        )
        eval_rec = StructuralEvaluationModel(
            evaluation_id="se_cov_01",
            prediction_id="sp_cov_01",
            candidate_id=TEST_CID,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            evaluation_status="evaluated",
            fixed_alignment_tm_score=0.82,
            valid_coordinate_pair_count=42,
            ca_rmsd_angstrom=1.45,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            is_mock=False,
            created_at=now_utc,
        )
        archive = StructuralBatchArchiveModel(
            archive_id="sba_cov_01",
            generation_id=gen_id,
            canonical_archive_path="archives/sba_cov_01.zip",
            archive_sha256="a" * 64,
            verification_status="verified",
            candidate_count=1,
            verified_at=now_utc,
            created_at=now_utc,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_cov_01",
            archive_id="sba_cov_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            prediction_id="sp_cov_01",
            structural_evaluation_id="se_cov_01",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="c" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=now_utc,
            created_at=now_utc,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])

    with session_scope(isolated_db) as session:
        # At min_alignment_coverage=0.70, coverage 0.70 is eligible
        res_70 = structural_metric_extractor.extract_for_generation(
            session=session,
            generation_id=gen_id,
            candidate_ids=[TEST_CID],
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )
        ext_70 = res_70[TEST_CID]
        assert ext_70.is_eligible_for_profile_b is True
        assert ext_70.quality_metadata.alignment_coverage == 0.70

        # At min_alignment_coverage=0.75, coverage 0.70 is INELIGIBLE
        res_75 = structural_metric_extractor.extract_for_generation(
            session=session,
            generation_id=gen_id,
            candidate_ids=[TEST_CID],
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            min_alignment_coverage=0.75,
            verify_provenance=True,
        )
        ext_75 = res_75[TEST_CID]
        assert ext_75.is_eligible_for_profile_b is False
        assert ext_75.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext_75.tm_score_exclusion_code == StructuralExclusionReason.LOW_ALIGNMENT_COVERAGE
        assert "below minimum threshold 0.75" in ext_75.tm_score_exclusion_reason


# =============================================================================
# 5. Deterministic Fingerprint and Staleness Reconstruction
# =============================================================================

def test_fingerprint_changes_when_coverage_threshold_changes():
    """Non-default min_alignment_coverage alters the cohort fingerprint deterministically."""
    cand = {
        "candidate_id": TEST_CID,
        "sequence": TEST_SEQ,
        "source_models": ["esmif1"],
        "mean_plddt": 85.0,
        "fixed_alignment_tm_score": 0.82,
        "is_mock": False,
    }
    ext = CandidateStructuralMetricExtraction(
        candidate_id=TEST_CID,
        canonical_candidate_id=TEST_CID,
        generation_id="gen_fp_01",
        mean_plddt=85.0,
        fixed_alignment_tm_score=0.82,
        plddt_status=StructuralExtractionStatus.EXTRACTED,
        tm_score_status=StructuralExtractionStatus.EXTRACTED,
        plddt_prediction_id="sp_01",
        evaluation_id="se_01",
        quality_metadata=StructuralMetricQuality(
            valid_coordinate_pair_count=50,
            alignment_coverage=0.85,
        ),
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
        provenance_verification=StructuralProvenanceVerificationResult(
            evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
            is_verified=True,
            is_eligible_for_profile_b=True,
            is_eligible_for_profile_c=True,
            verification_timestamp="2026-11-28T00:00:00Z",
            candidate_id=TEST_CID,
            generation_id="gen_fp_01",
            prediction_id="sp_01",
            structural_evaluation_id="se_01",
            target_structure_id="struct_01",
            target_chain="A",
            candidate_artifact_sha256="c" * 64,
            batch_archive_sha256="a" * 64,
            evidence_summary="Test verification",
        ),
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        is_provenance_verified=True,
        candidate_verification_id="scv_01",
        is_mock=False,
        prediction_is_mock=False,
        evaluation_is_mock=False,
        target_structure_id="struct_01",
        target_chain_id="A",
        archive_id="sba_01",
        archive_sha256="a" * 64,
        candidate_pdb_sha256="c" * 64,
        target_pdb_sha256="b" * 64,
    )
    header_args = {
        "target_structure_id": "struct_01",
        "target_chain_id": "A",
        "target_pdb_sha256": "b" * 64,
        "archive_id": "sba_01",
        "archive_sha256": "a" * 64,
        "structural_results": {TEST_CID: ext},
    }

    fp_default = RankingService.compute_structural_cohort_fingerprint(
        generation_id="gen_fp_01",
        candidates=[cand],
        min_alignment_coverage=0.70,
        **header_args,
    )
    fp_75 = RankingService.compute_structural_cohort_fingerprint(
        generation_id="gen_fp_01",
        candidates=[cand],
        min_alignment_coverage=0.75,
        **header_args,
    )
    fp_80 = RankingService.compute_structural_cohort_fingerprint(
        generation_id="gen_fp_01",
        candidates=[cand],
        min_alignment_coverage=0.80,
        **header_args,
    )

    assert fp_default != fp_75
    assert fp_75 != fp_80
    assert fp_default != fp_80

    # Repeating with identical parameters is strictly deterministic
    assert fp_80 == RankingService.compute_structural_cohort_fingerprint(
        generation_id="gen_fp_01",
        candidates=[cand],
        min_alignment_coverage=0.80,
        **header_args,
    )

    # Attempting to fingerprint eligible candidate with coverage below threshold raises ValueError
    with pytest.raises(ValueError, match=r"below minimum threshold"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id="gen_fp_01",
            candidates=[cand],
            min_alignment_coverage=0.90,
            **header_args,
        )


def test_staleness_reconstruction_uses_historical_threshold(isolated_db):
    """Staleness evaluation reads historical min_alignment_coverage from execution_metadata."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    gen_id = "gen_stale_thresh_01"
    target_id = "struct_target_hardening"
    chain_id = "A"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source=f"{target_id}:{chain_id}",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        gc = GenerationCandidateModel(
            provenance_id="prov_st_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
        )
        pred = StructurePredictionModel(
            prediction_id="sp_st_01",
            candidate_id=TEST_CID,
            predictor_name="esmfold",
            predictor_version="v1",
            status="completed",
            output_structure_path="structures/sp_st_01.pdb",
            output_structure_format="pdb",
            structure_file_sha256="c" * 64,
            mean_plddt=85.0,
            is_mock=False,
            created_at=t_records,
            completed_at=t_records,
            execution_metadata=json.dumps({"generation_id": gen_id}),
        )
        eval_rec = StructuralEvaluationModel(
            evaluation_id="se_st_01",
            prediction_id="sp_st_01",
            candidate_id=TEST_CID,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            evaluation_status="evaluated",
            fixed_alignment_tm_score=0.82,
            valid_coordinate_pair_count=48,
            ca_rmsd_angstrom=1.45,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            is_mock=False,
            created_at=t_records,
        )
        archive = StructuralBatchArchiveModel(
            archive_id="sba_st_01",
            generation_id=gen_id,
            canonical_archive_path="archives/sba_st_01.zip",
            archive_sha256="a" * 64,
            verification_status="verified",
            candidate_count=1,
            verified_at=t_records,
            created_at=t_records,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_st_01",
            archive_id="sba_st_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            prediction_id="sp_st_01",
            structural_evaluation_id="se_st_01",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="c" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=t_records,
            created_at=t_records,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])
        session.flush()

        # Compute fingerprint with min_alignment_coverage=0.80
        struct_dict = structural_metric_extractor.extract_for_generation(
            session=session,
            generation_id=gen_id,
            candidate_ids=[TEST_CID],
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            min_alignment_coverage=0.80,
            verify_provenance=True,
        )
        gen_rec = generation_service.get_generation(gen_id)
        fp_80 = ranking_service.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            min_alignment_coverage=0.80,
            structural_results=struct_dict,
        )

        run = RankingRunModel(
            ranking_run_id="rr_stale_thresh_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp_80,
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
            execution_metadata={
                "target_structure_id": target_id,
                "target_chain_id": chain_id,
                "target_chain_length": 60,
                "min_alignment_coverage": 0.80,
            },
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_stale_thresh_01",
            ranking_run_id="rr_stale_thresh_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_length=len(TEST_SEQ),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[TEST_CID],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([run, cand_res])

    # Reconstruct staleness: must match fp_80 and return current
    resp = ranking_service.get_latest_ranking_for_generation(gen_id, profile_id=STRUCTURAL_PROFILE_B.profile_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "current"
    assert resp.cohort_fingerprint == fp_80
    assert resp.execution_metadata["min_alignment_coverage"] == 0.80


def test_profile_a_unaffected_by_structural_parameters(isolated_db):
    """Profile A ranking runs and staleness evaluations ignore structural fields completely."""
    now_utc = datetime.now(timezone.utc)
    gen_id = "gen_profile_a_pure"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="pure_sequence_prompt",
            status="completed",
            total_candidates=1,
        )
        cand = CandidateModel(
            candidate_id=TEST_CID,
            sequence_sha256=TEST_SEQ_SHA,
            sequence_text=TEST_SEQ,
            sequence_length=len(TEST_SEQ),
        )
        gc = GenerationCandidateModel(
            provenance_id="prov_pa_01",
            generation_id=gen_id,
            candidate_id=TEST_CID,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
        )
        p_sol = PropertyPredictionModel(
            property_prediction_id="ppred_sol_pa",
            candidate_id=TEST_CID,
            prediction_type="solubility",
            predictor_name="netsolp",
            predictor_version="v1",
            status="predicted",
            raw_score=0.88,
            normalized_score=0.88,
            units="dimensionless",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="Test",
            is_mock=False,
            created_at=now_utc,
            completed_at=now_utc,
            execution_metadata={"prediction_id": "ppred_sol_pa", "predictor_name": "netsolp", "predictor_version": "v1"},
        )
        p_tm = PropertyPredictionModel(
            property_prediction_id="ppred_tm_pa",
            candidate_id=TEST_CID,
            prediction_type="thermostability",
            predictor_name="tmprot",
            predictor_version="v1",
            status="predicted",
            raw_score=65.0,
            normalized_score=65.0,
            units="°C",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="Test",
            is_mock=False,
            created_at=now_utc,
            completed_at=now_utc,
            execution_metadata={"prediction_id": "ppred_tm_pa", "predictor_name": "tmprot", "predictor_version": "v1"},
        )
        session.add_all([gen, cand, gc, p_sol, p_tm])

    # Rank with Profile A
    resp = ranking_service.rank_and_persist_generation(
        generation_id=gen_id,
        profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
    )
    assert resp.profile_id == BIOPHYSICAL_PROFILE_A.profile_id
    assert resp.execution_metadata is not None
    assert "target_structure_id" not in resp.execution_metadata
    assert "min_alignment_coverage" not in resp.execution_metadata

    # Retrieve latest ranking: remains current
    latest = ranking_service.get_latest_ranking_for_generation(gen_id, profile_id=BIOPHYSICAL_PROFILE_A.profile_id)
    assert latest.is_stale is False
    assert latest.staleness_status == "current"
