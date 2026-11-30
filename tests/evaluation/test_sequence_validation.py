"""Tests for candidate sequence validation (Feature A)."""
import pytest
from sequence_validation.evaluator import CandidateSequenceEvaluator


@pytest.fixture
def evaluator():
    return CandidateSequenceEvaluator()


def test_valid_canonical_sequence(evaluator):
    """Verifies that standard 20-canonical-amino-acid sequences pass validation."""
    seq = "ACDEFGHIKLMNPQRSTVWY"
    is_valid, errors, cleaned = evaluator.validate_sequence(seq)
    assert is_valid is True
    assert errors == []
    assert cleaned == seq


def test_lowercase_sequence_normalization(evaluator):
    """Verifies that lowercase letters are normalized to uppercase without altering residue identity."""
    seq = "acdefghiklmnpqrstvwy"
    is_valid, errors, cleaned = evaluator.validate_sequence(seq)
    assert is_valid is True
    assert errors == []
    assert cleaned == "ACDEFGHIKLMNPQRSTVWY"


def test_surrounding_whitespace_stripping(evaluator):
    """Verifies that leading and trailing whitespace is stripped."""
    seq = "   ACDEFGHIKLMNPQRSTVWY\n\t "
    is_valid, errors, cleaned = evaluator.validate_sequence(seq)
    assert is_valid is True
    assert errors == []
    assert cleaned == "ACDEFGHIKLMNPQRSTVWY"


def test_internal_whitespace_rejection(evaluator):
    """Verifies that internal whitespace is rejected to prevent silent sequence corruption."""
    seq = "ACDEF GHIKL"
    is_valid, errors, cleaned = evaluator.validate_sequence(seq)
    assert is_valid is False
    assert any("internal whitespace" in err for err in errors)


def test_empty_sequence_rejection(evaluator):
    """Verifies that an empty string is rejected with an explicit error."""
    is_valid, errors, cleaned = evaluator.validate_sequence("")
    assert is_valid is False
    assert any("empty" in err for err in errors)


def test_whitespace_only_rejection(evaluator):
    """Verifies that whitespace-only strings are rejected."""
    is_valid, errors, cleaned = evaluator.validate_sequence("   \n\t  ")
    assert is_valid is False
    assert any("empty" in err for err in errors)


def test_none_sequence_rejection(evaluator):
    """Verifies that None sequence is safely rejected without raising unhandled exceptions."""
    is_valid, errors, cleaned = evaluator.validate_sequence(None)
    assert is_valid is False
    assert any("None" in err for err in errors)


def test_non_string_type_rejection(evaluator):
    """Verifies that non-string types are safely rejected."""
    is_valid, errors, cleaned = evaluator.validate_sequence(12345)
    assert is_valid is False
    assert any("must be a string" in err for err in errors)


def test_ambiguous_amino_acids_rejection(evaluator):
    """Verifies that ambiguous IUPAC amino acids ('B', 'Z', 'J', 'X') are detected and rejected."""
    for ambiguous in ["X", "B", "Z", "J"]:
        seq = f"ACD{ambiguous}EF"
        is_valid, errors, cleaned = evaluator.validate_sequence(seq)
        assert is_valid is False, f"Expected ambiguous residue {ambiguous} to be rejected"
        assert any("ambiguous" in err for err in errors)


def test_invalid_characters_and_symbols(evaluator):
    """Verifies that non-amino-acid characters (numbers, punctuation, symbols) are rejected."""
    invalid_cases = ["ACD1EF", "ACD-EF", "ACD*EF", "ACD?EF", "ACD_EF"]
    for inv in invalid_cases:
        is_valid, errors, cleaned = evaluator.validate_sequence(inv)
        assert is_valid is False
        assert any("non-canonical" in err for err in errors)


def test_single_residue_sequence(evaluator):
    """Verifies that single-residue canonical sequences are accepted."""
    for aa in "ACDEFGHIKLMNPQRSTVWY":
        is_valid, errors, cleaned = evaluator.validate_sequence(aa)
        assert is_valid is True
        assert cleaned == aa


def test_varying_sequence_lengths(evaluator):
    """Verifies validation across varying sequence lengths."""
    for length in [1, 5, 20, 100, 300]:
        seq = "A" * length
        is_valid, errors, cleaned = evaluator.validate_sequence(seq)
        assert is_valid is True
        assert len(cleaned) == length
