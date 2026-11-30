"""Tests for amino acid composition and population statistics (Feature C)."""
import pytest
from sequence_validation.evaluator import CandidateSequenceEvaluator, CANONICAL_ALPHABET_ORDER


@pytest.fixture
def evaluator():
    return CandidateSequenceEvaluator()


def test_individual_amino_acid_counts(evaluator):
    """Verifies exact frequency counts for canonical amino acids."""
    seq = "ACDEFGHIKLMNPQRSTVWY"  # One of each 20
    counts, percentages = evaluator.calculate_composition(seq)
    for aa in CANONICAL_ALPHABET_ORDER:
        assert counts[aa] == 1
        assert percentages[aa] == 5.0  # 1 / 20 = 5%


def test_composition_percentages_sum_to_100(evaluator):
    """Verifies that composition percentages sum to 100% within floating point tolerance."""
    seq = "NLYIQWLKDGGPSSGRPPPS"  # Length 20
    counts, percentages = evaluator.calculate_composition(seq)
    assert sum(counts.values()) == 20
    assert abs(sum(percentages.values()) - 100.0) < 1e-3
    assert counts["P"] == 4
    assert percentages["P"] == 20.0


def test_position_wise_frequencies_batch(evaluator):
    """Verifies calculation of positional amino acid distribution across a batch."""
    # 4 sequences of length 3
    candidates = [
        "AAA",
        "ACA",
        "ADA",
        "AEA",
    ]
    batch = evaluator.evaluate_batch(candidates, reference_sequence="AAA")
    assert batch.total_candidates == 4
    assert batch.valid_candidates == 4
    assert len(batch.position_wise_frequencies) == 3

    # Position 0: all 'A' -> frequency 1.0, consensus 'A', entropy 0.0
    p0 = batch.position_wise_frequencies[0]
    assert p0.frequencies["A"] == 1.0
    assert p0.consensus_aa == "A"
    assert p0.shannon_entropy == 0.0

    # Position 1: 1 'A', 1 'C', 1 'D', 1 'E' -> frequency 0.25 each
    p1 = batch.position_wise_frequencies[1]
    assert p1.frequencies["A"] == 0.25
    assert p1.frequencies["C"] == 0.25
    assert p1.frequencies["D"] == 0.25
    assert p1.frequencies["E"] == 0.25
    # Entropy for 4 equiprobable states = -4 * (0.25 * log2(0.25)) = 2.0 bits
    assert abs(p1.shannon_entropy - 2.0) < 1e-3


def test_candidate_sequence_diversity(evaluator):
    """Verifies collection sequence diversity metric across unique candidates."""
    # Two identical sequences -> diversity 0.0
    batch_identical = evaluator.evaluate_batch(["AAA", "AAA"])
    assert batch_identical.unique_candidates == 1
    assert batch_identical.collection_diversity == 0.0

    # Two completely different sequences -> diversity 1.0
    batch_opposite = evaluator.evaluate_batch(["AAA", "CCC"])
    assert batch_opposite.unique_candidates == 2
    assert batch_opposite.collection_diversity == 1.0

    # Two sequences with 1 difference out of 3 -> diversity 1/3 = 0.3333
    batch_one_diff = evaluator.evaluate_batch(["AAA", "AAB"])
    # Note 'B' is invalid, so let's use canonical 'AAC'
    batch_one_diff = evaluator.evaluate_batch(["AAA", "AAC"])
    assert batch_one_diff.unique_candidates == 2
    assert abs(batch_one_diff.collection_diversity - (1.0 / 3.0)) < 1e-3
