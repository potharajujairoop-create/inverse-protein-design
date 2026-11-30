"""Unit and integration tests for ExternalStructureImportAdapter."""
from pathlib import Path
import pytest

from structure_prediction.exceptions import (
    AmbiguousChainError,
    InvalidPredictionRequestError,
    PredictionOutputValidationError,
    SequenceStructureMismatchError,
    StructureFileNotFoundError,
)
from structure_prediction.external_import import ExternalStructureImportAdapter
from structure_prediction.models import StructurePredictionRequest


def _pdb_line(
    idx: int,
    name: str,
    res: str,
    chain: str,
    resseq: int,
    x: float,
    y: float,
    z: float,
    icode: str = " ",
    b_factor: float = 20.0,
    elem: str = "C",
) -> str:
    """Helper formatting valid 80-character PDB ATOM lines."""
    return f"ATOM  {idx:5d}  {name:<3s} {res:3s} {chain:1s}{resseq:4d}{icode:1s}   {x:8.3f}{y:8.3f}{z:8.3f}  1.00{b_factor:6.2f}          {elem:>2s}\n"


def test_import_valid_1l2y_pdb_exact_match():
    """Verifies importing the real 1L2Y PDB structure with an exact sequence match."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    adapter = ExternalStructureImportAdapter()
    seq_1l2y = "NLYIQWLKDGGPSSGRPPPS"

    result = adapter.import_structure(
        structure_path=pdb_path,
        candidate_id="cand_1l2y",
        candidate_sequence=seq_1l2y,
        chain_id="A",
        confidence_provenance="unverified",
    )

    assert result.prediction_status == "completed"
    assert result.candidate_id == "cand_1l2y"
    assert result.input_sequence == seq_1l2y
    assert result.output_structure_path == pdb_path.resolve()
    assert result.output_structure_format == "pdb"
    assert result.is_mock is False
    assert len(result.errors) == 0

    # Since provenance is unverified, B-factors must NOT be extracted as pLDDT
    assert result.confidence_metadata.confidence_available is False
    assert result.confidence_metadata.plddt_values is None
    assert result.confidence_metadata.mean_plddt is None
    assert any("unverified" in w.lower() for w in result.confidence_metadata.confidence_warnings)


def test_import_valid_mmcif_format(tmp_path):
    """Verifies importing an mmCIF structure."""
    cif_text = """data_test_struct
_entry.id test_struct
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_alt_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_entity_id
_atom_site.label_seq_id
_atom_site.pdbx_PDB_ins_code
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.auth_seq_id
_atom_site.auth_asym_id
_atom_site.pdbx_PDB_model_num
ATOM 1 N N . ALA A 1 1 ? 0.000 0.000 0.000 1.00 85.00 1 A 1
ATOM 2 C CA . ALA A 1 1 ? 1.400 0.000 0.000 1.00 85.00 1 A 1
ATOM 3 C C . ALA A 1 1 ? 2.000 1.200 0.000 1.00 85.00 1 A 1
ATOM 4 O O . ALA A 1 1 ? 2.500 1.200 1.000 1.00 85.00 1 A 1
ATOM 5 N N . GLY A 1 2 ? 3.000 2.000 0.000 1.00 88.00 2 A 1
ATOM 6 C CA . GLY A 1 2 ? 4.200 2.500 0.000 1.00 88.00 2 A 1
ATOM 7 C C . GLY A 1 2 ? 5.000 2.000 0.000 1.00 88.00 2 A 1
ATOM 8 O O . GLY A 1 2 ? 5.500 1.000 0.000 1.00 88.00 2 A 1
#
"""
    cif_file = tmp_path / "test.cif"
    cif_file.write_text(cif_text, encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=cif_file,
        candidate_id="cand_cif",
        candidate_sequence="AG",
        chain_id="A",
        confidence_provenance="adapter_verified",
        confidence_method="colabfold_plddt",
    )

    assert result.prediction_status == "completed"
    assert result.output_structure_format == "mmcif"
    assert result.confidence_metadata.confidence_available is True
    assert result.confidence_metadata.mean_plddt == 86.5
    assert result.confidence_metadata.plddt_values == [85.0, 88.0]


def test_import_partial_structural_coverage_is_not_mismatch(tmp_path):
    """
    Verifies that unmodeled terminal residues (partial structural coverage)
    do not trigger a SequenceStructureMismatchError when aligned identity is 100%.
    """
    # Candidate sequence has 5 residues: ALA-GLY-VAL-LEU-PHE
    # Structure only covers residues 2-4: GLY-VAL-LEU
    pdb_lines = [
        _pdb_line(1, "N", "GLY", "A", 2, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "GLY", "A", 2, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "VAL", "A", 3, 3.0, 1.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "VAL", "A", 3, 4.5, 1.0, 0.0, elem="C"),
        _pdb_line(5, "N", "LEU", "A", 4, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "LEU", "A", 4, 7.5, 2.0, 0.0, elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "partial.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter(allow_partial_coverage=True)
    result = adapter.import_structure(
        structure_path=pdb_file,
        candidate_id="cand_partial",
        candidate_sequence="AGVLF",  # 5 residues
        chain_id="A",
    )

    assert result.prediction_status == "completed"
    assert any("Partial structural coverage detected" in w for w in result.warnings)
    assert any("covers 3 of 5 candidate residues" in w for w in result.warnings)


def test_import_sequence_mismatch_raises(tmp_path):
    """Verifies that an amino acid substitution in the aligned region raises SequenceStructureMismatchError."""
    # Candidate: ALA-GLY-VAL (AGV)
    # Structure: ALA-SER-VAL (ASV)
    pdb_lines = [
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "SER", "A", 2, 3.0, 1.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "SER", "A", 2, 4.5, 1.0, 0.0, elem="C"),
        _pdb_line(5, "N", "VAL", "A", 3, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "VAL", "A", 3, 7.5, 2.0, 0.0, elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "mismatch.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter(min_sequence_identity=1.0)
    with pytest.raises(SequenceStructureMismatchError, match="does not match candidate sequence"):
        adapter.import_structure(
            structure_path=pdb_file,
            candidate_id="cand_mismatch",
            candidate_sequence="AGV",
            chain_id="A",
        )


def test_multiple_chain_ambiguity_raises_when_chain_omitted(tmp_path):
    """Verifies that an imported multi-chain structure raises AmbiguousChainError when chain_id is omitted."""
    pdb_lines = [
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        "TER\n",
        _pdb_line(3, "N", "GLY", "B", 1, 10.0, 0.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "B", 1, 11.4, 0.0, 0.0, elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "multichain.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    with pytest.raises(AmbiguousChainError, match="contains multiple protein chains"):
        adapter.import_structure(
            structure_path=pdb_file,
            candidate_id="cand_ambiguous",
            candidate_sequence="A",
            chain_id=None,  # Omitted on purpose
        )


def test_explicit_chain_selection_resolves_multichain(tmp_path):
    """Verifies that providing an explicit chain_id successfully extracts the requested chain."""
    pdb_lines = [
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        "TER\n",
        _pdb_line(3, "N", "GLY", "B", 1, 10.0, 0.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "B", 1, 11.4, 0.0, 0.0, elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "multichain.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=pdb_file,
        candidate_id="cand_chain_b",
        candidate_sequence="G",
        chain_id="B",
    )

    assert result.prediction_status == "completed"
    assert result.input_sequence == "G"


def test_insertion_codes_preserved(tmp_path):
    """Verifies that insertion codes in residue numbering are parsed and preserved."""
    pdb_lines = [
        _pdb_line(1, "N", "ALA", "A", 14, 0.0, 0.0, 0.0, icode=" ", elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 14, 1.4, 0.0, 0.0, icode=" ", elem="C"),
        _pdb_line(3, "N", "GLY", "A", 14, 3.0, 1.0, 0.0, icode="A", elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 14, 4.5, 1.0, 0.0, icode="A", elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "icode.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=pdb_file,
        candidate_id="cand_icode",
        candidate_sequence="AG",
        chain_id="A",
    )
    assert result.prediction_status == "completed"


def test_unresolved_ca_residues_flagged_in_warnings(tmp_path):
    """Verifies that residues missing C-alpha atoms are recorded in warnings."""
    pdb_lines = [
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        # GLY has only N, no CA
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.0, 0.0, elem="N"),
        "END\n",
    ]
    pdb_file = tmp_path / "missing_ca.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=pdb_file,
        candidate_id="cand_missing_ca",
        candidate_sequence="AG",
        chain_id="A",
    )
    assert result.prediction_status == "completed"
    assert any("unresolved C-alpha" in w for w in result.warnings)


def test_missing_file_raises_structure_file_not_found(tmp_path):
    """Verifies that non-existent structure paths raise StructureFileNotFoundError."""
    adapter = ExternalStructureImportAdapter()
    missing_path = tmp_path / "does_not_exist.pdb"

    with pytest.raises(StructureFileNotFoundError, match="does not exist"):
        adapter.import_structure(
            structure_path=missing_path,
            candidate_id="c1",
            candidate_sequence="ACDEF",
        )


def test_invalid_or_empty_structure_file_raises(tmp_path):
    """Verifies that empty structure files raise PredictionOutputValidationError."""
    empty_file = tmp_path / "empty.pdb"
    empty_file.write_text("", encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    with pytest.raises(PredictionOutputValidationError, match="empty"):
        adapter.import_structure(
            structure_path=empty_file,
            candidate_id="c1",
            candidate_sequence="ACDEF",
        )


def test_mock_provenance_preservation(tmp_path):
    """Verifies that mock markers (REMARK 999 or is_mock flag) are preserved and never lost."""
    pdb_lines = [
        "REMARK 999 SYNTHETIC TEST FIXTURE - MOCK STRUCTURE\n",
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "mock.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=pdb_file,
        candidate_id="cand_mock",
        candidate_sequence="A",
        chain_id="A",
        is_mock=False,  # Even if caller omitted is_mock, header detection catches it!
    )

    assert result.is_mock is True
    assert any("QUARANTINE WARNING" in w for w in result.warnings)


def test_sidecar_pae_matrix_path_verified(tmp_path):
    """Verifies that a valid sidecar PAE matrix path is recorded in confidence metadata."""
    pdb_lines = [
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        "END\n",
    ]
    pdb_file = tmp_path / "struct.pdb"
    pdb_file.write_text("".join(pdb_lines), encoding="utf-8")

    pae_file = tmp_path / "pae.json"
    pae_file.write_text('{"pae": [[0.5]]}', encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=pdb_file,
        candidate_id="cand_pae",
        candidate_sequence="A",
        chain_id="A",
        pae_matrix_path=pae_file,
    )

    assert result.confidence_metadata.pae_matrix_path == pae_file
    assert result.confidence_metadata.pae_source == "sidecar_file"
