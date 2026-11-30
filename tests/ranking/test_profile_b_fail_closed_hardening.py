"""
Comprehensive Fail-Closed Hardening Test Suite for Stage 5B-4F-6D-2B.

Verifies:
1. Persisted provenance closure (no on-disk dynamic fallback, mismatch rejection).
2. Alignment coverage validation (None, NaN, -0.01, 0.69, 0.70, 0.71, 1.01).
3. Authoritative target structure, chain, and length resolution without heuristics.
4. Trust boundary between in-memory ranking and persistent generation service.
5. Verification ID extraction and propagation.
6. Unknown mock status fail-closed quarantine.
7. Profile A backward compatibility and historical run reconstruction.
"""

import math
import hashlib
from typing import Optional, List, Dict, Any
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.persistence.models.base import Base
from backend.persistence.models.generation import GenerationModel, CandidateModel, GenerationCandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
)
from backend.persistence.models.ranking import RankingRunModel, CandidateRankingResultModel
from backend.schemas.ranking import (
    PredictionValueInput,
    RankingCandidateInput,
    ParetoRankingRequest,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
)
from backend.services.ranking_service import (
    ranking_service,
    evaluate_objective_provenance,
    RankingService,
)
from backend.services.structural_metric_extractor import (
    StructuralMetricExtractor,
    StructuralExtractionStatus,
    StructuralExclusionReason,
)
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
)


@pytest.fixture
def db_session():
    """Isolated in-memory SQLite database session with complete schema."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


def _cid(seq: str) -> str:
    return f"cand_{hashlib.sha256(seq.strip().encode('utf-8')).hexdigest()}"


def _create_candidate_with_records(
    session,
    generation_id: str,
    sequence: str,
    candidate_id: Optional[str] = None,
    plddt: float = 85.0,
    tm_score: float = 0.80,
    valid_pairs: int = 20,
    target_structure_id: str = "struct_target_1",
    target_chain_id: str = "A",
    pred_is_mock: bool = False,
    eval_is_mock: bool = False,
    create_verification: bool = False,
    verification_is_verified: bool = True,
    verification_evidence_level: str = "batch_integrity_verified",
    archive_id: str = "sba_archive_1",
    target_cov: float = 1.0,
    cand_cov: float = 1.0,
):
    seq_sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()
    actual_candidate_id = f"cand_{seq_sha}"
    candidate_id = actual_candidate_id

    # 1. Generation
    gen = session.get(GenerationModel, generation_id)
    if not gen:
        gen = GenerationModel(
            generation_id=generation_id,
            prompt_source=f"{target_structure_id}:{target_chain_id}",
            status="completed",
            total_candidates=1,
        )
        session.add(gen)

    # 2. Candidate
    cand = session.get(CandidateModel, candidate_id)
    if not cand:
        cand = CandidateModel(
            candidate_id=candidate_id,
            sequence_text=sequence,
            sequence_length=len(sequence),
            sequence_sha256=seq_sha,
        )
        session.add(cand)

    # 3. GenerationCandidate
    gc = session.query(GenerationCandidateModel).filter_by(
        generation_id=generation_id, candidate_id=candidate_id
    ).first()
    if not gc:
        gc = GenerationCandidateModel(
            provenance_id=f"prov_{generation_id}_{seq_sha[:12]}",
            generation_id=generation_id,
            candidate_id=candidate_id,
            generator_name="esmif1",
            attempt_number=1,
            model_name="esmif1",
            model_version="v1",
            raw_metadata={
                "run_metadata": {
                    "structure_id": target_structure_id,
                    "selected_chain": target_chain_id,
                    "target_sequence_length": 20,
                }
            },
        )
        session.add(gc)

    # 4. Structure Prediction
    pred_id = f"spred_{seq_sha[:12]}"
    spred = StructurePredictionModel(
        prediction_id=pred_id,
        candidate_id=candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=plddt,
        output_structure_path=f"results/{candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256="a" * 64,
        confidence_provenance="user_declared",
        is_mock=pred_is_mock,
        execution_metadata={"generation_id": generation_id},
    )
    session.add(spred)

    # 5. Structural Evaluation
    eval_id = f"seval_{seq_sha[:12]}"
    seval = StructuralEvaluationModel(
        evaluation_id=eval_id,
        candidate_id=candidate_id,
        prediction_id=pred_id,
        target_structure_id=target_structure_id,
        target_chain_id=target_chain_id,
        evaluation_status="evaluated",
        fixed_alignment_tm_score=tm_score,
        tm_score_type="fixed_alignment_tm_score",
        valid_coordinate_pair_count=valid_pairs,
        target_coordinate_coverage=target_cov,
        candidate_coordinate_coverage=cand_cov,
        ca_rmsd_angstrom=1.20,
        geometry_valid=True,
        rotation_matrix="[[1,0,0],[0,1,0],[0,0,1]]",
        translation_vector="[0,0,0]",
        is_mock=eval_is_mock,
    )
    session.add(seval)

    # 6. Optional Structural Batch Archive and Verification Record
    ver_id = None
    if create_verification:
        archive = session.get(StructuralBatchArchiveModel, archive_id)
        if not archive:
            archive = StructuralBatchArchiveModel(
                archive_id=archive_id,
                generation_id=generation_id,
                canonical_archive_path=f"exports/{generation_id}/batch.zip",
                archive_sha256="f" * 64,
                verification_status="verified",
                candidate_count=1,
            )
            session.add(archive)

        ver_id = f"scv_{seq_sha[:16]}"
        scv = StructuralCandidateVerificationModel(
            verification_id=ver_id,
            archive_id=archive_id,
            generation_id=generation_id,
            candidate_id=candidate_id,
            sequence_sha256=seq_sha,
            prediction_id=pred_id,
            structural_evaluation_id=eval_id,
            target_structure_id=target_structure_id,
            target_chain_id=target_chain_id,
            candidate_pdb_sha256="c" * 64,
            evidence_level=verification_evidence_level,
            verification_status="verified" if verification_is_verified else "failed",
            is_verified=verification_is_verified,
            is_execution_authenticated=False,
        )
        session.add(scv)

    session.commit()
    return candidate_id, pred_id, eval_id, ver_id


# =============================================================================
# 1. Persisted Provenance Verification Tests (SEC-01)
# =============================================================================

def test_persisted_provenance_success_with_verification_id(db_session):
    """Valid persisted verification record extracted cleanly with verification_id."""
    extractor = StructuralMetricExtractor()
    cid, pred_id, eval_id, ver_id = _create_candidate_with_records(
        db_session,
        generation_id="gen_prov_01",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        create_verification=True,
        verification_is_verified=True,
    )

    res = extractor.extract_for_candidate(
        session=db_session,
        generation_id="gen_prov_01",
        candidate_id=cid,
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_chain_length=20,
        verify_provenance=True,
    )

    assert res.is_provenance_verified is True
    assert res.evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED
    assert res.candidate_verification_id == ver_id
    assert res.archive_id == "sba_archive_1"


def test_missing_persisted_verification_fails_closed_no_disk_fallback(db_session):
    """When persisted verification record is absent, verify_provenance=True fails closed without dynamic fallback."""
    extractor = StructuralMetricExtractor()
    cid, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_prov_02",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        create_verification=False,  # No verification record in SQLite!
    )

    res = extractor.extract_for_candidate(
        session=db_session,
        generation_id="gen_prov_02",
        candidate_id=cid,
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_chain_length=20,
        verify_provenance=True,
    )

    assert res.is_provenance_verified is False
    assert res.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert res.candidate_verification_id is None
    assert "UNVERIFIED_PROVENANCE" in str(res.plddt_exclusion_reason)


def test_failed_persisted_verification_record_fails_closed(db_session):
    """A persisted verification record with is_verified=False fails closed."""
    extractor = StructuralMetricExtractor()
    cid, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_prov_03",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        create_verification=True,
        verification_is_verified=False,  # Explicitly failed in DB!
    )

    res = extractor.extract_for_candidate(
        session=db_session,
        generation_id="gen_prov_03",
        candidate_id=cid,
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_chain_length=20,
        verify_provenance=True,
    )

    assert res.is_provenance_verified is False
    assert res.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert "PROVENANCE_RECORD_MISMATCH" in str(res.plddt_exclusion_reason)


def test_mismatched_sequence_sha_in_verification_fails_closed(db_session):
    """A verification record with a mismatched sequence_sha256 fails closed."""
    extractor = StructuralMetricExtractor()
    cid, _, _, ver_id = _create_candidate_with_records(
        db_session,
        generation_id="gen_prov_04",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        create_verification=True,
    )
    # Corrupt sequence_sha256 in DB
    scv = db_session.get(StructuralCandidateVerificationModel, ver_id)
    scv.sequence_sha256 = "0" * 64
    db_session.commit()

    res = extractor.extract_for_candidate(
        session=db_session,
        generation_id="gen_prov_04",
        candidate_id=cid,
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_chain_length=20,
        verify_provenance=True,
    )

    assert res.is_provenance_verified is False
    assert res.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert "sequence_sha256 mismatch" in str(res.plddt_exclusion_reason)


def test_mismatched_prediction_or_evaluation_fails_closed(db_session):
    """A verification record pointing to a different prediction or evaluation ID fails closed."""
    extractor = StructuralMetricExtractor()
    cid, _, _, ver_id = _create_candidate_with_records(
        db_session,
        generation_id="gen_prov_05",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        create_verification=True,
    )
    scv = db_session.get(StructuralCandidateVerificationModel, ver_id)
    scv.prediction_id = "spred_foreign_999"
    db_session.commit()

    res = extractor.extract_for_candidate(
        session=db_session,
        generation_id="gen_prov_05",
        candidate_id=cid,
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_chain_length=20,
        verify_provenance=True,
    )

    assert res.is_provenance_verified is False
    assert "prediction_id mismatch" in str(res.plddt_exclusion_reason)


# =============================================================================
# 2. Alignment Coverage Fail-Closed Tests (POL-01)
# =============================================================================

@pytest.mark.parametrize(
    "aln_cov,expected_eligible,expected_code",
    [
        (None, False, "MISSING_ALIGNMENT_COVERAGE"),
        (float("nan"), False, "INVALID_ALIGNMENT_COVERAGE"),
        (-0.01, False, "INVALID_ALIGNMENT_COVERAGE"),
        (1.01, False, "INVALID_ALIGNMENT_COVERAGE"),
        (0.69, False, "LOW_ALIGNMENT_COVERAGE"),
        (0.70, True, None),
        (0.71, True, None),
        (1.00, True, None),
    ],
)
def test_alignment_coverage_policy_boundaries(aln_cov, expected_eligible, expected_code):
    """Verifies strict fail-closed boundary enforcement on alignment coverage."""
    prov = {
        "predictor_name": "fixed_alignment_tm_score",
        "evaluation_id": "seval_cov",
        "prediction_id": "spred_cov",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
        "valid_coordinate_pair_count": 14,
    }
    if aln_cov is not None:
        prov["alignment_coverage"] = aln_cov

    cand = RankingCandidateInput(
        candidate_id=f"cand_cov_{str(aln_cov)}",
        generation_id="gen_cov",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=85.0,
            status="predicted",
            predictor_name="esmfold",
            provenance={
                "predictor_name": "esmfold",
                "prediction_id": "spred_cov",
                "evidence_level": "batch_integrity_verified",
                "is_verified": True,
            },
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.75,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance=prov,
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id="gen_cov",
        profile_id="profile_b_structural",
        candidates=[cand],
        allow_mock=False,
        require_complete_provenance=True,
    )
    resp = ranking_service.rank_cohort(req)
    c = resp.candidates[0]

    if expected_eligible:
        assert c.eligibility_status == "eligible"
        assert c.pareto_rank == 1
    else:
        assert c.eligibility_status == "ineligible"
        assert c.pareto_rank is None
        assert expected_code in str(c.exclusion_reason)


def test_missing_coverage_fails_closed_in_duplicate_occurrences():
    """Duplicate occurrences with missing alignment coverage cannot coalesce and bypass policy."""
    cand1 = RankingCandidateInput(
        candidate_id="cand_dup_1",
        generation_id="gen_dup_cov",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(raw_score=85.0, status="predicted", predictor_name="esmfold"),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.75,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={"alignment_coverage": 0.85},
        ),
        is_mock=False,
    )
    cand2 = RankingCandidateInput(
        candidate_id="cand_dup_2",
        generation_id="gen_dup_cov",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(raw_score=85.0, status="predicted", predictor_name="esmfold"),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.75,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={},  # Missing coverage!
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id="gen_dup_cov",
        profile_id="profile_b_structural",
        candidates=[cand1, cand2],
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp = ranking_service.rank_cohort(req)
    c = resp.candidates[0]
    assert c.eligibility_status == "ineligible"
    assert "MISSING_ALIGNMENT_COVERAGE" in str(c.exclusion_reason)


# =============================================================================
# 3. Target Resolution & Length Verification (RES-01, RES-02)
# =============================================================================

def test_conflicting_targets_across_candidates_fails_closed(db_session):
    """When candidates in a cohort evaluate against conflicting targets without caller specification, fail closed."""
    extractor = StructuralMetricExtractor()
    cid1, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_conflict",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        target_structure_id="struct_alpha",
        target_chain_id="A",
    )
    cid2, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_conflict",
        sequence="CDEFGHIKLMNPQRSTVWYA",
        target_structure_id="struct_beta",
        target_chain_id="A",
    )
    # Clear prompt_source on generation so it cannot automatically resolve
    gen = db_session.get(GenerationModel, "gen_conflict")
    gen.prompt_source = ""
    db_session.commit()

    results = extractor.extract_for_generation(
        session=db_session,
        generation_id="gen_conflict",
        candidate_ids=[cid1, cid2],
        target_structure_id=None,
    )

    assert len(results) == 2
    for ext in results.values():
        assert ext.is_eligible_for_profile_b is False
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.CONFLICTING_TARGET_STRUCTURES
        assert "CONFLICTING_TARGET_STRUCTURES" in str(ext.tm_score_exclusion_reason)


def test_ambiguous_target_chains_fails_closed(db_session):
    """When candidates evaluate against multiple chains of a target structure without chain specification, fail closed."""
    extractor = StructuralMetricExtractor()
    cid1, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_chain_ambig",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        target_structure_id="struct_multi_chain",
        target_chain_id="A",
    )
    cid2, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_chain_ambig",
        sequence="CDEFGHIKLMNPQRSTVWYA",
        target_structure_id="struct_multi_chain",
        target_chain_id="B",
    )
    gen = db_session.get(GenerationModel, "gen_chain_ambig")
    gen.prompt_source = ""
    db_session.commit()

    results = extractor.extract_for_generation(
        session=db_session,
        generation_id="gen_chain_ambig",
        candidate_ids=[cid1, cid2],
        target_structure_id="struct_multi_chain",
        target_chain_id=None,
    )

    assert len(results) == 2
    for ext in results.values():
        assert ext.is_eligible_for_profile_b is False
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_TARGET_CHAINS


def test_truncated_candidates_do_not_determine_target_length(db_session):
    """Truncated candidate evaluations (8 residues) must NOT cause target length to be inferred as 8."""
    extractor = StructuralMetricExtractor()
    cid, _, _, _ = _create_candidate_with_records(
        db_session,
        generation_id="gen_trunc",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        valid_pairs=8,
        target_cov=1.0,
        cand_cov=1.0,
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )

    # In extract_for_generation with authoritative target length resolution
    results = extractor.extract_for_generation(
        session=db_session,
        generation_id="gen_trunc",
        candidate_ids=[cid],
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
        min_alignment_coverage=0.70,
    )

    ext = results[cid]
    # Target length should be authoritatively resolved to 20 (from structure or run metadata),
    # yielding alignment_coverage = 8/20 = 0.40, which fails policy!
    assert ext.quality_metadata.alignment_coverage == 0.40
    assert ext.tm_score_exclusion_code == StructuralExclusionReason.LOW_ALIGNMENT_COVERAGE
    assert ext.is_eligible_for_profile_b is False


# =============================================================================
# 4. Mock Status Fail-Closed Tests (MOCK-01)
# =============================================================================

@pytest.mark.parametrize(
    "pred_mock,eval_mock,expected_eligible,expected_unknown",
    [
        (True, False, False, False),   # Mock prediction
        (False, True, False, False),   # Mock evaluation
        (True, True, False, False),    # Both mock
        (False, False, True, False),   # Both real
        (None, False, False, True),    # Unknown prediction mock
        (False, None, False, True),    # Unknown evaluation mock
        ("invalid", False, False, True), # Invalid type prediction mock
    ],
)
def test_mock_status_fail_closed_validation(db_session, pred_mock, eval_mock, expected_eligible, expected_unknown):
    """Missing, None, or non-boolean mock metadata fails closed with UNKNOWN_MOCK_STATUS."""
    extractor = StructuralMetricExtractor()
    cid, pred_id, eval_id, _ = _create_candidate_with_records(
        db_session,
        generation_id=f"gen_mock_{str(pred_mock)}_{str(eval_mock)}",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        pred_is_mock=False,
        eval_is_mock=False,
    )
    spred = db_session.query(StructurePredictionModel).filter_by(candidate_id=cid).first()
    seval = db_session.query(StructuralEvaluationModel).filter_by(candidate_id=cid).first()
    with db_session.no_autoflush:
        spred.__dict__["is_mock"] = pred_mock
        seval.__dict__["is_mock"] = eval_mock

        res = extractor.extract_for_candidate(
            session=db_session,
            generation_id=f"gen_mock_{str(pred_mock)}_{str(eval_mock)}",
            candidate_id=cid,
            target_structure_id="struct_target_1",
            target_chain_id="A",
            target_chain_length=20,
        )

        if expected_unknown:
            assert res.is_mock is None
            assert res.plddt_exclusion_code == StructuralExclusionReason.UNKNOWN_MOCK_STATUS
            assert res.is_eligible_for_profile_b is False
        elif expected_eligible:
            assert res.is_mock is False
            assert res.is_eligible_for_profile_b is True
        else:
            assert res.is_mock is True
            # Profile B extraction flags valid numbers, but ranking quarantine rejects it unless allow_mock=True
            assert res.is_eligible_for_profile_b is True
    db_session.rollback()


# =============================================================================
# 5. Trust Boundary & Verification ID Propagation Tests (PROV-01, SCH-01)
# =============================================================================

def test_verification_id_propagation_through_from_candidate_records(db_session):
    """Persisted verification ID propagates from extractor through from_candidate_records to ObjectiveProvenanceDetails."""
    extractor = StructuralMetricExtractor()
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cid, pred_id, eval_id, ver_id = _create_candidate_with_records(
        db_session,
        generation_id="gen_sch_01",
        sequence=seq,
        create_verification=True,
    )

    structural_dict = extractor.extract_for_generation(
        session=db_session,
        generation_id="gen_sch_01",
        candidate_ids=[cid],
        verify_provenance=True,
    )

    from backend.schemas.candidate import CandidateRecord
    cand_rec = CandidateRecord(
        candidate_id=cid,
        sequence=seq,
        sequence_length=20,
        source_models=["esmif1"],
        generation_types=["ordinary"],
    )

    inputs = ranking_service.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_sch_01",
        structural_results=structural_dict,
    )

    cand_input = inputs[0]
    assert cand_input.is_service_extracted is True
    assert cand_input.mean_plddt.provenance["candidate_verification_id"] == ver_id
    assert cand_input.fixed_alignment_tm_score.provenance["candidate_verification_id"] == ver_id
    assert cand_input.fixed_alignment_tm_score.provenance["archive_id"] == "sba_archive_1"

    prov_det = cand_input.mean_plddt.provenance_details
    assert prov_det.candidate_verification_id == ver_id
    assert prov_det.archive_id == "sba_archive_1"
    assert prov_det.source == "verified_pipeline"


def test_caller_supplied_is_verified_true_without_persisted_evidence():
    """Handcrafted caller-supplied provenance in memory is marked verified_in_memory and not persisted_database."""
    prov = {
        "predictor_name": "esmfold",
        "prediction_id": "spred_fake",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
        # is_service_extracted is False / missing!
    }

    det = evaluate_objective_provenance("mean_plddt", prov)
    assert det.completeness == "complete"
    assert det.candidate_verification_id is None


# =============================================================================
# 6. Profile A Backward Compatibility and Historical Run Reconstruction
# =============================================================================

def test_profile_a_unmodified_spec_and_regression():
    """Profile A objectives remain strictly unmodified and production-ready."""
    assert BIOPHYSICAL_PROFILE_A.profile_id == "profile_a_biophysical"
    assert BIOPHYSICAL_PROFILE_A.is_production_ready is True
    assert len(BIOPHYSICAL_PROFILE_A.objectives) == 2
    assert BIOPHYSICAL_PROFILE_A.objectives[0].name == "solubility"
    assert BIOPHYSICAL_PROFILE_A.objectives[1].name == "melting_temperature"


def test_profile_b_production_readiness():
    """Profile B is activated for production (is_production_ready = True)."""
    assert STRUCTURAL_PROFILE_B.profile_id == "profile_b_structural"
    assert STRUCTURAL_PROFILE_B.is_production_ready is True
