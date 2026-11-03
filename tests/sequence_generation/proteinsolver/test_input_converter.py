"""Unit tests for ProteinSolver input converter and contact graph construction."""

import pytest
from input_processing.models import (
    ProcessedStructureResult,
    ModelCompatibilityStatus,
    ResidueMapping,
)
from sequence_generation.proteinsolver.input_converter import ProteinSolverInputConverter
from sequence_generation.proteinsolver.exceptions import InputConversionError
from sequence_generation.proteinsolver.models import (
    MASK_TOKEN_INDEX,
    AMINO_ACID_TO_IDX,
)


def _create_mock_structure_result(
    ca_coords: list,
    compatible: bool = True,
    issues: list = None
) -> ProcessedStructureResult:
    L = len(ca_coords)
    mappings = [
        ResidueMapping(
            sequence_index=i,
            pdb_resseq=i + 1,
            pdb_icode=" ",
            amino_acid_1="A",
            amino_acid_3="ALA",
            is_standard=True,
            has_complete_backbone=True,
            missing_atoms=[]
        )
        for i in range(L)
    ]
    return ProcessedStructureResult(
        input_filename="test.pdb",
        structure_id="test_struct",
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence="A" * L,
        sequence_length=L,
        backbone_coordinates={"CA": ca_coords},
        residue_mappings=mappings,
        missing_atoms={},
        missing_residues=[],
        chain_breaks=[],
        validation_errors=[] if compatible else ["Error"],
        validation_warnings=[],
        informational_messages=[],
        validation_status="PASSED" if compatible else "FAILED",
        proteinsolver_compatible=compatible,
        proteinsolver_status=ModelCompatibilityStatus(compatible=compatible, issues=issues or []),
        proteinmpnn_compatible=compatible,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=compatible, issues=[]),
        esmif1_compatible=compatible,
        esmif1_status=ModelCompatibilityStatus(compatible=compatible, issues=[]),
    )


def test_contact_graph_conversion_success():
    # 3 residues in a line: dist(0, 1) = 4.0 A, dist(1, 2) = 4.0 A, dist(0, 2) = 8.0 A
    ca_coords = [
        [0.0, 0.0, 0.0],
        [4.0, 0.0, 0.0],
        [8.0, 0.0, 0.0],
    ]
    struct = _create_mock_structure_result(ca_coords)
    graph = ProteinSolverInputConverter.convert_structure(struct, cutoff_distance=5.0)

    assert graph.num_nodes == 3
    assert graph.structure_id == "test_struct"
    assert graph.chain_id == "A"
    assert graph.cutoff_distance == 5.0
    # With cutoff 5.0: edges are (0, 1), (1, 0), (1, 2), (2, 1) -> 4 directed edges
    assert len(graph.edge_distances) == 4
    assert all(d <= 5.0 for d in graph.edge_distances)
    # Check 2D edge_attr: [norm_cart_dist, norm_seq_dist]
    assert len(graph.edge_attr) == 4
    assert all(len(attr) == 2 for attr in graph.edge_attr)
    # For edge (0, 1) with d=4.0:
    # norm_cart = (4.0 - 6.0) / 12.0 = -0.166667
    # norm_seq = (1 - 0) / 68.1319 = 0.014677
    assert pytest.approx(graph.edge_attr[0][0], rel=1e-3) == -0.166667
    assert pytest.approx(graph.edge_attr[0][1], rel=1e-3) == 0.014677

    # Default node features are all MASK (20)
    assert graph.node_features == [MASK_TOKEN_INDEX, MASK_TOKEN_INDEX, MASK_TOKEN_INDEX]


def test_fixed_positions_encoding():
    ca_coords = [
        [0.0, 0.0, 0.0],
        [3.8, 0.0, 0.0],
    ]
    struct = _create_mock_structure_result(ca_coords)
    # Fix position 0 to native Ala (in official vocabulary, 'A' is at index 2)
    graph = ProteinSolverInputConverter.convert_structure(struct, fixed_positions=[0])

    assert graph.node_features[0] == AMINO_ACID_TO_IDX["A"]
    assert graph.node_features[0] == 2
    assert graph.node_features[1] == MASK_TOKEN_INDEX  # Position 1 remains masked (20)


def test_incompatible_structure_raises():
    ca_coords = [[0.0, 0.0, 0.0]]
    struct = _create_mock_structure_result(ca_coords, compatible=False, issues=["Missing CA atom"])

    with pytest.raises(InputConversionError, match="marked incompatible with ProteinSolver"):
        ProteinSolverInputConverter.convert_structure(struct)


def test_missing_ca_coordinate_raises():
    ca_coords = [
        [0.0, 0.0, 0.0],
        None,  # Missing CA
    ]
    struct = _create_mock_structure_result(ca_coords, compatible=True)

    with pytest.raises(InputConversionError, match="missing CA coordinates"):
        ProteinSolverInputConverter.convert_structure(struct)


def test_non_finite_ca_coordinate_raises():
    ca_coords = [
        [0.0, 0.0, 0.0],
        [float("inf"), 0.0, 0.0],  # Non-finite coordinate
    ]
    struct = _create_mock_structure_result(ca_coords, compatible=True)

    with pytest.raises(InputConversionError, match="invalid/non-finite CA coordinates"):
        ProteinSolverInputConverter.convert_structure(struct)
