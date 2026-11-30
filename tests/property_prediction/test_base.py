"""Tests for BasePropertyPredictor abstract contract and sequence validation."""

import pytest
from datetime import datetime, timezone
from typing import Optional

from property_prediction.base import (
    BasePropertyPredictor,
    InvalidSequenceError,
    PropertyPredictionError,
    PredictorExecutionError,
    CANONICAL_AMINO_ACIDS,
)
from backend.schemas.property import (
    PropertyScoreResult,
    PredictionType,
    MethodCategory,
)


class ConcreteTestPredictor(BasePropertyPredictor):
    """Minimal concrete predictor for testing base class behaviors."""

    def __init__(self, should_crash: bool = False, raw_return: float = 42.0):
        self.should_crash = should_crash
        self.raw_return = raw_return

    @property
    def predictor_name(self) -> str:
        return "test_concrete_predictor"

    @property
    def predictor_version(self) -> str:
        return "1.0.0"

    @property
    def prediction_type(self) -> PredictionType:
        return "thermostability"

    @property
    def method_category(self) -> MethodCategory:
        return "computational_heuristic"

    @property
    def score_interpretation(self) -> str:
        return "Test stability score"

    @property
    def higher_is_better(self) -> Optional[bool]:
        return True

    @property
    def units(self) -> Optional[str]:
        return "°C"

    def _predict_single(self, sequence: str) -> PropertyScoreResult:
        if self.should_crash:
            raise RuntimeError("Underlying predictor crashed during inference.")
        return PropertyScoreResult(
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            prediction_type=self.prediction_type,
            raw_score=self.raw_return,
            units=self.units,
            score_interpretation=self.score_interpretation,
            higher_is_better=self.higher_is_better,
            method_category=self.method_category,
            status="predicted",
            is_mock=False,
            is_computational=True,
            is_experimental=False,
            predicted_at=datetime.now(timezone.utc).isoformat(),
        )


def test_abstract_interface_enforcement():
    """Attempting to instantiate BasePropertyPredictor directly must raise TypeError."""
    with pytest.raises(TypeError):
        BasePropertyPredictor()  # type: ignore


def test_incomplete_subclass_enforcement():
    """Subclass missing abstract methods or properties must raise TypeError on instantiation."""
    class IncompletePredictor(BasePropertyPredictor):
        @property
        def predictor_name(self) -> str:
            return "incomplete"

    with pytest.raises(TypeError):
        IncompletePredictor()  # type: ignore


def test_valid_canonical_amino_acid_sequences():
    """Valid canonical amino-acid sequences must be accepted, stripped, and uppercased."""
    pred = ConcreteTestPredictor()
    all_20_aa = "ACDEFGHIKLMNPQRSTVWY"
    cleaned = pred.validate_sequence(all_20_aa)
    assert cleaned == all_20_aa

    # Whitespace stripping and lowercase conversion
    messy_seq = "  acdefghiklmnpqrstvwy \n\t "
    cleaned_messy = pred.validate_sequence(messy_seq)
    assert cleaned_messy == all_20_aa


def test_empty_sequence_rejection():
    """Empty or whitespace-only sequences must raise InvalidSequenceError."""
    pred = ConcreteTestPredictor()

    with pytest.raises(InvalidSequenceError, match="empty or whitespace-only"):
        pred.validate_sequence("")

    with pytest.raises(InvalidSequenceError, match="empty or whitespace-only"):
        pred.validate_sequence("   \t\n ")

    with pytest.raises(InvalidSequenceError, match="must be a string"):
        pred.validate_sequence(None)  # type: ignore


def test_invalid_amino_acid_character_rejection():
    """Sequences with non-canonical, ambiguous, or numeric characters must be rejected."""
    pred = ConcreteTestPredictor()

    # Ambiguous IUPAC codes (B, Z, X, J)
    with pytest.raises(InvalidSequenceError, match="non-canonical"):
        pred.validate_sequence("ACDEXKLM")

    # Digits and symbols
    with pytest.raises(InvalidSequenceError, match="non-canonical"):
        pred.validate_sequence("ACDE123KLM")

    with pytest.raises(InvalidSequenceError, match="non-canonical"):
        pred.validate_sequence("ACDE-KLM")

    with pytest.raises(InvalidSequenceError, match="non-canonical"):
        pred.validate_sequence("ACDE*KLM")


def test_predictor_metadata_properties():
    """Predictor metadata properties must be correctly exposed."""
    pred = ConcreteTestPredictor()
    assert pred.predictor_name == "test_concrete_predictor"
    assert pred.predictor_version == "1.0.0"
    assert pred.prediction_type == "thermostability"
    assert pred.method_category == "computational_heuristic"
    assert pred.score_interpretation == "Test stability score"
    assert pred.higher_is_better is True
    assert pred.units == "°C"
    assert pred.is_mock is False


def test_predict_sequence_success():
    """predict_sequence must return a successful PropertyScoreResult with finite raw_score."""
    pred = ConcreteTestPredictor(raw_return=62.5)
    res = pred.predict_sequence("NLYIQWLKDGGPSSGRPPPS")

    assert res.status == "predicted"
    assert res.raw_score == 62.5
    assert res.error_message is None
    assert res.is_mock is False
    assert res.is_computational is True
    assert res.is_experimental is False
    assert res.predictor_name == "test_concrete_predictor"


def test_predict_sequence_validation_failure_handling():
    """predict_sequence must gracefully capture InvalidSequenceError without crashing."""
    pred = ConcreteTestPredictor()
    res = pred.predict_sequence("INVALID_AMINO_ACIDS_X")

    assert res.status == "failed"
    assert res.raw_score is None
    assert "non-canonical" in (res.error_message or "")
    assert res.is_mock is False
    assert res.is_computational is True
    assert res.is_experimental is False


def test_predict_sequence_runtime_crash_handling():
    """predict_sequence must gracefully capture underlying runtime crashes without crashing."""
    pred = ConcreteTestPredictor(should_crash=True)
    res = pred.predict_sequence("NLYIQWLKDGGPSSGRPPPS")

    assert res.status == "failed"
    assert res.raw_score is None
    assert "Underlying predictor crashed" in (res.error_message or "")


def test_batch_prediction_workflow():
    """predict_batch must evaluate sequences preserving ordering."""
    pred = ConcreteTestPredictor(raw_return=50.0)
    sequences = [
        "NLYIQWLKDGGPSSGRPPPS",
        "INVALID_SEQ_Z",
        "MKTVRQERLKSIVRILERSK",
    ]
    results = pred.predict_batch(sequences)

    assert len(results) == 3
    assert results[0].status == "predicted"
    assert results[0].raw_score == 50.0
    assert results[1].status == "failed"
    assert results[1].raw_score is None
    assert results[2].status == "predicted"
    assert results[2].raw_score == 50.0


def test_batch_prediction_invalid_input_type():
    """predict_batch must raise ValueError if input is not a list."""
    pred = ConcreteTestPredictor()
    with pytest.raises(ValueError, match="must be a list"):
        pred.predict_batch("SINGLE_STRING_NOT_LIST")  # type: ignore
