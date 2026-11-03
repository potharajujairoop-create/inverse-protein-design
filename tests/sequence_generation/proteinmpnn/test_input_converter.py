"""Unit tests for ProteinMPNN input converter and coordinate safety verification."""

import pytest
import math
from pathlib import Path

from input_processing.preprocessing import process_target_pdb
from input_processing.models import ProcessedStructureResult, ModelCompatibilityStatus, ResidueMapping
from sequence_generation.proteinmpnn.input_converter import ProteinMPNNInputConverter
from sequence_generation.proteinmpnn.exceptions import InputConversionError

SAMPLE_PDB_PATH = Path("sample_data/1L2Y.pdb")


def test_convert_valid_structure_e2e():
    """Verifies end-to-end conversion of a validated structure into ProteinMPNN tensors."""
    assert SAMPLE_PDB_PATH.exists()
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")

    tensors = ProteinMPNNInputConverter.convert_structure(structure_result)

    assert tensors.structure_id == "1L2Y"
    assert tensors.chain_id == "A"
    assert tensors.sequence_length == 20
    assert len(tensors.X) == 20
    assert len(tensors.S) == 20
    assert len(tensors.mask) == 20
    assert len(tensors.chain_M) == 20
    assert len(tensors.residue_idx) == 20
    assert len(tensors.chain_encoding_all) == 20

    # Verify atom dimensions [N, CA, C, O]
    for res_atoms in tensors.X:
        assert len(res_atoms) == 4
        for atom_coord in res_atoms:
            assert len(atom_coord) == 3

    # All residues in 1L2Y have complete backbone
    assert all(m == 1.0 for m in tensors.mask)
    assert all(cm == 1.0 for cm in tensors.chain_M)
    assert all(ce == 1 for ce in tensors.chain_encoding_all)


def test_convert_with_fixed_positions():
    """Verifies that fixed residue positions receive chain_M = 0.0."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")

    tensors = ProteinMPNNInputConverter.convert_structure(
        structure_result=structure_result,
        fixed_positions=[0, 5, 10]
    )

    assert tensors.chain_M[0] == 0.0
    assert tensors.chain_M[5] == 0.0
    assert tensors.chain_M[10] == 0.0
    assert tensors.chain_M[1] == 1.0
    assert tensors.chain_M[4] == 1.0


def test_convert_with_chain_break_offset():
    """Verifies that chain breaks inject a +100 gap offset into residue_idx."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    # Simulate a chain break between residue 9 and 10
    structure_result.chain_breaks = [10]

    tensors = ProteinMPNNInputConverter.convert_structure(structure_result)

    assert tensors.residue_idx[9] == 10
    assert tensors.residue_idx[10] >= 111  # 11 + 100


def test_convert_missing_n_raises():
    """Verifies that missing N atom coordinate raises InputConversionError."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    structure_result.backbone_coordinates["N"][2] = None

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(structure_result)
    assert "missing 'N' backbone coordinate" in str(exc_info.value)
    assert exc_info.value.details["atom"] == "N"
    assert exc_info.value.details["sequence_index"] == 2


def test_convert_missing_ca_raises():
    """Verifies that missing Cα atom coordinate raises InputConversionError."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    structure_result.backbone_coordinates["CA"][4] = None

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(structure_result)
    assert "missing 'CA' backbone coordinate" in str(exc_info.value)
    assert exc_info.value.details["atom"] == "CA"
    assert exc_info.value.details["sequence_index"] == 4


def test_convert_missing_c_raises():
    """Verifies that missing C atom coordinate raises InputConversionError."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    structure_result.backbone_coordinates["C"][1] = None

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(structure_result)
    assert "missing 'C' backbone coordinate" in str(exc_info.value)
    assert exc_info.value.details["atom"] == "C"
    assert exc_info.value.details["sequence_index"] == 1


def test_convert_missing_o_raises():
    """Verifies that missing O atom coordinate raises InputConversionError."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    structure_result.backbone_coordinates["O"][3] = None

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(structure_result)
    assert "missing 'O' backbone coordinate" in str(exc_info.value)
    assert exc_info.value.details["atom"] == "O"
    assert exc_info.value.details["sequence_index"] == 3


def test_convert_nan_coordinate_raises():
    """Verifies that NaN coordinate values are strictly rejected."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    structure_result.backbone_coordinates["CA"][0] = [float("nan"), 1.0, 2.0]

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(structure_result)
    assert "non-finite or invalid" in str(exc_info.value)
    assert exc_info.value.details["atom"] == "CA"


def test_convert_inf_coordinate_raises():
    """Verifies that infinite coordinate values are strictly rejected."""
    structure_result = process_target_pdb(str(SAMPLE_PDB_PATH), selected_chain_id="A")
    structure_result.backbone_coordinates["N"][5] = [float("inf"), 0.0, 0.0]

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(structure_result)
    assert "non-finite or invalid" in str(exc_info.value)
    assert exc_info.value.details["atom"] == "N"


def test_convert_empty_structure_raises():
    """Verifies that structures with zero residues raise InputConversionError."""
    empty_result = ProcessedStructureResult(
        input_filename="empty.pdb",
        structure_id="EMPTY",
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence="",
        sequence_length=0,
        backbone_coordinates={"N": [], "CA": [], "C": [], "O": []},
        residue_mappings=[],
        validation_status="FAILED",
        proteinsolver_compatible=False,
        proteinsolver_status=ModelCompatibilityStatus(compatible=False, issues=["Empty"]),
        proteinmpnn_compatible=False,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=False, issues=["Empty"]),
        esmif1_compatible=False,
        esmif1_status=ModelCompatibilityStatus(compatible=False, issues=["Empty"]),
    )

    with pytest.raises(InputConversionError) as exc_info:
        ProteinMPNNInputConverter.convert_structure(empty_result)
    assert "sequence_length <= 0" in str(exc_info.value)
