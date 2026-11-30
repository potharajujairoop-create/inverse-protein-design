"""Unit tests verifying lazy model loading behavior in UnifiedInverseFoldingOrchestrator."""
import pytest
from unittest.mock import MagicMock

from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator


def _make_dummy_structure(compatible: bool = True) -> ProcessedStructureResult:
    return ProcessedStructureResult(
        input_filename="test.pdb",
        structure_id="TEST_STRUCT",
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence="ACDEFGHIKL",
        sequence_length=10,
        backbone_coordinates={
            "N": [[0.0, 0.0, 0.0]] * 10,
            "CA": [[1.0, 1.0, 1.0]] * 10,
            "C": [[2.0, 2.0, 2.0]] * 10,
            "O": [[3.0, 3.0, 3.0]] * 10,
        },
        residue_mappings=[
            ResidueMapping(
                sequence_index=i,
                pdb_resseq=i + 1,
                amino_acid_1="A",
                amino_acid_3="ALA",
            )
            for i in range(10)
        ],
        validation_status="PASSED",
        proteinsolver_compatible=compatible,
        proteinsolver_status=ModelCompatibilityStatus(compatible=compatible),
        proteinmpnn_compatible=compatible,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=compatible),
        esmif1_compatible=compatible,
        esmif1_status=ModelCompatibilityStatus(compatible=compatible),
    )


def test_initialization_does_not_load_any_model():
    """Initializing orchestrator does not invoke factories or load models."""
    factories = {
        "proteinsolver": MagicMock(),
        "proteinmpnn": MagicMock(),
        "esmif1": MagicMock(),
    }
    orchestrator = UnifiedInverseFoldingOrchestrator(adapter_factories=factories)

    for factory in factories.values():
        factory.assert_not_called()

    assert not orchestrator.is_model_loaded("proteinsolver")
    assert not orchestrator.is_model_loaded("proteinmpnn")
    assert not orchestrator.is_model_loaded("esmif1")


def test_unselected_models_never_instantiated():
    """Models not included in selected_models are never constructed or loaded."""
    ps_factory = MagicMock()
    pmpnn_factory = MagicMock()
    esm_factory = MagicMock()

    mock_mpnn = MagicMock(spec=BaseInverseFoldingAdapter)
    mock_mpnn.model_name = "proteinmpnn"
    mock_mpnn.is_loaded.return_value = False
    mock_mpnn.is_compatible.return_value = True
    mock_mpnn.generate_candidates.return_value = []
    pmpnn_factory.return_value = mock_mpnn

    factories = {
        "proteinsolver": ps_factory,
        "proteinmpnn": pmpnn_factory,
        "esmif1": esm_factory,
    }
    orchestrator = UnifiedInverseFoldingOrchestrator(adapter_factories=factories)
    struct = _make_dummy_structure(compatible=True)

    orchestrator.run(struct, selected_models=["proteinmpnn"])

    # ProteinMPNN was constructed and loaded
    pmpnn_factory.assert_called_once_with("cpu")
    mock_mpnn.load_model.assert_called_once_with(device="cpu")
    mock_mpnn.generate_candidates.assert_called_once()

    # Unselected models were never touched
    ps_factory.assert_not_called()
    esm_factory.assert_not_called()


def test_model_loaded_once_and_reused_across_runs():
    """A loaded model is not re-loaded during a second run."""
    mock_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    mock_adapter.model_name = "proteinsolver"
    # First check: not loaded. Once loaded, is_loaded returns True
    mock_adapter.is_loaded.side_effect = [False, True, True, True, True]
    mock_adapter.is_compatible.return_value = True
    mock_adapter.generate_candidates.return_value = []

    factory = MagicMock(return_value=mock_adapter)
    orchestrator = UnifiedInverseFoldingOrchestrator(adapter_factories={"proteinsolver": factory})
    struct = _make_dummy_structure(compatible=True)

    # First run: loads model
    orchestrator.run(struct, selected_models=["proteinsolver"])
    assert mock_adapter.load_model.call_count == 1
    assert factory.call_count == 1

    # Second run: reuses loaded model without calling load_model again
    orchestrator.run(struct, selected_models=["proteinsolver"])
    assert mock_adapter.load_model.call_count == 1
    assert factory.call_count == 1


def test_incompatible_structure_prevents_loading():
    """If structure is incompatible, adapter.load_model is never called."""
    mock_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    mock_adapter.model_name = "esmif1"
    mock_adapter.is_loaded.return_value = False
    mock_adapter.is_compatible.return_value = False

    orchestrator = UnifiedInverseFoldingOrchestrator(adapters={"esmif1": mock_adapter})
    struct = _make_dummy_structure(compatible=False)

    res = orchestrator.run(struct, selected_models=["esmif1"])

    assert res.overall_status == "failed"
    assert res.model_results["esmif1"].status == "incompatible"
    mock_adapter.load_model.assert_not_called()
    mock_adapter.generate_candidates.assert_not_called()
