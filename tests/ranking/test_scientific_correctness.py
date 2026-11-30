"""Unit tests verifying scientific correctness invariants, units, raw scores, and isolation."""

import pytest
from backend.schemas.candidate import CandidateRecord, PropertyPredictionMetrics
from backend.schemas.property import CandidatePropertyPredictionResult, PropertyScoreResult
from backend.schemas.ranking import (
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService


@pytest.fixture
def ranking_service():
    return RankingService()


def test_no_weighted_score_produced(ranking_service):
    """Verify that ranking output contains pure front ranks and zero weighted linear scores."""
    candidates = [
        RankingCandidateInput(
            candidate_id="c_1",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.85),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=65.0),
            is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="c_2",
            sequence="CCCCC",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.70),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=50.0),
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    for c in res.candidates:
        # Candidate output has pareto_rank, but no weighted or composite score attribute
        assert hasattr(c, "pareto_rank")
        assert not hasattr(c, "weighted_score")
        assert not hasattr(c, "composite_score")


def test_raw_values_and_units_strictly_preserved(ranking_service):
    """Verify that raw NetSolP solubility and TmProt Celsius values are preserved exactly."""
    exact_sol = 0.824719
    exact_tm = 68.3912

    candidates = [
        RankingCandidateInput(
            candidate_id="c_exact",
            sequence="KKKKK",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=exact_sol),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=exact_tm),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.raw_objectives["solubility"] == exact_sol
    assert cand.raw_objectives["melting_temperature"] == exact_tm


def test_generator_specific_model_scores_are_completely_ignored(ranking_service):
    """
    Verify that raw generator scores (e.g. ProteinSolver perplexity, ESM-IF1 log-likelihood)
    are retained strictly as metadata and NEVER affect dominance or front assignment.
    """
    candidates = [
        RankingCandidateInput(
            candidate_id="cand_bad_raw_score",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.90),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=70.0),
            model_scores={"proteinsolver": -999.0, "esmif1": -50.0},
            is_mock=False,
        ),
        RankingCandidateInput(
            candidate_id="cand_good_raw_score",
            sequence="KKKKK",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="predicted", raw_score=0.70),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=50.0),
            model_scores={"proteinsolver": 100.0, "esmif1": 100.0},
            is_mock=False,
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    ranked = {c.candidate_id: c for c in res.candidates}

    assert ranked["cand_bad_raw_score"].pareto_rank == 1
    assert ranked["cand_bad_raw_score"].pareto_status == "pareto_optimal"
    assert ranked["cand_good_raw_score"].pareto_rank == 2
    assert ranked["cand_good_raw_score"].pareto_status == "dominated"


def test_missing_predictions_never_converted_to_zero(ranking_service):
    """
    Verify that missing predictions are NEVER replaced with 0.0.
    Replacing missing with 0.0 would allow a candidate with (0.1, 10.0) to dominate it,
    falsely treating missing data as evaluated zero.
    """
    candidates = [
        RankingCandidateInput(
            candidate_id="missing_cand",
            sequence="AAAAA",
            generation_id="gen_test",
            solubility=PredictionValueInput(status="missing", raw_score=None),
            melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
        )
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]

    assert cand.raw_objectives["solubility"] is None
    assert cand.raw_objectives["solubility"] != 0.0
    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_rank is None


def test_sequence_hashes_never_affect_dominance_or_front_assignment(ranking_service):
    """
    Verify that sequence hash has ZERO influence on front assignment.
    Even if Candidate A's hash begins with 'zzz' and Candidate B's hash begins with 'aaa',
    Candidate A still dominates B if its objectives are superior.
    """
    cand_a = RankingCandidateInput(
        candidate_id="c_a",
        sequence="WWWWW",  # Check its hash
        generation_id="gen_test",
        solubility=PredictionValueInput(status="predicted", raw_score=0.95),
        melting_temperature=PredictionValueInput(status="predicted", raw_score=85.0),
            is_mock=False,
    )
    cand_b = RankingCandidateInput(
        candidate_id="c_b",
        sequence="AAAAA",
        generation_id="gen_test",
        solubility=PredictionValueInput(status="predicted", raw_score=0.70),
        melting_temperature=PredictionValueInput(status="predicted", raw_score=60.0),
            is_mock=False,
    )

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=[cand_a, cand_b]))
    ranked = {c.candidate_id: c for c in res.candidates}

    assert ranked["c_a"].pareto_rank == 1
    assert ranked["c_b"].pareto_rank == 2


def test_mock_quarantine_enforcement(ranking_service):
    """Verify that mock synthetic candidates are quarantined unless allow_mock=True."""
    mock_cand = RankingCandidateInput(
        candidate_id="cand_mock",
        sequence="AAAAA",
        generation_id="gen_test",
        solubility=PredictionValueInput(status="predicted", raw_score=0.90, is_mock=True),
        melting_temperature=PredictionValueInput(status="predicted", raw_score=70.0),
        is_mock=True,
    )

    # 1. Production call with allow_mock=False -> Candidate is quarantined
    res_prod = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=[mock_cand], allow_mock=False))
    assert res_prod.candidates[0].eligibility_status == "ineligible"
    assert "mock quarantine" in res_prod.candidates[0].exclusion_reason.lower()

    # 2. Test call with allow_mock=True -> Candidate is ranked
    res_test = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=[mock_cand], allow_mock=True))
    assert res_test.candidates[0].eligibility_status == "eligible"
    assert res_test.candidates[0].pareto_rank == 1


def test_from_candidate_records_adapter():
    """Verify bridge conversion from backend CandidateRecord schema."""
    cand_rec = CandidateRecord(
        candidate_id="cand_test_01",
        sequence="MKLLVVAA",
        sequence_length=8,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        property_predictions=PropertyPredictionMetrics(
            solubility_score=0.84,
            solubility_predictor="NetSolP-1.0",
            thermostability_score=66.5,
            thermostability_predictor="TmProt-1.0",
        ),
    )

    ranking_inputs = RankingService.from_candidate_records([cand_rec], generation_id="gen_123")
    assert len(ranking_inputs) == 1

    inp = ranking_inputs[0]
    assert inp.candidate_id == "cand_test_01"
    assert inp.sequence == "MKLLVVAA"
    assert inp.generation_id == "gen_123"
    assert inp.solubility.raw_score == 0.84
    assert inp.solubility.status == "predicted"
    assert inp.melting_temperature.raw_score == 66.5
    assert inp.melting_temperature.status == "predicted"
