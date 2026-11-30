"""Unit tests for BiotiteStructureParser supporting PDB and mmCIF structure parsing."""
from pathlib import Path
import pytest

from structure_evaluation.exceptions import (
    ChainNotFoundError,
    StructureParsingError,
    StructureValidationError,
)
from structure_evaluation.structure_parser import StructureParser


def test_parse_1l2y_real_pdb():
    """Verifies parsing of the real sample_data/1L2Y.pdb Trp-cage structure."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(
        file_input=pdb_path,
        chain_id="A",
        confidence_provenance="standard_experimental",
    )

    # 1L2Y Trp-cage sequence
    expected_seq = "NLYIQWLKDGGPSSGRPPPS"
    assert record.extracted_sequence == expected_seq
    assert record.sequence_length == 20
    assert record.selected_chain == "A"
    assert "A" in record.available_chains

    # Validation checks
    val = record.validation_result
    assert val.structure_valid is True
    assert val.total_residue_count == 20
    assert val.resolved_ca_count == 20
    assert val.coordinate_coverage == 1.0
    assert len(val.missing_ca_positions) == 0

    # Residue numbers: 1 to 20
    assert record.residues[0].original_resseq == 1
    assert record.residues[0].three_letter_code == "ASN"
    assert record.residues[0].one_letter_code == "N"
    assert record.residues[0].has_ca is True
    assert len(record.residues[0].ca_coordinates) == 3

    assert record.residues[-1].original_resseq == 20
    assert record.residues[-1].three_letter_code == "SER"
    assert record.residues[-1].one_letter_code == "S"

    # Standard experimental provenance must NOT interpret B-factors as pLDDT
    assert record.mean_plddt is None
    assert record.plddt_per_residue is None
    assert record.metadata.provenance == "standard_experimental"
    assert len(record.metadata.source_file_sha256) == 64


def test_chain_not_found_raises():
    """Verifies that requesting a non-existent chain raises ChainNotFoundError."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    with pytest.raises(ChainNotFoundError) as exc_info:
        parser.parse(file_input=pdb_path, chain_id="Z")
    assert "Chain 'Z' not found" in str(exc_info.value)


def test_candidate_sequence_concordance_exact():
    """Verifies 100% concordance when candidate sequence exactly matches 1L2Y."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    candidate_seq = "NLYIQWLKDGGPSSGRPPPS"
    record = parser.parse(
        file_input=pdb_path,
        candidate_sequence=candidate_seq,
    )
    val = record.validation_result
    assert val.sequence_concordance == 1.0
    assert len(val.sequence_mismatches) == 0


def test_candidate_sequence_concordance_with_mismatches():
    """Verifies detection and recording of sequence mismatches."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    # Mutate position 0 (N->A) and position 5 (W->A)
    mutated_seq = "ALYIQALKDGGPS SGRPPPS".replace(" ", "")
    record = parser.parse(
        file_input=pdb_path,
        candidate_sequence=mutated_seq,
    )
    val = record.validation_result
    assert val.sequence_concordance == 0.9  # 18/20 = 0.90
    assert len(val.sequence_mismatches) == 2

    # Check first mismatch
    assert val.sequence_mismatches[0].position == 0
    assert val.sequence_mismatches[0].expected_aa == "A"
    assert val.sequence_mismatches[0].structure_aa == "N"


def test_missing_ca_detection(tmp_path):
    """Verifies detection of residues missing a C-alpha atom."""
    # Synthetic 2-residue PDB: ALA 1 has CA; GLY 2 has only N and C (no CA)
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 20.00           C\n"
        "ATOM      3  C   ALA A   1       2.000   1.200   0.000  1.00 20.00           C\n"
        "ATOM      4  N   GLY A   2       3.000   1.200   0.000  1.00 20.00           N\n"
        "ATOM      5  C   GLY A   2       4.500   2.000   0.000  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_missing_ca.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")

    assert record.extracted_sequence == "AG"
    assert record.sequence_length == 2
    assert record.validation_result.total_residue_count == 2
    assert record.validation_result.resolved_ca_count == 1
    assert record.validation_result.coordinate_coverage == 0.5
    assert record.validation_result.missing_ca_positions == [1]
    assert record.residues[0].has_ca is True
    assert record.residues[1].has_ca is False
    assert record.residues[1].ca_coordinates is None


def test_non_standard_residue_mapping(tmp_path):
    """Verifies mapping of non-standard amino acid MSE to MET (M)."""
    pdb_content = (
        "HETATM    1  N   MSE A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "HETATM    2  CA  MSE A   1       1.458   0.000   0.000  1.00 20.00           C\n"
        "HETATM    3  SE  MSE A   1       2.000   2.000   0.000  1.00 20.00          SE\n"
        "ATOM      4  N   ALA A   2       3.000   1.200   0.000  1.00 20.00           N\n"
        "ATOM      5  CA  ALA A   2       4.500   1.200   0.000  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_mse.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")

    assert record.extracted_sequence == "MA"
    assert record.residues[0].three_letter_code == "MSE"
    assert record.residues[0].one_letter_code == "M"
    assert record.residues[0].is_non_standard is True
    assert record.residues[0].mapped_standard_name == "MET"

    non_std = record.validation_result.non_standard_residues
    assert len(non_std) == 1
    assert non_std[0].three_letter_code == "MSE"
    assert non_std[0].mapped_one_letter == "M"


def test_duplicate_atom_detection(tmp_path):
    """Verifies detection of duplicate atom records within a residue."""
    # Synthetic ALA with two CA atom records
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 20.00           C\n"
        "ATOM      3  CA  ALA A   1       1.460   0.000   0.000  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_dup.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")
    assert record.validation_result.duplicate_atom_records >= 1


def test_confidence_provenance_verified_adapter(tmp_path):
    """Verifies that B-factors are extracted as pLDDT when provenance is adapter_verified."""
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 85.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 85.00           C\n"
        "ATOM      3  N   GLY A   2       3.000   1.200   0.000  1.00 95.00           N\n"
        "ATOM      4  CA  GLY A   2       4.500   1.200   0.000  1.00 95.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_plddt.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(
        test_file,
        confidence_provenance="adapter_verified",
        is_mock=False,
    )
    assert record.mean_plddt == 90.0  # mean of 85.0 and 95.0
    assert record.plddt_per_residue == [85.0, 95.0]
    assert record.metadata.provenance == "adapter_verified"


def test_mmcif_parsing_support(tmp_path):
    """Verifies mmCIF parsing support using a minimal mmCIF fixture."""
    cif_content = """data_TEST
#
_entry.id   TEST
#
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
_atom_site.auth_comp_id
_atom_site.auth_asym_id
_atom_site.auth_atom_id
_atom_site.pdbx_PDB_model_num
ATOM   1  N  N  . ALA A 1 1 ? 0.000 0.000 0.000 1.00 20.00 1 ALA A N 1
ATOM   2  C  CA . ALA A 1 1 ? 1.458 0.000 0.000 1.00 20.00 1 ALA A CA 1
ATOM   3  C  C  . ALA A 1 1 ? 2.000 1.200 0.000 1.00 20.00 1 ALA A C 1
ATOM   4  N  N  . GLY A 1 2 ? 3.000 1.200 0.000 1.00 20.00 2 GLY A N 1
ATOM   5  C  CA . GLY A 1 2 ? 4.500 1.200 0.000 1.00 20.00 2 GLY A CA 1
#
"""
    test_cif = tmp_path / "test.cif"
    test_cif.write_text(cif_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_cif, chain_id="A")

    assert record.extracted_sequence == "AG"
    assert record.sequence_length == 2
    assert record.selected_chain == "A"
    assert record.validation_result.coordinate_coverage == 1.0
    assert record.metadata.source_format in ["cif", "mmcif"]


def test_malformed_input_raises():
    """Verifies that completely malformed gibberish input raises StructureParsingError."""
    parser = StructureParser()
    with pytest.raises(StructureParsingError):
        parser.parse("THIS IS NOT A VALID PDB FILE AT ALL GIBBERISH !@#$%^&*")


def test_parse_bytes_input(tmp_path):
    """Verifies that raw bytes content can be passed directly to parse()."""
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 20.00           C\n"
        "END\n"
    ).encode("utf-8")

    parser = StructureParser()
    record = parser.parse(pdb_content, structure_id="bytes_test", chain_id="A")
    assert record.extracted_sequence == "A"
    assert record.metadata.structure_id == "bytes_test"
    assert record.sequence_length == 1
    assert record.validation_result.coordinate_coverage == 1.0


def test_detect_format_utility(tmp_path):
    """Verifies detect_format logic on extensions and content."""
    assert StructureParser.detect_format("test.pdb") == "pdb"
    assert StructureParser.detect_format("test.ent") == "pdb"
    assert StructureParser.detect_format("test.cif") == "mmcif"
    assert StructureParser.detect_format("test.mmcif") == "mmcif"
    assert StructureParser.detect_format("HEADER    PROTEIN\nATOM ...") == "pdb"
    assert StructureParser.detect_format("data_TEST\nloop_\n_atom_site...") == "mmcif"


def test_non_finite_coordinates_flagged(tmp_path):
    """Verifies that NaN coordinates are not marked as resolved CA."""
    # Synthetic PDB line with NaN coordinates
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A   1         NaN     NaN     NaN  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_nan.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")
    # CA had NaN coordinates so has_ca must be False
    assert record.residues[0].has_ca is False
    assert record.validation_result.resolved_ca_count == 0
    assert 0 in record.validation_result.missing_ca_positions


def test_infinity_coordinates_flagged(tmp_path):
    """Verifies that Inf coordinates are not marked as resolved CA."""
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A   1         Inf     0.0     0.0  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_inf.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")
    assert record.residues[0].has_ca is False
    assert record.validation_result.resolved_ca_count == 0
    assert 0 in record.validation_result.missing_ca_positions


def test_insertion_code_preservation(tmp_path):
    """Verifies that PDB insertion codes (e.g. 14, 14A) are preserved."""
    pdb_content = (
        "ATOM      1  N   ALA A  14       0.000   0.000   0.000  1.00 20.00           N\n"
        "ATOM      2  CA  ALA A  14       1.458   0.000   0.000  1.00 20.00           C\n"
        "ATOM      3  N   GLY A  14A      3.000   1.200   0.000  1.00 20.00           N\n"
        "ATOM      4  CA  GLY A  14A      4.500   1.200   0.000  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_icode.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")

    assert record.sequence_length == 2
    assert record.extracted_sequence == "AG"

    # Residue 1: resseq 14, icode ' '
    assert record.residues[0].original_resseq == 14
    assert record.residues[0].insertion_code == " "

    # Residue 2: resseq 14, icode 'A'
    assert record.residues[1].original_resseq == 14
    assert record.residues[1].insertion_code == "A"


def test_alternate_atom_locations_deterministic_first(tmp_path):
    """Verifies that altloc conformations (A and B) collapse deterministically to first conformation."""
    pdb_content = (
        "ATOM      1  N  AALA A   1       0.000   0.000   0.000  0.50 20.00           N\n"
        "ATOM      2  N  BALA A   1       0.100   0.000   0.000  0.50 20.00           N\n"
        "ATOM      3  CA AALA A   1       1.458   0.000   0.000  0.50 20.00           C\n"
        "ATOM      4  CA BALA A   1       1.500   0.000   0.000  0.50 20.00           C\n"
        "ATOM      5  C   ALA A   1       2.000   1.200   0.000  1.00 20.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_altloc.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_file, chain_id="A")

    # Must result in exactly 1 residue
    assert record.sequence_length == 1
    assert len(record.residues) == 1
    res = record.residues[0]
    assert res.has_ca is True
    # Coordinates must match altloc 'A' (1.458), NOT altloc 'B' (1.500)
    assert round(res.ca_coordinates[0], 3) == 1.458
    # Alternate conformations must not be flagged as biological duplicate atoms
    assert record.validation_result.duplicate_atom_records == 0


def test_adapter_verified_vs_user_declared_vs_unverified(tmp_path):
    """Verifies that confidence provenance strictly separates adapter_verified from user_declared."""
    pdb_content = (
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 85.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 85.00           C\n"
        "ATOM      3  N   GLY A   2       3.000   1.200   0.000  1.00 95.00           N\n"
        "ATOM      4  CA  GLY A   2       4.500   1.200   0.000  1.00 95.00           C\n"
        "END\n"
    )
    test_file = tmp_path / "test_prov.pdb"
    test_file.write_text(pdb_content, encoding="utf-8")

    parser = StructureParser()

    rec_adapter = parser.parse(test_file, confidence_provenance="adapter_verified")
    rec_user = parser.parse(test_file, confidence_provenance="user_declared")
    rec_exp = parser.parse(test_file, confidence_provenance="standard_experimental")
    rec_unver = parser.parse(test_file, confidence_provenance="unverified")

    # adapter_verified exposes pLDDT and tags provenance
    assert rec_adapter.mean_plddt == 90.0
    assert rec_adapter.metadata.provenance == "adapter_verified"

    # user_declared exposes pLDDT but tags provenance as user_declared (distinguishable!)
    assert rec_user.mean_plddt == 90.0
    assert rec_user.metadata.provenance == "user_declared"
    assert rec_user.metadata.provenance != rec_adapter.metadata.provenance

    # standard_experimental leaves pLDDT as None (not zero!)
    assert rec_exp.mean_plddt is None
    assert rec_exp.metadata.provenance == "standard_experimental"

    # unverified leaves pLDDT as None
    assert rec_unver.mean_plddt is None
    assert rec_unver.metadata.provenance == "unverified"


def test_mmcif_author_vs_label_identifiers(tmp_path):
    """Verifies that mmCIF author chain and residue identifiers are preserved when present."""
    cif_content = """data_TEST_AUTH
#
_entry.id   TEST_AUTH
#
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_seq_id
_atom_site.auth_asym_id
_atom_site.auth_seq_id
_atom_site.auth_comp_id
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.pdbx_PDB_model_num
ATOM 1 N N ALA L 1 A 101 ALA 0.0 0.0 0.0 1
ATOM 2 C CA ALA L 1 A 101 ALA 1.458 0.0 0.0 1
ATOM 3 C C ALA L 1 A 101 ALA 2.0 1.2 0.0 1
#
"""
    test_cif = tmp_path / "test_auth.cif"
    test_cif.write_text(cif_content, encoding="utf-8")

    parser = StructureParser()
    record = parser.parse(test_cif, chain_id="A")

    # Selected chain matches author chain 'A' (not label chain 'L')
    assert record.selected_chain == "A"
    # Residue number matches author residue number 101 (not label seq 1)
    assert record.residues[0].original_resseq == 101
    assert record.extracted_sequence == "A"


