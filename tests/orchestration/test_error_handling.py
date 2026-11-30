"""Unit tests for robust error handling, failure isolation, and edge cases in the orchestrator."""
import pytest
from unittest.mock import MagicMock

from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from backend.schemas.candidate import CandidateRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.exceptions import (
    ModelLoadingError,
    CandidateGenerationError,
    UnsupportedParameterError,
)
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator


def _make_dummy_structure() -> ProcessedStructureResult:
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
        proteinsolver_compatible=True,
        proteinsolver_status=ModelCompatibilityStatus(compatible=True),
        proteinmpnn_compatible=True,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=True),
        esmif1_compatible=True,
        esmif1_status=ModelCompatibilityStatus(compatible=True),
    )


def test_single_model_failure_does_not_abort_subsequent_models():
    """An error in the first model does not prevent subsequent models from generating."""
    failing_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    failing_adapter.model_name = "proteinsolver"
    failing_adapter.is_loaded.return_value = True
    failing_adapter.is_compatible.return_value = True
    failing_adapter.generate_candidates.side_effect = CandidateGenerationError("ProteinSolver sampling failed")

    success_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    success_adapter.model_name = "proteinmpnn"
    success_adapter.is_loaded.return_value = True
    success_adapter.is_compatible.return_value = True
    success_adapter.generate_candidates.return_value = [
        CandidateRecord(
            candidate_id="mpnn_0",
            sequence="ACDEFGHIKL",
            sequence_length=10,
            source_models=["proteinmpnn"],
            generation_types=["ordinary"],
        )
    ]

    adapters = {"proteinsolver": failing_adapter, "proteinmpnn": success_adapter}
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure()

    result = orchestrator.run(struct, selected_models=["proteinsolver", "proteinmpnn"])

    assert result.overall_status == "partial_success"
    assert result.successful_models == ["proteinmpnn"]
    assert result.failed_models == ["proteinsolver"]
    assert result.incompatible_models == []

    # Failing model outcome
    ps_res = result.model_results["proteinsolver"]
    assert ps_res.status == "failed"
    assert ps_res.error_type == "CandidateGenerationError"
    assert "ProteinSolver sampling failed" in ps_res.error_message
    assert ps_res.candidates == []

    # Success model outcome
    mpnn_res = result.model_results["proteinmpnn"]
    assert mpnn_res.status == "success"
    assert mpnn_res.num_candidates_generated == 1


def test_model_loading_failure_isolated():
    """A failure during load_model() is captured and subsequent models still run."""
    load_fail_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    load_fail_adapter.model_name = "esmif1"
    load_fail_adapter.is_loaded.return_value = False
    load_fail_adapter.is_compatible.return_value = True
    load_fail_adapter.load_model.side_effect = ModelLoadingError("Checkpoint weights corrupted")

    success_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    success_adapter.model_name = "proteinmpnn"
    success_adapter.is_loaded.return_value = True
    success_adapter.is_compatible.return_value = True
    success_adapter.generate_candidates.return_value = []

    adapters = {"esmif1": load_fail_adapter, "proteinmpnn": success_adapter}
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure()

    result = orchestrator.run(struct, selected_models=["esmif1", "proteinmpnn"])

    assert result.overall_status == "partial_success"
    assert result.failed_models == ["esmif1"]
    assert result.successful_models == ["proteinmpnn"]
    assert result.model_results["esmif1"].error_type == "ModelLoadingError"


def test_all_models_failing_results_in_failed_status():
    """When all selected models fail during execution, overall_status is 'failed'."""
    ps_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    ps_adapter.model_name = "proteinsolver"
    ps_adapter.is_loaded.return_value = True
    ps_adapter.is_compatible.return_value = True
    ps_adapter.generate_candidates.side_effect = RuntimeError("PS crashed")

    mpnn_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    mpnn_adapter.model_name = "proteinmpnn"
    mpnn_adapter.is_loaded.return_value = True
    mpnn_adapter.is_compatible.return_value = True
    mpnn_adapter.generate_candidates.side_effect = RuntimeError("MPNN crashed")

    adapters = {"proteinsolver": ps_adapter, "proteinmpnn": mpnn_adapter}
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure()

    result = orchestrator.run(struct, selected_models=["proteinsolver", "proteinmpnn"])

    assert result.overall_status == "failed"
    assert result.total_candidates_generated == 0
    assert len(result.failed_models) == 2
    assert result.successful_models == []


def test_unsupported_parameter_error_captured():
    """An UnsupportedParameterError raised by an adapter is cleanly recorded as 'failed'."""
    adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    adapter.model_name = "esmif1"
    adapter.is_loaded.return_value = True
    adapter.is_compatible.return_value = True
    adapter.generate_candidates.side_effect = UnsupportedParameterError(
        "ESM-IF1 does not support fixed_positions parameter."
    )

    orchestrator = UnifiedInverseFoldingOrchestrator(adapters={"esmif1": adapter})
    struct = _make_dummy_structure()

    result = orchestrator.run(struct, selected_models=["esmif1"], fixed_positions=[1, 2])

    assert result.overall_status == "failed"
    esm_res = result.model_results["esmif1"]
    assert esm_res.status == "failed"
    assert esm_res.error_type == "UnsupportedParameterError"
    assert "fixed_positions" in esm_res.error_message


def test_none_structure_raises_value_error():
    """Passing None for structure raises ValueError immediately."""
    orchestrator = UnifiedInverseFoldingOrchestrator()
    with pytest.raises(ValueError) as exc_info:
        orchestrator.run(structure=None)
    assert "valid ProcessedStructureResult" in str(exc_info.value)
