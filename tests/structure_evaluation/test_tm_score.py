"""Unit tests for fixed-alignment TM-like structural similarity score calculation."""
import math
import numpy as np
import pytest

from structure_evaluation.exceptions import StructureEvaluationError
from structure_evaluation.tm_score import calculate_fixed_alignment_tm_score, compute_d0


def test_compute_d0_values():
    """Verifies length-dependent scale factor d0 calculation across short and long sequences."""
    # L <= 15 must yield 0.5
    assert compute_d0(10) == 0.5
    assert compute_d0(15) == 0.5

    # L > 15
    # For L=100: 1.24 * (85)^(1/3) - 1.8 ~= 3.652
    d0_100 = compute_d0(100)
    assert d0_100 > 3.0
    assert np.isclose(d0_100, 1.24 * ((85) ** (1/3)) - 1.8, atol=1e-3)

    # Rejection of zero/negative length
    with pytest.raises(ValueError):
        compute_d0(0)
    with pytest.raises(ValueError):
        compute_d0(-5)


def test_compute_d0_required_boundaries():
    """
    Verifies critical boundary behavior for d0 formula:
    For L <= 15: d0 = 0.5
    For L > 15:  d0 = max(0.5, 1.24 * (L - 15)^(1/3) - 1.8)
    
    Explicitly tests L = 1, 15, 16, 18, 19, 20, 21, 22, 100.
    """
    boundary_lengths = [1, 15, 16, 18, 19, 20, 21, 22, 100]

    for L in boundary_lengths:
        d0 = compute_d0(L)
        # 1. d0 is always finite
        assert math.isfinite(d0), f"d0 must be finite for L={L}, got {d0}"
        # 2. d0 is never below 0.5 Å
        assert d0 >= 0.5, f"d0 must be >= 0.5 for L={L}, got {d0}"

    # 3. Short-length convention (L <= 15) returns exactly 0.5 Å
    assert compute_d0(1) == 0.5
    assert compute_d0(15) == 0.5

    # Sub-0.5 and negative raw formula cases for 15 < L <= 21 must clamp to exactly 0.5 Å
    # L=16: raw is 1.24 * (1)^(1/3) - 1.8 = -0.56
    assert compute_d0(16) == 0.5
    # L=18: raw is 1.24 * (3)^(1/3) - 1.8 ~= -0.0116
    assert compute_d0(18) == 0.5
    # L=19: raw is 1.24 * (4)^(1/3) - 1.8 ~= +0.1684
    assert compute_d0(19) == 0.5
    # L=20: raw is 1.24 * (5)^(1/3) - 1.8 ~= +0.3204
    assert compute_d0(20) == 0.5
    # L=21: raw is 1.24 * (6)^(1/3) - 1.8 ~= +0.4532
    assert compute_d0(21) == 0.5

    # 4. Formula correctly applied when raw calculation exceeds 0.5 Å
    # L=22: raw is 1.24 * (7)^(1/3) - 1.8 ~= 0.572035 > 0.5
    expected_d0_22 = 1.24 * (7.0 ** (1.0 / 3.0)) - 1.8
    assert expected_d0_22 > 0.5
    assert np.isclose(compute_d0(22), expected_d0_22, atol=1e-6)

    # L=100: raw is 1.24 * (85)^(1/3) - 1.8 ~= 3.652069 > 0.5
    expected_d0_100 = 1.24 * (85.0 ** (1.0 / 3.0)) - 1.8
    assert expected_d0_100 > 0.5
    assert np.isclose(compute_d0(100), expected_d0_100, atol=1e-6)


def test_tm_score_boundary_conditions_and_monotonicity():
    """
    Verifies across all required boundary lengths that:
    - Score calculations remain bounded in [0, 1].
    - Identical structures produce a score approximately equal to 1.
    - Increasing coordinate deviations do not increase the score.
    """
    boundary_lengths = [1, 15, 16, 18, 19, 20, 21, 22, 100]

    for L in boundary_lengths:
        # Identical structure (0.0 distances for all residues)
        res_zero = calculate_fixed_alignment_tm_score(
            distances=[0.0] * L,
            target_length=L,
            candidate_length=L,
        )
        assert np.isclose(res_zero.fixed_alignment_tm_score, 1.0, atol=1e-4), (
            f"Expected score ~ 1.0 for L={L}, got {res_zero.fixed_alignment_tm_score}"
        )
        assert 0.0 <= res_zero.fixed_alignment_tm_score <= 1.0

        # Deviations: 0.5 Å vs 2.0 Å vs 5.0 Å
        res_small = calculate_fixed_alignment_tm_score(
            distances=[0.5] * L,
            target_length=L,
            candidate_length=L,
        )
        res_med = calculate_fixed_alignment_tm_score(
            distances=[2.0] * L,
            target_length=L,
            candidate_length=L,
        )
        res_large = calculate_fixed_alignment_tm_score(
            distances=[5.0] * L,
            target_length=L,
            candidate_length=L,
        )

        # Monotonicity check
        assert res_zero.fixed_alignment_tm_score >= res_small.fixed_alignment_tm_score
        assert res_small.fixed_alignment_tm_score >= res_med.fixed_alignment_tm_score
        assert res_med.fixed_alignment_tm_score >= res_large.fixed_alignment_tm_score

        # Range bounds [0, 1]
        assert 0.0 <= res_small.fixed_alignment_tm_score <= 1.0
        assert 0.0 <= res_med.fixed_alignment_tm_score <= 1.0
        assert 0.0 <= res_large.fixed_alignment_tm_score <= 1.0


def test_tm_score_identical_structures():
    """Verifies that all-zero distances yield a score of exactly 1.0."""
    distances = [0.0] * 20
    res = calculate_fixed_alignment_tm_score(
        distances=distances,
        target_length=20,
        candidate_length=20,
    )
    assert res.fixed_alignment_tm_score == 1.0
    assert res.candidate_normalized_tm_score == 1.0
    assert res.valid_coordinate_pair_count == 20
    assert res.d0 == compute_d0(20)


def test_tm_score_monotonically_decreases_with_deviation():
    """Verifies that greater coordinate displacement yields lower TM-like score."""
    res_small = calculate_fixed_alignment_tm_score(
        distances=[0.5] * 20,
        target_length=20,
        candidate_length=20,
    )
    res_large = calculate_fixed_alignment_tm_score(
        distances=[5.0] * 20,
        target_length=20,
        candidate_length=20,
    )
    assert res_small.fixed_alignment_tm_score > res_large.fixed_alignment_tm_score
    assert 0.0 <= res_large.fixed_alignment_tm_score <= 1.0


def test_tm_score_target_length_normalization_penalizes_partial_coverage():
    """Verifies that partial coverage appropriately penalizes the target-normalized score."""
    # Target length is 100, but only 50 residues are present with 0.0 distance
    distances = [0.0] * 50
    res = calculate_fixed_alignment_tm_score(
        distances=distances,
        target_length=100,
        candidate_length=50,
    )
    # Target score is 50/100 = 0.50
    assert res.fixed_alignment_tm_score == 0.5
    # Candidate-normalized score is 50/50 = 1.00
    assert res.candidate_normalized_tm_score == 1.0


def test_tm_score_zero_pairs_evaluated():
    """Verifies handling when zero coordinate pairs are provided."""
    res = calculate_fixed_alignment_tm_score(
        distances=[],
        target_length=20,
        candidate_length=20,
    )
    assert res.fixed_alignment_tm_score == 0.0
    assert res.valid_coordinate_pair_count == 0


def test_tm_score_invalid_inputs_raise():
    """Verifies error handling on non-positive sequence lengths or non-finite distances."""
    with pytest.raises(StructureEvaluationError):
        calculate_fixed_alignment_tm_score([0.0], target_length=0, candidate_length=10)

    with pytest.raises(StructureEvaluationError):
        calculate_fixed_alignment_tm_score([np.nan], target_length=20, candidate_length=20)

