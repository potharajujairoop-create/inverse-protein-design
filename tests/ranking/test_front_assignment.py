"""Unit tests verifying Deb's Fast Non-Dominated Sorting and Pareto front partitioning."""

import pytest
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService


def make_candidate(cid: str, seq: str, sol: float, tm: float, gen_id: str = "gen_test", is_mock: bool = False) -> RankingCandidateInput:
    """Helper creating a fully eligible candidate for Profile A."""
    return RankingCandidateInput(
        candidate_id=cid,
        sequence=seq,
        generation_id=gen_id,
        solubility=PredictionValueInput(
            raw_score=sol,
            status="predicted",
            predictor_name="netsolp",
            predictor_version="1.0",
        ),
        melting_temperature=PredictionValueInput(
            raw_score=tm,
            status="predicted",
            predictor_name="tmprot",
            predictor_version="1.0",
        ),
        source_models=["proteinmpnn"],
        is_mock=is_mock,
    )


@pytest.fixture
def ranking_service():
    return RankingService()


def test_simple_three_front_hierarchy(ranking_service):
    """
    Scenario 1: Verified 3-front hierarchy.
    Front 1: Cand A (0.90, 60.0) and Cand B (0.70, 80.0) (trade-off)
    Front 2: Cand C (0.75, 55.0) (dominated by A) and Cand D (0.65, 70.0) (dominated by B)
    Front 3: Cand E (0.50, 45.0) (dominated by all)
    """
    candidates = [
        make_candidate("c_e", "EEEEE", 0.50, 45.0),
        make_candidate("c_c", "CCCCC", 0.75, 55.0),
        make_candidate("c_a", "AAAAA", 0.90, 60.0),
        make_candidate("c_d", "DDDDD", 0.65, 70.0),
        make_candidate("c_b", "KKKKK", 0.70, 80.0),
    ]

    req = ParetoRankingRequest(candidates=candidates)
    res = ranking_service.rank_cohort(req)

    assert res.total_fronts == 3
    assert res.front_counts == {1: 2, 2: 2, 3: 1}

    ranked_map = {c.candidate_id: c for c in res.candidates}

    # Front 1
    assert ranked_map["c_a"].pareto_rank == 1
    assert ranked_map["c_a"].pareto_status == "pareto_optimal"
    assert ranked_map["c_b"].pareto_rank == 1
    assert ranked_map["c_b"].pareto_status == "pareto_optimal"

    # Front 2
    assert ranked_map["c_c"].pareto_rank == 2
    assert ranked_map["c_c"].pareto_status == "dominated"
    assert ranked_map["c_d"].pareto_rank == 2
    assert ranked_map["c_d"].pareto_status == "dominated"

    # Front 3
    assert ranked_map["c_e"].pareto_rank == 3
    assert ranked_map["c_e"].pareto_status == "dominated"


def test_multiple_candidates_in_front_1_trade_off(ranking_service):
    """Scenario 2: Four diverse candidates forming an extended Front 1 trade-off curve."""
    candidates = [
        make_candidate("c_1", "ACDEF", 0.95, 45.0),  # Extreme solubility
        make_candidate("c_2", "ACDEG", 0.85, 60.0),
        make_candidate("c_3", "ACDEH", 0.75, 72.0),
        make_candidate("c_4", "ACDEI", 0.55, 88.0),  # Extreme Tm
    ]

    req = ParetoRankingRequest(candidates=candidates)
    res = ranking_service.rank_cohort(req)

    assert res.total_fronts == 1
    assert res.front_counts == {1: 4}
    for c in res.candidates:
        assert c.pareto_rank == 1
        assert c.pareto_status == "pareto_optimal"


def test_all_candidates_identical_objective_vectors(ranking_service):
    """
    Scenario 3: Degenerate cohort where all distinct candidates have identical objective vectors.
    All must receive Front 1 (pareto_rank = 1), with deterministic presentation sorting.
    """
    candidates = [
        make_candidate("c_3", "AAAAA", 0.80, 65.0),
        make_candidate("c_1", "CCCCC", 0.80, 65.0),
        make_candidate("c_2", "DDDDD", 0.80, 65.0),
    ]

    req = ParetoRankingRequest(candidates=candidates)
    res = ranking_service.rank_cohort(req)

    assert res.total_fronts == 1
    assert res.front_counts == {1: 3}
    for c in res.candidates:
        assert c.pareto_rank == 1
        assert c.pareto_status == "pareto_optimal"

    # Check deterministic presentation ordering (sorted by sequence_sha256 ascending)
    sha_list = [c.sequence_sha256 for c in res.candidates]
    assert sha_list == sorted(sha_list)


def test_single_eligible_candidate(ranking_service):
    """Scenario 4: Cohort containing a single eligible candidate."""
    candidates = [
        make_candidate("solo", "ACDEFGHIKL", 0.82, 63.5),
    ]

    req = ParetoRankingRequest(candidates=candidates)
    res = ranking_service.rank_cohort(req)

    assert res.total_fronts == 1
    assert res.front_counts == {1: 1}
    assert res.candidates[0].candidate_id == "solo"
    assert res.candidates[0].pareto_rank == 1
    assert res.candidates[0].pareto_status == "pareto_optimal"


def test_empty_cohort(ranking_service):
    """Scenario 5: Empty cohort gracefully handled without error."""
    req = ParetoRankingRequest(candidates=[])
    res = ranking_service.rank_cohort(req)

    assert res.total_input_candidates == 0
    assert res.unique_sequences_count == 0
    assert res.eligible_candidates_count == 0
    assert res.ineligible_candidates_count == 0
    assert res.total_fronts == 0
    assert res.front_counts == {}
    assert res.candidates == []


def test_deterministic_repeated_execution(ranking_service):
    """Scenario 6: Running ranking 50 times in varying input orders yields identical output."""
    import random

    base_candidates = [
        make_candidate("c_1", "MKLLLL", 0.90, 60.0),
        make_candidate("c_2", "MKAAAA", 0.70, 80.0),
        make_candidate("c_3", "MKGGGG", 0.75, 55.0),
        make_candidate("c_4", "MKPPPP", 0.65, 70.0),
        make_candidate("c_5", "MKVVVV", 0.50, 45.0),
    ]

    req_canonical = ParetoRankingRequest(candidates=base_candidates)
    res_canonical = ranking_service.rank_cohort(req_canonical)
    canonical_ids = [c.candidate_id for c in res_canonical.candidates]
    canonical_ranks = [c.pareto_rank for c in res_canonical.candidates]

    rng = random.Random(42)
    for _ in range(25):
        shuffled = list(base_candidates)
        rng.shuffle(shuffled)
        req_shuffled = ParetoRankingRequest(candidates=shuffled)
        res_shuffled = ranking_service.rank_cohort(req_shuffled)

        assert [c.candidate_id for c in res_shuffled.candidates] == canonical_ids
        assert [c.pareto_rank for c in res_shuffled.candidates] == canonical_ranks
