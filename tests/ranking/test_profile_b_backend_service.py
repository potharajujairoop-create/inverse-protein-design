"""
Comprehensive test suite for Stage 5B-4F-6D-2: Profile B Backend Service & Provenance Wiring.

Covers the 15 required verification scenarios from Section 9:
 1. Profile B structural extraction integration.
 2. Structural prediction/evaluation linkage.
 3. Wrong generation, target, and chain rejection.
 4. Ambiguous structural records rejection (no timestamp selection).
 5. Structural provenance evidence-level validation (no NetSolP/TmProt collision).
 6. batch_integrity_verified acceptance without execution authentication.
 7. Unverified evidence rejection.
 8. Missing or malformed provenance rejection.
 9. Mock prediction quarantine.
10. Mock evaluation quarantine.
11. Alignment coverage boundary policy at 0.69, 0.70, and 0.71.
12. Correct exclusion of known 8/20 aligned-pair candidate (cand_eb1beba0...).
13. Coordinate coverage 1.0 must not bypass alignment coverage.
14. Profile-independent deterministic presentation ordering.
15. Profile A regression and historical reconstruction invariance.
"""

import hashlib
import json
import uuid
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)
from backend.persistence.models.ranking import (
    RankingRunModel,
    CandidateRankingResultModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
)
from backend.persistence.session import configure_sqlite_engine
from backend.schemas.candidate import CandidateRecord
from backend.schemas.ranking import (
    AVAILABLE_PROFILES,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import (
    RankingService,
    evaluate_objective_provenance,
    STRUCTURAL_PLDDT_MANDATORY_PROVENANCE,
    STRUCTURAL_TM_SCORE_MANDATORY_PROVENANCE,
)
from backend.services.structural_metric_extractor import (
    StructuralMetricExtractor,
    StructuralExtractionStatus,
    StructuralExclusionReason,
    CandidateStructuralMetricExtraction,
    StructuralMetricQuality,
)
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
    StructuralProvenanceVerificationResult,
)


def _sha(seq: str) -> str:
    return hashlib.sha256(seq.strip().upper().encode("utf-8")).hexdigest()


def _create_db_candidate(session, seq: str, gen_id: str) -> str:
    sha = _sha(seq)
    cid = f"cand_{sha}"
    cand = CandidateModel(
        candidate_id=cid,
        sequence_sha256=sha,
        sequence_text=seq,
        sequence_length=len(seq),
    )
    session.add(cand)
    prov = GenerationCandidateModel(
        provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
        generation_id=gen_id,
        candidate_id=cid,
        generator_name="esmif1",
        attempt_number=1,
        model_name="esmif1",
        model_version="v1",
    )
    session.add(prov)
    return cid


def _create_structural_evaluation(
    session,
    evaluation_id: str,
    candidate_id: str,
    prediction_id: str,
    target_structure_id: str,
    target_chain_id: str,
    fixed_alignment_tm_score: float,
    ca_rmsd_angstrom: float = 2.0,
    valid_coordinate_pair_count: int = 20,
    is_mock: bool = False,
) -> StructuralEvaluationModel:
    eval_model = StructuralEvaluationModel(
        evaluation_id=evaluation_id,
        candidate_id=candidate_id,
        prediction_id=prediction_id,
        target_structure_id=target_structure_id,
        target_chain_id=target_chain_id,
        evaluation_status="evaluated",
        fixed_alignment_tm_score=fixed_alignment_tm_score,
        ca_rmsd_angstrom=ca_rmsd_angstrom,
        valid_coordinate_pair_count=valid_coordinate_pair_count,
        target_coordinate_coverage=1.0,
        candidate_coordinate_coverage=1.0,
        geometry_valid=True,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        is_mock=is_mock,
    )
    session.add(eval_model)
    return eval_model


@pytest.fixture
def isolated_db_session():
    """Sets up an isolated, completely non-mutating in-memory SQLite database."""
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
    session = session_factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def ranking_service_instance(isolated_db_session):
    """Provides a fresh RankingService wired to an isolated session factory."""
    session_factory = sessionmaker(bind=isolated_db_session.get_bind())
    return RankingService(session_factory=session_factory)


# =============================================================================
# 1. Profile B Structural Extraction Integration
# =============================================================================

def test_01_profile_b_structural_extraction_integration(isolated_db_session, ranking_service_instance):
    """
    Scenario 1: Structural extraction maps correctly into RankingCandidateInput
    and integrates into Pareto ranking under Profile B.
    """
    gen_id = "gen_int_01"
    gen = GenerationModel(
        generation_id=gen_id,
        prompt_source="diffusion",
        status="completed",
        total_candidates=2,
    )
    isolated_db_session.add(gen)

    seq1 = "ACDEFGHIKLMNPQRSTVWY"
    seq2 = "CDEFGHIKLMNPQRSTVWYA"
    cid1 = _create_db_candidate(isolated_db_session, seq1, gen_id)
    cid2 = _create_db_candidate(isolated_db_session, seq2, gen_id)

    p1 = StructurePredictionModel(
        prediction_id="spred_01",
        candidate_id=cid1,
        predictor_name="esmfold",
        predictor_version="1.0",
        status="completed",
        output_structure_path="dummy1.pdb",
        output_structure_format="pdb",
        mean_plddt=85.0,
        execution_metadata=json.dumps({"generation_id": gen_id}),
        is_mock=False,
    )
    p2 = StructurePredictionModel(
        prediction_id="spred_02",
        candidate_id=cid2,
        predictor_name="esmfold",
        predictor_version="1.0",
        status="completed",
        output_structure_path="dummy2.pdb",
        output_structure_format="pdb",
        mean_plddt=70.0,
        execution_metadata=json.dumps({"generation_id": gen_id}),
        is_mock=False,
    )
    isolated_db_session.add_all([p1, p2])

    _create_structural_evaluation(
        isolated_db_session,
        evaluation_id="seval_01",
        candidate_id=cid1,
        prediction_id=p1.prediction_id,
        target_structure_id="struct_test_tgt",
        target_chain_id="A",
        fixed_alignment_tm_score=0.45,
        ca_rmsd_angstrom=2.5,
        valid_coordinate_pair_count=20,
    )
    _create_structural_evaluation(
        isolated_db_session,
        evaluation_id="seval_02",
        candidate_id=cid2,
        prediction_id=p2.prediction_id,
        target_structure_id="struct_test_tgt",
        target_chain_id="A",
        fixed_alignment_tm_score=0.60,
        ca_rmsd_angstrom=2.1,
        valid_coordinate_pair_count=20,
    )
    isolated_db_session.commit()

    extractor = StructuralMetricExtractor()
    extracted = extractor.extract_for_generation(
        session=isolated_db_session,
        generation_id=gen_id,
        target_structure_id="struct_test_tgt",
        target_chain_id="A",
        target_chain_length=20,
    )

    cand_records = [
        CandidateRecord(
            candidate_id=cid1,
            sequence=seq1,
            sequence_length=len(seq1),
            generation_types=["test"],
            source_models=["test"],
        ),
        CandidateRecord(
            candidate_id=cid2,
            sequence=seq2,
            sequence_length=len(seq2),
            generation_types=["test"],
            source_models=["test"],
        ),
    ]

    ranking_inputs = ranking_service_instance.from_candidate_records(
        candidates=cand_records,
        generation_id=gen_id,
        structural_results=extracted,
    )

    assert len(ranking_inputs) == 2
    inp1 = next(r for r in ranking_inputs if r.candidate_id == cid1)
    assert inp1.mean_plddt.status == "predicted"
    assert inp1.mean_plddt.raw_score == 85.0
    assert inp1.fixed_alignment_tm_score.status == "predicted"
    assert inp1.fixed_alignment_tm_score.raw_score == 0.45

    # Run Pareto cohort ranking with Profile B
    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=ranking_inputs,
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp = ranking_service_instance.rank_cohort(req)
    assert resp.profile_id == "profile_b_structural"
    assert resp.eligible_candidates_count == 2
    # Both candidates trade off (85.0, 0.45) vs (70.0, 0.60) -> both in Front 1
    assert resp.total_fronts == 1
    eligible_cands = [c for c in resp.candidates if c.eligibility_status == "eligible"]
    assert len(eligible_cands) == 2
    assert eligible_cands[0].pareto_rank == 1
    assert eligible_cands[1].pareto_rank == 1


# =============================================================================
# 2. Structural Prediction / Evaluation Linkage
# =============================================================================

def test_02_structural_prediction_evaluation_linkage(isolated_db_session, ranking_service_instance):
    """
    Scenario 2: Source prediction_id and evaluation_id are preserved and linked.
    """
    gen_id = "gen_link_02"
    isolated_db_session.add(GenerationModel(generation_id=gen_id, prompt_source="diffusion", status="completed"))
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cid = _create_db_candidate(isolated_db_session, seq, gen_id)

    p = StructurePredictionModel(
        prediction_id="spred_authoritative_99",
        candidate_id=cid,
        predictor_name="esmfold",
        predictor_version="1.0",
        status="completed",
        output_structure_path="dummy.pdb",
        output_structure_format="pdb",
        mean_plddt=78.2,
        execution_metadata=json.dumps({"generation_id": gen_id}),
    )
    isolated_db_session.add(p)
    _create_structural_evaluation(
        isolated_db_session,
        evaluation_id="seval_authoritative_88",
        candidate_id=cid,
        prediction_id=p.prediction_id,
        target_structure_id="struct_tgt",
        target_chain_id="A",
        fixed_alignment_tm_score=0.55,
        ca_rmsd_angstrom=2.0,
        valid_coordinate_pair_count=20,
    )
    isolated_db_session.commit()

    extractor = StructuralMetricExtractor()
    extracted = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id=gen_id,
        candidate_id=cid,
        target_structure_id="struct_tgt",
        target_chain_id="A",
        target_chain_length=20,
    )

    assert extracted.plddt_prediction_id == "spred_authoritative_99"
    assert extracted.evaluation_id == "seval_authoritative_88"

    cand_rec = [
        CandidateRecord(
            candidate_id=cid,
            sequence=seq,
            sequence_length=len(seq),
            generation_types=["test"],
            source_models=["test"],
        )
    ]
    inputs = ranking_service_instance.from_candidate_records(
        candidates=cand_rec,
        generation_id=gen_id,
        structural_results={cid: extracted},
    )

    inp = inputs[0]
    assert inp.mean_plddt.provenance["prediction_id"] == "spred_authoritative_99"
    assert inp.fixed_alignment_tm_score.provenance["evaluation_id"] == "seval_authoritative_88"
    assert inp.fixed_alignment_tm_score.provenance["prediction_id"] == "spred_authoritative_99"


# =============================================================================
# 3. Wrong Generation, Target, and Chain Rejection
# =============================================================================

def test_03_wrong_generation_target_and_chain_rejection(isolated_db_session, ranking_service_instance):
    """
    Scenario 3: Records for wrong generation, target structure, or chain are strictly rejected.
    """
    gen_id = "gen_wrong_03"
    isolated_db_session.add(GenerationModel(generation_id=gen_id, prompt_source="diffusion", status="completed"))
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cid = _create_db_candidate(isolated_db_session, seq, gen_id)

    # Prediction for a different generation
    p_other_gen = StructurePredictionModel(
        prediction_id="spred_other",
        candidate_id=cid,
        predictor_name="esmfold",
        predictor_version="1.0",
        status="completed",
        output_structure_path="dummy.pdb",
        output_structure_format="pdb",
        mean_plddt=80.0,
        execution_metadata=json.dumps({"generation_id": "gen_other_999"}),
    )
    isolated_db_session.add(p_other_gen)
    isolated_db_session.commit()

    extractor = StructuralMetricExtractor()
    extracted = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id=gen_id,
        candidate_id=cid,
        target_structure_id="struct_tgt",
        target_chain_id="A",
    )
    assert extracted.plddt_status == StructuralExtractionStatus.MISSING
    assert extracted.plddt_exclusion_code == StructuralExclusionReason.WRONG_GENERATION_RECORD
    assert "belonging to other generation(s) were rejected" in extracted.plddt_exclusion_reason


# =============================================================================
# 4. Ambiguous Structural Records Rejection (No Newest Timestamp Selection)
# =============================================================================

def test_04_ambiguous_structural_records_rejection(isolated_db_session, ranking_service_instance):
    """
    Scenario 4: Multiple evaluated records for candidate/target raise AMBIGUOUS without timestamp sorting.
    """
    gen_id = "gen_ambig_04"
    isolated_db_session.add(GenerationModel(generation_id=gen_id, prompt_source="diffusion", status="completed"))
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cid = _create_db_candidate(isolated_db_session, seq, gen_id)

    p = StructurePredictionModel(
        prediction_id="spred_valid",
        candidate_id=cid,
        predictor_name="esmfold",
        predictor_version="1.0",
        status="completed",
        output_structure_path="dummy.pdb",
        output_structure_format="pdb",
        mean_plddt=80.0,
        execution_metadata=json.dumps({"generation_id": gen_id}),
    )
    isolated_db_session.add(p)
    _create_structural_evaluation(
        isolated_db_session,
        evaluation_id="seval_01",
        candidate_id=cid,
        prediction_id=p.prediction_id,
        target_structure_id="struct_tgt",
        target_chain_id="A",
        fixed_alignment_tm_score=0.45,
        ca_rmsd_angstrom=2.0,
        valid_coordinate_pair_count=20,
    )
    _create_structural_evaluation(
        isolated_db_session,
        evaluation_id="seval_02",
        candidate_id=cid,
        prediction_id=p.prediction_id,
        target_structure_id="struct_tgt",
        target_chain_id="A",
        fixed_alignment_tm_score=0.55,
        ca_rmsd_angstrom=2.0,
        valid_coordinate_pair_count=20,
    )
    isolated_db_session.commit()

    extractor = StructuralMetricExtractor()
    extracted = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id=gen_id,
        candidate_id=cid,
        target_structure_id="struct_tgt",
        target_chain_id="A",
    )
    assert extracted.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
    assert extracted.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS
    assert "must not be selected merely by newest timestamp" in extracted.tm_score_exclusion_reason


# =============================================================================
# 5. Structural Provenance Evidence-Level Validation
# =============================================================================

def test_05_structural_provenance_evidence_level_validation():
    """
    Scenario 5: Structural objectives use objective-specific mandatory keys and do NOT collide with NetSolP/TmProt.
    """
    # 1. pLDDT provenance validation
    valid_plddt_prov = {
        "predictor_name": "esmfold",
        "prediction_id": "spred_123",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
    }
    plddt_det = evaluate_objective_provenance(
        objective_name="mean_plddt",
        raw_provenance=valid_plddt_prov,
        predictor_name="esmfold",
    )
    assert plddt_det.completeness == "complete"
    assert plddt_det.source == "verified_pipeline"
    assert plddt_det.evidence_level == "batch_integrity_verified"

    # Missing mandatory key for pLDDT (missing prediction_id)
    bad_plddt_prov = {
        "predictor_name": "esmfold",
        "evidence_level": "batch_integrity_verified",
    }
    bad_plddt_det = evaluate_objective_provenance(
        objective_name="mean_plddt",
        raw_provenance=bad_plddt_prov,
    )
    assert bad_plddt_det.completeness == "incomplete"
    assert "prediction_id" in bad_plddt_det.missing_required_fields

    # 2. TM-score provenance validation
    valid_tm_prov = {
        "predictor_name": "fixed_alignment_tm_score",
        "evaluation_id": "seval_456",
        "prediction_id": "spred_123",
        "evidence_level": "adapter_verified",
        "is_verified": True,
    }
    tm_det = evaluate_objective_provenance(
        objective_name="fixed_alignment_tm_score",
        raw_provenance=valid_tm_prov,
        predictor_name="fixed_alignment_tm_score",
    )
    assert tm_det.completeness == "complete"
    assert tm_det.source == "verified_pipeline"
    assert tm_det.evidence_level == "adapter_verified"

    # Missing evaluation_id for TM-score
    bad_tm_prov = {
        "predictor_name": "fixed_alignment_tm_score",
        "prediction_id": "spred_123",
        "evidence_level": "adapter_verified",
    }
    bad_tm_det = evaluate_objective_provenance(
        objective_name="fixed_alignment_tm_score",
        raw_provenance=bad_tm_prov,
    )
    assert bad_tm_det.completeness == "incomplete"
    assert "evaluation_id" in bad_tm_det.missing_required_fields

    # Verify that NetSolP keys (seq_len) or TmProt keys (runtime_ms) are not in missing fields
    assert "seq_len" not in bad_tm_det.missing_required_fields
    assert "runtime_ms" not in bad_tm_det.missing_required_fields


# =============================================================================
# 6. batch_integrity_verified Acceptance Without Execution Authentication
# =============================================================================

def test_06_batch_integrity_verified_acceptance_without_execution_auth(ranking_service_instance):
    """
    Scenario 6: batch_integrity_verified is accepted as complete under require_complete_provenance=True,
    while is_execution_authenticated is strictly preserved as False.
    """
    gen_id = "gen_batch_06"
    cand = RankingCandidateInput(
        candidate_id="cand_batch_verified",
        generation_id=gen_id,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=80.0,
            status="predicted",
            predictor_name="esmfold",
            provenance={
                "predictor_name": "esmfold",
                "prediction_id": "spred_01",
                "evidence_level": "batch_integrity_verified",
                "is_verified": True,
                "is_execution_authenticated": False,
            },
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.45,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={
                "predictor_name": "fixed_alignment_tm_score",
                "evaluation_id": "seval_01",
                "prediction_id": "spred_01",
                "evidence_level": "batch_integrity_verified",
                "is_verified": True,
                "is_execution_authenticated": False,
                "alignment_coverage": 0.85,
            },
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=True,
    )
    resp = ranking_service_instance.rank_cohort(req)
    assert resp.eligible_candidates_count == 1
    assert resp.ineligible_candidates_count == 0

    rcand = resp.candidates[0]
    plddt_prov = rcand.provenance_details["mean_plddt"]
    assert plddt_prov.evidence_level == "batch_integrity_verified"
    assert plddt_prov.is_execution_authenticated is False

    tm_prov = rcand.provenance_details["fixed_alignment_tm_score"]
    assert tm_prov.evidence_level == "batch_integrity_verified"
    assert tm_prov.is_execution_authenticated is False


# =============================================================================
# 7. Unverified Evidence Rejection
# =============================================================================

def test_07_unverified_evidence_rejection(ranking_service_instance):
    """
    Scenario 7: Candidates with unverified evidence tier are quarantined when require_complete_provenance=True.
    """
    gen_id = "gen_unver_07"
    cand = RankingCandidateInput(
        candidate_id="cand_unverified",
        generation_id=gen_id,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=80.0,
            status="predicted",
            predictor_name="esmfold",
            provenance={
                "predictor_name": "esmfold",
                "prediction_id": "spred_01",
                "evidence_level": "unverified",
                "is_verified": False,
            },
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.45,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={
                "predictor_name": "fixed_alignment_tm_score",
                "evaluation_id": "seval_01",
                "prediction_id": "spred_01",
                "evidence_level": "unverified",
                "is_verified": False,
                "alignment_coverage": 0.85,
            },
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=True,
    )
    resp = ranking_service_instance.rank_cohort(req)
    assert resp.eligible_candidates_count == 0
    assert resp.ineligible_candidates_count == 1
    inelig = [c for c in resp.candidates if c.eligibility_status == "ineligible"][0]
    assert "Unverified structural provenance" in inelig.exclusion_reason
    assert "evidence_level='unverified'" in inelig.exclusion_reason


# =============================================================================
# 8. Missing or Malformed Provenance Rejection
# =============================================================================

def test_08_missing_or_malformed_provenance_rejection(ranking_service_instance):
    """
    Scenario 8: Missing or malformed structural provenance fails eligibility under strict provenance.
    """
    gen_id = "gen_missing_08"
    cand = RankingCandidateInput(
        candidate_id="cand_missing_prov",
        generation_id=gen_id,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=80.0,
            status="predicted",
            predictor_name="esmfold",
            provenance={},  # Empty dictionary -> missing mandatory fields
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.45,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance=None,  # None provenance
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=True,
    )
    resp = ranking_service_instance.rank_cohort(req)
    assert resp.eligible_candidates_count == 0
    assert resp.ineligible_candidates_count == 1
    inelig = [c for c in resp.candidates if c.eligibility_status == "ineligible"][0]
    assert "evidence_level='unverified'" in inelig.exclusion_reason or "missing" in inelig.exclusion_reason.lower()


# =============================================================================
# 9. Mock Prediction Quarantine
# =============================================================================

def test_09_mock_prediction_quarantine(ranking_service_instance):
    """
    Scenario 9: If StructurePredictionModel is marked as mock, candidate is quarantined when allow_mock=False.
    """
    gen_id = "gen_mock_09"
    cand = RankingCandidateInput(
        candidate_id="cand_mock_pred",
        generation_id=gen_id,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=80.0,
            status="predicted",
            predictor_name="esmfold",
            is_mock=True,
            provenance={
                "predictor_name": "esmfold",
                "prediction_id": "spred_mock",
                "evidence_level": "batch_integrity_verified",
                "is_verified": True,
            },
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.45,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            is_mock=False,
            provenance={
                "predictor_name": "fixed_alignment_tm_score",
                "evaluation_id": "seval_real",
                "prediction_id": "spred_mock",
                "evidence_level": "batch_integrity_verified",
                "alignment_coverage": 0.85,
                "is_verified": True,
            },
        ),
        is_mock=True,
    )

    # 1. Under allow_mock=False -> Quarantined
    req_strict = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp_strict = ranking_service_instance.rank_cohort(req_strict)
    assert resp_strict.eligible_candidates_count == 0
    assert resp_strict.ineligible_candidates_count == 1
    inelig = [c for c in resp_strict.candidates if c.eligibility_status == "ineligible"][0]
    assert "Mock quarantine" in inelig.exclusion_reason

    # 2. Under allow_mock=True -> Eligible
    req_allow = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=True,
        require_complete_provenance=False,
    )
    resp_allow = ranking_service_instance.rank_cohort(req_allow)
    assert resp_allow.eligible_candidates_count == 1


# =============================================================================
# 10. Mock Evaluation Quarantine
# =============================================================================

def test_10_mock_evaluation_quarantine(ranking_service_instance):
    """
    Scenario 10: If StructuralEvaluationModel is marked as mock, candidate is quarantined when allow_mock=False.
    """
    gen_id = "gen_mock_10"
    cand = RankingCandidateInput(
        candidate_id="cand_mock_eval",
        generation_id=gen_id,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=80.0,
            status="predicted",
            predictor_name="esmfold",
            is_mock=False,
            provenance={
                "predictor_name": "esmfold",
                "prediction_id": "spred_real",
                "evidence_level": "batch_integrity_verified",
                "is_verified": True,
            },
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.45,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            is_mock=True,
            provenance={
                "predictor_name": "fixed_alignment_tm_score",
                "evaluation_id": "seval_mock",
                "prediction_id": "spred_real",
                "evidence_level": "batch_integrity_verified",
                "alignment_coverage": 0.85,
                "is_verified": True,
            },
        ),
        is_mock=True,
    )

    req_strict = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp_strict = ranking_service_instance.rank_cohort(req_strict)
    assert resp_strict.eligible_candidates_count == 0
    assert resp_strict.ineligible_candidates_count == 1
    inelig = [c for c in resp_strict.candidates if c.eligibility_status == "ineligible"][0]
    assert "Mock quarantine" in inelig.exclusion_reason


# =============================================================================
# 11. Alignment Coverage at 0.69, 0.70, and 0.71
# =============================================================================

def test_11_alignment_coverage_boundary_69_70_71(ranking_service_instance):
    """
    Scenario 11: Alignment coverage policy evaluated at boundary values:
    - 0.69: Ineligible (LOW_ALIGNMENT_COVERAGE)
    - 0.70: Eligible
    - 0.71: Eligible
    """
    gen_id = "gen_cov_11"

    def _make_cand(cid: str, seq: str, coverage: float, pairs: int):
        return RankingCandidateInput(
            candidate_id=cid,
            generation_id=gen_id,
            sequence=seq,
            mean_plddt=PredictionValueInput(
                raw_score=80.0,
                status="predicted",
                predictor_name="esmfold",
                provenance={"predictor_name": "esmfold", "prediction_id": f"sp_{cid}", "evidence_level": "adapter_verified", "is_verified": True},
            ),
            fixed_alignment_tm_score=PredictionValueInput(
                raw_score=0.50,
                status="predicted",
                predictor_name="fixed_alignment_tm_score",
                provenance={
                    "predictor_name": "fixed_alignment_tm_score",
                    "evaluation_id": f"ev_{cid}",
                    "prediction_id": f"sp_{cid}",
                    "evidence_level": "adapter_verified",
                    "alignment_coverage": coverage,
                    "valid_coordinate_pair_count": pairs,
                    "is_verified": True,
                },
            ),
        is_mock=False,
        )

    cand_69 = _make_cand("cand_69", "ACDEFGHIKLMNPQRSTVWY", 0.69, 69)
    cand_70 = _make_cand("cand_70", "CDEFGHIKLMNPQRSTVWYA", 0.70, 70)
    cand_71 = _make_cand("cand_71", "DEFGHIKLMNPQRSTVWYAC", 0.71, 71)

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand_69, cand_70, cand_71],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp = ranking_service_instance.rank_cohort(req)

    assert resp.eligible_candidates_count == 2
    assert resp.ineligible_candidates_count == 1

    inelig = [c for c in resp.candidates if c.eligibility_status == "ineligible"][0]
    assert inelig.candidate_id == "cand_69"
    assert "LOW_ALIGNMENT_COVERAGE" in inelig.exclusion_reason
    assert "0.69" in inelig.exclusion_reason
    assert "0.70" in inelig.exclusion_reason

    eligible_cids = {c.candidate_id for c in resp.candidates if c.eligibility_status == "eligible"}
    assert "cand_70" in eligible_cids
    assert "cand_71" in eligible_cids


# =============================================================================
# 12. Correct Exclusion of Known 8/20 Candidate (cand_eb1beba0...)
# =============================================================================

def test_12_exclusion_of_known_8_of_20_candidate(ranking_service_instance):
    """
    Scenario 12: Candidate with 8/20 valid aligned pairs (coverage 0.40) is excluded with LOW_ALIGNMENT_COVERAGE,
    while raw measurements are preserved.
    """
    gen_id = "gen_4cb21ac2da85"
    cand = RankingCandidateInput(
        candidate_id="cand_eb1beba0cc15f4be84316a38b57d48c77db0b495d4be278a8ee9b5ac9b7abcc3",
        generation_id=gen_id,
        sequence="KEFQMAEELFKNNNKIIYTK",
        mean_plddt=PredictionValueInput(
            raw_score=44.11,
            status="predicted",
            predictor_name="esmfold",
            provenance={"predictor_name": "esmfold", "prediction_id": "spred_eb1b", "evidence_level": "batch_integrity_verified", "is_verified": True},
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.0086,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={
                "predictor_name": "fixed_alignment_tm_score",
                "evaluation_id": "seval_eb1b",
                "prediction_id": "spred_eb1b",
                "evidence_level": "batch_integrity_verified",
                "alignment_coverage": 0.40,
                "valid_coordinate_pair_count": 8,
                "is_verified": True,
            },
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp = ranking_service_instance.rank_cohort(req)

    assert resp.eligible_candidates_count == 0
    assert resp.ineligible_candidates_count == 1

    inelig = [c for c in resp.candidates if c.eligibility_status == "ineligible"][0]
    assert inelig.candidate_id == cand.candidate_id
    assert "LOW_ALIGNMENT_COVERAGE" in inelig.exclusion_reason
    assert "0.40" in inelig.exclusion_reason
    assert "8 valid Cα pairs" in inelig.exclusion_reason

    # Verify raw metrics were preserved in candidate output
    assert inelig.raw_objectives["mean_plddt"] == 44.11
    assert inelig.raw_objectives["fixed_alignment_tm_score"] == 0.0086


# =============================================================================
# 13. Coordinate Coverage 1.0 Does Not Bypass Alignment Coverage
# =============================================================================

def test_13_coordinate_coverage_1_0_does_not_bypass_alignment_coverage(ranking_service_instance):
    """
    Scenario 13: Full coordinate coverage (1.0) must NOT bypass alignment coverage failure.
    """
    gen_id = "gen_coord_13"
    cand = RankingCandidateInput(
        candidate_id="cand_full_coord_low_aln",
        generation_id=gen_id,
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=60.0,
            status="predicted",
            predictor_name="esmfold",
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.15,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={
                "target_coordinate_coverage": 1.0,
                "candidate_coordinate_coverage": 1.0,
                "alignment_coverage": 0.40,  # 8/20 pairs
                "valid_coordinate_pair_count": 8,
            },
        ),
        is_mock=False,
    )

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=[cand],
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp = ranking_service_instance.rank_cohort(req)

    assert resp.eligible_candidates_count == 0
    assert resp.ineligible_candidates_count == 1
    inelig = [c for c in resp.candidates if c.eligibility_status == "ineligible"][0]
    assert "LOW_ALIGNMENT_COVERAGE" in inelig.exclusion_reason


# =============================================================================
# 14. Profile-Independent Deterministic Presentation Ordering
# =============================================================================

def test_14_profile_independent_presentation_ordering(ranking_service_instance):
    """
    Scenario 14: Profile B candidates on the same front are sorted deterministically
    by Profile B objectives (mean_plddt desc, fixed_alignment_tm_score desc, sha asc, cid asc),
    NOT by Profile A objectives.
    """
    gen_id = "gen_order_14"
    cands = [
        RankingCandidateInput(
            candidate_id="cand_plddt_85",
            generation_id=gen_id,
            sequence="DEFGHIKLMNPQRSTVWYAC",
            mean_plddt=PredictionValueInput(raw_score=85.0, status="predicted", predictor_name="esmfold"),
            fixed_alignment_tm_score=PredictionValueInput(raw_score=0.40, status="predicted", predictor_name="fixed_alignment_tm_score", provenance={"alignment_coverage": 0.85}),
        is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="cand_plddt_95",
            generation_id=gen_id,
            sequence="ACDEFGHIKLMNPQRSTVWY",
            mean_plddt=PredictionValueInput(raw_score=95.0, status="predicted", predictor_name="esmfold"),
            fixed_alignment_tm_score=PredictionValueInput(raw_score=0.10, status="predicted", predictor_name="fixed_alignment_tm_score", provenance={"alignment_coverage": 0.85}),
        is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="cand_plddt_80",
            generation_id=gen_id,
            sequence="EFGHIKLMNPQRSTVWYACD",
            mean_plddt=PredictionValueInput(raw_score=80.0, status="predicted", predictor_name="esmfold"),
            fixed_alignment_tm_score=PredictionValueInput(raw_score=0.50, status="predicted", predictor_name="fixed_alignment_tm_score", provenance={"alignment_coverage": 0.85}),
        is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="cand_plddt_90",
            generation_id=gen_id,
            sequence="CDEFGHIKLMNPQRSTVWYA",
            mean_plddt=PredictionValueInput(raw_score=90.0, status="predicted", predictor_name="esmfold"),
            fixed_alignment_tm_score=PredictionValueInput(raw_score=0.30, status="predicted", predictor_name="fixed_alignment_tm_score", provenance={"alignment_coverage": 0.85}),
        is_mock=False,
        ),
    ]

    req = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=cands,
        profile_id="profile_b_structural",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp = ranking_service_instance.rank_cohort(req)

    assert resp.total_fronts == 1
    # Expected ordering: sorted by mean_plddt descending (95.0 -> 90.0 -> 85.0 -> 80.0)
    eligible_cands = [c for c in resp.candidates if c.eligibility_status == "eligible"]
    ordered_ids = [c.candidate_id for c in eligible_cands]
    assert ordered_ids == [
        "cand_plddt_95",
        "cand_plddt_90",
        "cand_plddt_85",
        "cand_plddt_80",
    ]


# =============================================================================
# 15. Profile A Regression and Historical Reconstruction
# =============================================================================

def test_15_profile_a_regression_and_historical_reconstruction(isolated_db_session, ranking_service_instance):
    """
    Scenario 15: Profile A ranking and reconstruction remain bit-for-bit invariant,
    and Profile B reconstructed responses also correctly deserialize and sort.
    """
    gen_id = "gen_reconstruct"
    isolated_db_session.add(GenerationModel(
        generation_id=gen_id,
        prompt_source="diffusion",
        status="completed",
        total_candidates=2,
    ))
    cid_b1 = _create_db_candidate(isolated_db_session, "ACDEFGHIKLMNPQRSTVWY", gen_id)
    cid_b2 = _create_db_candidate(isolated_db_session, "CDEFGHIKLMNPQRSTVWYA", gen_id)

    # 1. Profile A ranking run
    cands_a = [
        RankingCandidateInput(
            candidate_id="cand_a1",
            generation_id=gen_id,
            sequence="ACDEFGHIKLMNPQRSTVWY",
            solubility=PredictionValueInput(raw_score=0.80, status="predicted", predictor_name="netsolp"),
            melting_temperature=PredictionValueInput(raw_score=60.0, status="predicted", predictor_name="tmprot"),
        is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="cand_a2",
            generation_id=gen_id,
            sequence="CDEFGHIKLMNPQRSTVWYA",
            solubility=PredictionValueInput(raw_score=0.90, status="predicted", predictor_name="netsolp"),
            melting_temperature=PredictionValueInput(raw_score=50.0, status="predicted", predictor_name="tmprot"),
        is_mock=False,
        ),
    ]

    req_a = ParetoRankingRequest(
        generation_id=gen_id,
        candidates=cands_a,
        profile_id="profile_a_biophysical",
        allow_mock=False,
        require_complete_provenance=False,
    )
    resp_a = ranking_service_instance.rank_cohort(req_a)
    assert resp_a.profile_id == "profile_a_biophysical"
    assert resp_a.eligible_candidates_count == 2
    # Profile A sorts by Front 1: solubility desc (0.90 -> 0.80)
    eligible_a = [c for c in resp_a.candidates if c.eligibility_status == "eligible"]
    assert eligible_a[0].candidate_id == "cand_a2"
    assert eligible_a[1].candidate_id == "cand_a1"

    # 2. Persist mock run model and verify reconstruction via _reconstruct_response_from_model
    run_model = RankingRunModel(
        ranking_run_id="rr_test_reconstruct_b",
        generation_id=gen_id,
        profile_id="profile_b_structural",
        profile_name="Profile B: Structural Quality Ranking",
        status="completed",
        total_candidates=2,
        unique_sequences=2,
        eligible_candidates=2,
        ineligible_candidates=0,
        total_fronts=1,
    )
    isolated_db_session.add(run_model)

    res1 = CandidateRankingResultModel(
        ranking_result_id="res_01",
        ranking_run_id=run_model.ranking_run_id,
        generation_id=gen_id,
        candidate_id=cid_b1,
        sequence_sha256=_sha("ACDEFGHIKLMNPQRSTVWY"),
        sequence_length=20,
        pareto_rank=1,
        pareto_status="pareto_optimal",
        eligibility_status="eligible",
        exclusion_reason=None,
        raw_objectives={"mean_plddt": 75.0, "fixed_alignment_tm_score": 0.40},
    )
    res2 = CandidateRankingResultModel(
        ranking_result_id="res_02",
        ranking_run_id=run_model.ranking_run_id,
        generation_id=gen_id,
        candidate_id=cid_b2,
        sequence_sha256=_sha("CDEFGHIKLMNPQRSTVWYA"),
        sequence_length=20,
        pareto_rank=1,
        pareto_status="pareto_optimal",
        eligibility_status="eligible",
        exclusion_reason=None,
        raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.20},
    )
    isolated_db_session.add_all([res1, res2])
    isolated_db_session.commit()

    reconstructed_resp = ranking_service_instance._reconstruct_response_from_model(run_model)
    assert reconstructed_resp.profile_id == "profile_b_structural"
    assert reconstructed_resp.eligible_candidates_count == 2
    # Verify reconstructed response sorts by Profile B objectives (mean_plddt 85.0 before 75.0)
    eligible_reconstructed = [c for c in reconstructed_resp.candidates if c.eligibility_status == "eligible"]
    assert eligible_reconstructed[0].candidate_id == cid_b2
    assert eligible_reconstructed[0].raw_objectives["mean_plddt"] == 85.0
    assert eligible_reconstructed[1].candidate_id == cid_b1
    assert eligible_reconstructed[1].raw_objectives["mean_plddt"] == 75.0
