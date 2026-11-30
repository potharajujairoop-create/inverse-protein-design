"""Unit tests for sequential execution, parameter passing, and candidate provenance in the orchestrator."""
import pytest
from unittest.mock import MagicMock

from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator
from orchestration.models import OrchestrationConfig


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


def test_sequential_execution_order_preserved():
    """Models are executed strictly sequentially in the exact requested order."""
    call_order = []

    def make_adapter(name: str):
        adapter = MagicMock(spec=BaseInverseFoldingAdapter)
        adapter.model_name = name
        adapter.is_loaded.return_value = True
        adapter.is_compatible.return_value = True

        def gen(*args, **kwargs):
            call_order.append(name)
            return [
                CandidateRecord(
                    candidate_id=f"{name}_0",
                    sequence="ACDEFGHIKL",
                    sequence_length=10,
                    source_models=[name],
                    generation_types=["ordinary"],
                )
            ]

        adapter.generate_candidates.side_effect = gen
        return adapter

    requested_order = ["esmif1", "proteinsolver", "proteinmpnn"]
    adapters = {m: make_adapter(m) for m in requested_order}
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)

    struct = _make_dummy_structure()
    result = orchestrator.run(struct, selected_models=requested_order)

    assert call_order == requested_order
    assert result.selected_models == requested_order
    assert list(result.model_results.keys()) == requested_order


def test_parameter_forwarding():
    """Execution parameters (num_candidates, temp, seed, fixed_positions) are passed to adapters."""
    adapters = {}
    for name in ["proteinsolver", "proteinmpnn"]:
        a = MagicMock(spec=BaseInverseFoldingAdapter)
        a.model_name = name
        a.is_loaded.return_value = True
        a.is_compatible.return_value = True
        a.generate_candidates.return_value = []
        adapters[name] = a

    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure()

    orchestrator.run(
        struct,
        selected_models=["proteinsolver", "proteinmpnn"],
        num_candidates=5,
        temperature=0.7,
        random_seed=1234,
        fixed_positions=[0, 1],
    )

    for name in ["proteinsolver", "proteinmpnn"]:
        adapters[name].generate_candidates.assert_called_once_with(
            structure=struct,
            num_candidates=5,
            temperature=0.7,
            random_seed=1234,
            fixed_positions=[0, 1],
        )


def test_model_specific_options_forwarding():
    """Model-specific options in model_options are forwarded only to the matching model."""
    ps_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    ps_adapter.model_name = "proteinsolver"
    ps_adapter.is_loaded.return_value = True
    ps_adapter.is_compatible.return_value = True
    ps_adapter.generate_candidates.return_value = []

    pmpnn_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    pmpnn_adapter.model_name = "proteinmpnn"
    pmpnn_adapter.is_loaded.return_value = True
    pmpnn_adapter.is_compatible.return_value = True
    pmpnn_adapter.generate_candidates.return_value = []

    adapters = {"proteinsolver": ps_adapter, "proteinmpnn": pmpnn_adapter}
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure()

    orchestrator.run(
        struct,
        selected_models=["proteinsolver", "proteinmpnn"],
        model_options={
            "proteinmpnn": {"ca_only": False, "save_score": 1},
        },
    )

    # ProteinMPNN received extra options
    pmpnn_adapter.generate_candidates.assert_called_once_with(
        structure=struct,
        num_candidates=10,
        temperature=1.0,
        random_seed=42,
        fixed_positions=None,
        ca_only=False,
        save_score=1,
    )

    # ProteinSolver did not receive ProteinMPNN options
    ps_adapter.generate_candidates.assert_called_once_with(
        structure=struct,
        num_candidates=10,
        temperature=1.0,
        random_seed=42,
        fixed_positions=None,
    )


def test_candidate_provenance_and_no_deduplication():
    """
    Candidate records retain their per-model provenance and scores.
    Identical sequences across models are NOT merged or deduplicated in Phase 3D.3.
    """
    same_seq = "ACDEFGHIKL"

    ps_cand = CandidateRecord(
        candidate_id="ps_candidate_1",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinsolver"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinsolver",
                generation_type="ordinary",
                raw_score=2.34,
                timestamp="2026-11-05T12:00:00Z",
            )
        ],
        model_scores={"proteinsolver": 2.34},
    )

    pmpnn_cand = CandidateRecord(
        candidate_id="pmpnn_candidate_1",
        sequence=same_seq,
        sequence_length=10,
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinmpnn",
                generation_type="ordinary",
                raw_score=1.12,
                timestamp="2026-11-05T12:00:05Z",
            )
        ],
        model_scores={"proteinmpnn": 1.12},
    )

    ps_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    ps_adapter.model_name = "proteinsolver"
    ps_adapter.is_loaded.return_value = True
    ps_adapter.is_compatible.return_value = True
    ps_adapter.generate_candidates.return_value = [ps_cand]

    pmpnn_adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    pmpnn_adapter.model_name = "proteinmpnn"
    pmpnn_adapter.is_loaded.return_value = True
    pmpnn_adapter.is_compatible.return_value = True
    pmpnn_adapter.generate_candidates.return_value = [pmpnn_cand]

    adapters = {"proteinsolver": ps_adapter, "proteinmpnn": pmpnn_adapter}
    orchestrator = UnifiedInverseFoldingOrchestrator(adapters=adapters)
    struct = _make_dummy_structure()

    result = orchestrator.run(struct, selected_models=["proteinsolver", "proteinmpnn"])

    # Both models succeeded
    assert result.overall_status == "success"
    assert result.total_candidates_generated == 2

    # Separate candidates in model results
    assert len(result.model_results["proteinsolver"].candidates) == 1
    assert result.model_results["proteinsolver"].candidates[0].candidate_id == "ps_candidate_1"
    assert result.model_results["proteinsolver"].candidates[0].model_scores == {"proteinsolver": 2.34}

    assert len(result.model_results["proteinmpnn"].candidates) == 1
    assert result.model_results["proteinmpnn"].candidates[0].candidate_id == "pmpnn_candidate_1"
    assert result.model_results["proteinmpnn"].candidates[0].model_scores == {"proteinmpnn": 1.12}

    # all_candidates contains both unmerged
    assert len(result.all_candidates) == 2
    assert result.all_candidates[0].source_models == ["proteinsolver"]
    assert result.all_candidates[1].source_models == ["proteinmpnn"]


def test_orchestration_config_object_support():
    """Orchestrator correctly uses parameters provided via OrchestrationConfig."""
    adapter = MagicMock(spec=BaseInverseFoldingAdapter)
    adapter.model_name = "proteinsolver"
    adapter.is_loaded.return_value = True
    adapter.is_compatible.return_value = True
    adapter.generate_candidates.return_value = []

    orchestrator = UnifiedInverseFoldingOrchestrator(adapters={"proteinsolver": adapter})
    struct = _make_dummy_structure()

    cfg = OrchestrationConfig(
        num_candidates_per_model=7,
        temperature=0.8,
        random_seed=999,
        fixed_positions=[2, 3],
    )
    result = orchestrator.run(struct, selected_models=["proteinsolver"], config=cfg)

    adapter.generate_candidates.assert_called_once_with(
        structure=struct,
        num_candidates=7,
        temperature=0.8,
        random_seed=999,
        fixed_positions=[2, 3],
    )
    assert result.generation_config["num_candidates_per_model"] == 7
    assert result.generation_config["temperature"] == 0.8
