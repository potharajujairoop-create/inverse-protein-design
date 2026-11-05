"""Unit tests for ESMIF1Scoring verifying conditional likelihoods and perplexity calculation."""

import math
import pytest
import numpy as np

from sequence_generation.esmif1.scoring import ESMIF1Scoring
from sequence_generation.esmif1.exceptions import ScoringError
from sequence_generation.esmif1.models import MockESMAlphabet


def test_scoring_complete_finite_coordinates():
    """Verify scoring calculation when all backbone coordinates are finite."""
    coords = np.zeros((4, 3, 3), dtype=np.float32)
    seq = "ACDE"
    log_probs = [-1.0, -2.0, -3.0, -4.0]

    ll_full, ll_coord, ppl = ESMIF1Scoring.calculate_log_likelihoods(
        coords=coords,
        sequence=seq,
        per_residue_log_probs=log_probs,
    )

    # Average is (-1 - 2 - 3 - 4) / 4 = -2.5
    assert ll_full == pytest.approx(-2.5)
    assert ll_coord == pytest.approx(-2.5)
    assert ppl == pytest.approx(math.exp(2.5))


def test_scoring_with_masked_infinity_coordinates():
    """Verify that residues masked with infinity are excluded from ll_withcoord denominator."""
    coords = np.zeros((4, 3, 3), dtype=np.float32)
    coords[1, :, :] = float("inf")
    coords[3, :, :] = float("inf")

    seq = "ACDE"
    log_probs = [-1.0, -10.0, -3.0, -20.0]

    ll_full, ll_coord, ppl = ESMIF1Scoring.calculate_log_likelihoods(
        coords=coords,
        sequence=seq,
        per_residue_log_probs=log_probs,
    )

    # ll_fullseq averages all 4: (-1 - 10 - 3 - 20) / 4 = -8.5
    assert ll_full == pytest.approx(-8.5)

    # ll_withcoord averages only pos0 and pos2: (-1 - 3) / 2 = -2.0
    assert ll_coord == pytest.approx(-2.0)
    assert ppl == pytest.approx(math.exp(2.0))


def test_scoring_all_coordinates_masked():
    """Verify defensive boundary policy when all coordinates are masked with infinity."""
    coords = np.full((3, 3, 3), float("inf"), dtype=np.float32)
    seq = "ACD"
    log_probs = [-2.0, -2.0, -2.0]

    ll_full, ll_coord, ppl = ESMIF1Scoring.calculate_log_likelihoods(
        coords=coords,
        sequence=seq,
        per_residue_log_probs=log_probs,
    )

    assert ll_full == pytest.approx(-2.0)
    assert math.isinf(ll_coord) and ll_coord < 0  # Defensive boundary returns -inf
    # Perplexity derived from ll_full when withcoord is -inf
    assert ppl == pytest.approx(math.exp(2.0))


def test_scoring_length_mismatch_raises():
    """Verify ScoringError on length mismatch between coordinates and sequence."""
    coords = np.zeros((3, 3, 3), dtype=np.float32)
    with pytest.raises(ScoringError, match="does not match sequence length"):
        ESMIF1Scoring.calculate_log_likelihoods(
            coords=coords,
            sequence="ACDEFG",  # Length 6 vs 3
            per_residue_log_probs=[-1.0] * 6,
        )


def test_scoring_non_canonical_amino_acid_raises():
    """Verify ScoringError if sequence contains non-canonical amino acids."""
    coords = np.zeros((3, 3, 3), dtype=np.float32)
    with pytest.raises(ScoringError, match="Non-canonical amino acid"):
        ESMIF1Scoring.calculate_log_likelihoods(
            coords=coords,
            sequence="ACX",  # 'X' is non-canonical
            per_residue_log_probs=[-1.0, -1.0, -1.0],
        )


def test_score_sequence_official_with_mocked_function():
    """
    Verify that score_sequence_official correctly calls the injected official function,
    retains both ll_fullseq and ll_withcoord, and calculates perplexity.
    """
    calls = []

    def fake_official_score_seq(model, alphabet, coords, seq):
        calls.append((seq, coords.shape))
        return -2.1, -1.8  # ll_fullseq, ll_withcoord

    fake_model = object()
    fake_alphabet = MockESMAlphabet()
    coords = np.zeros((5, 3, 3), dtype=np.float32)
    seq = "ACDEF"

    ll_full, ll_coord, ppl = ESMIF1Scoring.score_sequence_official(
        model=fake_model,
        alphabet=fake_alphabet,
        coords=coords,
        sequence=seq,
        scoring_fn=fake_official_score_seq,
    )

    assert len(calls) == 1
    assert calls[0] == ("ACDEF", (5, 3, 3))
    assert ll_full == pytest.approx(-2.1)
    assert ll_coord == pytest.approx(-1.8)
    assert ppl == pytest.approx(math.exp(1.8))


def test_score_sequence_official_defensive_boundary_policy_on_nan():
    """
    Verify that if the official scoring function returns NaN for ll_withcoord
    (due to division by zero on all-masked input), the adapter applies its defensive boundary policy.
    """
    def fake_official_score_seq_div_zero(model, alphabet, coords, seq):
        return -3.5, float("nan")

    fake_model = object()
    fake_alphabet = MockESMAlphabet()
    coords = np.full((4, 3, 3), float("inf"), dtype=np.float32)
    seq = "ACDE"

    ll_full, ll_coord, ppl = ESMIF1Scoring.score_sequence_official(
        model=fake_model,
        alphabet=fake_alphabet,
        coords=coords,
        sequence=seq,
        scoring_fn=fake_official_score_seq_div_zero,
    )

    assert ll_full == pytest.approx(-3.5)
    assert math.isinf(ll_coord) and ll_coord < 0  # Replaced NaN with -inf
    assert ppl == pytest.approx(math.exp(3.5))
