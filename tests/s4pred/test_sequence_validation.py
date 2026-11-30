"""Tests for S4PRED sequence validation rules and error handling."""
import pytest

from sequence_generation.s4pred.adapter import S4PREDPredictor
from sequence_generation.s4pred.config import S4PREDConfig
from sequence_generation.s4pred.exceptions import S4PREDSequenceValidationError


def test_validate_sequence_canonical_lowercase_normalized():
    """Verifies that valid canonical sequences in mixed case are uppercase normalized."""
    predictor = S4PREDPredictor()
    result = predictor.validate_sequence("acdefghiklmnpqrstvwy")
    assert result == "ACDEFGHIKLMNPQRSTVWY"
    assert len(result) == 20


def test_validate_sequence_whitespace_stripped():
    """Verifies that surrounding whitespace is stripped cleanly."""
    predictor = S4PREDPredictor()
    result = predictor.validate_sequence("  ACDEFGHIKLMNPQRSTVWY \n ")
    assert result == "ACDEFGHIKLMNPQRSTVWY"


def test_validate_sequence_empty_raises():
    """Verifies that empty strings raise S4PREDSequenceValidationError."""
    predictor = S4PREDPredictor()
    with pytest.raises(S4PREDSequenceValidationError, match="non-empty string"):
        predictor.validate_sequence("")

    with pytest.raises(S4PREDSequenceValidationError, match="empty or blank whitespace"):
        predictor.validate_sequence("   \n\t  ")


def test_validate_sequence_non_string_raises():
    """Verifies that non-string inputs raise S4PREDSequenceValidationError."""
    predictor = S4PREDPredictor()
    with pytest.raises(S4PREDSequenceValidationError, match="non-empty string"):
        predictor.validate_sequence(None)  # type: ignore

    with pytest.raises(S4PREDSequenceValidationError, match="non-empty string"):
        predictor.validate_sequence(12345)  # type: ignore


def test_validate_sequence_non_canonical_strict():
    """Verifies that non-canonical amino acids (X, B, Z, J, U, O) raise in strict mode."""
    predictor = S4PREDPredictor(S4PREDConfig(strict_validation=True))
    invalid_cases = [
        ("ACDXEF", "Non-canonical amino acid 'X'"),
        ("ACDBEF", "Non-canonical amino acid 'B'"),
        ("ACDZEF", "Non-canonical amino acid 'Z'"),
        ("ACDJEF", "Non-canonical amino acid 'J'"),
        ("ACD-EF", "Non-canonical amino acid '-'"),
        ("ACD1EF", "Non-canonical amino acid '1'"),
    ]
    for seq, expected_err in invalid_cases:
        with pytest.raises(S4PREDSequenceValidationError, match=expected_err):
            predictor.validate_sequence(seq)


def test_validate_sequence_non_strict_allows_unknown():
    """Verifies that non-strict validation allows unknown residues through to tokenization."""
    predictor = S4PREDPredictor(S4PREDConfig(strict_validation=False))
    result = predictor.validate_sequence("ACDXEF")
    assert result == "ACDXEF"
