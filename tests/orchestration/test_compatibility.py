"""Unit tests for backbone compatibility handling in the unified orchestrator."""
import pytest
from unittest.mock import MagicMock

from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from backend.schemas.candidate import CandidateRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.capabilities import ModelCapabilities
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator


def _create_mock_adapter(model_name: str, compatible: bool = True, num_seqs: int = 2) -> MagicMock:
    """Creates a mock BaseInverseFoldingAdapter."""
    adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    adapter.model_name = model_name
    adapter.is_loaded.return_value = False
    adapter.is_compatible.return_value = compatible
    
    caps = MagicMock(spec=ModelCapabilities)
    caps.supports_scoring = True
    caps.supports_fixed_positions = True
    adapter.capabilities = caps

    def _generate(*args, **kwargs):
        return [
            CandidateRecord(
                candidate_id=f"{model_name}_{i}",
                sequence="ACDEFGHIKL",
                sequence_length=10,
                source_models=[model_name],
                generation_types=["ordinary"],
            )
            for i in range(num_seqs)
        ]

    adapter.generate_candidates.side_effect = _generate
    return adapter


def _make_dummy_structure(has_full_backbone: bool = True) -> ProcessedStructureResult:
    coords = {"CA": [[1.0, 1.0, 1.0]] * 10}
    if has_full_backbone:
        coords["N"] = [[0.0, 0.0, 0.0]] * 10
        coords["C"] = [[2.0, 2.0, 2.0]] * 10
        coords["O"] = [[3.0, 3.0, 3.0]] * 10

    return ProcessedStructureResult(
        input_filename="test.pdb",
        structure_id="TEST_STRUCT",
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence="ACDEFGHIKL",
        sequence_length=10,
        backbone_coordinates=coords,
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
        proteinmpnn_compatible=has_full_backbone,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=has_full_backbone),
        esmif1_compatible=has_full_backbone,
        esmif1_status=ModelCompatibilityStatus(compatible=has_full_backbone),
    )


def test_all_models_compatible():
    """When all models are compatible, all execute and overall_status is 'success'."""
    adapters = {
        "proteinsolver": _create_mock_adapter("proteinsolver", compatible=True),
        "proteinmpnn": _create_mock_adapter("proteinmpnn", compatible=True),
        "esmif1": _create_mock_adapter("esmif1", compatible=True),
    }
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure(has_full_backbone=True)

    result = orchestrator.run(struct)

    assert result.overall_status == "success"
    assert len(result.model_results) == 3
    for model_name, m_res in result.model_results.items():
        assert m_res.status == "success"
        assert m_res.is_compatible is True
        assert m_res.num_candidates_generated == 2
        adapters[model_name].load_model.assert_called_once()
        adapters[model_name].generate_candidates.assert_called_once()


def test_mixed_compatibility_partial_success():
    """Incompatible models are skipped without loading, resulting in 'partial_success'."""
    ps_mock = _create_mock_adapter("proteinsolver", compatible=True)
    pmpnn_mock = _create_mock_adapter("proteinmpnn", compatible=False)
    esm_mock = _create_mock_adapter("esmif1", compatible=False)

    adapters = {
        "proteinsolver": ps_mock,
        "proteinmpnn": pmpnn_mock,
        "esmif1": esm_mock,
    }
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure(has_full_backbone=False)

    result = orchestrator.run(struct)

    assert result.overall_status == "partial_success"
    assert result.successful_models == ["proteinsolver"]
    assert set(result.incompatible_models) == {"proteinmpnn", "esmif1"}
    assert result.failed_models == []

    # ProteinSolver executed
    assert result.model_results["proteinsolver"].status == "success"
    assert result.model_results["proteinsolver"].num_candidates_generated == 2
    ps_mock.load_model.assert_called_once()
    ps_mock.generate_candidates.assert_called_once()

    # Incompatible models were NEVER loaded and NEVER generated
    for name in ["proteinmpnn", "esmif1"]:
        res = result.model_results[name]
        assert res.status == "incompatible"
        assert res.is_compatible is False
        assert res.num_candidates_generated == 0
        assert res.candidates == []
        assert res.model_loaded is False
        assert "incompatible" in res.compatibility_details.lower()
        adapters[name].load_model.assert_not_called()
        adapters[name].generate_candidates.assert_not_called()


def test_all_models_incompatible_failed():
    """When all models reject the structure, overall_status is 'failed'."""
    adapters = {
        "proteinsolver": _create_mock_adapter("proteinsolver", compatible=False),
        "proteinmpnn": _create_mock_adapter("proteinmpnn", compatible=False),
        "esmif1": _create_mock_adapter("esmif1", compatible=False),
    }
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure(has_full_backbone=False)

    result = orchestrator.run(struct)

    assert result.overall_status == "failed"
    assert result.total_candidates_generated == 0
    assert result.successful_models == []
    assert len(result.incompatible_models) == 3
    for name, adapter in adapters.items():
        adapter.load_model.assert_not_called()
        adapter.generate_candidates.assert_not_called()
