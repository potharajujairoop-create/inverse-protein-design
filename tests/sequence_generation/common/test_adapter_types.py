"""Unit tests for shared adapter request and response data types."""
import pytest
from pydantic import ValidationError

from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from sequence_generation.common.adapter_types import (
    GenerationRequest,
    ScoringRequest,
    ScoringResult,
)


def _make_sample_structure() -> ProcessedStructureResult:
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
        proteinsolver_compatible=True,
        proteinsolver_status=ModelCompatibilityStatus(compatible=True),
        proteinmpnn_compatible=True,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=True),
        esmif1_compatible=True,
        esmif1_status=ModelCompatibilityStatus(compatible=True),
    )


def test_generation_request_valid():
    """Tests creating a valid GenerationRequest."""
    struct = _make_sample_structure()
    req = GenerationRequest(
        structure=struct,
        num_candidates=5,
        temperature=0.8,
        random_seed=123,
        fixed_positions=[0, 1],
        model_options={"cutoff_distance": 10.0},
    )
    assert req.num_candidates == 5
    assert req.temperature == 0.8
    assert req.random_seed == 123
    assert req.fixed_positions == [0, 1]
    assert req.model_options == {"cutoff_distance": 10.0}


def test_generation_request_bounds_validation():
    """Tests invalid candidate count and temperature bounds."""
    struct = _make_sample_structure()
    with pytest.raises(ValidationError):
        GenerationRequest(structure=struct, num_candidates=0)

    with pytest.raises(ValidationError):
        GenerationRequest(structure=struct, num_candidates=101)

    with pytest.raises(ValidationError):
        GenerationRequest(structure=struct, temperature=0.0)

    with pytest.raises(ValidationError):
        GenerationRequest(structure=struct, temperature=10.0)


def test_scoring_result_structure():
    """Tests structure of ScoringResult."""
    res = ScoringResult(
        sequence="ACDEFGHIKL",
        model_name="esmif1",
        primary_score=-1.54,
        scores={"ll_fullseq": -1.54, "ll_withcoord": -1.54, "perplexity": 4.66},
        metadata={"mode": "withcoord"},
    )
    assert res.sequence == "ACDEFGHIKL"
    assert res.model_name == "esmif1"
    assert res.primary_score == -1.54
    assert res.scores["perplexity"] == 4.66
