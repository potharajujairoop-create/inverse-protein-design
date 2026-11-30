"""
Focused provenance integrity and completeness tests for Stage 4 Step 4D-2.

Verifies:
1. Complete NetSolP provenance.
2. Incomplete NetSolP provenance.
3. Complete TmProt provenance.
4. Incomplete TmProt provenance.
5. Empty provenance dictionary.
6. Fallback metadata clearly distinguished from verified metadata.
7. Missing checkpoint hash.
8. Missing model revision.
9. Conflicting duplicate provenance.
10. Mock prediction exclusion.
11. Explicit mock override.
"""

import pytest

from backend.schemas.ranking import (
    ParetoRankingRequest,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import (
    RankingService,
    evaluate_objective_provenance,
)


@pytest.fixture
def ranking_service():
    return RankingService()


def _make_candidate(
    cid: str,
    seq: str = "ACDEFGHIKLMNPQRSTVWY",
    sol_score: float = 0.85,
    sol_prov: dict = None,
    tm_score: float = 65.0,
    tm_prov: dict = None,
    sol_status: str = "predicted",
    tm_status: str = "predicted",
    is_mock: bool = False,
) -> RankingCandidateInput:
    return RankingCandidateInput(
        candidate_id=cid,
        sequence=seq,
        generation_id="gen_prov_test",
        solubility=PredictionValueInput(
            status=sol_status,
            raw_score=sol_score,
            predictor_name="netsolp-1.0",
            predictor_version="1.0",
            provenance=sol_prov,
            is_mock=is_mock,
        ),
        melting_temperature=PredictionValueInput(
            status=tm_status,
            raw_score=tm_score,
            predictor_name="tmprot",
            predictor_version="1.0",
            provenance=tm_prov,
            is_mock=is_mock,
        ),
        source_models=["proteinmpnn"],
        is_mock=is_mock,
    )


# 1. Complete NetSolP provenance
def test_complete_netsolp_provenance():
    prov = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
        "model_variant": "Distilled",
        "checkpoint_sha256": {"weights": "a1b2c3d4"},
    }
    details = evaluate_objective_provenance("solubility", prov)
    assert details.completeness == "complete"
    assert details.source == "verified_pipeline"
    assert "model_variant" in details.verified_fields
    assert "predictor_name" in details.verified_fields
    assert "predictor_version" in details.verified_fields
    assert details.missing_required_fields == []
    assert details.fallback_fields == []


# 2. Incomplete NetSolP provenance
def test_incomplete_netsolp_provenance(ranking_service):
    prov = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
        # missing model_variant
    }
    details = evaluate_objective_provenance("solubility", prov)
    assert details.completeness == "incomplete"
    assert details.source == "unverified"
    assert "model_variant" in details.missing_required_fields

    cand = _make_candidate("cand_incomp_sol", sol_prov=prov)
    # Under strict require_complete_provenance=True, candidate is disqualified
    req = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res = ranking_service.rank_cohort(req)
    assert res.eligible_candidates_count == 0
    assert res.ineligible_candidates_count == 1
    assert "missing mandatory fields" in res.candidates[0].exclusion_reason
    assert "model_variant" in res.candidates[0].exclusion_reason


# 3. Complete TmProt provenance
def test_complete_tmprot_provenance():
    prov = {
        "predictor_name": "tmprot",
        "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
        "base_model": "facebook/esm2_t33_650M_UR50D",
        "units": "°C",
    }
    details = evaluate_objective_provenance("melting_temperature", prov)
    assert details.completeness == "complete"
    assert details.source == "verified_pipeline"
    assert details.missing_required_fields == []
    assert details.fallback_fields == []


# 4. Incomplete TmProt provenance
def test_incomplete_tmprot_provenance(ranking_service):
    prov = {
        "predictor_name": "tmprot",
        # missing adapter_revision and base_model
    }
    details = evaluate_objective_provenance("melting_temperature", prov)
    assert details.completeness == "incomplete"
    assert "adapter_revision" in details.missing_required_fields
    assert "base_model" in details.missing_required_fields

    cand = _make_candidate("cand_incomp_tm", tm_prov=prov)
    req = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res = ranking_service.rank_cohort(req)
    assert res.eligible_candidates_count == 0
    assert res.ineligible_candidates_count == 1
    assert "adapter_revision" in res.candidates[0].exclusion_reason


# 5. Empty provenance dictionary
def test_empty_provenance_dictionary():
    details = evaluate_objective_provenance(
        "solubility",
        raw_provenance={},
        predictor_name="netsolp-1.0",
        predictor_version="1.0",
    )
    assert details.completeness == "missing"
    assert details.source == "fallback_pipeline_default"
    assert "predictor_name" in details.fallback_fields
    assert "predictor_version" in details.fallback_fields
    assert "model_variant" in details.missing_required_fields


# 6. Fallback metadata clearly distinguished from verified metadata
def test_fallback_metadata_clearly_distinguished():
    complete_prov = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
        "model_variant": "Distilled",
    }
    verified_details = evaluate_objective_provenance("solubility", complete_prov)
    fallback_details = evaluate_objective_provenance(
        "solubility",
        raw_provenance=None,
        predictor_name="netsolp-1.0",
        predictor_version="1.0",
    )

    assert verified_details.source == "verified_pipeline"
    assert verified_details.completeness == "complete"
    assert verified_details.fallback_fields == []

    assert fallback_details.source == "fallback_pipeline_default"
    assert fallback_details.completeness == "missing"
    assert fallback_details.fallback_fields == ["predictor_name", "predictor_version"]
    assert fallback_details != verified_details


# 7. Missing checkpoint hash
def test_missing_checkpoint_hash_evaluation():
    prov = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
    }
    details = evaluate_objective_provenance("solubility", prov)
    assert details.completeness == "incomplete"
    assert "model_variant" in details.missing_required_fields


# 8. Missing model revision
def test_missing_model_revision_evaluation():
    prov = {
        "predictor_name": "tmprot",
        "base_model": "facebook/esm2_t33_650M_UR50D",
        # missing adapter_revision
    }
    details = evaluate_objective_provenance("melting_temperature", prov)
    assert details.completeness == "incomplete"
    assert "adapter_revision" in details.missing_required_fields


# 9. Conflicting duplicate provenance
def test_conflicting_duplicate_provenance(ranking_service):
    prov1 = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
        "model_variant": "Distilled",
    }
    prov2 = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
        "model_variant": "Ensemble",  # Conflict!
    }
    cand1 = _make_candidate("cand_dup_1", sol_prov=prov1)
    cand2 = _make_candidate("cand_dup_2", sol_prov=prov2)

    req = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand1, cand2],
    )
    res = ranking_service.rank_cohort(req)
    assert res.eligible_candidates_count == 0
    assert res.ineligible_candidates_count == 1
    assert "incompatible checkpoint or model revisions" in res.candidates[0].exclusion_reason.lower()


# 10. Mock prediction exclusion
def test_mock_prediction_exclusion_default(ranking_service):
    cand = _make_candidate("cand_mock_01", is_mock=True)
    req = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        allow_mock=False,
    )
    res = ranking_service.rank_cohort(req)
    assert res.eligible_candidates_count == 0
    assert res.ineligible_candidates_count == 1
    assert "Mock quarantine" in res.candidates[0].exclusion_reason


# 11. Explicit mock override
def test_mock_prediction_explicit_override(ranking_service):
    cand = _make_candidate("cand_mock_02", is_mock=True)
    req = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        allow_mock=True,
    )
    res = ranking_service.rank_cohort(req)
    assert res.eligible_candidates_count == 1
    assert res.candidates[0].is_mock is True
    assert res.candidates[0].eligibility_status == "eligible"


# 12. Missing provenance rejected under strict mode, accepted under permissive mode
def test_missing_provenance_strict_vs_permissive(ranking_service):
    cand = _make_candidate("cand_miss_prov", sol_prov=None, tm_prov=None)

    # Strict mode: must reject missing provenance
    req_strict = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res_strict = ranking_service.rank_cohort(req_strict)
    assert res_strict.eligible_candidates_count == 0
    assert res_strict.ineligible_candidates_count == 1
    assert "Missing prediction provenance" in res_strict.candidates[0].exclusion_reason or "missing mandatory fields" in res_strict.candidates[0].exclusion_reason

    # Permissive mode: accepts missing provenance
    req_perm = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=False,
    )
    res_perm = ranking_service.rank_cohort(req_perm)
    assert res_perm.eligible_candidates_count == 1
    assert res_perm.candidates[0].eligibility_status == "eligible"


# 13. Empty provenance dictionary rejected under strict mode, accepted under permissive mode
def test_empty_provenance_strict_vs_permissive(ranking_service):
    cand = _make_candidate("cand_empty_prov", sol_prov={}, tm_prov={})

    # Strict mode: empty dict rejected
    req_strict = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res_strict = ranking_service.rank_cohort(req_strict)
    assert res_strict.eligible_candidates_count == 0
    assert res_strict.ineligible_candidates_count == 1
    assert "missing mandatory fields" in res_strict.candidates[0].exclusion_reason

    # Permissive mode: empty dict accepted
    req_perm = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=False,
    )
    res_perm = ranking_service.rank_cohort(req_perm)
    assert res_perm.eligible_candidates_count == 1
    assert res_perm.candidates[0].eligibility_status == "eligible"


# 14. Incomplete provenance rejected under strict mode, accepted under permissive mode
def test_incomplete_provenance_strict_vs_permissive(ranking_service):
    # NetSolP missing model_variant
    sol_incomp = {"predictor_name": "netsolp-1.0", "predictor_version": "1.0"}
    tm_comp = {
        "predictor_name": "tmprot",
        "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
        "base_model": "facebook/esm2_t33_650M_UR50D",
    }
    cand = _make_candidate("cand_incomp_prov", sol_prov=sol_incomp, tm_prov=tm_comp)

    # Strict mode: rejected
    req_strict = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res_strict = ranking_service.rank_cohort(req_strict)
    assert res_strict.eligible_candidates_count == 0
    assert "model_variant" in res_strict.candidates[0].exclusion_reason

    # Permissive mode: accepted
    req_perm = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=False,
    )
    res_perm = ranking_service.rank_cohort(req_perm)
    assert res_perm.eligible_candidates_count == 1
    assert res_perm.candidates[0].eligibility_status == "eligible"


# 15. Fallback provenance rejected under strict mode, accepted under permissive mode
def test_fallback_provenance_strict_vs_permissive(ranking_service):
    # Cand has only predictor_name and predictor_version, no provenance metadata
    cand = RankingCandidateInput(
        candidate_id="cand_fallback",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        generation_id="gen_prov_test",
        solubility=PredictionValueInput(
            status="predicted",
            raw_score=0.85,
            predictor_name="netsolp-1.0",
            predictor_version="1.0",
            provenance=None,
        ),
        melting_temperature=PredictionValueInput(
            status="predicted",
            raw_score=65.0,
            predictor_name="tmprot",
            predictor_version="1.0",
            provenance=None,
        ),
        is_mock=False,
    )

    req_strict = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res_strict = ranking_service.rank_cohort(req_strict)
    assert res_strict.eligible_candidates_count == 0
    assert "missing mandatory fields" in res_strict.candidates[0].exclusion_reason

    req_perm = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=False,
    )
    res_perm = ranking_service.rank_cohort(req_perm)
    assert res_perm.eligible_candidates_count == 1
    assert res_perm.candidates[0].eligibility_status == "eligible"


# 16. Verified provenance accepted under both strict and permissive modes
def test_verified_provenance_accepted_under_both(ranking_service):
    sol_comp = {
        "predictor_name": "netsolp-1.0",
        "predictor_version": "1.0",
        "model_variant": "Distilled",
    }
    tm_comp = {
        "predictor_name": "tmprot",
        "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
        "base_model": "facebook/esm2_t33_650M_UR50D",
    }
    cand = _make_candidate("cand_verified", sol_prov=sol_comp, tm_prov=tm_comp)

    # Strict mode: accepted
    req_strict = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=True,
    )
    res_strict = ranking_service.rank_cohort(req_strict)
    assert res_strict.eligible_candidates_count == 1
    assert res_strict.candidates[0].eligibility_status == "eligible"
    assert res_strict.candidates[0].provenance_details["solubility"].completeness == "complete"
    assert res_strict.candidates[0].provenance_details["melting_temperature"].completeness == "complete"

    # Permissive mode: accepted
    req_perm = ParetoRankingRequest(
        generation_id="gen_prov_test",
        candidates=[cand],
        require_complete_provenance=False,
    )
    res_perm = ranking_service.rank_cohort(req_perm)
    assert res_perm.eligible_candidates_count == 1


# 17. Mock override separation: allow_mock does NOT automatically imply verified provenance
def test_mock_policy_and_provenance_strictness_separation(ranking_service):
    # Cand has mock data without complete provenance
    cand_unverified_mock = _make_candidate("cand_mock_unver", is_mock=True, sol_prov=None, tm_prov=None)

    # 1. allow_mock=False, strict=True -> rejected by mock quarantine
    res1 = ranking_service.rank_cohort(
        ParetoRankingRequest(generation_id="gen_prov_test", candidates=[cand_unverified_mock], allow_mock=False, require_complete_provenance=True)
    )
    assert res1.eligible_candidates_count == 0
    assert "Mock quarantine" in res1.candidates[0].exclusion_reason

    # 2. allow_mock=True, strict=True -> rejected by strict provenance! allow_mock does not bypass missing provenance!
    res2 = ranking_service.rank_cohort(
        ParetoRankingRequest(generation_id="gen_prov_test", candidates=[cand_unverified_mock], allow_mock=True, require_complete_provenance=True)
    )
    assert res2.eligible_candidates_count == 0
    assert "missing mandatory fields" in res2.candidates[0].exclusion_reason

    # 3. allow_mock=True, strict=False (permissive) -> accepted!
    res3 = ranking_service.rank_cohort(
        ParetoRankingRequest(generation_id="gen_prov_test", candidates=[cand_unverified_mock], allow_mock=True, require_complete_provenance=False)
    )
    assert res3.eligible_candidates_count == 1

    # 4. allow_mock=True, strict=True, WITH complete verified mock provenance -> accepted!
    sol_comp = {"predictor_name": "netsolp-1.0", "predictor_version": "1.0", "model_variant": "Distilled"}
    tm_comp = {"predictor_name": "tmprot", "adapter_revision": "rev1", "base_model": "esm2"}
    cand_verified_mock = _make_candidate("cand_mock_ver", is_mock=True, sol_prov=sol_comp, tm_prov=tm_comp)
    res4 = ranking_service.rank_cohort(
        ParetoRankingRequest(generation_id="gen_prov_test", candidates=[cand_verified_mock], allow_mock=True, require_complete_provenance=True)
    )
    assert res4.eligible_candidates_count == 1
    assert res4.candidates[0].is_mock is True
    assert res4.candidates[0].eligibility_status == "eligible"


# 18. Historical ranking snapshots remain readable and not silently reclassified
def test_historical_snapshots_not_reclassified():
    from backend.persistence.models.ranking import RankingRunModel
    from datetime import datetime, timezone

    # Simulate historical run model without require_complete_provenance in execution_metadata
    run_model = RankingRunModel(
        ranking_run_id="rr_hist_001",
        generation_id="gen_hist",
        profile_id="profile_a_biophysical",
        profile_name="Profile A",
        algorithm_version="deb_fast_non_dominated_sort_v1",
        cohort_fingerprint=None,
        status="completed",
        total_candidates=1,
        unique_sequences=1,
        eligible_candidates=1,
        ineligible_candidates=0,
        total_fronts=1,
        front_counts={"1": 1},
        allow_mock=False,
        warnings=[],
        execution_metadata={"generation_id": "gen_hist"},  # lacks require_complete_provenance
        created_at=datetime.now(timezone.utc),
    )
    resp = RankingService()._reconstruct_response_from_model(run_model)
    # Must default to False for historical runs so they are not silently reclassified as newly verified
    assert resp.require_complete_provenance is False
    assert resp.ranking_run_id == "rr_hist_001"
    assert resp.staleness_status == "current"
