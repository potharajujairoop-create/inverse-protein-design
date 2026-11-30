"""Unit tests verifying missing-data handling, non-finite values, and eligibility rules."""

import math
import pytest
from backend.schemas.ranking import (
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService


@pytest.fixture
def ranking_service():
    return RankingService()


def make_full_candidate(cid: str, seq: str, sol: float, tm: float, gen_id: str = "gen_test", is_mock: bool = False) -> RankingCandidateInput:
    return RankingCandidateInput(
        candidate_id=cid,
        sequence=seq,
        generation_id=gen_id,
        solubility=PredictionValueInput(raw_score=sol, status="predicted"),
        melting_temperature=PredictionValueInput(raw_score=tm, status="predicted"),
        is_mock=is_mock,
    )


def test_missing_netsolp(ranking_service):
    """Scenario 1: Candidate missing NetSolP is marked unranked."""
    candidates = [
        make_full_candidate("valid_cand", "AAAAA", 0.85, 65.0),
        RankingCandidateInput(
            candidate_id="missing_sol",
            sequence="KKKKK",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="missing", raw_score=None    ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=70.0),
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    ranked = {c.candidate_id: c for c in res.candidates}

    assert ranked["valid_cand"].eligibility_status == "eligible"
    assert ranked["valid_cand"].pareto_rank == 1

    assert ranked["missing_sol"].eligibility_status == "ineligible"
    assert ranked["missing_sol"].pareto_rank is None
    assert ranked["missing_sol"].pareto_status == "unranked"
    assert "solubility" in ranked["missing_sol"].missing_objectives


def test_missing_tmprot(ranking_service):
    """Scenario 2: Candidate missing TmProt is marked unranked."""
    candidates = [
        make_full_candidate("valid_cand", "AAAAA", 0.85, 65.0),
        RankingCandidateInput(
            candidate_id="missing_tm",
            sequence="KKKKK",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.80    ),
            melting_temperature=PredictionValueInput(status="missing", raw_score=None),
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    ranked = {c.candidate_id: c for c in res.candidates}

    assert ranked["missing_tm"].eligibility_status == "ineligible"
    assert ranked["missing_tm"].pareto_rank is None
    assert ranked["missing_tm"].pareto_status == "unranked"
    assert "melting_temperature" in ranked["missing_tm"].missing_objectives


def test_netsolp_pending(ranking_service):
    """Scenario 3: NetSolP status 'pending' marks candidate ineligible with clear reason."""
    candidates = [
        RankingCandidateInput(
            candidate_id="pending_sol",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="pending", raw_score=None    ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_status == "unranked"
    assert "pending" in cand.exclusion_reason.lower()


def test_tmprot_pending(ranking_service):
    """Scenario 4: TmProt status 'pending' marks candidate ineligible with clear reason."""
    candidates = [
        RankingCandidateInput(
            candidate_id="pending_tm",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.75    ),
            melting_temperature=PredictionValueInput(status="pending", raw_score=None),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_status == "unranked"
    assert "pending" in cand.exclusion_reason.lower()


def test_failed_netsolp(ranking_service):
    """Scenario 5: NetSolP status 'failed' records failure detail."""
    candidates = [
        RankingCandidateInput(
            candidate_id="fail_sol",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(
                status="failed",
                raw_score=None,
                error_message="Runtime out of memory in ESM-1b feature extraction",
                ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=65.0),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_status == "unranked"
    assert "failed" in cand.exclusion_reason.lower()
    assert "memory" in cand.exclusion_reason.lower()


def test_failed_tmprot(ranking_service):
    """Scenario 6: TmProt status 'failed' records failure detail."""
    candidates = [
        RankingCandidateInput(
            candidate_id="fail_tm",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.82    ),
            melting_temperature=PredictionValueInput(
                status="failed",
                raw_score=None,
                error_message="Batch tokenization truncation limit exceeded",
            ),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_status == "unranked"
    assert "failed" in cand.exclusion_reason.lower()
    assert "truncation" in cand.exclusion_reason.lower()


def test_skipped_prediction(ranking_service):
    """Scenario 7: Skipped prediction marks candidate ineligible with skip reason."""
    candidates = [
        RankingCandidateInput(
            candidate_id="skip_cand",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(
                status="skipped",
                raw_score=None,
                skip_reason="Sequence contains unsupported unnatural residue alias",
                ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=65.0),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_status == "unranked"
    assert "skipped" in cand.exclusion_reason.lower()
    assert "unnatural residue" in cand.exclusion_reason.lower()


def test_nan_prediction_rejected():
    """Scenario 8: Passing NaN in raw_score is strictly rejected by Pydantic validator."""
    with pytest.raises(ValueError, match="NaN, \\+Inf, and -Inf are rejected"):
        PredictionValueInput(raw_score=float("nan"), status="predicted")


def test_positive_infinity_rejected():
    """Scenario 9: Passing +Inf in raw_score is strictly rejected by Pydantic validator."""
    with pytest.raises(ValueError, match="NaN, \\+Inf, and -Inf are rejected"):
        PredictionValueInput(raw_score=float("inf"), status="predicted")


def test_negative_infinity_rejected():
    """Scenario 10: Passing -Inf in raw_score is strictly rejected by Pydantic validator."""
    with pytest.raises(ValueError, match="NaN, \\+Inf, and -Inf are rejected"):
        PredictionValueInput(raw_score=float("-inf"), status="predicted")


def test_invalid_netsolp_domain_value(ranking_service):
    """Scenario 11: NetSolP score outside [0.0, 1.0] (e.g. 1.25 or -0.1) is rejected as invalid domain."""
    candidates = [
        RankingCandidateInput(
            candidate_id="high_sol",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=1.25    ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="neg_sol",
            sequence="CCCCC",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=-0.05    ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    for cand in res.candidates:
        assert cand.eligibility_status == "ineligible"
        assert cand.pareto_status == "unranked"
        assert "predictor domain" in cand.exclusion_reason.lower()


def test_invalid_sequence_characters(ranking_service):
    """Scenario 12: Sequence containing non-canonical or non-amino acid characters (e.g. 'BJZX123')."""
    candidates = [
        RankingCandidateInput(
            candidate_id="bad_seq",
            sequence="ACDXEFG123",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.80    ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="empty_seq",
            sequence="   ",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.80    ),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    for cand in res.candidates:
        assert cand.eligibility_status == "ineligible"
        assert cand.pareto_status == "unranked"
        assert "invalid sequence" in cand.exclusion_reason.lower()


def test_excluded_candidates_never_participate_in_dominance(ranking_service):
    """
    CRITICAL INVARIANT TEST:
    Verify that an ineligible candidate (e.g. with higher scores but missing TmProt or invalid seq)
    CANNOT dominate an eligible candidate.
    """
    candidates = [
        make_full_candidate("cand_a", "AAAAA", 0.70, 50.0),
        RankingCandidateInput(
            candidate_id="cand_b_ineligible",
            sequence="CCCCC",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.99    ),
            melting_temperature=PredictionValueInput(status="failed", raw_score=None),
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    ranked = {c.candidate_id: c for c in res.candidates}

    assert ranked["cand_a"].eligibility_status == "eligible"
    assert ranked["cand_a"].pareto_rank == 1
    assert ranked["cand_a"].pareto_status == "pareto_optimal"

    assert ranked["cand_b_ineligible"].eligibility_status == "ineligible"
    assert ranked["cand_b_ineligible"].pareto_rank is None
    assert ranked["cand_b_ineligible"].pareto_status == "unranked"


# -----------------------------------------------------------------------------
# TmProt Numerical Bounds and Domain Verification (Correction B)
# -----------------------------------------------------------------------------

def test_tmprot_domain_finite_negative(ranking_service):
    """Correction B: Finite negative temperatures (e.g. -15.0°C) are fully valid and eligible."""
    candidates = [
        make_full_candidate("cold_cand", "AAAAA", 0.85, -15.0),
    ]
    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["melting_temperature"] == -15.0


def test_tmprot_domain_zero(ranking_service):
    """Correction B: Exact zero temperature (0.0°C) is valid and eligible."""
    candidates = [
        make_full_candidate("zero_cand", "AAAAA", 0.85, 0.0),
    ]
    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["melting_temperature"] == 0.0


def test_tmprot_domain_below_former_bound(ranking_service):
    """Correction B: Finite values below former -50°C bound (e.g. -60.0°C) are valid and eligible."""
    candidates = [
        make_full_candidate("sub_bound_cand", "AAAAA", 0.85, -60.0),
    ]
    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["melting_temperature"] == -60.0


def test_tmprot_domain_above_former_bound(ranking_service):
    """Correction B: Finite values above former 200°C bound (e.g. 210.0°C) are valid and eligible."""
    candidates = [
        make_full_candidate("super_bound_cand", "AAAAA", 0.85, 210.0),
    ]
    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["melting_temperature"] == 210.0
