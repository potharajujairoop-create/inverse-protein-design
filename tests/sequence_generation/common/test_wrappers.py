"""Unit tests for lightweight model wrappers (ProteinSolver, ProteinMPNN, ESM-IF1)."""
import pytest
from unittest.mock import MagicMock
import torch

from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from sequence_generation.common.wrappers import (
    ProteinSolverWrapper,
    ProteinMPNNWrapper,
    ESMIF1Wrapper,
)
from sequence_generation.common.exceptions import (
    ModelCompatibilityError,
    UnsupportedParameterError,
    UnsupportedCapabilityError,
    DeviceNotAvailableError,
)


def _make_dummy_structure(
    ps_compat: bool = True,
    pmpnn_compat: bool = True,
    esm_compat: bool = True,
) -> ProcessedStructureResult:
    return ProcessedStructureResult(
        input_filename="test.pdb",
        structure_id="TEST",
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
        proteinsolver_compatible=ps_compat,
        proteinsolver_status=ModelCompatibilityStatus(compatible=ps_compat),
        proteinmpnn_compatible=pmpnn_compat,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=pmpnn_compat),
        esmif1_compatible=esm_compat,
        esmif1_status=ModelCompatibilityStatus(compatible=esm_compat),
    )


def _make_dummy_candidate(model_name: str, score: float) -> CandidateRecord:
    return CandidateRecord(
        candidate_id="cand_test123",
        sequence="ACDEFGHIKL",
        sequence_length=10,
        source_models=[model_name],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name=model_name,
                generation_type="ordinary",
                raw_score=score,
                timestamp="2026-11-05T00:00:00Z",
            )
        ],
        model_scores={model_name: score},
        validation_status="valid",
    )


# =========================================================================
# ProteinSolver Wrapper Tests
# =========================================================================

def test_proteinsolver_wrapper_lazy_loading():
    """Confirms ProteinSolver model is not loaded upon wrapper initialization."""
    mock_factory = MagicMock()
    wrapper = ProteinSolverWrapper(adapter_factory=mock_factory)

    assert wrapper.is_loaded() is False
    mock_factory.assert_not_called()

    # Explicit load_model
    wrapper.load_model("cpu")
    assert wrapper.is_loaded() is True
    mock_factory.assert_called_once()


def test_proteinsolver_wrapper_device_not_available():
    """Confirms CUDA request raises DeviceNotAvailableError when CUDA is unavailable."""
    if not torch.cuda.is_available():
        wrapper = ProteinSolverWrapper()
        with pytest.raises(DeviceNotAvailableError) as exc_info:
            wrapper.load_model("cuda")
        assert "CUDA is not available" in str(exc_info.value)


def test_proteinsolver_wrapper_incompatibility_raises():
    """Confirms incompatible structure raises ModelCompatibilityError."""
    struct = _make_dummy_structure(ps_compat=False)
    wrapper = ProteinSolverWrapper()
    with pytest.raises(ModelCompatibilityError):
        wrapper.generate_candidates(struct)


def test_proteinsolver_wrapper_generate_candidates_delegation():
    """Confirms parameter translation and delegation to underlying adapter."""
    mock_adapter = MagicMock()
    dummy_cand = _make_dummy_candidate("proteinsolver", 5.42)
    mock_adapter.generate_candidates.return_value = [dummy_cand]
    mock_factory = MagicMock(return_value=mock_adapter)

    wrapper = ProteinSolverWrapper(adapter_factory=mock_factory)
    struct = _make_dummy_structure()

    results = wrapper.generate_candidates(
        structure=struct,
        num_candidates=5,
        temperature=0.7,
        random_seed=999,
        fixed_positions=[0, 1],
        value_selection_strategy="map",
    )

    assert len(results) == 1
    assert results[0].model_scores["proteinsolver"] == 5.42
    assert wrapper.config.num_candidates == 5
    assert wrapper.config.temperature == 0.7
    assert wrapper.config.random_seed == 999
    assert wrapper.config.value_selection_strategy == "map"
    mock_adapter.generate_candidates.assert_called_once_with(
        structure_result=struct,
        fixed_positions=[0, 1],
    )


def test_proteinsolver_wrapper_scoring_unsupported():
    """Confirms score_sequence raises UnsupportedCapabilityError."""
    wrapper = ProteinSolverWrapper()
    struct = _make_dummy_structure()
    with pytest.raises(UnsupportedCapabilityError):
        wrapper.score_sequence(struct, "ACDEFGHIKL")


# =========================================================================
# ProteinMPNN Wrapper Tests
# =========================================================================

def test_proteinmpnn_wrapper_lazy_loading():
    """Confirms ProteinMPNN model is not loaded upon wrapper initialization."""
    mock_factory = MagicMock()
    wrapper = ProteinMPNNWrapper(adapter_factory=mock_factory)

    assert wrapper.is_loaded() is False
    mock_factory.assert_not_called()

    wrapper.load_model("cpu")
    assert wrapper.is_loaded() is True
    mock_factory.assert_called_once()


def test_proteinmpnn_wrapper_device_not_available():
    """Confirms CUDA request raises DeviceNotAvailableError when CUDA is unavailable."""
    if not torch.cuda.is_available():
        wrapper = ProteinMPNNWrapper()
        with pytest.raises(DeviceNotAvailableError):
            wrapper.load_model("cuda")


def test_proteinmpnn_wrapper_incompatibility_raises():
    """Confirms incompatible structure raises ModelCompatibilityError."""
    struct = _make_dummy_structure(pmpnn_compat=False)
    wrapper = ProteinMPNNWrapper()
    with pytest.raises(ModelCompatibilityError):
        wrapper.generate_candidates(struct)


def test_proteinmpnn_wrapper_generate_candidates_delegation():
    """Confirms translation of num_candidates to num_sequences and adapter delegation."""
    mock_adapter = MagicMock()
    dummy_cand = _make_dummy_candidate("proteinmpnn", 1.45)
    mock_adapter.generate_candidates.return_value = [dummy_cand]
    mock_factory = MagicMock(return_value=mock_adapter)

    wrapper = ProteinMPNNWrapper(adapter_factory=mock_factory)
    struct = _make_dummy_structure()

    results = wrapper.generate_candidates(
        structure=struct,
        num_candidates=7,
        temperature=0.5,
        random_seed=432,
        fixed_positions=[2, 3],
        sampling_strategy="map",
    )

    assert len(results) == 1
    assert results[0].model_scores["proteinmpnn"] == 1.45
    # Confirms translation to num_sequences
    assert wrapper.config.num_sequences == 7
    assert wrapper.config.temperature == 0.5
    assert wrapper.config.random_seed == 432
    assert wrapper.config.sampling_strategy == "map"
    mock_adapter.generate_candidates.assert_called_once_with(
        structure_result=struct,
        fixed_positions=[2, 3],
    )


def test_proteinmpnn_wrapper_scoring_unsupported():
    """Confirms score_sequence raises UnsupportedCapabilityError."""
    wrapper = ProteinMPNNWrapper()
    struct = _make_dummy_structure()
    with pytest.raises(UnsupportedCapabilityError):
        wrapper.score_sequence(struct, "ACDEFGHIKL")


# =========================================================================
# ESM-IF1 Wrapper Tests
# =========================================================================

def test_esmif1_wrapper_lazy_loading():
    """Confirms ESM-IF1 1.7 GB checkpoint is deferred until explicitly requested."""
    mock_factory = MagicMock()
    wrapper = ESMIF1Wrapper(adapter_factory=mock_factory)

    assert wrapper.is_loaded() is False
    mock_factory.assert_not_called()

    wrapper.load_model("cpu")
    assert wrapper.is_loaded() is True
    mock_factory.assert_called_once()


def test_esmif1_wrapper_device_not_available():
    """Confirms CUDA request raises DeviceNotAvailableError when CUDA is unavailable."""
    if not torch.cuda.is_available():
        wrapper = ESMIF1Wrapper()
        with pytest.raises(DeviceNotAvailableError):
            wrapper.load_model("cuda")


def test_esmif1_wrapper_incompatibility_raises():
    """Confirms incompatible structure raises ModelCompatibilityError."""
    struct = _make_dummy_structure(esm_compat=False)
    wrapper = ESMIF1Wrapper()
    with pytest.raises(ModelCompatibilityError):
        wrapper.generate_candidates(struct)


def test_esmif1_wrapper_rejects_fixed_positions():
    """Confirms non-empty fixed_positions raises UnsupportedParameterError."""
    struct = _make_dummy_structure()
    wrapper = ESMIF1Wrapper()
    with pytest.raises(UnsupportedParameterError) as exc_info:
        wrapper.generate_candidates(struct, fixed_positions=[0, 1])
    assert "does not support fixed-position constraints" in str(exc_info.value)


def test_esmif1_wrapper_accepts_empty_or_none_fixed_positions():
    """Confirms fixed_positions=None or [] is accepted without error."""
    mock_adapter = MagicMock()
    mock_adapter.generate_candidates.return_value = [_make_dummy_candidate("esmif1", -1.65)]
    wrapper = ESMIF1Wrapper(adapter_factory=lambda cfg: mock_adapter)
    struct = _make_dummy_structure()

    res1 = wrapper.generate_candidates(struct, fixed_positions=None)
    assert len(res1) == 1
    res2 = wrapper.generate_candidates(struct, fixed_positions=[])
    assert len(res2) == 1


def test_esmif1_wrapper_generate_candidates_delegation():
    """Confirms translation of num_candidates to num_sequences and adapter delegation."""
    mock_adapter = MagicMock()
    dummy_cand = _make_dummy_candidate("esmif1", -1.54)
    mock_adapter.generate_candidates.return_value = [dummy_cand]
    wrapper = ESMIF1Wrapper(adapter_factory=lambda cfg: mock_adapter)
    struct = _make_dummy_structure()

    results = wrapper.generate_candidates(
        structure=struct,
        num_candidates=3,
        temperature=0.9,
        random_seed=777,
        enable_span_masking=True,
    )

    assert len(results) == 1
    assert results[0].model_scores["esmif1"] == -1.54
    assert wrapper.config.num_sequences == 3
    assert wrapper.config.temperature == 0.9
    assert wrapper.config.random_seed == 777
    assert wrapper.config.enable_span_masking is True
    mock_adapter.generate_candidates.assert_called_with(structure_result=struct)


def test_esmif1_wrapper_score_sequence_supported():
    """Confirms score_sequence delegates to underlying adapter and returns ScoringResult."""
    mock_adapter = MagicMock()
    mock_adapter.score_sequence.return_value = (-1.7349, -1.7349, 5.6685)
    wrapper = ESMIF1Wrapper(adapter_factory=lambda cfg: mock_adapter)
    struct = _make_dummy_structure()

    res = wrapper.score_sequence(struct, "ACDEFGHIKL")

    assert res.sequence == "ACDEFGHIKL"
    assert res.model_name == "esmif1"
    assert res.primary_score == -1.7349
    assert res.scores["perplexity"] == 5.6685
    mock_adapter.score_sequence.assert_called_once_with(struct, "ACDEFGHIKL")
