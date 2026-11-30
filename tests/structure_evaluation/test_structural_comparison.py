"""End-to-end integration tests for StructuralComparator using real and synthetic structures."""
from pathlib import Path
import numpy as np
import pytest

from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import StructureParser


def test_compare_1l2y_against_identical_copy():
    """Verifies end-to-end comparison of real 1L2Y structure against an identical copy."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    target = parser.parse(pdb_path, structure_id="target_1l2y", chain_id="A")
    candidate = parser.parse(pdb_path, structure_id="cand_1l2y", chain_id="A")

    comparator = StructuralComparator()
    result = comparator.compare(target, candidate)

    # Identifiers
    assert result.target_structure_id == "target_1l2y"
    assert result.candidate_structure_id == "cand_1l2y"
    assert result.target_chain_id == "A"
    assert result.candidate_chain_id == "A"

    # Sequence alignment
    assert result.sequence_identity == 1.0
    assert result.alignment_unique is True
    assert result.target_residue_count == 20
    assert result.candidate_residue_count == 20
    assert result.target_resolved_ca_count == 20
    assert result.candidate_resolved_ca_count == 20
    assert result.target_coordinate_coverage == 1.0
    assert result.candidate_coordinate_coverage == 1.0
    assert result.valid_coordinate_pair_count == 20
    assert result.excluded_coordinate_pair_count == 0

    # 3D Metrics
    assert result.geometry_valid is True
    assert result.ca_rmsd_angstrom is not None
    assert np.isclose(result.ca_rmsd_angstrom, 0.0, atol=1e-3)
    assert result.fixed_alignment_tm_score is not None
    assert np.isclose(result.fixed_alignment_tm_score, 1.0, atol=1e-3)
    assert result.d0_angstrom is not None
    assert result.d0_angstrom > 0.0

    # Superposition
    assert result.rotation_matrix is not None
    assert result.translation_vector is not None


def test_compare_1l2y_against_rotated_and_translated_copy(tmp_path):
    """Verifies that Kabsch superposition recovers identical fold despite rigid 3D transformation."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    target = parser.parse(pdb_path, structure_id="target_1l2y", chain_id="A")

    # Read original PDB text and apply rigid transformation to all ATOM coordinate fields
    theta = np.pi / 3  # 60 degrees
    R = np.array([
        [np.cos(theta), -np.sin(theta), 0.0],
        [np.sin(theta),  np.cos(theta), 0.0],
        [0.0,            0.0,           1.0],
    ])
    t = np.array([15.0, -25.0, 40.0])

    lines = pdb_path.read_text(encoding="utf-8").splitlines()
    transformed_lines = []
    for line in lines:
        if line.startswith("ATOM  "):
            x = float(line[30:38])
            y = float(line[38:46])
            z = float(line[46:54])
            xyz_new = np.dot(np.array([x, y, z]), R.T) + t
            new_line = (
                line[:30]
                + f"{xyz_new[0]:8.3f}{xyz_new[1]:8.3f}{xyz_new[2]:8.3f}"
                + line[54:]
            )
            transformed_lines.append(new_line)
        else:
            transformed_lines.append(line)

    transformed_pdb = tmp_path / "1l2y_transformed.pdb"
    transformed_pdb.write_text("\n".join(transformed_lines), encoding="utf-8")

    candidate = parser.parse(transformed_pdb, structure_id="cand_transformed", chain_id="A")

    comparator = StructuralComparator()
    result = comparator.compare(target, candidate)

    # Superposition must recover near-zero RMSD and ~1.0 TM-score
    assert result.ca_rmsd_angstrom is not None
    assert np.isclose(result.ca_rmsd_angstrom, 0.0, atol=1e-3)
    assert result.fixed_alignment_tm_score is not None
    assert np.isclose(result.fixed_alignment_tm_score, 1.0, atol=1e-3)


def _pdb_line(idx: int, name: str, res: str, chain: str, resseq: int, x: float, y: float, z: float, icode: str = " ", elem: str = "C") -> str:
    return f"ATOM  {idx:5d}  {name:<3s} {res:3s} {chain:1s}{resseq:4d}{icode:1s}   {x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2s}\n"


def test_compare_with_partial_coordinates_and_mismatches(tmp_path):
    """Verifies comparison behavior with missing candidate C-alpha and sequence substitutions."""
    # Target: 5 residues
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 2, 4.5, 1.0, 0.0, elem="C"),
        _pdb_line(5, "N", "VAL", "A", 3, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "VAL", "A", 3, 7.5, 2.0, 0.0, elem="C"),
        _pdb_line(7, "N", "LEU", "A", 4, 9.0, 3.0, 0.0, elem="N"),
        _pdb_line(8, "CA", "LEU", "A", 4, 10.5, 3.0, 0.0, elem="C"),
        _pdb_line(9, "N", "PHE", "A", 5, 12.0, 4.0, 0.0, elem="N"),
        _pdb_line(10, "CA", "PHE", "A", 5, 13.5, 4.0, 0.0, elem="C"),
        "END\n",
    ])
    # Candidate: ALA-SER-VAL-LEU-PHE (GLY->SER substitution), with LEU missing C-alpha
    pdb_c = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "SER", "A", 2, 3.0, 1.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "SER", "A", 2, 4.5, 1.0, 0.0, elem="C"),
        _pdb_line(5, "N", "VAL", "A", 3, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "VAL", "A", 3, 7.5, 2.0, 0.0, elem="C"),
        _pdb_line(7, "N", "LEU", "A", 4, 9.0, 3.0, 0.0, elem="N"),
        _pdb_line(8, "C", "LEU", "A", 4, 10.5, 3.0, 0.0, elem="C"),
        _pdb_line(9, "N", "PHE", "A", 5, 12.0, 4.0, 0.0, elem="N"),
        _pdb_line(10, "CA", "PHE", "A", 5, 13.5, 4.0, 0.0, elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_c)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="A")

    comparator = StructuralComparator()
    result = comparator.compare(target, candidate)

    assert result.sequence_identity == 0.8  # 4/5
    assert result.target_residue_count == 5
    assert result.candidate_residue_count == 5
    assert result.target_resolved_ca_count == 5
    assert result.candidate_resolved_ca_count == 4
    assert result.valid_coordinate_pair_count == 4  # ALA, SER/GLY, VAL, PHE
    assert result.excluded_coordinate_pair_count == 1  # LEU excluded due to missing CA

    assert result.ca_rmsd_angstrom is not None
    assert result.ca_rmsd_angstrom == 0.0  # coordinates are identical where present
    assert result.fixed_alignment_tm_score is not None
    # TM-score penalized by target length: 4 / 5 = 0.80
    assert np.isclose(result.fixed_alignment_tm_score, 0.80, atol=1e-3)


def test_compare_insufficient_coordinates(tmp_path):
    """Verifies that comparisons with fewer than 3 mutually resolved C-alpha pairs are handled safely."""
    # Target: 2 residues
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 2, 4.5, 1.0, 0.0, elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_t)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="A")

    comparator = StructuralComparator()
    result = comparator.compare(target, candidate)

    # N = 2, so 3D superposition cannot proceed
    assert result.valid_coordinate_pair_count == 2
    assert result.ca_rmsd_angstrom is None
    assert result.fixed_alignment_tm_score is None
    assert result.geometry_valid is False
    assert any("Insufficient mutually resolved C-alpha pairs" in w for w in result.comparison_warnings)
