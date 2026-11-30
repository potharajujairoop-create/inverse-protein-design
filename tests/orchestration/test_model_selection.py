"""Unit tests for model selection and validation in UnifiedInverseFoldingOrchestrator."""
import pytest

from orchestration.orchestrator import (
    UnifiedInverseFoldingOrchestrator,
    CANONICAL_MODELS,
)
from orchestration.exceptions import InvalidModelSelectionError


def test_canonical_models_constant():
    """Verify supported canonical model names."""
    expected = ["proteinsolver", "proteinmpnn", "esmif1"]
    assert list(CANONICAL_MODELS) == expected
    assert UnifiedInverseFoldingOrchestrator.get_canonical_models() == expected


def test_default_model_selection():
    """Omitting selected_models defaults to all canonical models."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    models = orchestrator.validate_model_selection(None)
    assert models == ["proteinsolver", "proteinmpnn", "esmif1"]


def test_single_model_selection():
    """Selecting a single canonical model returns a list of that model."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    for m in CANONICAL_MODELS:
        assert orchestrator.validate_model_selection([m]) == [m]


def test_multiple_model_selection_preserves_order():
    """Selected models preserve custom ordering requested by caller."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    custom_order = ["esmif1", "proteinsolver"]
    assert orchestrator.validate_model_selection(custom_order) == custom_order

    custom_order_2 = ["proteinmpnn", "esmif1", "proteinsolver"]
    assert orchestrator.validate_model_selection(custom_order_2) == custom_order_2


def test_duplicate_model_selection_normalized():
    """Duplicate model entries are deduplicated while preserving first-seen order."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    duplicates = ["esmif1", "proteinmpnn", "esmif1", "proteinsolver", "proteinmpnn"]
    normalized = orchestrator.validate_model_selection(duplicates)
    assert normalized == ["esmif1", "proteinmpnn", "proteinsolver"]


def test_empty_model_selection_raises():
    """Empty list of models raises InvalidModelSelectionError."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    with pytest.raises(InvalidModelSelectionError) as exc_info:
        orchestrator.validate_model_selection([])
    assert "cannot be empty" in str(exc_info.value)


def test_unknown_model_selection_raises():
    """Unrecognized model identifier raises InvalidModelSelectionError with diagnostic details."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    with pytest.raises(InvalidModelSelectionError) as exc_info:
        orchestrator.validate_model_selection(["alphafold", "proteinmpnn"])
    assert "alphafold" in str(exc_info.value)
    assert "alphafold" in exc_info.value.details["unknown_models"]


def test_get_adapter_unknown_model_raises():
    """Requesting an adapter for a non-canonical model raises InvalidModelSelectionError."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    with pytest.raises(InvalidModelSelectionError):
        orchestrator.get_adapter("unknown_model")
