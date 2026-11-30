"""Dedicated unit and integration tests for Phase 6D.3.3.2 scientific safety corrections.

Covers:
1. Sequence alignment classification (exact, N-term missing, C-term missing, internal deletion,
   internal insertion, substitutions, repeated motifs, co-optimal ambiguity, multiple chains).
2. Sidecar PAE matrix validation (valid JSON, valid NPY, corrupt, non-numeric, NaN/Inf,
   negative values, non-square, dimension mismatch, missing file).
3. Confidence provenance distinction (unverified, user_declared, adapter_verified, range validation).
4. Mock contamination enforcement (rejected by default, target mock, candidate mock, allow_mock opt-in).
5. Comprehensive prediction result provenance (candidate seq, observed seq, hashes, chain, mappings).
"""
import json
from pathlib import Path
import numpy as np
import pytest

from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.exceptions import MockContaminationError
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.exceptions import (
    AlignmentAmbiguityError,
    AmbiguousChainError,
    PAEValidationError,
    PredictionOutputValidationError,
    SequenceStructureMismatchError,
    StructureFileNotFoundError,
)
from structure_prediction.external_import import (
    ExternalStructureImportAdapter,
    validate_pae_matrix_file,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    StructurePredictionRequest,
    StructurePredictionResult,
)


def _write_pdb_chain(path: Path, sequence: str, chain: str = "A", b_factor: float = 85.0) -> None:
    """Helper writing a minimal valid backbone PDB file with specified sequence."""
    lines = []
    aa_map = {
        "A": "ALA", "C": "CYS", "D": "ASP", "E": "GLU", "F": "PHE",
        "G": "GLY", "H": "HIS", "I": "ILE", "K": "LYS", "L": "LEU",
        "M": "MET", "N": "ASN", "P": "PRO", "Q": "GLN", "R": "ARG",
        "S": "SER", "T": "THR", "V": "VAL", "W": "TRP", "Y": "TYR",
    }
    atom_id = 1
    for res_idx, aa in enumerate(sequence, start=1):
        resname = aa_map.get(aa, "ALA")
        x = float(res_idx) * 1.5
        lines.append(
            f"ATOM  {atom_id:5d}  N   {resname:3s} {chain:1s}{res_idx:4d}    {x:8.3f}{0.0:8.3f}{0.0:8.3f}  1.00{b_factor:6.2f}           N\n"
        )
        atom_id += 1
        lines.append(
            f"ATOM  {atom_id:5d}  CA  {resname:3s} {chain:1s}{res_idx:4d}    {x + 0.5:8.3f}{1.0:8.3f}{0.0:8.3f}  1.00{b_factor:6.2f}           C\n"
        )
        atom_id += 1
        lines.append(
            f"ATOM  {atom_id:5d}  C   {resname:3s} {chain:1s}{res_idx:4d}    {x + 1.0:8.3f}{0.5:8.3f}{0.0:8.3f}  1.00{b_factor:6.2f}           C\n"
        )
        atom_id += 1
    lines.append("END\n")
    path.write_text("".join(lines), encoding="utf-8")


# ============================================================================
# 1. SEQUENCE ALIGNMENT CLASSIFICATION TESTS
# ============================================================================

def test_alignment_exact_match(tmp_path):
    """Exact sequence match classifies as exact_match=True, partial=False, mismatch=False."""
    f = tmp_path / "exact.pdb"
    _write_pdb_chain(f, "ACDEF")
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "ACDEF", chain_id="A")
    assert result.prediction_status == "completed"
    assert result.concordance_classification["exact_match"] is True
    assert result.concordance_classification["partial_coverage"] is False
    assert result.concordance_classification["sequence_mismatch"] is False
    assert result.concordance_classification["identity"] == 1.0
    assert result.partial_coverage_info is None


def test_alignment_missing_n_terminal_coverage(tmp_path):
    """Missing N-terminal residues qualify as valid partial coverage."""
    f = tmp_path / "n_term.pdb"
    _write_pdb_chain(f, "DEF")  # Missing first 2 residues (AC)
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "ACDEF", chain_id="A")
    assert result.prediction_status == "completed"
    assert result.concordance_classification["exact_match"] is False
    assert result.concordance_classification["partial_coverage"] is True
    assert result.concordance_classification["sequence_mismatch"] is False
    assert result.concordance_classification["missing_n_term"] == 2
    assert result.concordance_classification["missing_c_term"] == 0
    assert result.partial_coverage_info["missing_n_term"] == 2


def test_alignment_missing_c_terminal_coverage(tmp_path):
    """Missing C-terminal residues qualify as valid partial coverage."""
    f = tmp_path / "c_term.pdb"
    _write_pdb_chain(f, "ACD")  # Missing last 2 residues (EF)
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "ACDEF", chain_id="A")
    assert result.prediction_status == "completed"
    assert result.concordance_classification["exact_match"] is False
    assert result.concordance_classification["partial_coverage"] is True
    assert result.concordance_classification["sequence_mismatch"] is False
    assert result.concordance_classification["missing_c_term"] == 2
    assert result.concordance_classification["missing_n_term"] == 0
    assert result.partial_coverage_info["missing_c_term"] == 2


def test_alignment_internal_deletion_rejected(tmp_path):
    """Internal deletions in the structure must NEVER qualify as partial coverage; must raise."""
    f = tmp_path / "internal_del.pdb"
    _write_pdb_chain(f, "ADEF")  # Candidate has C between A and D; structure deleted C
    adapter = ExternalStructureImportAdapter()
    with pytest.raises(SequenceStructureMismatchError) as exc_info:
        adapter.import_structure(f, "cand", "ACDEF", chain_id="A")
    assert "internal deletion" in str(exc_info.value).lower()


def test_alignment_internal_insertion_rejected(tmp_path):
    """Internal insertions in the structure must NEVER pass silently; must raise."""
    f = tmp_path / "internal_ins.pdb"
    _write_pdb_chain(f, "ACGHDEF")  # Structure has GH inserted between C and D
    adapter = ExternalStructureImportAdapter()
    with pytest.raises(SequenceStructureMismatchError) as exc_info:
        adapter.import_structure(f, "cand", "ACDEF", chain_id="A")
    assert "internal insertion" in str(exc_info.value).lower()


def test_alignment_substitution_rejected(tmp_path):
    """Amino acid substitution must raise SequenceStructureMismatchError."""
    f = tmp_path / "subst.pdb"
    _write_pdb_chain(f, "ACXEF")  # D -> X (non-standard mapped or mutation)
    adapter = ExternalStructureImportAdapter()
    with pytest.raises(SequenceStructureMismatchError):
        adapter.import_structure(f, "cand", "ACDEF", chain_id="A")


def test_alignment_repeated_motifs_handling(tmp_path):
    """Repeated motifs without ambiguity map deterministically."""
    f = tmp_path / "repeat.pdb"
    _write_pdb_chain(f, "GAGAGA")
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "GAGAGA", chain_id="A")
    assert result.concordance_classification["exact_match"] is True


def test_alignment_cooptimal_ambiguity_raises(tmp_path):
    """When co-optimal alignments produce conflicting residue mappings, raises AlignmentAmbiguityError."""
    # Symmetrical ambiguous alignment: candidate has extra repeat compared to structure
    # e.g. candidate "GAGAGA" (length 6) vs structure "GAGA" (length 4) with ambiguous placement
    f = tmp_path / "ambig.pdb"
    _write_pdb_chain(f, "GAGA")
    adapter = ExternalStructureImportAdapter()
    with pytest.raises((AlignmentAmbiguityError, SequenceStructureMismatchError)) as exc_info:
        adapter.import_structure(f, "cand", "GAGAGA", chain_id="A")
    assert "ambiguous" in str(exc_info.value).lower() or "mismatch" in str(exc_info.value).lower()


def test_alignment_multiple_chains_requires_explicit_id(tmp_path):
    """Multiple chains present in structure raises AmbiguousChainError unless chain_id given."""
    f = tmp_path / "multichain.pdb"
    lines = []
    lines.append("ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 85.00           C\n")
    lines.append("ATOM      2  CA  ALA B   1       5.000   0.000   0.000  1.00 85.00           C\n")
    lines.append("END\n")
    f.write_text("".join(lines), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    with pytest.raises(AmbiguousChainError):
        adapter.import_structure(f, "cand", "A", chain_id=None)

    # Passing chain resolves ambiguity
    res = adapter.import_structure(f, "cand", "A", chain_id="A")
    assert res.prediction_status == "completed"
    assert res.selected_chain == "A"


# ============================================================================
# 2. PAE MATRIX VALIDATION TESTS
# ============================================================================

def test_pae_valid_json(tmp_path):
    """Valid JSON PAE matrix with dictionary key 'predicted_aligned_error' passes."""
    f = tmp_path / "pae.json"
    data = {"predicted_aligned_error": [[0.0, 1.5], [2.1, 0.0]]}
    f.write_text(json.dumps(data), encoding="utf-8")
    arr = validate_pae_matrix_file(f, expected_lengths=[2])
    assert arr.shape == (2, 2)
    assert np.isclose(arr[0, 1], 1.5)


def test_pae_valid_npy(tmp_path):
    """Valid NPY PAE matrix passes."""
    f = tmp_path / "pae.npy"
    mat = np.array([[0.0, 3.2], [4.5, 0.0]], dtype=float)
    np.save(str(f), mat)
    arr = validate_pae_matrix_file(f, expected_lengths=[2])
    assert arr.shape == (2, 2)
    assert np.isclose(arr[1, 0], 4.5)


def test_pae_corrupt_file(tmp_path):
    """Corrupt JSON raises PAEValidationError."""
    f = tmp_path / "corrupt.json"
    f.write_text("{this is not valid json", encoding="utf-8")
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[2])


def test_pae_invalid_format(tmp_path):
    """Unsupported extension raises PAEValidationError."""
    f = tmp_path / "pae.txt"
    f.write_text("0.0 1.0\n1.0 0.0", encoding="utf-8")
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[2])


def test_pae_non_numeric_matrix(tmp_path):
    """Non-numeric elements raise PAEValidationError."""
    f = tmp_path / "pae.json"
    f.write_text('{"pae": [["0.0", "bad"], [1.0, 0.0]]}', encoding="utf-8")
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[2])


def test_pae_nan_and_infinity_rejected(tmp_path):
    """Matrices containing NaN or infinity are rejected."""
    f = tmp_path / "pae_nan.json"
    f.write_text('{"pae": [[0.0, null], [1.0, 0.0]]}', encoding="utf-8")
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[2])

    f_npy = tmp_path / "pae_inf.npy"
    np.save(str(f_npy), np.array([[0.0, np.inf], [1.0, 0.0]]))
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f_npy, expected_lengths=[2])


def test_pae_negative_values_rejected(tmp_path):
    """Matrices containing negative error values are rejected."""
    f = tmp_path / "neg.json"
    f.write_text('{"pae": [[0.0, -1.5], [1.0, 0.0]]}', encoding="utf-8")
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[2])


def test_pae_non_square_rejected(tmp_path):
    """Non-square matrices (e.g. 2x3) are rejected."""
    f = tmp_path / "nonsquare.json"
    f.write_text('{"pae": [[0.0, 1.0, 2.0], [1.0, 0.0, 3.0]]}', encoding="utf-8")
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[2, 3])


def test_pae_dimension_mismatch_rejected(tmp_path):
    """Square matrix whose dimension does not match sequence length is rejected."""
    f = tmp_path / "dim_mismatch.json"
    f.write_text('{"pae": [[0.0, 1.0], [1.0, 0.0]]}', encoding="utf-8")  # 2x2
    with pytest.raises(PAEValidationError):
        validate_pae_matrix_file(f, expected_lengths=[5])  # Expected 5x5


def test_pae_missing_file_raises_structure_file_not_found(tmp_path):
    """Non-existent PAE file raises StructureFileNotFoundError."""
    f = tmp_path / "nonexistent.json"
    with pytest.raises(StructureFileNotFoundError):
        validate_pae_matrix_file(f, expected_lengths=[2])


# ============================================================================
# 3. CONFIDENCE AND pLDDT PROVENANCE TESTS
# ============================================================================

def test_confidence_unverified_provenance_rejects_b_factors(tmp_path):
    """In unverified mode, B-factors are strictly omitted from pLDDT."""
    f = tmp_path / "struct.pdb"
    _write_pdb_chain(f, "AC", b_factor=85.0)
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "AC", chain_id="A", confidence_provenance="unverified")
    assert result.confidence_metadata.confidence_available is False
    assert result.confidence_metadata.mean_plddt is None
    assert result.confidence_metadata.plddt_values is None
    assert result.confidence_metadata.confidence_provenance == "unverified"


def test_confidence_user_declared_provenance_preserved(tmp_path):
    """user_declared provenance extracts B-factors with explicit provenance preserved."""
    f = tmp_path / "struct.pdb"
    _write_pdb_chain(f, "AC", b_factor=88.0)
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "AC", chain_id="A", confidence_provenance="user_declared")
    assert result.confidence_metadata.confidence_available is True
    assert result.confidence_metadata.mean_plddt == 88.0
    assert result.confidence_metadata.confidence_provenance == "user_declared"
    assert any("user declaration" in w.lower() for w in result.confidence_metadata.confidence_warnings)


def test_confidence_adapter_verified_provenance_preserved(tmp_path):
    """Verify that ExternalStructureImportAdapter quarantines caller-supplied 'adapter_verified' to 'user_declared'."""
    f = tmp_path / "struct.pdb"
    _write_pdb_chain(f, "AC", b_factor=92.5)
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand", "AC", chain_id="A", confidence_provenance="adapter_verified")
    assert result.confidence_metadata.confidence_available is True
    assert result.confidence_metadata.mean_plddt == 92.5
    # Strict trust boundary: external import cannot claim adapter_verified
    assert result.confidence_metadata.confidence_provenance == "user_declared"
    assert any("quarantined to 'user_declared'" in w for w in result.confidence_metadata.confidence_warnings)
    assert any("unverified user declaration" in w.lower() for w in result.confidence_metadata.confidence_warnings)


def test_confidence_plddt_range_validation():
    """ConfidenceMetadata rejects pLDDT outside [0.0, 100.0]."""
    with pytest.raises(ValueError):
        ConfidenceMetadata(plddt_values=[105.0])
    with pytest.raises(ValueError):
        ConfidenceMetadata(mean_plddt=-5.0)


# ============================================================================
# 4. MOCK CONTAMINATION ENFORCEMENT TESTS
# ============================================================================

def test_mock_comparison_rejected_by_default(tmp_path):
    """StructuralComparator.compare() must reject mock structures by default."""
    parser = StructureParser()
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    _write_pdb_chain(f_t, "ACDEF")
    _write_pdb_chain(f_c, "ACDEF")

    target = parser.parse(f_t, is_mock=False)
    candidate_mock = parser.parse(f_c, is_mock=True)

    comparator = StructuralComparator()
    with pytest.raises(MockContaminationError) as exc_info:
        comparator.compare(target, candidate_mock)
    assert "mock quarantine" in str(exc_info.value).lower()


def test_mock_target_rejected(tmp_path):
    """StructuralComparator.compare() rejects mock target structure."""
    parser = StructureParser()
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    _write_pdb_chain(f_t, "ACDEF")
    _write_pdb_chain(f_c, "ACDEF")

    target_mock = parser.parse(f_t, is_mock=True)
    candidate = parser.parse(f_c, is_mock=False)

    comparator = StructuralComparator()
    with pytest.raises(MockContaminationError) as exc_info:
        comparator.compare(target_mock, candidate)
    assert "target structure" in str(exc_info.value).lower()


def test_mock_isolated_test_opt_in_allows_comparison(tmp_path):
    """Explicit allow_mock=True permits isolated comparisons for synthetic testing."""
    parser = StructureParser()
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    _write_pdb_chain(f_t, "ACDEF")
    _write_pdb_chain(f_c, "ACDEF")

    target = parser.parse(f_t, is_mock=True)
    candidate = parser.parse(f_c, is_mock=True)

    comparator = StructuralComparator()
    res = comparator.compare(target, candidate, allow_mock=True)
    assert res.target_is_mock is True
    assert res.candidate_is_mock is True
    assert res.ca_rmsd_angstrom is not None


def test_genuine_structures_remain_comparable(tmp_path):
    """Genuine non-mock structures compare successfully without allow_mock."""
    parser = StructureParser()
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    _write_pdb_chain(f_t, "ACDEF")
    _write_pdb_chain(f_c, "ACDEF")

    target = parser.parse(f_t, is_mock=False)
    candidate = parser.parse(f_c, is_mock=False)

    comparator = StructuralComparator()
    res = comparator.compare(target, candidate)
    assert res.target_is_mock is False
    assert res.candidate_is_mock is False
    assert res.ca_rmsd_angstrom is not None


def test_mock_provenance_survives_external_import(tmp_path):
    """Mock header in external PDB is flagged and persists through external import."""
    f = tmp_path / "mock.pdb"
    content = "REMARK 999 SYNTHETIC TEST FIXTURE\n" + f.read_text(encoding="utf-8") if f.exists() else "REMARK 999 SYNTHETIC TEST FIXTURE\n"
    _write_pdb_chain(f, "ACDEF")
    f.write_text("REMARK 999 SYNTHETIC TEST FIXTURE\n" + f.read_text(encoding="utf-8"), encoding="utf-8")

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand_mock", "ACDEF", chain_id="A")
    assert result.is_mock is True
    assert any("synthetic test double" in w.lower() for w in result.warnings)


# ============================================================================
# 5. PREDICTION RESULT PROVENANCE PRESERVATION TESTS
# ============================================================================

def test_result_provenance_preservation(tmp_path):
    """Verifies all backward-compatible provenance fields are exposed on StructurePredictionResult."""
    f = tmp_path / "prov.pdb"
    _write_pdb_chain(f, "ACDEF", chain="B")
    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(f, "cand_prov", "ACDEF", chain_id="B")

    # Complete candidate sequence preserved
    assert result.input_sequence == "ACDEF"
    # Observed structure sequence preserved separately
    assert result.observed_sequence == "ACDEF"
    # Selected chain preserved
    assert result.selected_chain == "B"
    # Candidate SHA256 preserved
    assert len(result.sequence_sha256) == 64
    # Structure file SHA256 preserved
    assert len(result.structure_file_sha256) == 64
    # Concordance classification exposed
    assert isinstance(result.concordance_classification, dict)
    assert result.concordance_classification["exact_match"] is True
    # Residue mapping exposed
    assert isinstance(result.residue_mapping_provenance, dict)
    assert result.residue_mapping_provenance["is_alignment_unique"] is True
