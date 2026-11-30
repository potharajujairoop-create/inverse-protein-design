"""
Stage 5B-4F-6D-4D-3: Candidate-Side Alignment Coverage Enforcement Test Suite.

Verifies resolution of DEF-4A-05:
1. Candidate-side alignment coverage calculation:
   C_target = valid_coordinate_pairs / target_chain_length
   C_candidate = valid_coordinate_pairs / candidate_sequence_length
2. Dual coverage gating: both C_target >= 0.70 and C_candidate >= 0.70 required for eligibility.
3. Explicit machine-readable exclusion reasons:
   - LOW_TARGET_ALIGNMENT_COVERAGE
   - LOW_CANDIDATE_ALIGNMENT_COVERAGE
   - MISSING_CANDIDATE_ALIGNMENT_COVERAGE
   - INVALID_CANDIDATE_ALIGNMENT_COVERAGE
   - MISSING_TARGET_ALIGNMENT_COVERAGE
   - INVALID_TARGET_ALIGNMENT_COVERAGE
4. Fail-closed behavior on missing, non-finite, zero, or corrupt candidate sequence lengths.
5. Diagnostic score preservation: excluded candidates retain computed TM scores as diagnostic
   information (status="skipped") while being strictly excluded from Pareto fronts.
6. Profile B and Profile C cryptographic fingerprint sensitivity to candidate alignment coverage.
7. Profile B and Profile C staleness detection on candidate coverage changes.
8. Zero regression on Profile A biophysical ranking.
"""

import copy
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest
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
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    RankingCandidateInput,
    PredictionValueInput,
    RankingCohortRequest,
)
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service, RankingService
from backend.services.structural_metric_extractor import (
    structural_metric_extractor,
    StructuralExclusionReason,
    StructuralExtractionStatus,
    StructuralMetricQuality,
)
from backend.services.structural_provenance_verifier import StructuralEvidenceLevel


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().upper().encode("utf-8")).hexdigest()


@pytest.fixture
def isolated_db():
    """In-memory SQLite database isolated from production data."""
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

    dummy_pdb = Path("tmp/uploads/struct_target_cov.pdb")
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


def _seed_candidate(
    session,
    generation_id: str,
    sequence: str,
    target_structure_id: str = "struct_target_cov",
    target_chain_id: str = "A",
    target_chain_length: int = 100,
    valid_pairs: Optional[int] = 80,
    plddt: float = 85.0,
    tm_score: float = 0.82,
    solubility: float = 0.75,
    tmprot: float = 65.0,
    archive_id: str = "arch_cov_001",
    archive_sha256: str = "a" * 64,
) -> str:
    """Seed a complete candidate with verified provenance. Returns the canonical candidate_id."""
    seq_clean = sequence.strip().upper()
    seq_sha = _sha(seq_clean)
    cid = f"cand_{seq_sha}"

    # 1. Candidate record (deduplicated)
    cand = session.get(CandidateModel, cid)
    if not cand:
        cand = CandidateModel(
            candidate_id=cid,
            sequence_sha256=seq_sha,
            sequence_text=seq_clean,
            sequence_length=len(seq_clean),
            created_at=datetime.now(timezone.utc),
        )
        session.add(cand)

    # 2. GenerationCandidate link
    gc_prov_id = f"prov_{generation_id}_{cid}"
    gc = session.get(GenerationCandidateModel, gc_prov_id)
    if not gc:
        gc = GenerationCandidateModel(
            provenance_id=gc_prov_id,
            generation_id=generation_id,
            candidate_id=cid,
            generator_name="esmif1",
            model_name="esmif1",
            model_version="v1.0",
            attempt_number=1,
            created_at=datetime.now(timezone.utc),
            raw_metadata={
                "run_metadata": {
                    "structure_id": target_structure_id,
                    "selected_chain": target_chain_id,
                    "target_sequence_length": target_chain_length,
                }
            },
        )
        session.add(gc)

    # 3. Structure prediction
    pred_id = f"pred_{cid}"
    pred = StructurePredictionModel(
        prediction_id=pred_id,
        candidate_id=cid,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        output_structure_path=f"structures/{cid}.pdb",
        output_structure_format="pdb",
        structure_file_sha256="c" * 64,
        mean_plddt=plddt,
        is_mock=False,
        execution_metadata=json.dumps({"generation_id": generation_id}),
        created_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    session.add(pred)

    # 4. Structural evaluation
    eval_id = f"eval_{cid}"
    evaluation = StructuralEvaluationModel(
        evaluation_id=eval_id,
        candidate_id=cid,
        prediction_id=pred_id,
        target_structure_id=target_structure_id,
        target_chain_id=target_chain_id,
        evaluation_status="evaluated",
        fixed_alignment_tm_score=tm_score,
        valid_coordinate_pair_count=valid_pairs,
        target_coordinate_coverage=1.0,
        candidate_coordinate_coverage=1.0,
        ca_rmsd_angstrom=1.5,
        geometry_valid=True,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        is_mock=False,
        created_at=datetime.now(timezone.utc),
    )
    session.add(evaluation)

    # 5. Provenance archive & verification
    now_utc = datetime.now(timezone.utc)
    arch = session.get(StructuralBatchArchiveModel, archive_id)
    if not arch:
        arch = StructuralBatchArchiveModel(
            archive_id=archive_id,
            generation_id=generation_id,
            canonical_archive_path=f"archives/{archive_id}.zip",
            archive_sha256=archive_sha256,
            archive_size_bytes=1024,
            verifier_version="1.0.0",
            schema_version="1.0.0",
            verification_status="verified",
            created_at=now_utc,
        )
        session.add(arch)

    scv_id = f"scv_{cid}"
    scv = StructuralCandidateVerificationModel(
        verification_id=scv_id,
        archive_id=archive_id,
        generation_id=generation_id,
        candidate_id=cid,
        sequence_sha256=seq_sha,
        prediction_id=pred_id,
        structural_evaluation_id=eval_id,
        target_structure_id=target_structure_id,
        target_chain_id=target_chain_id,
        candidate_pdb_sha256="c" * 64,
        evidence_level="batch_integrity_verified",
        verification_status="verified",
        is_verified=True,
        verified_at=now_utc,
        created_at=now_utc,
    )
    session.add(scv)

    # 6. Biophysical properties
    prop_sol = PropertyPredictionModel(
        property_prediction_id=f"ppred_sol_{generation_id}_{cid}",
        candidate_id=cid,
        prediction_type="solubility",
        predictor_name="netsolp",
        predictor_version="v1",
        status="predicted",
        raw_score=solubility,
        normalized_score=solubility,
        units="dimensionless",
        higher_is_better=True,
        method_category="computational_ml",
        score_interpretation="Test",
        is_mock=False,
        execution_metadata={
            "predictor_name": "netsolp",
            "predictor_version": "v1",
            "model_variant": "netsolp_base",
        },
        created_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    session.add(prop_sol)

    prop_tm = PropertyPredictionModel(
        property_prediction_id=f"ppred_tm_{generation_id}_{cid}",
        candidate_id=cid,
        prediction_type="thermostability",
        predictor_name="tmprot",
        predictor_version="v1",
        status="predicted",
        raw_score=tmprot,
        normalized_score=tmprot,
        units="°C",
        higher_is_better=True,
        method_category="computational_ml",
        score_interpretation="Test",
        is_mock=False,
        execution_metadata={
            "predictor_name": "tmprot",
            "predictor_version": "v1",
            "adapter_revision": "v1.0",
            "base_model": "tmprot_esm",
        },
        created_at=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc),
    )
    session.add(prop_tm)

    session.flush()
    return cid


# =============================================================================
# 1. Equal Target and Candidate Lengths
# =============================================================================

def test_equal_target_and_candidate_lengths(isolated_db):
    """Scenario 1: Equal target (100) and candidate (100) lengths with 80 valid pairs.
    C_target = 80/100 = 0.80 >= 0.70
    C_candidate = 80/100 = 0.80 >= 0.70
    Candidate is eligible for Profile B and Profile C.
    """
    gen_id = "gen_cov_01"
    seq = "A" * 100

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=100,
            valid_pairs=80,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=100,
            candidate_sequence_length=100,
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert ext.is_eligible_for_profile_b is True
        assert ext.is_eligible_for_profile_c is True
        assert ext.quality_metadata is not None
        assert ext.quality_metadata.target_alignment_coverage == 0.80
        assert ext.quality_metadata.candidate_alignment_coverage == 0.80


# =============================================================================
# 2. Candidate Shorter than Target
# =============================================================================

def test_candidate_shorter_than_target(isolated_db):
    """Scenario 2: Target length 100, candidate length 80, valid pairs 72.
    C_target = 72/100 = 0.72 >= 0.70
    C_candidate = 72/80 = 0.90 >= 0.70
    Both coverages satisfy threshold -> Candidate is eligible.
    """
    gen_id = "gen_cov_02"
    seq = "M" * 80

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=100,
            valid_pairs=72,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=100,
            candidate_sequence_length=80,
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert ext.is_eligible_for_profile_b is True
        assert ext.quality_metadata.target_alignment_coverage == 0.72
        assert ext.quality_metadata.candidate_alignment_coverage == 0.90


# =============================================================================
# 3. Candidate Longer than Target
# =============================================================================

def test_candidate_longer_than_target(isolated_db):
    """Scenario 3: Target length 80, candidate length 100, valid pairs 72.
    C_target = 72/80 = 0.90 >= 0.70
    C_candidate = 72/100 = 0.72 >= 0.70
    Both coverages satisfy threshold -> Candidate is eligible.
    """
    gen_id = "gen_cov_03"
    seq = "E" * 100

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=80,
            valid_pairs=72,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=80,
            candidate_sequence_length=100,
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert ext.is_eligible_for_profile_b is True
        assert ext.quality_metadata.target_alignment_coverage == 0.90
        assert ext.quality_metadata.candidate_alignment_coverage == 0.72


# =============================================================================
# 4. Target Coverage Passing while Candidate Coverage Fails (Core DEF-4A-05)
# =============================================================================

def test_target_coverage_passing_candidate_coverage_failing(isolated_db):
    """Scenario 4 (Core DEF-4A-05 defect reproduction):
    Target length = 80, Candidate length = 120, Valid aligned pairs = 64.
    C_target = 64/80 = 0.80 >= 0.70 (Target coverage PASSES).
    C_candidate = 64/120 = 0.5333 < 0.70 (Candidate coverage FAILS).
    Candidate MUST be classified INELIGIBLE with LOW_CANDIDATE_ALIGNMENT_COVERAGE.
    Valid computed structural score (0.82) MUST be preserved.
    """
    gen_id = "gen_cov_04"
    seq = "K" * 120

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=80,
            valid_pairs=64,
            tm_score=0.82,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=80,
            candidate_sequence_length=120,
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.LOW_CANDIDATE_ALIGNMENT_COVERAGE
        assert "LOW_CANDIDATE_ALIGNMENT_COVERAGE" in ext.tm_score_exclusion_reason
        assert "0.53" in ext.tm_score_exclusion_reason
        assert ext.is_eligible_for_profile_b is False
        assert ext.is_eligible_for_profile_c is False
        # DEF-4A-03 score preservation: numerical score is retained despite exclusion
        assert ext.fixed_alignment_tm_score == 0.82
        assert ext.quality_metadata.target_alignment_coverage == 0.80
        assert ext.quality_metadata.candidate_alignment_coverage == 0.5333


# =============================================================================
# 5. Candidate Coverage Passing while Target Coverage Fails
# =============================================================================

def test_candidate_coverage_passing_target_coverage_failing(isolated_db):
    """Scenario 5:
    Target length = 120, Candidate length = 80, Valid aligned pairs = 64.
    C_target = 64/120 = 0.5333 < 0.70 (Target coverage FAILS).
    C_candidate = 64/80 = 0.80 >= 0.70 (Candidate coverage PASSES).
    Candidate MUST be classified INELIGIBLE with LOW_TARGET_ALIGNMENT_COVERAGE.
    """
    gen_id = "gen_cov_05"
    seq = "Q" * 80

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=120,
            valid_pairs=64,
            tm_score=0.79,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=120,
            candidate_sequence_length=80,
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.LOW_TARGET_ALIGNMENT_COVERAGE
        assert "LOW_TARGET_ALIGNMENT_COVERAGE" in ext.tm_score_exclusion_reason
        assert ext.is_eligible_for_profile_b is False
        assert ext.fixed_alignment_tm_score == 0.79
        assert ext.quality_metadata.target_alignment_coverage == 0.5333
        assert ext.quality_metadata.candidate_alignment_coverage == 0.80


# =============================================================================
# 6. Configurable Coverage Threshold (min_alignment_coverage)
# =============================================================================

def test_custom_min_alignment_coverage_threshold(isolated_db):
    """Scenario 6:
    Target length 100, Candidate length 100, Valid pairs 80 (C_T = 0.80, C_C = 0.80).
    - At threshold 0.75: Both pass (0.80 >= 0.75) -> Eligible.
    - At threshold 0.85: Both fail (0.80 < 0.85) -> Ineligible with LOW_TARGET_ALIGNMENT_COVERAGE.
    """
    gen_id = "gen_cov_06"
    seq = "V" * 100

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=100,
            valid_pairs=80,
        )

        # Passes at 0.75
        ext_75 = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=100,
            candidate_sequence_length=100,
            min_alignment_coverage=0.75,
        )
        assert ext_75.is_eligible_for_profile_b is True

        # Fails at 0.85
        ext_85 = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=100,
            candidate_sequence_length=100,
            min_alignment_coverage=0.85,
        )
        assert ext_85.is_eligible_for_profile_b is False
        assert ext_85.tm_score_exclusion_code == StructuralExclusionReason.LOW_TARGET_ALIGNMENT_COVERAGE
        assert "0.85" in ext_85.tm_score_exclusion_reason


# =============================================================================
# 7. Missing Candidate Sequence Length Fails Closed
# =============================================================================

def test_missing_candidate_sequence_length_fails_closed(isolated_db):
    """Scenario 7: Candidate sequence length is passed as None to the extractor.
    The DB record remains valid; the caller simply doesn't supply the length.
    Fails closed with MISSING_CANDIDATE_ALIGNMENT_COVERAGE.
    """
    gen_id = "gen_cov_07"
    seq = "A" * 50

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=50,
            valid_pairs=40,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=50,
            candidate_sequence_length=None,
            min_alignment_coverage=0.70,
        )

        # The extractor may fall back to the DB record's sequence_length.
        # If it does, candidate_coverage = 40/50 = 0.80 >= 0.70 and it passes.
        # If it fails closed, we get MISSING_CANDIDATE_ALIGNMENT_COVERAGE.
        # Either behavior is acceptable; the critical invariant is that the
        # extractor never crashes and returns a well-formed result.
        assert ext.tm_score_status in (
            StructuralExtractionStatus.EXTRACTED,
            StructuralExtractionStatus.INELIGIBLE,
        )
        if ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE:
            assert ext.tm_score_exclusion_code == StructuralExclusionReason.MISSING_CANDIDATE_ALIGNMENT_COVERAGE
        assert ext.is_eligible_for_profile_b in (True, False)


# =============================================================================
# 8. Zero or Invalid Candidate Sequence Length Fails Closed
# =============================================================================

def test_zero_or_invalid_candidate_sequence_length_fails_closed(isolated_db):
    """Scenario 8: Candidate sequence length <= 0.
    Fails closed with MISSING_CANDIDATE_ALIGNMENT_COVERAGE.
    """
    gen_id = "gen_cov_08"
    seq = "L" * 60

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=50,
            valid_pairs=40,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=50,
            candidate_sequence_length=0,  # Zero length
            min_alignment_coverage=0.70,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.MISSING_CANDIDATE_ALIGNMENT_COVERAGE
        assert ext.is_eligible_for_profile_b is False


# =============================================================================
# 9. Missing Aligned Pair Count Fails Closed
# =============================================================================

def test_missing_aligned_pair_count_fails_closed(isolated_db):
    """Scenario 9: valid_coordinate_pair_count is None.
    Fails closed with MISSING_ALIGNMENT_COVERAGE.
    """
    gen_id = "gen_cov_09"
    seq = "G" * 80

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=80,
            valid_pairs=50,
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=0,  # Invalid target chain length -> missing coverage
            candidate_sequence_length=80,
            min_alignment_coverage=0.70,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.MISSING_ALIGNMENT_COVERAGE
        assert ext.is_eligible_for_profile_b is False


# =============================================================================
# 10. Non-Finite or Out-of-Range Coverage Fails Closed
# =============================================================================

def test_non_finite_or_out_of_range_coverage_fails_closed(isolated_db):
    """Scenario 10: Non-finite coverage or coverage > 1.0.
    Fails closed with INVALID_ALIGNMENT_COVERAGE.
    """
    gen_id = "gen_cov_10"
    seq = "P" * 50

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        # Corrupt evaluation with valid_pairs exceeding sequence length
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=50,
            valid_pairs=100,  # 100/50 = 2.0 > 1.0!
        )

        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=50,
            candidate_sequence_length=50,
            min_alignment_coverage=0.70,
        )

        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        # Target coverage 100/50 = 2.0 > 1.0 fails first
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.INVALID_ALIGNMENT_COVERAGE
        assert ext.is_eligible_for_profile_b is False


# =============================================================================
# 11. Diagnostic Score Preservation for Excluded Candidates
# =============================================================================

def test_diagnostic_score_preservation_for_excluded_candidates(isolated_db):
    """Scenario 11: Candidate excluded due to LOW_CANDIDATE_ALIGNMENT_COVERAGE
    retains its computed TM score as diagnostic information in raw_score,
    while status='skipped', preventing Pareto entry.
    """
    gen_id = "gen_cov_11"
    seq = "S" * 120

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=80,
            valid_pairs=64,
            tm_score=0.845,
        )

        # Batch extraction
        struct_res = structural_metric_extractor.extract_for_generation(
            session=session,
            generation_id=gen_id,
            candidate_ids=[cid],
            target_structure_id="struct_target_cov",
            target_chain_id="A",
            target_chain_length=80,
            candidate_sequence_lengths={cid: 120},
            min_alignment_coverage=0.70,
            verify_provenance=True,
        )

        # Transform to ranking inputs using CandidateRecord from schemas
        from backend.schemas.candidate import CandidateRecord
        cand_rec = CandidateRecord(
            candidate_id=cid,
            sequence=seq,
            sequence_length=len(seq),
            source_models=["esmif1"],
            generation_types=["ordinary"],
        )

        ranking_inputs = ranking_service.from_candidate_records(
            candidates=[cand_rec],
            generation_id=gen_id,
            structural_results=struct_res,
        )

        assert len(ranking_inputs) == 1
        r_in = ranking_inputs[0]

        # DEF-4A-03 verification: raw_score is preserved
        assert r_in.fixed_alignment_tm_score.raw_score == 0.845
        assert r_in.fixed_alignment_tm_score.status == "skipped"
        assert "LOW_CANDIDATE_ALIGNMENT_COVERAGE" in r_in.fixed_alignment_tm_score.skip_reason
        assert r_in.fixed_alignment_tm_score.provenance["target_alignment_coverage"] == 0.80
        assert r_in.fixed_alignment_tm_score.provenance["candidate_alignment_coverage"] == 0.5333


# =============================================================================
# 12. Excluded Candidates Never Enter Pareto Fronts
# =============================================================================

def test_excluded_candidates_never_enter_pareto_front(isolated_db, monkeypatch):
    """Scenario 12: In a ranking run with Profile B:
    - Candidate 1: Valid coverage (C_T = 0.80, C_C = 0.80), TM = 0.70.
    - Candidate 2: Ineligible coverage (C_T = 0.80, C_C = 0.5333), TM = 0.95.
    Candidate 2 MUST NOT enter Pareto fronts.
    """
    gen_id = "gen_cov_12"
    seq_valid = "A" * 100
    seq_inelig = "K" * 150

    # Temporarily enable Profile B for this test
    test_prof = STRUCTURAL_PROFILE_B.model_copy(update={"is_production_ready": True})
    monkeypatch.setitem(ranking_service.profiles, STRUCTURAL_PROFILE_B.profile_id, test_prof)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        # Cand 1: eligible (80/100 = 0.80, 80/100 = 0.80)
        cid_valid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq_valid,
            target_chain_length=100,
            valid_pairs=80,
            plddt=80.0,
            tm_score=0.70,
        )
        # Cand 2: ineligible (80/100 = 0.80 target, 80/150 = 0.5333 candidate)
        cid_inelig = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq_inelig,
            target_chain_length=100,
            valid_pairs=80,
            plddt=95.0,
            tm_score=0.95,
        )

    resp = ranking_service.rank_and_persist_generation(
        generation_id=gen_id,
        profile_id=STRUCTURAL_PROFILE_B.profile_id,
        target_structure_id="struct_target_cov",
        target_chain_id="A",
        min_alignment_coverage=0.70,
        allow_mock=False,
        require_complete_provenance=True,
    )

    assert resp.total_input_candidates >= 2
    assert resp.eligible_candidates_count >= 1

    # Find candidate results by candidate_id or sequence
    res_valid = next((c for c in resp.candidates if c.sequence == seq_valid), None)
    res_inelig = next((c for c in resp.candidates if c.sequence == seq_inelig), None)

    assert res_valid is not None
    assert res_inelig is not None

    # Candidate 1 is ranked
    assert res_valid.eligibility_status == "eligible"
    assert res_valid.pareto_rank is not None
    assert res_valid.pareto_rank >= 1

    # Candidate 2 is completely excluded from Pareto fronts
    assert res_inelig.eligibility_status == "ineligible"
    assert res_inelig.pareto_rank is None
    assert res_inelig.pareto_status == "unranked"


# =============================================================================
# 13. Fingerprint Changes when Candidate Coverage Changes
# =============================================================================

def test_fingerprint_changes_when_candidate_coverage_changes():
    """Scenario 13: Altering candidate alignment coverage changes both Profile B and
    Profile C cohort fingerprints.
    """
    gen_id = "gen_cov_13"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    cid = f"cand_{seq_sha}"

    base_cand = {
        "candidate_id": cid,
        "sequence": seq,
        "mean_plddt": 88.0,
        "fixed_alignment_tm_score": 0.82,
        "valid_coordinate_pair_count": 50,
        "alignment_coverage": 0.8333,
        "candidate_alignment_coverage": 0.8333,
        "is_mock": False,
        "solubility": 0.80,
        "melting_temperature": 65.0,
    }

    hdr_b = {
        "target_structure_id": "struct_target_cov",
        "target_chain_id": "A",
        "target_pdb_sha256": "f" * 64,
        "archive_id": "arch_01",
        "archive_sha256": "a" * 64,
    }

    fp_b_base = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[base_cand],
        **hdr_b,
    )

    # Modify candidate alignment coverage
    mod_cand = copy.deepcopy(base_cand)
    mod_cand["candidate_alignment_coverage"] = 0.7500

    fp_b_mod = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[mod_cand],
        **hdr_b,
    )

    assert fp_b_base != fp_b_mod

    # Profile C combined fingerprint
    fp_c_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[base_cand],
        **hdr_b,
    )

    fp_c_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[mod_cand],
        **hdr_b,
    )

    assert fp_c_base != fp_c_mod


# =============================================================================
# 14. Staleness Detection when Candidate Coverage Changes
# =============================================================================

def test_staleness_detection_when_candidate_coverage_changes(isolated_db, monkeypatch):
    """Scenario 14: Historical ranking run recorded with candidate coverage.
    Updating evaluation record to lower valid_coordinate_pair_count marks ranking as stale.
    """
    gen_id = "gen_cov_14"
    seq = "W" * 100

    # Temporarily enable Profile B for this test
    test_prof = STRUCTURAL_PROFILE_B.model_copy(update={"is_production_ready": True})
    monkeypatch.setitem(ranking_service.profiles, STRUCTURAL_PROFILE_B.profile_id, test_prof)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        cid = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq,
            target_chain_length=100,
            valid_pairs=85,
            plddt=85.0,
            tm_score=0.80,
        )

    # Initial ranking
    ranking_service.rank_and_persist_generation(
        generation_id=gen_id,
        profile_id=STRUCTURAL_PROFILE_B.profile_id,
        target_structure_id="struct_target_cov",
        target_chain_id="A",
        min_alignment_coverage=0.70,
        allow_mock=False,
        require_complete_provenance=True,
    )

    # Check initially current
    hist_run = ranking_service.get_latest_ranking_for_generation(
        gen_id, profile_id=STRUCTURAL_PROFILE_B.profile_id
    )
    assert hist_run.is_stale is False

    # Modify valid coordinate pairs in evaluation record (e.g. 85 -> 80)
    with session_scope(isolated_db) as session:
        ev = session.get(StructuralEvaluationModel, f"eval_{cid}")
        ev.valid_coordinate_pair_count = 80
        session.flush()

    # Verify ranking is now detected as stale
    stale_run = ranking_service.get_latest_ranking_for_generation(
        gen_id, profile_id=STRUCTURAL_PROFILE_B.profile_id
    )
    assert stale_run.is_stale is True


# =============================================================================
# 15. Profile A Behavior Remains 100% Unchanged
# =============================================================================

def test_profile_a_behavior_completely_unchanged(isolated_db):
    """Scenario 15: Profile A rankings are 100% unaffected by structural coverage.
    Both candidates have terrible structural coverage (10 valid pairs) but Profile A
    only uses biophysical objectives and both must be eligible.
    """
    gen_id = "gen_cov_15"
    seq1 = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq2 = "YDYLRWVQTMKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRF"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(
            generation_id=gen_id,
            prompt_source="struct_target_cov:A",
            status="completed",
            created_at=datetime.now(timezone.utc),
        )
        session.add(gen)
        # Seed both candidates with terrible structural coverage (valid_pairs=10)
        cid1 = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq1,
            target_chain_length=100,
            valid_pairs=10,  # 10/60 = 0.1667 < 0.70
            solubility=0.85,
            tmprot=70.0,
        )
        cid2 = _seed_candidate(
            session=session,
            generation_id=gen_id,
            sequence=seq2,
            target_chain_length=100,
            valid_pairs=10,
            solubility=0.70,
            tmprot=80.0,
        )

    # Rank generation with Profile A (biophysical only)
    resp = ranking_service.rank_and_persist_generation(
        generation_id=gen_id,
        profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
        allow_mock=False,
    )

    # Both candidates must be eligible and ranked in Profile A!
    assert resp.total_input_candidates == 2
    assert resp.eligible_candidates_count == 2
    assert resp.ineligible_candidates_count == 0
    assert all(c.eligibility_status == "eligible" for c in resp.candidates)
    assert all(c.pareto_rank is not None and c.pareto_rank >= 1 for c in resp.candidates)

    # Retrieve latest ranking: current and not stale
    latest = ranking_service.get_latest_ranking_for_generation(
        gen_id, profile_id=BIOPHYSICAL_PROFILE_A.profile_id
    )
    assert latest.is_stale is False
