"""Unit tests for BaseStructurePredictionAdapter abstract base class."""
from typing import List, Tuple
import pytest

from structure_prediction.base_adapter import BaseStructurePredictionAdapter
from structure_prediction.exceptions import (
    InvalidPredictionRequestError,
    PredictorUnavailableError,
    UnsupportedSequenceError,
)
from structure_prediction.models import (
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)


class DummyAdapter(BaseStructurePredictionAdapter):
    """Concrete test implementation of BaseStructurePredictionAdapter."""

    def __init__(self, available: bool = True, max_len: int = 50):
        self._available = available
        self._max_len = max_len

    def get_predictor_name(self) -> str:
        return "dummy_predictor"

    def get_predictor_version(self) -> str:
        return "1.0.0"

    def get_capabilities(self) -> StructurePredictorCapabilities:
        return StructurePredictorCapabilities(
            predictor_name=self.get_predictor_name(),
            predictor_version=self.get_predictor_version(),
            supports_plddt=False,
            supports_pae=False,
            is_local=True,
            requires_gpu=False,
            max_sequence_length=self._max_len,
        )

    def is_available(self) -> bool:
        return self._available

    def validate_environment(self) -> Tuple[bool, List[str]]:
        if self._available:
            return True, ["Environment operational"]
        return False, ["Missing backend runtime"]

    def predict(self, request: StructurePredictionRequest) -> StructurePredictionResult:
        self.validate_request(request)
        raise NotImplementedError("Dummy does not produce structures")


def test_cannot_instantiate_abstract_adapter():
    """Verifies that BaseStructurePredictionAdapter cannot be instantiated directly."""
    with pytest.raises(TypeError):
        BaseStructurePredictionAdapter()  # type: ignore


def test_adapter_validate_request_success():
    """Verifies successful request validation against adapter capabilities."""
    adapter = DummyAdapter(available=True, max_len=100)
    req = StructurePredictionRequest.create(
        candidate_id="c1",
        input_sequence="ACDEFGHIKL",
        predictor_name="dummy_predictor",
    )
    # Should not raise
    adapter.validate_request(req)


def test_adapter_validate_request_unavailable_raises():
    """Verifies that an unavailable predictor raises PredictorUnavailableError."""
    adapter = DummyAdapter(available=False)
    req = StructurePredictionRequest.create(
        candidate_id="c1",
        input_sequence="ACDEF",
        predictor_name="dummy_predictor",
    )
    with pytest.raises(PredictorUnavailableError, match="not available"):
        adapter.validate_request(req)


def test_adapter_validate_request_wrong_name_raises():
    """Verifies that targeting a mismatched predictor raises InvalidPredictionRequestError."""
    adapter = DummyAdapter(available=True)
    req = StructurePredictionRequest.create(
        candidate_id="c1",
        input_sequence="ACDEF",
        predictor_name="other_predictor",
    )
    with pytest.raises(InvalidPredictionRequestError, match="targeted predictor"):
        adapter.validate_request(req)


def test_adapter_validate_request_exceeds_max_length_raises():
    """Verifies that sequences exceeding max_sequence_length raise UnsupportedSequenceError."""
    adapter = DummyAdapter(available=True, max_len=5)
    req = StructurePredictionRequest.create(
        candidate_id="c1",
        input_sequence="ACDEFGHIKL",  # Length 10 > 5
        predictor_name="dummy_predictor",
    )
    with pytest.raises(UnsupportedSequenceError, match="exceeds max supported length"):
        adapter.validate_request(req)
