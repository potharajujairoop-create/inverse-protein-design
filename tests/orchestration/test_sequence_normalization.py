"""Unit tests for sequence normalization and validation in Phase 3D.4."""
import pytest

from orchestration.candidate_aggregator import (
    normalize_and_validate_sequence,
    CANONICAL_AMINO_ACIDS,
    CANONICAL_ALPHABET_STR,
)
from orchestration.exceptions import InvalidSequenceError


def test_valid_canonical_sequence_passes():
    """A valid 20-letter sequence passes normalization unchanged."""
    valid_seq = "ACDEFGHIKLMNPQRSTVWY"
    normalized = normalize_and_validate_sequence(valid_seq)
    assert normalized == valid_seq


def test_lowercase_normalized_to_uppercase():
    """Lowercase amino acid characters are normalized to uppercase."""
    seq = "acdefghiklmnpqrstvwy"
    normalized = normalize_and_validate_sequence(seq)
    assert normalized == "ACDEFGHIKLMNPQRSTVWY"


def test_mixed_case_normalized_to_uppercase():
    """Mixed-case amino acid sequences are normalized to all uppercase."""
    seq = "AcDeFgHiKlMnPqRsTvWy"
    normalized = normalize_and_validate_sequence(seq)
    assert normalized == "ACDEFGHIKLMNPQRSTVWY"


def test_surrounding_whitespace_stripped():
    """Surrounding whitespace (leading and trailing) is cleanly removed."""
    seq = "   ACDEFGHIKL   \n\t"
    normalized = normalize_and_validate_sequence(seq)
    assert normalized == "ACDEFGHIKL"


def test_internal_whitespace_rejected():
    """Internal whitespace is strictly rejected to prevent silent sequence corruption."""
    with pytest.raises(InvalidSequenceError) as exc_info:
        normalize_and_validate_sequence("ACDEF GHIKL")
    assert "internal whitespace" in str(exc_info.value).lower()

    with pytest.raises(InvalidSequenceError) as exc_info2:
        normalize_and_validate_sequence("ACDEF\tGHIKL")
    assert "internal whitespace" in str(exc_info2.value).lower()

    with pytest.raises(InvalidSequenceError) as exc_info3:
        normalize_and_validate_sequence("ACDEF\nGHIKL")
    assert "internal whitespace" in str(exc_info3.value).lower()


def test_empty_sequence_rejected():
    """Empty sequence string raises InvalidSequenceError."""
    with pytest.raises(InvalidSequenceError) as exc_info:
        normalize_and_validate_sequence("")
    assert "empty" in str(exc_info.value).lower()


def test_whitespace_only_sequence_rejected():
    """Whitespace-only string raises InvalidSequenceError."""
    with pytest.raises(InvalidSequenceError) as exc_info:
        normalize_and_validate_sequence("   \t  \n ")
    assert "empty" in str(exc_info.value).lower()


def test_non_string_sequence_rejected():
    """Non-string inputs raise InvalidSequenceError."""
    with pytest.raises(InvalidSequenceError) as exc_info:
        normalize_and_validate_sequence(None)
    assert "string" in str(exc_info.value).lower()

    with pytest.raises(InvalidSequenceError):
        normalize_and_validate_sequence(12345)

    with pytest.raises(InvalidSequenceError):
        normalize_and_validate_sequence(["A", "C", "D"])


@pytest.mark.parametrize("invalid_symbol", ["X", "B", "Z", "J", "O", "U", "1", "-", "*", "?"])
def test_non_canonical_symbols_rejected(invalid_symbol):
    """Non-canonical or ambiguous symbols are strictly rejected with details."""
    seq = f"ACDEF{invalid_symbol}GHIKL"
    with pytest.raises(InvalidSequenceError) as exc_info:
        normalize_and_validate_sequence(seq)
    assert "non-canonical" in str(exc_info.value).lower()
    assert invalid_symbol in str(exc_info.value)


def test_canonical_alphabet_completeness():
    """The canonical alphabet has exactly the 20 standard biological amino acids."""
    assert len(CANONICAL_AMINO_ACIDS) == 20
    assert len(CANONICAL_ALPHABET_STR) == 20
    assert CANONICAL_AMINO_ACIDS == set("ACDEFGHIKLMNPQRSTVWY")
