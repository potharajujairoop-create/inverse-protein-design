"""Unit tests for BaseInverseFoldingAdapter abstract interface."""
import pytest
from typing import List, Optional, Any

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.capabilities import ModelCapabilities
from sequence_generation.common.exceptions import UnsupportedCapabilityError


def test_base_adapter_cannot_be_instantiated_directly():
    """Verifies that BaseInverseFoldingAdapter is an abstract class."""
    with pytest.raises(TypeError) as exc_info:
        BaseInverseFoldingAdapter()
    assert "Can't instantiate abstract class" in str(exc_info.value)


def test_incomplete_subclass_cannot_be_instantiated():
    """Verifies that subclasses missing required abstract methods cannot be instantiated."""
    class IncompleteAdapter(BaseInverseFoldingAdapter):
        @property
        def model_name(self) -> str:
            return "incomplete"

    with pytest.raises(TypeError) as exc_info:
        IncompleteAdapter()
    assert "Can't instantiate abstract class" in str(exc_info.value)


def test_concrete_subclass_instantiation_and_scoring_unsupported():
    """Verifies a fully implemented concrete subclass and default score_sequence rejection."""
    class DummyAdapter(BaseInverseFoldingAdapter):
        @property
        def model_name(self) -> str:
            return "dummy"

        @property
        def capabilities(self) -> ModelCapabilities:
            return ModelCapabilities(
                model_name="dummy",
                supports_fixed_positions=False,
                supports_temperature=True,
                supports_random_seed=True,
                supports_greedy_generation=False,
                supports_scoring=False,
                supports_batch_generation=True,
                supports_cpu=True,
                supports_cuda=False,
                required_backbone_atoms=["CA"],
                coordinate_format="[L, 3]",
                native_score_names=["dummy_score"],
            )

        def is_loaded(self) -> bool:
            return True

        def load_model(self, device: Optional[str] = None) -> None:
            pass

        def is_compatible(self, structure: ProcessedStructureResult) -> bool:
            return True

        def generate_candidates(
            self,
            structure: ProcessedStructureResult,
            num_candidates: int = 10,
            temperature: float = 1.0,
            random_seed: Optional[int] = 42,
            fixed_positions: Optional[List[int]] = None,
            **model_options: Any,
        ) -> List[CandidateRecord]:
            return []

    adapter = DummyAdapter()
    assert adapter.model_name == "dummy"
    assert adapter.is_loaded() is True
    assert adapter.capabilities.supports_scoring is False

    # Calling score_sequence on an adapter that doesn't support scoring raises UnsupportedCapabilityError
    with pytest.raises(UnsupportedCapabilityError) as exc_info:
        adapter.score_sequence(None, "ACDEFGHIKLMNPQRSTVWY")
    assert "does not support standalone sequence scoring" in str(exc_info.value)
