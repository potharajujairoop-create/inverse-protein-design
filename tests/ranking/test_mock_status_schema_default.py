"""
Unit and regression tests for Stage 5B-4F-6D-2D:
Structural Mock-Status Schema Default Correction.

Verifies:
1. Omitted `is_mock` defaults to None in RankingCandidateInput.
2. Explicit True remains True.
3. Explicit False remains False.
4. Profile B rejects omitted mock status when allow_mock=False.
5. Profile B rejects None mock status when allow_mock=False.
6. Profile B accepts explicit False (subject to other eligibility rules).
7. Profile A historical ranking behavior remains unchanged (with explicit source-backed non-mock mapping).
8. Existing mock-enabled isolated test workflows remain functional under allow_mock=True.
"""

import pytest
from backend.schemas.candidate import CandidateRecord, PropertyPredictionMetrics
from backend.schemas.property import CandidatePropertyPredictionResult, PropertyScoreResult
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService


@pytest.fixture
def ranking_service():
    return RankingService()


# -----------------------------------------------------------------------------
# 1. Schema Default Verification
# -----------------------------------------------------------------------------

def test_01_omitted_is_mock_defaults_to_none():
    """Verify that omitted is_mock defaults to None rather than False."""
    cand = RankingCandidateInput(
        candidate_id="cand_default_none",
        sequence="ACDEFGHIKLMNPQRSTVWY",
    )
    assert cand.is_mock is None


def test_02_explicit_true_remains_true():
    """Verify that explicit is_mock=True is preserved."""
    cand = RankingCandidateInput(
        candidate_id="cand_mock_true",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        is_mock=True,
    )
    assert cand.is_mock is True


def test_03_explicit_false_remains_false():
    """Verify that explicit is_mock=False is preserved."""
    cand = RankingCandidateInput(
        candidate_id="cand_mock_false",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        is_mock=False,
    )
    assert cand.is_mock is False


# -----------------------------------------------------------------------------
# 2. Profile B Mock Status Fail-Closed Rejection
# -----------------------------------------------------------------------------

def test_04_profile_b_rejects_omitted_mock_status(ranking_service):
    """Verify that Profile B rejects candidate with omitted mock status when allow_mock=False."""
    prov_plddt = {
        "predictor_name": "esmfold",
        "prediction_id": "spred_b_01",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
    }
    prov_tm = {
        "predictor_name": "fixed_alignment_tm_score",
        "evaluation_id": "seval_b_01",
        "prediction_id": "spred_b_01",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
        "valid_coordinate_pair_count": 20,
        "alignment_coverage": 1.0,
    }

    # is_mock is intentionally omitted
    cand = RankingCandidateInput(
        candidate_id="cand_b_omitted_mock",
        generation_id="gen_b_mock_test",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=85.0,
            status="predicted",
            predictor_name="esmfold",
            provenance=prov_plddt,
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.80,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance=prov_tm,
        ),
    )
    assert cand.is_mock is None

    req = ParetoRankingRequest(
        generation_id="gen_b_mock_test",
        profile_id="profile_b_structural",
        candidates=[cand],
        allow_mock=False,
        require_complete_provenance=True,
    )
    res = ranking_service.rank_cohort(req)
    c = res.candidates[0]
    assert c.eligibility_status == "ineligible"
    assert "UNKNOWN_MOCK_STATUS" in (c.exclusion_reason or "")
    assert c.pareto_rank is None
    assert c.pareto_status == "unranked"


def test_05_profile_b_rejects_none(ranking_service):
    """Verify that Profile B rejects explicit None mock status when allow_mock=False."""
    prov_plddt = {
        "predictor_name": "esmfold",
        "prediction_id": "spred_b_02",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
    }
    prov_tm = {
        "predictor_name": "fixed_alignment_tm_score",
        "evaluation_id": "seval_b_02",
        "prediction_id": "spred_b_02",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
        "valid_coordinate_pair_count": 20,
        "alignment_coverage": 1.0,
    }

    cand = RankingCandidateInput(
        candidate_id="cand_b_explicit_none",
        generation_id="gen_b_mock_test",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=85.0,
            status="predicted",
            predictor_name="esmfold",
            provenance=prov_plddt,
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.80,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance=prov_tm,
        ),
        is_mock=None,
    )
    assert cand.is_mock is None

    req = ParetoRankingRequest(
        generation_id="gen_b_mock_test",
        profile_id="profile_b_structural",
        candidates=[cand],
        allow_mock=False,
        require_complete_provenance=True,
    )
    res = ranking_service.rank_cohort(req)
    c = res.candidates[0]
    assert c.eligibility_status == "ineligible"
    assert "UNKNOWN_MOCK_STATUS" in (c.exclusion_reason or "")


def test_06_profile_b_accepts_explicit_false(ranking_service):
    """Verify that Profile B accepts explicit is_mock=False subject to complete provenance and coverage."""
    prov_plddt = {
        "predictor_name": "esmfold",
        "prediction_id": "spred_b_03",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
        "candidate_verification_id": "scv_verified_03",
    }
    prov_tm = {
        "predictor_name": "fixed_alignment_tm_score",
        "evaluation_id": "seval_b_03",
        "prediction_id": "spred_b_03",
        "evidence_level": "batch_integrity_verified",
        "is_verified": True,
        "valid_coordinate_pair_count": 20,
        "alignment_coverage": 1.0,
        "candidate_verification_id": "scv_verified_03",
    }

    cand = RankingCandidateInput(
        candidate_id="cand_b_explicit_false",
        generation_id="gen_b_mock_test",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        mean_plddt=PredictionValueInput(
            raw_score=85.0,
            status="predicted",
            predictor_name="esmfold",
            provenance=prov_plddt,
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.80,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance=prov_tm,
        ),
        is_mock=False,
    )
    assert cand.is_mock is False

    req = ParetoRankingRequest(
        generation_id="gen_b_mock_test",
        profile_id="profile_b_structural",
        candidates=[cand],
        allow_mock=False,
        require_complete_provenance=True,
    )
    res = ranking_service.rank_cohort(req)
    c = res.candidates[0]
    assert c.eligibility_status == "eligible"
    assert c.pareto_rank == 1
    assert c.pareto_status == "pareto_optimal"


# -----------------------------------------------------------------------------
# 3. Profile A Historical Compatibility
# -----------------------------------------------------------------------------

def test_07_profile_a_historical_ranking_behavior_remains_unchanged(ranking_service):
    """Verify Profile A historical input construction with source-backed non-mock status ranks identically."""
    cand_rec = CandidateRecord(
        candidate_id="cand_a_hist_1",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        property_predictions=PropertyPredictionMetrics(
            solubility_score=0.85,
            solubility_predictor="netsolp:1.0",
            thermostability_score=68.0,
            thermostability_predictor="tmprot:1.0",
            is_mock=False,
        ),
    )

    ranking_inputs = ranking_service.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_a_hist",
    )
    assert len(ranking_inputs) == 1
    r_in = ranking_inputs[0]
    assert r_in.is_mock is False

    req = ParetoRankingRequest(
        generation_id="gen_a_hist",
        profile_id="profile_a_biophysical",
        candidates=ranking_inputs,
        allow_mock=False,
    )
    res = ranking_service.rank_cohort(req)
    assert res.eligible_candidates_count == 1
    assert res.candidates[0].eligibility_status == "eligible"
    assert res.candidates[0].pareto_rank == 1


# -----------------------------------------------------------------------------
# 4. Mock-Enabled Workflows Under allow_mock=True
# -----------------------------------------------------------------------------

def test_08_existing_mock_enabled_isolated_test_workflows_remain_functional(ranking_service):
    """Verify that allow_mock=True admits candidates with is_mock=True in test workflows."""
    cand = RankingCandidateInput(
        candidate_id="cand_mock_admitted",
        generation_id="gen_mock_admit",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        solubility=PredictionValueInput(
            status="predicted",
            raw_score=0.88,
            predictor_name="netsolp",
            predictor_version="1.0",
            is_mock=True,
        ),
        melting_temperature=PredictionValueInput(
            status="predicted",
            raw_score=72.0,
            predictor_name="tmprot",
            predictor_version="1.0",
            is_mock=True,
        ),
        is_mock=True,
    )

    # With allow_mock=False -> Quarantined
    req_quarantine = ParetoRankingRequest(
        generation_id="gen_mock_admit",
        profile_id="profile_a_biophysical",
        candidates=[cand],
        allow_mock=False,
    )
    res_q = ranking_service.rank_cohort(req_quarantine)
    assert res_q.candidates[0].eligibility_status == "ineligible"
    assert "Mock quarantine" in (res_q.candidates[0].exclusion_reason or "")

    # With allow_mock=True -> Admitted and eligible
    req_admit = ParetoRankingRequest(
        generation_id="gen_mock_admit",
        profile_id="profile_a_biophysical",
        candidates=[cand],
        allow_mock=True,
    )
    res_a = ranking_service.rank_cohort(req_admit)
    assert res_a.candidates[0].eligibility_status == "eligible"
    assert res_a.candidates[0].pareto_rank == 1
