"""Unit tests verifying strict Pareto dominance relations and objective equality."""

import pytest
from backend.schemas.ranking import BIOPHYSICAL_PROFILE_A, ObjectiveDefinition
from backend.services.ranking_service import RankingService


@pytest.fixture
def ranking_service():
    return RankingService()


@pytest.fixture
def profile_a_objectives():
    return BIOPHYSICAL_PROFILE_A.objectives


def test_candidate_a_dominates_b_strictly(ranking_service, profile_a_objectives):
    """Scenario 1: Candidate A is strictly superior to B on both objectives."""
    u = {"solubility": 0.85, "melting_temperature": 65.0}
    v = {"solubility": 0.70, "melting_temperature": 58.0}

    assert ranking_service.check_dominance(u, v, profile_a_objectives) is True
    assert ranking_service.check_dominance(v, u, profile_a_objectives) is False


def test_candidate_b_dominates_a_strictly(ranking_service, profile_a_objectives):
    """Scenario 2: Candidate B is strictly superior to A on both objectives."""
    u = {"solubility": 0.60, "melting_temperature": 50.0}
    v = {"solubility": 0.75, "melting_temperature": 62.0}

    assert ranking_service.check_dominance(u, v, profile_a_objectives) is False
    assert ranking_service.check_dominance(v, u, profile_a_objectives) is True


def test_candidates_a_and_b_non_dominated_trade_off(ranking_service, profile_a_objectives):
    """Scenario 3: A has higher solubility, B has higher Tm (biophysical trade-off)."""
    # A: high solubility, lower Tm
    u = {"solubility": 0.90, "melting_temperature": 55.0}
    # B: lower solubility, high Tm
    v = {"solubility": 0.65, "melting_temperature": 75.0}

    # Neither dominates the other
    assert ranking_service.check_dominance(u, v, profile_a_objectives) is False
    assert ranking_service.check_dominance(v, u, profile_a_objectives) is False


def test_exact_objective_vector_equality(ranking_service, profile_a_objectives):
    """Scenario 4: Candidates have identical objective values (u == v). Neither dominates."""
    u = {"solubility": 0.80, "melting_temperature": 60.0}
    v = {"solubility": 0.80, "melting_temperature": 60.0}

    assert ranking_service.check_dominance(u, v, profile_a_objectives) is False
    assert ranking_service.check_dominance(v, u, profile_a_objectives) is False


def test_equal_solubility_different_tmprot(ranking_service, profile_a_objectives):
    """Scenario 5: Equal solubility, but A has strictly higher melting temperature."""
    u = {"solubility": 0.80, "melting_temperature": 70.0}
    v = {"solubility": 0.80, "melting_temperature": 55.0}

    # A dominates V because it is equal on solubility and strictly better on Tm
    assert ranking_service.check_dominance(u, v, profile_a_objectives) is True
    assert ranking_service.check_dominance(v, u, profile_a_objectives) is False


def test_equal_tmprot_different_solubility(ranking_service, profile_a_objectives):
    """Scenario 6: Equal melting temperature, but A has strictly higher solubility."""
    u = {"solubility": 0.88, "melting_temperature": 65.0}
    v = {"solubility": 0.72, "melting_temperature": 65.0}

    # A dominates V because it is strictly better on solubility and equal on Tm
    assert ranking_service.check_dominance(u, v, profile_a_objectives) is True
    assert ranking_service.check_dominance(v, u, profile_a_objectives) is False


def test_minimization_objective_direction():
    """Verify that minimization objectives invert the dominance inequality correctly."""
    min_obj = [
        ObjectiveDefinition(
            name="energy",
            display_name="Free Energy",
            direction="minimize",
            unit="kcal/mol",
            description="Energy score",
        ),
        ObjectiveDefinition(
            name="solubility",
            display_name="Solubility",
            direction="maximize",
            unit="dimensionless",
            description="Solubility score",
        ),
    ]
    service = RankingService()

    # Candidate A has lower energy (-15 vs -10) and equal solubility (0.8 vs 0.8) -> A dominates B
    u = {"energy": -15.0, "solubility": 0.8}
    v = {"energy": -10.0, "solubility": 0.8}

    assert service.check_dominance(u, v, min_obj) is True
    assert service.check_dominance(v, u, min_obj) is False
