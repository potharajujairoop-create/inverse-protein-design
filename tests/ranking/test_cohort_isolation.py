"""Unit tests verifying generation cohort isolation, validation, and mismatch errors."""

import pytest
from backend.schemas.ranking import (
    GenerationCohortMismatchError,
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService


@pytest.fixture
def ranking_service():
    return RankingService()


def make_cand(cid: str, seq: str, gen_id: str = None, is_mock: bool = False) -> RankingCandidateInput:
    return RankingCandidateInput(
        candidate_id=cid,
        sequence=seq,
        generation_id=gen_id,
        solubility=PredictionValueInput(status="predicted", raw_score=0.80),
        melting_temperature=PredictionValueInput(status="predicted", raw_score=65.0),
        is_mock=is_mock,
    )


def test_generation_cohort_mismatch_error_is_value_error():
    """Verify that GenerationCohortMismatchError inherits from ValueError for backward compatibility."""
    assert issubclass(GenerationCohortMismatchError, ValueError)
    err = GenerationCohortMismatchError("test")
    assert isinstance(err, ValueError)


def test_matching_generation_id_passes(ranking_service):
    """When request and all candidates share identical generation_id -> passes and ranks."""
    candidates = [
        make_cand("c1", "AAAAA", gen_id="gen_alpha"),
        make_cand("c2", "CCCCC", gen_id="gen_alpha"),
    ]
    req = ParetoRankingRequest(generation_id="gen_alpha", candidates=candidates)
    res = ranking_service.rank_cohort(req)

    assert res.generation_id == "gen_alpha"
    assert res.eligible_candidates_count == 2
    assert res.total_fronts >= 1


def test_candidate_different_generation_id_raises_error(ranking_service):
    """When a candidate has a different generation_id than request -> raises GenerationCohortMismatchError."""
    candidates = [
        make_cand("c1", "AAAAA", gen_id="gen_alpha"),
        make_cand("c2", "CCCCC", gen_id="gen_beta"),
    ]
    req = ParetoRankingRequest(generation_id="gen_alpha", candidates=candidates)

    with pytest.raises(GenerationCohortMismatchError, match="belongs to generation 'gen_beta', which does not match request generation_id 'gen_alpha'"):
        ranking_service.rank_cohort(req)


def test_candidate_missing_generation_id_when_request_specified(ranking_service):
    """When request specifies generation_id but candidate has None/empty -> raises GenerationCohortMismatchError."""
    candidates = [
        make_cand("c1", "AAAAA", gen_id="gen_alpha"),
        make_cand("c2", "CCCCC", gen_id=None),
    ]
    req = ParetoRankingRequest(generation_id="gen_alpha", candidates=candidates)

    with pytest.raises(GenerationCohortMismatchError, match="has missing generation_id; expected 'gen_alpha'"):
        ranking_service.rank_cohort(req)


def test_request_omitted_generation_id_homogeneous_cohort_passes(ranking_service):
    """When request generation_id is omitted, but all candidates share same generation_id -> resolves and passes."""
    candidates = [
        make_cand("c1", "AAAAA", gen_id="gen_shared"),
        make_cand("c2", "CCCCC", gen_id="gen_shared"),
    ]
    req = ParetoRankingRequest(generation_id=None, candidates=candidates)
    res = ranking_service.rank_cohort(req)

    assert res.generation_id == "gen_shared"
    assert res.eligible_candidates_count == 2


def test_request_omitted_generation_id_mixed_cohort_raises_error(ranking_service):
    """When request generation_id is omitted and cohort has mixed generation_ids -> raises GenerationCohortMismatchError."""
    candidates = [
        make_cand("c1", "AAAAA", gen_id="gen_alpha"),
        make_cand("c2", "CCCCC", gen_id="gen_beta"),
    ]
    req = ParetoRankingRequest(generation_id=None, candidates=candidates)

    with pytest.raises(GenerationCohortMismatchError, match="Mixed generation cohort submitted: Multiple distinct generation IDs found"):
        ranking_service.rank_cohort(req)


def test_request_omitted_generation_id_missing_candidate_id_raises_error(ranking_service):
    """When request generation_id is omitted and a candidate lacks generation_id -> raises GenerationCohortMismatchError."""
    candidates = [
        make_cand("c1", "AAAAA", gen_id="gen_alpha"),
        make_cand("c2", "CCCCC", gen_id=None),
    ]
    req = ParetoRankingRequest(generation_id=None, candidates=candidates)

    with pytest.raises(GenerationCohortMismatchError, match="Missing generation_id in cohort: All candidates must possess an explicit generation_id"):
        ranking_service.rank_cohort(req)


def test_empty_cohort_with_specified_generation_id(ranking_service):
    """Empty cohort with specified generation_id returns gracefully."""
    req = ParetoRankingRequest(generation_id="gen_empty", candidates=[])
    res = ranking_service.rank_cohort(req)

    assert res.generation_id == "gen_empty"
    assert res.total_input_candidates == 0
    assert res.candidates == []


def test_empty_cohort_with_omitted_generation_id(ranking_service):
    """Empty cohort with omitted generation_id returns gracefully."""
    req = ParetoRankingRequest(generation_id=None, candidates=[])
    res = ranking_service.rank_cohort(req)

    assert res.generation_id is None
    assert res.total_input_candidates == 0
    assert res.candidates == []
