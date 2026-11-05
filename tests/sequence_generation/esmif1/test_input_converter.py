"""Unit tests for ESMIF1InputConverter verifying coordinate extraction and masking."""

import math
import pytest

from input_processing.models import (
    ProcessedStructureResult,
    ResidueMapping,
    ModelCompatibilityStatus,
)
from sequence_generation.esmif1.input_converter import ESMIF1InputConverter
from sequence_generation.esmif1.exceptions import InputConversionError


def _create_mock_structure_result(
    sequence: str = "ACD",
    coords_dict=None,
) -> ProcessedStructureResult:
    """Helper creating a valid ProcessedStructureResult for testing."""
    L = len(sequence)
    if coords_dict is None:
        coords_dict = {
            "N": [[1.0, 2.0, 3.0] for _ in range(L)],
            "CA": [[2.0, 3.0, 4.0] for _ in range(L)],
            "C": [[3.0, 4.0, 5.0] for _ in range(L)],
            "O": [[4.0, 5.0, 6.0] for _ in range(L)],  # Oxygen should be dropped
        }

    mappings = [
        ResidueMapping(
            sequence_index=i,
            pdb_resseq=i + 1,
            pdb_icode=" ",
            amino_acid_1=sequence[i],
            amino_acid_3="ALA",
            is_standard=True,
            has_complete_backbone=True,
            missing_atoms=[],
        )
        for i in range(L)
    ]

    status = ModelCompatibilityStatus(compatible=True, issues=[])

    return ProcessedStructureResult(
        input_filename="test.pdb",
        structure_id="TEST_STRUCT",
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence=sequence,
        sequence_length=L,
        backbone_coordinates=coords_dict,
        residue_mappings=mappings,
        validation_status="PASSED",
        proteinsolver_compatible=True,
        proteinsolver_status=status,
        proteinmpnn_compatible=True,
        proteinmpnn_status=status,
        esmif1_compatible=True,
        esmif1_status=status,
    )


def test_convert_valid_structure_e2e():
    """Verify standard [L, 4, 3] to [L, 3, 3] conversion and atom ordering."""
    struct = _create_mock_structure_result(sequence="ACDEF")
    inputs = ESMIF1InputConverter.convert_structure(struct)

    assert inputs.sequence_length == 5
    assert inputs.sequence == "ACDEF"
    assert inputs.structure_id == "TEST_STRUCT"
    assert inputs.chain_id == "A"
    assert len(inputs.coords) == 5

    # Check that each residue has shape (3, 3) for N, CA, C
    for i, res_coords in enumerate(inputs.coords):
        assert len(res_coords) == 3, "Expected 3 atoms (N, CA, C)"
        assert res_coords[0] == [1.0, 2.0, 3.0], "N coordinate mismatch"
        assert res_coords[1] == [2.0, 3.0, 4.0], "CA coordinate mismatch"
        assert res_coords[2] == [3.0, 4.0, 5.0], "C coordinate mismatch"
        # Atom O [4.0, 5.0, 6.0] is discarded

    assert all(inputs.coord_mask)
    assert len(inputs.masked_positions) == 0
    assert len(inputs.residue_mappings) == 5


def test_convert_missing_residue_raises_when_span_masking_disabled():
    """Verify completely missing residue raises InputConversionError when span masking is disabled."""
    coords = {
        "N": [[1.0, 2.0, 3.0], None, [1.0, 2.0, 3.0]],
        "CA": [[2.0, 3.0, 4.0], None, [2.0, 3.0, 4.0]],
        "C": [[3.0, 4.0, 5.0], None, [3.0, 4.0, 5.0]],
        "O": [[4.0, 5.0, 6.0], None, [4.0, 5.0, 6.0]],
    }
    struct = _create_mock_structure_result(sequence="ACD", coords_dict=coords)

    with pytest.raises(InputConversionError, match="Missing complete backbone coordinates"):
        ESMIF1InputConverter.convert_structure(struct, enable_span_masking=False)


def test_convert_missing_residue_sets_inf_when_span_masking_enabled():
    """Verify completely missing residue is assigned infinity coordinates when span masking is enabled."""
    coords = {
        "N": [[1.0, 2.0, 3.0], None, [1.0, 2.0, 3.0]],
        "CA": [[2.0, 3.0, 4.0], None, [2.0, 3.0, 4.0]],
        "C": [[3.0, 4.0, 5.0], None, [3.0, 4.0, 5.0]],
        "O": [[4.0, 5.0, 6.0], None, [4.0, 5.0, 6.0]],
    }
    struct = _create_mock_structure_result(sequence="ACD", coords_dict=coords)

    inputs = ESMIF1InputConverter.convert_structure(struct, enable_span_masking=True)
    assert inputs.sequence_length == 3
    assert inputs.coord_mask == [True, False, True]
    assert inputs.masked_positions == [1]

    # Check masked residue 1 has infinity across all atoms
    masked_res = inputs.coords[1]
    for atom_c in masked_res:
        assert all(math.isinf(v) for v in atom_c)


def test_convert_multiple_masked_residues_when_span_masking_enabled():
    """Verify multiple non-contiguous missing residues are all masked to infinity."""
    # 5 residues: indices 1 and 3 are missing
    coords = {
        "N": [[1.0, 2.0, 3.0], None, [1.0, 2.0, 3.0], None, [1.0, 2.0, 3.0]],
        "CA": [[2.0, 3.0, 4.0], None, [2.0, 3.0, 4.0], None, [2.0, 3.0, 4.0]],
        "C": [[3.0, 4.0, 5.0], None, [3.0, 4.0, 5.0], None, [3.0, 4.0, 5.0]],
        "O": [[4.0, 5.0, 6.0], None, [4.0, 5.0, 6.0], None, [4.0, 5.0, 6.0]],
    }
    struct = _create_mock_structure_result(sequence="ACDEF", coords_dict=coords)

    inputs = ESMIF1InputConverter.convert_structure(struct, enable_span_masking=True)
    assert inputs.sequence_length == 5
    assert inputs.coord_mask == [True, False, True, False, True]
    assert inputs.masked_positions == [1, 3]

    for idx in [1, 3]:
        for atom in inputs.coords[idx]:
            assert all(math.isinf(v) for v in atom)


def test_convert_all_residues_masked_when_span_masking_enabled():
    """Verify behavior when 100% of residues are missing and span masking is enabled."""
    coords = {
        "N": [None, None, None],
        "CA": [None, None, None],
        "C": [None, None, None],
        "O": [None, None, None],
    }
    struct = _create_mock_structure_result(sequence="ACD", coords_dict=coords)

    inputs = ESMIF1InputConverter.convert_structure(struct, enable_span_masking=True)
    assert inputs.sequence_length == 3
    assert inputs.coord_mask == [False, False, False]
    assert inputs.masked_positions == [0, 1, 2]

    for res in inputs.coords:
        for atom in res:
            assert all(math.isinf(v) for v in atom)


def test_convert_partial_missing_atom_raises():
    """Verify missing individual atom within residue raises InputConversionError."""
    # Residue 1 has N and C, but missing CA
    coords = {
        "N": [[1.0, 2.0, 3.0], [1.0, 2.0, 3.0], [1.0, 2.0, 3.0]],
        "CA": [[2.0, 3.0, 4.0], None, [2.0, 3.0, 4.0]],
        "C": [[3.0, 4.0, 5.0], [3.0, 4.0, 5.0], [3.0, 4.0, 5.0]],
        "O": [[4.0, 5.0, 6.0], [4.0, 5.0, 6.0], [4.0, 5.0, 6.0]],
    }
    struct = _create_mock_structure_result(sequence="ACD", coords_dict=coords)

    with pytest.raises(InputConversionError, match="partial backbone atoms missing"):
        ESMIF1InputConverter.convert_structure(struct, enable_span_masking=True)


def test_convert_nan_coordinate_raises():
    """Verify NaN coordinate values are strictly rejected."""
    coords = {
        "N": [[1.0, 2.0, 3.0], [float("nan"), 2.0, 3.0]],
        "CA": [[2.0, 3.0, 4.0], [2.0, 3.0, 4.0]],
        "C": [[3.0, 4.0, 5.0], [3.0, 4.0, 5.0]],
        "O": [[4.0, 5.0, 6.0], [4.0, 5.0, 6.0]],
    }
    struct = _create_mock_structure_result(sequence="AC", coords_dict=coords)

    with pytest.raises(InputConversionError, match="Non-finite NaN coordinate detected"):
        ESMIF1InputConverter.convert_structure(struct, enable_span_masking=True)


def test_convert_missing_required_atom_key_raises():
    """Verify error if N, CA, or C dictionary keys are absent."""
    coords = {
        "N": [[1.0, 2.0, 3.0]],
        "CA": [[2.0, 3.0, 4.0]],
        # "C" is missing
    }
    struct = _create_mock_structure_result(sequence="A", coords_dict=coords)

    with pytest.raises(InputConversionError, match="Required backbone atom 'C' is missing"):
        ESMIF1InputConverter.convert_structure(struct)


def test_convert_empty_sequence_raises():
    """Verify error on empty input sequence."""
    struct = _create_mock_structure_result(sequence="", coords_dict={"N": [], "CA": [], "C": [], "O": []})
    with pytest.raises(InputConversionError, match="empty amino acid sequence"):
        ESMIF1InputConverter.convert_structure(struct)
