"""Unit tests verifying objective profile definitions, metadata contracts, and exact Pareto dominance."""

import pytest
from pydantic import ValidationError

from backend.schemas.ranking import (
    AVAILABLE_PROFILES,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
    OBJECTIVE_SOLUBILITY,
    OBJECTIVE_MELTING_TEMPERATURE,
    OBJECTIVE_MEAN_PLDDT,
    OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
    ObjectiveDefinition,
    ObjectiveProfile,
    RankingCohortRequest,
    ParetoRankingRequest,
)
from backend.services.ranking_service import RankingService


@pytest.fixture
def ranking_service():
    return RankingService()


# =============================================================================
# 1. Profile Registry and Availability Tests
# =============================================================================

def test_available_profiles_registry():
    """Verify that AVAILABLE_PROFILES contains exactly the three authoritative profiles."""
    assert len(AVAILABLE_PROFILES) == 3
    assert set(AVAILABLE_PROFILES.keys()) == {
        "profile_a_biophysical",
        "profile_b_structural",
        "profile_c_combined",
    }
    assert AVAILABLE_PROFILES["profile_a_biophysical"] is BIOPHYSICAL_PROFILE_A
    assert AVAILABLE_PROFILES["profile_b_structural"] is STRUCTURAL_PROFILE_B
    assert AVAILABLE_PROFILES["profile_c_combined"] is COMBINED_PROFILE_C


def test_backward_compatibility_defaults():
    """Verify that Profile A remains the default across all request schemas."""
    cohort_req = RankingCohortRequest(generation_id="gen_test_01")
    assert cohort_req.profile_id == "profile_a_biophysical"

    pareto_req = ParetoRankingRequest(candidates=[])
    assert pareto_req.profile_id == "profile_a_biophysical"


# =============================================================================
# 2. Profile A: Biophysical Dual-Objective Specification Tests
# =============================================================================

def test_profile_a_biophysical_specification():
    """Verify Profile A metadata, ordering, and objective definitions."""
    profile = BIOPHYSICAL_PROFILE_A
    assert profile.profile_id == "profile_a_biophysical"
    assert profile.name == "Profile A: Biophysical Dual-Objective"
    assert profile.is_production_ready is True
    assert len(profile.objectives) == 2

    # Objective 1: Solubility (NetSolP)
    obj_sol = profile.objectives[0]
    assert obj_sol.name == "solubility"
    assert obj_sol.display_name == "NetSolP Predicted Solubility"
    assert obj_sol.source_metric == "solubility"
    assert obj_sol.direction == "maximize"
    assert obj_sol.unit == "dimensionless"
    assert obj_sol.min_valid_value == 0.0
    assert obj_sol.max_valid_value == 1.0
    assert "solubility" in obj_sol.score_interpretation.lower()

    # Objective 2: Melting Temperature (TmProt)
    obj_tm = profile.objectives[1]
    assert obj_tm.name == "melting_temperature"
    assert obj_tm.display_name == "TmProt Predicted Melting Temperature"
    assert obj_tm.source_metric == "melting_temperature"
    assert obj_tm.direction == "maximize"
    assert obj_tm.unit == "°C"
    # Scientifically justified: no arbitrary biological truncation thresholds
    assert obj_tm.min_valid_value is None
    assert obj_tm.max_valid_value is None
    assert "thermal stability" in obj_tm.score_interpretation.lower()


# =============================================================================
# 3. Profile B: Structural Quality Dual-Objective Specification Tests
# =============================================================================

def test_profile_b_structural_specification():
    """Verify Profile B metadata, ordering, and structural metric definitions."""
    profile = STRUCTURAL_PROFILE_B
    assert profile.profile_id == "profile_b_structural"
    assert profile.name == "Profile B: Structural Quality Dual-Objective"
    # Stage 5B-4F-6D-4D-5A: Activated for production (is_production_ready = True)
    assert profile.is_production_ready is True
    assert len(profile.objectives) == 2

    obj_names = [o.name for o in profile.objectives]
    assert obj_names == ["mean_plddt", "fixed_alignment_tm_score"]

    # Critical requirement: RMSD is NOT an objective
    assert "ca_rmsd" not in obj_names
    assert "ca_rmsd_angstrom" not in obj_names
    assert "rmsd" not in obj_names

    # Objective 1: mean_plddt
    obj_plddt = profile.objectives[0]
    assert obj_plddt.name == "mean_plddt"
    assert obj_plddt.display_name == "ESMFold Mean pLDDT"
    assert obj_plddt.source_metric == "mean_plddt"
    assert obj_plddt.direction == "maximize"
    assert obj_plddt.unit == "dimensionless"
    assert obj_plddt.min_valid_value == 0.0
    assert obj_plddt.max_valid_value == 100.0
    assert "0.0, 100.0" in obj_plddt.description

    # Objective 2: fixed_alignment_tm_score
    obj_tm = profile.objectives[1]
    assert obj_tm.name == "fixed_alignment_tm_score"
    assert obj_tm.display_name == "Fixed-Alignment TM-like Score"
    assert obj_tm.source_metric == "fixed_alignment_tm_score"
    assert obj_tm.direction == "maximize"
    assert obj_tm.unit == "dimensionless"
    assert obj_tm.min_valid_value == 0.0
    assert obj_tm.max_valid_value == 1.0
    # Must explicitly state distinction from standard TM-align
    assert "fixed sequence-aligned" in obj_tm.description
    assert "distinct from standard iterative dynamic-programming tm-align" in obj_tm.description.lower()
    assert "d0 clamped to >=0.5" in obj_tm.description


# =============================================================================
# 4. Profile C: Combined 4D Objective Specification Tests
# =============================================================================

def test_profile_c_combined_specification():
    """Verify Profile C metadata, 4-objective ordering, and domain validity."""
    profile = COMBINED_PROFILE_C
    assert profile.profile_id == "profile_c_combined"
    assert profile.name == "Profile C: Combined Biophysical and Structural Quality"
    # Stage 5B-4F-6D-4F-2: Profile C is approved and production-ready
    assert profile.is_production_ready is True
    assert len(profile.objectives) == 4

    expected_names = ["solubility", "melting_temperature", "mean_plddt", "fixed_alignment_tm_score"]
    actual_names = [o.name for o in profile.objectives]
    assert actual_names == expected_names

    # All 4 objectives must be maximization
    for obj in profile.objectives:
        assert obj.direction == "maximize"

    # Critical requirement: RMSD is NOT an objective
    assert "ca_rmsd_angstrom" not in actual_names
    assert "rmsd" not in actual_names


# =============================================================================
# 5. Immutability and Schema Rigor Tests
# =============================================================================

def test_profile_and_objective_immutability():
    """Verify that ObjectiveDefinition and ObjectiveProfile cannot be mutated at runtime."""
    with pytest.raises(ValidationError):
        OBJECTIVE_SOLUBILITY.direction = "minimize"

    with pytest.raises(ValidationError):
        OBJECTIVE_MEAN_PLDDT.max_valid_value = 1.0

    with pytest.raises(ValidationError):
        STRUCTURAL_PROFILE_B.profile_id = "profile_b_modified"


# =============================================================================
# 6. Profile B Exact Pareto Dominance Tests (No Epsilon Flutter)
# =============================================================================

def test_profile_b_strict_dominance(ranking_service):
    """Verify 2D Pareto dominance evaluation under Profile B objectives."""
    objs = STRUCTURAL_PROFILE_B.objectives

    # u dominates v strictly (both metrics higher)
    u = {"mean_plddt": 82.30, "fixed_alignment_tm_score": 0.0115}
    v = {"mean_plddt": 75.10, "fixed_alignment_tm_score": 0.0085}
    assert ranking_service.check_dominance(u, v, objs) is True
    assert ranking_service.check_dominance(v, u, objs) is False

    # Trade-off: u has higher pLDDT, w has higher TM-score -> Non-dominated trade-off
    w = {"mean_plddt": 75.10, "fixed_alignment_tm_score": 0.2082}
    assert ranking_service.check_dominance(u, w, objs) is False
    assert ranking_service.check_dominance(w, u, objs) is False

    # Exact equality -> Non-dominance
    assert ranking_service.check_dominance(u, u, objs) is False


def test_profile_b_exact_floating_point_precision(ranking_service):
    """Verify that exact comparisons are preserved without epsilon collapse."""
    objs = STRUCTURAL_PROFILE_B.objectives

    # Difference of 1e-7 must NOT be collapsed by a 1e-6 epsilon
    u = {"mean_plddt": 80.0000000, "fixed_alignment_tm_score": 0.0500001}
    v = {"mean_plddt": 80.0000000, "fixed_alignment_tm_score": 0.0500000}

    assert ranking_service.check_dominance(u, v, objs) is True
    assert ranking_service.check_dominance(v, u, objs) is False


# =============================================================================
# 7. Profile C Exact Pareto Dominance Tests (4-Dimensional)
# =============================================================================

def test_profile_c_strict_dominance(ranking_service):
    """Verify 4D Pareto dominance evaluation under Profile C objectives."""
    objs = COMBINED_PROFILE_C.objectives

    u = {
        "solubility": 0.65,
        "melting_temperature": 56.0,
        "mean_plddt": 80.0,
        "fixed_alignment_tm_score": 0.15,
    }
    v = {
        "solubility": 0.50,
        "melting_temperature": 52.0,
        "mean_plddt": 70.0,
        "fixed_alignment_tm_score": 0.05,
    }
    assert ranking_service.check_dominance(u, v, objs) is True
    assert ranking_service.check_dominance(v, u, objs) is False


def test_profile_c_empirical_trade_off_reproduction(ranking_service):
    """
    Verify that real candidate trade-offs are non-dominated.
    Reproduces cand_99fb vs cand_eb1b from cohort gen_4cb21ac2da85.
    """
    objs = COMBINED_PROFILE_C.objectives

    cand_99fb = {
        "solubility": 0.51704586,
        "melting_temperature": 54.08275986,
        "mean_plddt": 53.950000,
        "fixed_alignment_tm_score": 0.01200000,
    }
    cand_eb1b = {
        "solubility": 0.56192076,
        "melting_temperature": 53.36221313,
        "mean_plddt": 63.600000,
        "fixed_alignment_tm_score": 0.00860000,
    }

    # cand_eb1b has higher solubility & pLDDT; cand_99fb has higher Tm & TM-score
    assert ranking_service.check_dominance(cand_99fb, cand_eb1b, objs) is False
    assert ranking_service.check_dominance(cand_eb1b, cand_99fb, objs) is False
