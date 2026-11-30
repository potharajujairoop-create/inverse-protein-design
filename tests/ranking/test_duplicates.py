"""Unit tests verifying duplicate sequence coalescence, exact objective-value equality, status reconciliation, and inference configuration compatibility."""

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


def make_dup_cand(
    cid: str,
    seq: str,
    sol_score: float = 0.85,
    sol_status: str = "predicted",
    sol_pred: str = "netsolp",
    sol_ver: str = "1.0",
    sol_prov: dict = None,
    tm_score: float = 65.0,
    tm_status: str = "predicted",
    tm_pred: str = "tmprot",
    tm_ver: str = "1.0",
    tm_prov: dict = None,
    gen_id: str = "gen_test",
    source_models: list = None,
    generation_provenance: list = None,
    sol_err: str = None,
    sol_skip: str = None,
    tm_err: str = None,
    tm_skip: str = None,
    is_mock: bool = False,
) -> RankingCandidateInput:
    """Helper creating a candidate occurrence with explicit predictor provenance."""
    return RankingCandidateInput(
        candidate_id=cid,
        sequence=seq,
        generation_id=gen_id,
        solubility=PredictionValueInput(
            status=sol_status,
            raw_score=sol_score,
            predictor_name=sol_pred,
            predictor_version=sol_ver,
            provenance=sol_prov,
            error_message=sol_err,
            skip_reason=sol_skip,
        ),
        melting_temperature=PredictionValueInput(
            status=tm_status,
            raw_score=tm_score,
            predictor_name=tm_pred,
            predictor_version=tm_ver,
            provenance=tm_prov,
            error_message=tm_err,
            skip_reason=tm_skip,
        ),
        source_models=source_models or ["proteinmpnn"],
        generation_provenance=generation_provenance or [{"seed": 42}],
        is_mock=is_mock,
    )


# =============================================================================
# 1. Exact Duplicate Coalescence and Aggregation
# =============================================================================

def test_exact_duplicate_sequence_from_two_generators(ranking_service):
    """
    Scenario 1: Identical sequence produced by ProteinSolver and ESM-IF1 under different IDs.
    Must coalesce into 1 representative candidate in objective space while preserving both IDs.
    """
    candidates = [
        make_dup_cand(
            cid="cand_ps_01",
            seq="MKLLVVAA",
            source_models=["proteinsolver"],
            generation_provenance=[{"generator": "proteinsolver", "seed": 42}],
        ),
        make_dup_cand(
            cid="cand_esm_02",
            seq="MKLLVVAA",
            source_models=["esmif1"],
            generation_provenance=[{"generator": "esmif1", "temperature": 0.2}],
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))

    assert res.total_input_candidates == 2
    assert res.unique_sequences_count == 1
    assert res.eligible_candidates_count == 1
    assert len(res.candidates) == 1

    rep = res.candidates[0]
    assert rep.is_duplicate is True
    assert rep.occurrence_count == 2
    assert set(rep.aggregated_candidate_ids) == {"cand_ps_01", "cand_esm_02"}
    assert set(rep.source_models) == {"proteinsolver", "esmif1"}
    assert len(rep.occurrences) == 2


# =============================================================================
# 2. Strict Duplicate Status Reconciliation
# =============================================================================

def test_duplicate_completed_vs_failed_quarantined(ranking_service):
    """If occurrence 1 succeeded but occurrence 2 failed -> quarantined as ambiguous."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85, sol_status="predicted"),
        make_dup_cand(
            "cand_2",
            "ACDEFGHIK",
            sol_score=None,
            sol_status="failed",
            sol_err="OOM during ESM-1b inference",
        ),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.unique_sequences_count == 1
    assert res.eligible_candidates_count == 0
    assert res.ineligible_candidates_count == 1

    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert cand.pareto_status == "unranked"
    assert "ambiguous prediction status" in cand.exclusion_reason.lower()
    assert "failed" in cand.exclusion_reason.lower()
    assert "solubility" in cand.exclusion_reason.lower()


def test_duplicate_completed_vs_pending_quarantined(ranking_service):
    """If occurrence 1 succeeded but occurrence 2 is pending -> quarantined as ambiguous."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", tm_score=62.0, tm_status="predicted"),
        make_dup_cand("cand_2", "ACDEFGHIK", tm_score=None, tm_status="pending"),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "ambiguous prediction status" in cand.exclusion_reason.lower()
    assert "pending" in cand.exclusion_reason.lower()
    assert "melting_temperature" in cand.exclusion_reason.lower()


def test_duplicate_completed_vs_skipped_quarantined(ranking_service):
    """If occurrence 1 succeeded but occurrence 2 was skipped -> quarantined as ambiguous."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85, sol_status="predicted"),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=None, sol_status="skipped", sol_skip="Filter triggered"),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "ambiguous prediction status" in cand.exclusion_reason.lower()
    assert "skipped" in cand.exclusion_reason.lower()


def test_duplicate_completed_vs_missing_quarantined(ranking_service):
    """If occurrence 1 succeeded but occurrence 2 is missing -> quarantined as incomplete."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85, sol_status="predicted"),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=None, sol_status="missing"),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incomplete cohort evaluation" in cand.exclusion_reason.lower()


def test_duplicate_both_failed_quarantined(ranking_service):
    """If all duplicate occurrences failed -> quarantined as failed."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=None, sol_status="failed", sol_err="Err 1"),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=None, sol_status="failed", sol_err="Err 2"),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "failed" in cand.exclusion_reason.lower()


def test_duplicate_both_pending_quarantined(ranking_service):
    """If all duplicate occurrences pending -> quarantined as pending."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=None, sol_status="pending"),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=None, sol_status="pending"),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "pending" in cand.exclusion_reason.lower()


# =============================================================================
# 3. Correction A: Exact Duplicate Objective-Value Equality Tests
# =============================================================================

def test_exact_equality_identical_values_pass(ranking_service):
    """Scenario 1: Identical NetSolP and TmProt finite floating-point values are reconciled as eligible."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85, tm_score=65.0),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.85, tm_score=65.0),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["solubility"] == 0.85
    assert cand.raw_objectives["melting_temperature"] == 65.0


def test_exact_equality_slightly_different_netsolp_conflict(ranking_service):
    """Scenario 2: Slightly different NetSolP values (0.85 vs 0.85001) are strictly rejected as conflicting."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85, tm_score=65.0),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.85001, tm_score=65.0),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "conflicting predictions across duplicate occurrences for objective 'solubility'" in cand.exclusion_reason.lower()


def test_exact_equality_slightly_different_tmprot_conflict(ranking_service):
    """Scenario 3: Slightly different TmProt values (65.0 vs 65.0001) are strictly rejected as conflicting."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85, tm_score=65.0),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.85, tm_score=65.0001),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "conflicting predictions across duplicate occurrences for objective 'melting_temperature'" in cand.exclusion_reason.lower()


def test_exact_equality_difference_smaller_than_previous_tolerance(ranking_service):
    """
    Scenario 4: Numerical difference smaller than the previous 1e-5 tolerance (e.g. 5e-6).
    Under Step 4C-2, this would have silently passed.
    Under Step 4C-2A, it MUST be strictly quarantined as conflicting!
    """
    # Difference = 0.800005 - 0.800000 = 5e-6 < 1e-5
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.800000, tm_score=65.0),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.800005, tm_score=65.0),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "conflicting predictions" in cand.exclusion_reason.lower()
    assert "solubility" in cand.exclusion_reason.lower()

    # Also test for TmProt difference smaller than 1e-5 (e.g. 65.000000 vs 65.000005)
    candidates_tm = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, tm_score=65.000000),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, tm_score=65.000005),
    ]
    res_tm = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates_tm))
    assert res_tm.eligible_candidates_count == 0
    cand_tm = res_tm.candidates[0]
    assert cand_tm.eligibility_status == "ineligible"
    assert "conflicting predictions" in cand_tm.exclusion_reason.lower()
    assert "melting_temperature" in cand_tm.exclusion_reason.lower()


def test_exact_equality_difference_larger_than_previous_tolerance(ranking_service):
    """Scenario 5: Large numerical difference (e.g. 0.85 vs 0.42) is strictly quarantined."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.85),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.42),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "conflicting predictions" in cand.exclusion_reason.lower()


def test_exact_equality_identical_values_with_compatible_provenance(ranking_service):
    """Scenario 6: Identical objective values and compatible provenance pass successfully."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.824719, sol_prov={"checkpoint_hash": "sha_clean"}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.824719, sol_prov={"checkpoint_hash": "sha_clean"}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["solubility"] == 0.824719


def test_exact_equality_conflicting_values_with_otherwise_compatible_provenance(ranking_service):
    """Scenario 7: Compatible provenance cannot rescue numerically conflicting objective values."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"checkpoint_hash": "sha_clean"}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.85, sol_prov={"checkpoint_hash": "sha_clean"}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "conflicting predictions" in cand.exclusion_reason.lower()


def test_exact_equality_input_ordering_permutations(ranking_service):
    """Scenario 8: Input ordering permutations ([A, B] vs [B, A]) produce identical conflict quarantine."""
    c1 = make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80)
    c2 = make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.85)

    res_1 = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=[c1, c2]))
    res_2 = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=[c2, c1]))

    assert res_1.eligible_candidates_count == res_2.eligible_candidates_count == 0
    assert res_1.candidates[0].eligibility_status == res_2.candidates[0].eligibility_status == "ineligible"
    assert "conflicting predictions" in res_1.candidates[0].exclusion_reason.lower()
    assert "conflicting predictions" in res_2.candidates[0].exclusion_reason.lower()


# =============================================================================
# 4. Correction B: Inference Configuration Compatibility Tests
# =============================================================================

def test_inference_config_identical_configurations_pass(ranking_service):
    """Scenario 1: Identical detailed inference configurations pass and are marked eligible."""
    cfg = {
        "preprocessing_config": {"trim_termini": False, "target_format": "fasta"},
        "normalization_config": {"method": "none"},
        "inference_params": {"temperature": 0.0, "batch_chunk_size": 16},
    }
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov=dict(cfg), tm_score=65.0, tm_prov=dict(cfg)),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov=dict(cfg), tm_score=65.0, tm_prov=dict(cfg)),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"


def test_inference_config_different_preprocessing_quarantined(ranking_service):
    """Scenario 2: Different preprocessing configurations are quarantined with category detail."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"preprocessing_config": {"mode": "standard"}}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov={"preprocessing_config": {"mode": "aggressive"}}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible preprocessing configuration" in cand.exclusion_reason.lower()
    assert "solubility" in cand.exclusion_reason.lower()


def test_inference_config_different_normalization_quarantined(ranking_service):
    """Scenario 3: Different normalization configurations are quarantined with category detail."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"normalization_config": {"method": "zscore"}}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov={"normalization_config": {"method": "minmax"}}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible normalization configuration" in cand.exclusion_reason.lower()
    assert "solubility" in cand.exclusion_reason.lower()


def test_inference_config_different_inference_parameters_quarantined(ranking_service):
    """Scenario 4: Different inference parameters (e.g. temperature 0.0 vs 0.7) are quarantined."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"inference_params": {"temperature": 0.0}}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov={"inference_params": {"temperature": 0.7}}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible inference configuration" in cand.exclusion_reason.lower()
    assert "solubility" in cand.exclusion_reason.lower()


def test_inference_config_missing_configuration_metadata_quarantined(ranking_service):
    """
    Scenario 5: Missing configuration metadata on one occurrence.
    If occurrence 1 defines inference_params but occurrence 2 omits it -> quarantined.
    """
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"inference_params": {"temperature": 0.0}}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov={}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "missing configuration metadata" in cand.exclusion_reason.lower()
    assert "inference_params" in cand.exclusion_reason.lower()


def test_inference_config_different_checkpoint_revisions_quarantined(ranking_service):
    """Scenario 6: Different checkpoint revisions are quarantined."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"checkpoint_hash": "sha_rev_a"}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov={"checkpoint_hash": "sha_rev_b"}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible checkpoint" in cand.exclusion_reason.lower()


def test_inference_config_matching_version_incompatible_configuration(ranking_service):
    """Scenario 7: Matching predictor version ('1.0') but incompatible inference parameter -> quarantined."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_ver="1.0", sol_prov={"inference_params": {"temperature": 0.0}}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_ver="1.0", sol_prov={"inference_params": {"temperature": 1.0}}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible inference configuration" in cand.exclusion_reason.lower()


def test_inference_config_matching_configuration_different_version(ranking_service):
    """Scenario 8: Matching inference configuration but different predictor version ('1.0' vs '2.0') -> quarantined."""
    shared_prov = {"checkpoint_hash": "sha_exact_match", "inference_params": {"temperature": 0.0}}
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_ver="1.0", sol_prov=shared_prov),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_ver="2.0", sol_prov=shared_prov),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible predictor versions" in cand.exclusion_reason.lower()


def test_inference_config_both_objectives_compatible(ranking_service):
    """Scenario 9: Both NetSolP and TmProt duplicate occurrences are fully compatible -> eligible."""
    sol_cfg = {"model_variant": "Distilled", "esm_backbone_identity": "esm1b_t33_650M_UR50S_distilled"}
    tm_cfg = {"adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f", "base_model": "facebook/esm2_t33_650M_UR50D"}

    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.88, sol_prov=sol_cfg, tm_score=68.5, tm_prov=tm_cfg),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.88, sol_prov=sol_cfg, tm_score=68.5, tm_prov=tm_cfg),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"
    assert cand.raw_objectives["solubility"] == 0.88
    assert cand.raw_objectives["melting_temperature"] == 68.5


def test_inference_config_only_one_objective_incompatible(ranking_service):
    """
    Scenario 10: NetSolP occurrences have incompatible inference configuration,
    while TmProt occurrences are completely compatible and have identical scores.
    Reconciliation must be independent: NetSolP is quarantined, TmProt score is preserved,
    and candidate is overall ineligible without polluting TmProt.
    """
    sol_cfg_1 = {"inference_params": {"temperature": 0.0}}
    sol_cfg_2 = {"inference_params": {"temperature": 0.5}}
    tm_cfg = {"adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f"}

    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov=sol_cfg_1, tm_score=65.0, tm_prov=tm_cfg),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov=sol_cfg_2, tm_score=65.0, tm_prov=tm_cfg),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 0
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    # NetSolP was quarantined
    assert cand.raw_objectives["solubility"] is None
    assert "solubility" in cand.missing_objectives
    assert "incompatible inference configuration" in cand.exclusion_reason.lower()
    # TmProt was reconciled successfully and preserved independently
    assert cand.raw_objectives["melting_temperature"] == 65.0
    assert "melting_temperature" not in cand.missing_objectives


# =============================================================================
# 5. Predictor Identity & Version Validation
# =============================================================================

def test_duplicate_missing_predictor_version_quarantined(ranking_service):
    """If duplicate occurrences lack predictor_version -> quarantined."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_ver="1.0"),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_ver=""),  # Empty version
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "unavailable predictor version" in cand.exclusion_reason.lower()


def test_duplicate_incompatible_predictor_names_quarantined(ranking_service):
    """If occurrences were predicted with different predictors -> quarantined."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_pred="netsolp"),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_pred="esm_solubility"),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    cand = res.candidates[0]
    assert cand.eligibility_status == "ineligible"
    assert "incompatible predictor identities" in cand.exclusion_reason.lower()


def test_duplicate_compatible_checkpoint_hashes_pass(ranking_service):
    """If occurrences have identical checkpoint hashes in provenance -> passes."""
    candidates = [
        make_dup_cand("cand_1", "ACDEFGHIK", sol_score=0.80, sol_prov={"checkpoint_hash": "sha_aaa"}),
        make_dup_cand("cand_2", "ACDEFGHIK", sol_score=0.80, sol_prov={"checkpoint_hash": "sha_aaa"}),
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))
    assert res.eligible_candidates_count == 1
    cand = res.candidates[0]
    assert cand.eligibility_status == "eligible"


# =============================================================================
# 6. Multi-Occurrence Preservation & Pareto Front Invariance
# =============================================================================

def test_multiple_provenance_records_and_counts_preserved(ranking_service):
    """Sampling identical sequence 4 times across runs preserves exact count = 4."""
    candidates = [
        make_dup_cand(
            cid=f"sample_{i}",
            seq="GHIKLMNP",
            sol_score=0.80,
            tm_score=70.0,
            source_models=["proteinmpnn"],
            generation_provenance=[{"sample_idx": i}],
        )
        for i in range(1, 5)
    ]

    res = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=candidates))

    assert res.total_input_candidates == 4
    assert res.unique_sequences_count == 1
    rep = res.candidates[0]
    assert rep.occurrence_count == 4
    assert len(rep.aggregated_candidate_ids) == 4
    assert len(rep.occurrences) == 4
    assert [occ.candidate_id for occ in rep.occurrences] == ["sample_1", "sample_2", "sample_3", "sample_4"]


def test_duplicate_coalescence_preserves_pareto_front_hierarchy(ranking_service):
    """
    Pareto front partitioning is mathematically identical whether duplicates exist or not.
    Duplicating candidate A three times must not push candidate B into a worse front or distort ranking.
    """
    base_unique = [
        make_dup_cand("c_a", "AAAAA", sol_score=0.90, tm_score=60.0),
        make_dup_cand("c_b", "KKKKK", sol_score=0.70, tm_score=80.0),
        make_dup_cand("c_c", "CCCCC", sol_score=0.65, tm_score=55.0),
    ]

    res_unique = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=base_unique))
    unique_ranks = {c.sequence: c.pareto_rank for c in res_unique.candidates}

    duplicated_cohort = list(base_unique)
    duplicated_cohort.append(make_dup_cand("c_a_dup1", "AAAAA", sol_score=0.90, tm_score=60.0))
    duplicated_cohort.append(make_dup_cand("c_a_dup2", "AAAAA", sol_score=0.90, tm_score=60.0))
    duplicated_cohort.append(make_dup_cand("c_c_dup1", "CCCCC", sol_score=0.65, tm_score=55.0))

    res_dup = ranking_service.rank_cohort(ParetoRankingRequest(generation_id="gen_test", candidates=duplicated_cohort))
    dup_ranks = {c.sequence: c.pareto_rank for c in res_dup.candidates}

    assert dup_ranks == unique_ranks
    assert dup_ranks["AAAAA"] == 1
    assert dup_ranks["KKKKK"] == 1
    assert dup_ranks["CCCCC"] == 2
