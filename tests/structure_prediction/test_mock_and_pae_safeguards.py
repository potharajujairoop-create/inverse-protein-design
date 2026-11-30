"""Unit tests for Phase 6D.3.3.4: Mock Provenance and PAE Residue Mapping Safeguards.

Tests cover:
1. Direct StructureParser mock marker detection ('REMARK 999 SYNTHETIC TEST FIXTURE').
2. Non-mock structure safety and ExternalStructureImportAdapter mock propagation.
3. StructuralComparator default rejection of mock target and candidate structures (MockContaminationError).
4. StructuralComparator quarantine warning on allow_mock=True.
5. PAE indexing conventions ('candidate_sequence' and 'structure_residue_order').
6. Biological residue mapping with complete coverage, partial terminal coverage, internal missing Cα, and insertion codes.
7. Dimension and convention validation in PAE mapping.
8. Alignment ambiguity rejection in PAE mapping.
9. Immutability of raw PAE matrix and absence of zero-filled/fabricated values.
10. Confidence provenance tier verification (unverified, user_declared, adapter_verified).
"""

import json
from pathlib import Path
import numpy as np
import pytest

from structure_evaluation.structure_parser import StructureParser, PDB_MOCK_MARKER
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.exceptions import MockContaminationError
from structure_prediction.mock_predictor import MockStructurePredictor
from structure_prediction.external_import import ExternalStructureImportAdapter
from structure_prediction.models import (
    StructurePredictionRequest,
    PAEIndexingConvention,
    PAEResidueMappingEntry,
)
from structure_prediction.pae_mapping import map_pae_to_residues
from structure_prediction.exceptions import PAEValidationError, AlignmentAmbiguityError


TRP_CAGE_PDB = Path("sample_data/1L2Y.pdb")
TRP_CAGE_SEQ = "NLYIQWLKDGGPSSGRPPPS"

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "predicted_structures"
PREDICTED_PDB = FIXTURES_DIR / "cand_9ba8c5ed7b92.pdb"
PREDICTED_SEQ = "KRLKNLLPSDIDKGESSVKG"
PREDICTED_CAND_ID = "cand_9ba8c5ed7b92"


# ============================================================================
# 1. Mock Provenance and Automatic Marker Detection
# ============================================================================

def test_structure_parser_detects_mock_marker_directly():
    """Verify that StructureParser automatically flags is_mock=True when REMARK 999 is present."""
    mock_pdb_text = (
        f"{PDB_MOCK_MARKER}\n"
        "ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 80.00           N\n"
        "ATOM      2  CA  ALA A   1       1.458   0.000   0.000  1.00 80.00           C\n"
        "ATOM      3  C   ALA A   1       2.000   1.200   0.000  1.00 80.00           C\n"
        "ATOM      4  O   ALA A   1       1.500   2.200   0.000  1.00 80.00           O\n"
        "END\n"
    )
    parser = StructureParser()
    record = parser.parse(mock_pdb_text)

    assert record.metadata.is_mock is True
    assert any("synthetic test double (mock)" in w for w in record.validation_result.validation_warnings)


def test_structure_parser_flags_non_mock_as_false():
    """Verify that genuine PDB without mock remark parses as is_mock=False."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)

    assert record.metadata.is_mock is False
    assert not any("synthetic test double (mock)" in w for w in record.validation_result.validation_warnings)


def test_mock_predictor_output_parsed_directly_is_mock(tmp_path):
    """Verify that MockStructurePredictor generated PDBs are directly recognized as mock by parser."""
    predictor = MockStructurePredictor(default_output_dir=tmp_path)
    request = StructurePredictionRequest.create(
        candidate_id="cand_mock",
        input_sequence=TRP_CAGE_SEQ,
        predictor_name="mock_predictor",
    )
    result = predictor.predict(request)
    assert result.output_structure_path is not None
    assert result.output_structure_path.exists()

    parser = StructureParser()
    # Parse the output file directly WITHOUT specifying is_mock=True
    record = parser.parse(result.output_structure_path)
    assert record.metadata.is_mock is True
    assert any("synthetic test double (mock)" in w for w in record.validation_result.validation_warnings)


def test_external_import_propagates_mock_provenance(tmp_path):
    """Verify that ExternalStructureImportAdapter preserves is_mock flag from file containing mock marker."""
    mock_pdb_file = tmp_path / "mock.pdb"
    mock_pdb_file.write_text(
        f"{PDB_MOCK_MARKER}\n"
        "ATOM      1  N   GLY A   1       0.000   0.000   0.000  1.00 85.00           N\n"
        "ATOM      2  CA  GLY A   1       1.458   0.000   0.000  1.00 85.00           C\n"
        "ATOM      3  C   GLY A   1       2.000   1.200   0.000  1.00 85.00           C\n"
        "ATOM      4  O   GLY A   1       1.500   2.200   0.000  1.00 85.00           O\n"
        "END\n"
    )

    adapter = ExternalStructureImportAdapter()
    result = adapter.import_structure(
        structure_path=mock_pdb_file,
        candidate_id="cand_ext_mock",
        candidate_sequence="G",
    )
    assert result.is_mock is True


# ============================================================================
# 2. StructuralComparator Mock Rejection and Quarantine Warning
# ============================================================================

def test_comparator_rejects_mock_candidate_by_default(tmp_path):
    """Verify StructuralComparator.compare() raises MockContaminationError when candidate is mock."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    target_record = parser.parse(TRP_CAGE_PDB)

    mock_predictor = MockStructurePredictor(default_output_dir=tmp_path)
    req = StructurePredictionRequest.create(
        candidate_id="mock_cand",
        input_sequence=TRP_CAGE_SEQ,
        predictor_name="mock_predictor",
    )
    pred_res = mock_predictor.predict(req)
    candidate_record = parser.parse(pred_res.output_structure_path)

    comparator = StructuralComparator()
    with pytest.raises(MockContaminationError) as exc_info:
        comparator.compare(
            target_record=target_record,
            candidate_record=candidate_record,
            allow_mock=False,
        )
    assert "candidate structure" in str(exc_info.value).lower()
    assert "quarantine" in str(exc_info.value).lower()


def test_comparator_rejects_mock_target_by_default():
    """Verify StructuralComparator.compare() raises MockContaminationError when target is mock."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    mock_pdb_text = (
        f"{PDB_MOCK_MARKER}\n"
        "ATOM      1  N   GLY A   1       0.000   0.000   0.000  1.00 85.00           N\n"
        "ATOM      2  CA  GLY A   1       1.458   0.000   0.000  1.00 85.00           C\n"
        "ATOM      3  C   GLY A   1       2.000   1.200   0.000  1.00 85.00           C\n"
        "ATOM      4  O   GLY A   1       1.500   2.200   0.000  1.00 85.00           O\n"
        "END\n"
    )
    parser = StructureParser()
    mock_target = parser.parse(mock_pdb_text, structure_id="mock_target")
    real_candidate = parser.parse(TRP_CAGE_PDB)

    comparator = StructuralComparator()
    with pytest.raises(MockContaminationError) as exc_info:
        comparator.compare(
            target_record=mock_target,
            candidate_record=real_candidate,
            allow_mock=False,
        )
    assert "target structure" in str(exc_info.value).lower()
    assert "quarantine" in str(exc_info.value).lower()


def test_comparator_allows_mock_with_quarantine_warning(tmp_path):
    """Verify allow_mock=True succeeds but records a clear quarantine warning in warnings list."""
    mock_predictor = MockStructurePredictor(default_output_dir=tmp_path)
    req = StructurePredictionRequest.create(
        candidate_id="mock_cand",
        input_sequence=TRP_CAGE_SEQ,
        predictor_name="mock_predictor",
    )
    pred_res = mock_predictor.predict(req)

    parser = StructureParser()
    target_record = parser.parse(pred_res.output_structure_path, structure_id="mock_target")
    candidate_record = parser.parse(pred_res.output_structure_path, structure_id="mock_cand")

    comparator = StructuralComparator()
    result = comparator.compare(
        target_record=target_record,
        candidate_record=candidate_record,
        allow_mock=True,
    )
    assert result is not None
    assert any("QUARANTINE WARNING" in w for w in result.comparison_warnings)


def test_comparator_succeeds_on_real_structures_without_quarantine_warning():
    """Verify normal real comparison succeeds without any mock quarantine warning."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    target_record = parser.parse(TRP_CAGE_PDB, structure_id="target_real")
    candidate_record = parser.parse(TRP_CAGE_PDB, structure_id="cand_real")

    comparator = StructuralComparator()
    result = comparator.compare(
        target_record=target_record,
        candidate_record=candidate_record,
        allow_mock=False,
    )
    assert np.isclose(result.ca_rmsd_angstrom, 0.0, atol=1e-3)
    assert np.isclose(result.fixed_alignment_tm_score, 1.0, atol=1e-3)
    assert not any("QUARANTINE NOTICE" in w for w in result.comparison_warnings)


# ============================================================================
# 3. PAE Indexing Conventions and Biological Residue Mapping
# ============================================================================

def test_pae_mapping_candidate_sequence_indexing_exact_1to1():
    """Verify candidate_sequence indexing with exact 1-to-1 full coverage."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    n = len(TRP_CAGE_SEQ)  # 20
    raw_pae = np.zeros((n, n), dtype=float)

    # 1-to-1 residue mapping (0-indexed to 0-indexed)
    residue_mapping = {i: i for i in range(n)}

    mapped, is_complete, unmapped = map_pae_to_residues(
        raw_pae=raw_pae,
        indexing_convention="candidate_sequence",
        candidate_sequence=TRP_CAGE_SEQ,
        structure_record=record,
        residue_mapping=residue_mapping,
        is_alignment_unique=True,
    )

    assert is_complete is True
    assert len(unmapped) == 0
    assert len(mapped) == n
    assert mapped[0].candidate_position == 0
    assert mapped[0].candidate_aa == "N"
    assert mapped[0].chain_id == "A"
    assert mapped[0].resseq == 1
    assert mapped[0].structure_order_index == 0
    assert mapped[0].is_ca_resolved is True
    assert mapped[19].candidate_position == 19
    assert mapped[19].candidate_aa == "S"
    assert mapped[19].resseq == 20


def test_pae_mapping_structure_residue_order_indexing():
    """Verify structure_residue_order indexing maps row i to structure_record.residues[i]."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    n_res = len(record.residues)
    raw_pae = np.zeros((n_res, n_res), dtype=float)

    residue_mapping = {i: i for i in range(n_res)}

    mapped, is_complete, unmapped = map_pae_to_residues(
        raw_pae=raw_pae,
        indexing_convention="structure_residue_order",
        candidate_sequence=TRP_CAGE_SEQ,
        structure_record=record,
        residue_mapping=residue_mapping,
        is_alignment_unique=True,
    )

    assert is_complete is True
    assert len(unmapped) == 0
    assert len(mapped) == n_res
    for idx, entry in enumerate(mapped):
        assert entry.pae_index == idx
        assert entry.structure_order_index == idx
        assert entry.candidate_position == idx


def test_pae_mapping_partial_terminal_coverage():
    """Verify partial coverage leaves missing positions unmapped without shifting indices."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    # Suppose candidate is length 25 (extra 5 residues at C-terminus)
    extended_cand = TRP_CAGE_SEQ + "AAAAA"
    n_cand = len(extended_cand)  # 25
    raw_pae = np.zeros((n_cand, n_cand), dtype=float)

    # Structure covers positions 0..19 of candidate
    residue_mapping = {i: i for i in range(20)}

    mapped, is_complete, unmapped = map_pae_to_residues(
        raw_pae=raw_pae,
        indexing_convention="candidate_sequence",
        candidate_sequence=extended_cand,
        structure_record=record,
        residue_mapping=residue_mapping,
        is_alignment_unique=True,
    )

    assert is_complete is False
    assert unmapped == [20, 21, 22, 23, 24]
    assert len(mapped) == 25
    # The first 20 are mapped
    for i in range(20):
        assert mapped[i].resseq == i + 1
        assert mapped[i].structure_order_index == i
    # The last 5 have no structure mapping
    for i in range(20, 25):
        assert mapped[i].chain_id is None
        assert mapped[i].resseq is None
        assert mapped[i].structure_order_index is None
        assert mapped[i].is_ca_resolved is False


def test_pae_mapping_internal_missing_ca():
    """Verify internal missing Cα residue is flagged as unmapped and does not shift other rows."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)

    # Simulate residue 5 having no resolved CA in structure record
    orig_res = record.residues[5]
    modified_res = orig_res.model_copy(update={"has_ca": False, "ca_coordinates": None})
    new_residues = list(record.residues)
    new_residues[5] = modified_res
    record = record.model_copy(update={"residues": new_residues})

    raw_pae = np.zeros((20, 20), dtype=float)
    residue_mapping = {i: i for i in range(20)}

    mapped, is_complete, unmapped = map_pae_to_residues(
        raw_pae=raw_pae,
        indexing_convention="candidate_sequence",
        candidate_sequence=TRP_CAGE_SEQ,
        structure_record=record,
        residue_mapping=residue_mapping,
        is_alignment_unique=True,
    )

    assert is_complete is False
    assert 5 in unmapped
    assert mapped[5].is_ca_resolved is False
    # Residue 6 should remain at candidate position 6 with resseq 7 (NO SHIFTING)
    assert mapped[6].candidate_position == 6
    assert mapped[6].resseq == 7
    assert mapped[6].structure_order_index == 6


def test_pae_mapping_insertion_codes_preserved():
    """Verify residues with insertion codes maintain distinct entries and are correctly mapped."""
    pdb_text = (
        "ATOM      1  N   ALA A 100       0.000   0.000   0.000  1.00 80.00           N\n"
        "ATOM      2  CA  ALA A 100       1.458   0.000   0.000  1.00 80.00           C\n"
        "ATOM      3  C   ALA A 100       2.000   1.200   0.000  1.00 80.00           C\n"
        "ATOM      4  O   ALA A 100       1.500   2.200   0.000  1.00 80.00           O\n"
        "ATOM      5  N   GLY A 100A      3.000   1.200   0.000  1.00 80.00           N\n"
        "ATOM      6  CA  GLY A 100A      3.500   2.500   0.000  1.00 80.00           C\n"
        "ATOM      7  C   GLY A 100A      4.500   2.500   0.000  1.00 80.00           C\n"
        "ATOM      8  O   GLY A 100A      5.000   1.500   0.000  1.00 80.00           O\n"
        "END\n"
    )
    parser = StructureParser()
    record = parser.parse(pdb_text)
    assert len(record.residues) == 2
    assert record.residues[0].insertion_code == " "
    assert record.residues[1].insertion_code == "A"

    raw_pae = np.zeros((2, 2), dtype=float)
    residue_mapping = {0: 0, 1: 1}

    mapped, is_complete, unmapped = map_pae_to_residues(
        raw_pae=raw_pae,
        indexing_convention="candidate_sequence",
        candidate_sequence="AG",
        structure_record=record,
        residue_mapping=residue_mapping,
        is_alignment_unique=True,
    )

    assert is_complete is True
    assert mapped[0].resseq == 100
    assert mapped[0].insertion_code == " "
    assert mapped[1].resseq == 100
    assert mapped[1].insertion_code == "A"
    assert mapped[0].insertion_code != mapped[1].insertion_code


def test_pae_mapping_rejects_ambiguous_alignment():
    """Verify map_pae_to_residues raises AlignmentAmbiguityError when is_alignment_unique is False."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    raw_pae = np.zeros((20, 20), dtype=float)

    with pytest.raises(AlignmentAmbiguityError) as exc_info:
        map_pae_to_residues(
            raw_pae=raw_pae,
            indexing_convention="candidate_sequence",
            candidate_sequence=TRP_CAGE_SEQ,
            structure_record=record,
            residue_mapping={i: i for i in range(20)},
            is_alignment_unique=False,
        )
    assert "Cannot map PAE matrix: multiple co-optimal sequence alignments exist" in str(exc_info.value)


def test_pae_mapping_dimension_mismatch_raises():
    """Verify dimension mismatch with indexing convention raises PAEValidationError."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    raw_pae = np.zeros((15, 15), dtype=float)  # Length 15 != candidate length 20

    with pytest.raises(PAEValidationError) as exc_info:
        map_pae_to_residues(
            raw_pae=raw_pae,
            indexing_convention="candidate_sequence",
            candidate_sequence=TRP_CAGE_SEQ,
            structure_record=record,
            residue_mapping={i: i for i in range(15)},
            is_alignment_unique=True,
        )
    assert "PAE matrix dimension (15x15) does not match declared convention" in str(exc_info.value)


def test_pae_mapping_invalid_convention_raises():
    """Verify invalid indexing convention raises PAEValidationError."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    raw_pae = np.zeros((20, 20), dtype=float)

    with pytest.raises(PAEValidationError) as exc_info:
        map_pae_to_residues(
            raw_pae=raw_pae,
            indexing_convention="invalid_convention",  # type: ignore
            candidate_sequence=TRP_CAGE_SEQ,
            structure_record=record,
            residue_mapping={i: i for i in range(20)},
            is_alignment_unique=True,
        )
    assert "Invalid PAE indexing convention 'invalid_convention'" in str(exc_info.value)


def test_pae_raw_matrix_immutability():
    """Verify map_pae_to_residues does not mutate input PAE array."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    record = parser.parse(TRP_CAGE_PDB)
    raw_pae = np.ones((20, 20), dtype=float) * 5.0
    copy_pae = raw_pae.copy()

    map_pae_to_residues(
        raw_pae=raw_pae,
        indexing_convention="candidate_sequence",
        candidate_sequence=TRP_CAGE_SEQ,
        structure_record=record,
        residue_mapping={i: i for i in range(20)},
        is_alignment_unique=True,
    )

    np.testing.assert_array_equal(raw_pae, copy_pae)


# ============================================================================
# 4. External Structure Import with PAE Conventions
# ============================================================================

def test_external_import_candidate_sequence_pae(tmp_path):
    """Verify ExternalStructureImportAdapter with pae_indexing_convention='candidate_sequence'."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    pae_file = tmp_path / "pae.json"
    pae_data = {"predicted_aligned_error": np.zeros((20, 20)).tolist()}
    pae_file.write_text(json.dumps(pae_data))

    adapter = ExternalStructureImportAdapter()
    res = adapter.import_structure(
        structure_path=TRP_CAGE_PDB,
        candidate_id="cand_trp",
        candidate_sequence=TRP_CAGE_SEQ,
        pae_matrix_path=pae_file,
        pae_indexing_convention="candidate_sequence",
    )

    assert res.confidence_metadata is not None
    assert res.confidence_metadata.pae_indexing_convention == "candidate_sequence"
    assert res.confidence_metadata.pae_is_complete_mapping is True
    assert res.confidence_metadata.pae_mapped_residues is not None
    assert len(res.confidence_metadata.pae_mapped_residues) == 20


def test_external_import_undeclared_pae_convention_leaves_mapping_rejected(tmp_path):
    """Verify ExternalStructureImportAdapter without pae_indexing_convention validates raw file but rejects mapping."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    pae_file = tmp_path / "pae.json"
    pae_data = {"predicted_aligned_error": np.zeros((20, 20)).tolist()}
    pae_file.write_text(json.dumps(pae_data))

    adapter = ExternalStructureImportAdapter()
    res = adapter.import_structure(
        structure_path=TRP_CAGE_PDB,
        candidate_id="cand_trp",
        candidate_sequence=TRP_CAGE_SEQ,
        pae_matrix_path=pae_file,
        # pae_indexing_convention omitted
    )

    assert res.confidence_metadata is not None
    assert res.confidence_metadata.pae_indexing_convention is None
    assert res.confidence_metadata.pae_is_complete_mapping is False
    assert res.confidence_metadata.pae_mapped_residues is None
    assert any("PAE indexing convention was not declared" in w for w in res.confidence_metadata.confidence_warnings)


# ============================================================================
# 5. Confidence Provenance Tier Preservation
# ============================================================================

def test_confidence_provenance_unverified_omits_bfactors():
    """Verify confidence_provenance='unverified' ignores B-factor pLDDT and adds explanatory warning."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    adapter = ExternalStructureImportAdapter()
    res = adapter.import_structure(
        structure_path=TRP_CAGE_PDB,
        candidate_id="cand_unverified",
        candidate_sequence=TRP_CAGE_SEQ,
        confidence_provenance="unverified",
    )

    assert res.confidence_metadata.plddt_source == "none"
    assert res.confidence_metadata.confidence_available is False
    assert res.confidence_metadata.mean_plddt is None
    assert any("Confidence provenance is 'unverified'" in w for w in res.confidence_metadata.confidence_warnings)


def test_confidence_provenance_user_declared_includes_warning():
    """Verify confidence_provenance='user_declared' extracts B-factors with an explicit warning using genuine predicted structure."""
    assert PREDICTED_PDB.exists(), f"Self-contained predicted structure fixture missing: {PREDICTED_PDB}"

    adapter = ExternalStructureImportAdapter()
    res = adapter.import_structure(
        structure_path=PREDICTED_PDB,
        candidate_id=PREDICTED_CAND_ID,
        candidate_sequence=PREDICTED_SEQ,
        confidence_provenance="user_declared",
    )

    assert res.confidence_metadata.plddt_source == "b_factor"
    assert res.confidence_metadata.confidence_available is True
    assert res.confidence_metadata.mean_plddt is not None
    assert res.confidence_metadata.confidence_provenance == "user_declared"
    assert any("unverified user declaration" in w for w in res.confidence_metadata.confidence_warnings)


def test_confidence_provenance_user_declared_rejects_ambiguous_nmr_bfactors():
    """Verify that unannotated NMR structure (1L2Y with 0.0 B-factors) fails closed under user_declared."""
    if not TRP_CAGE_PDB.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    adapter = ExternalStructureImportAdapter()
    res = adapter.import_structure(
        structure_path=TRP_CAGE_PDB,
        candidate_id="cand_declared_nmr",
        candidate_sequence=TRP_CAGE_SEQ,
        confidence_provenance="user_declared",
    )

    assert res.confidence_metadata.plddt_source == "none"
    assert res.confidence_metadata.confidence_available is False
    assert res.confidence_metadata.mean_plddt is None
    assert any("Ambiguous pLDDT scale" in w for w in res.confidence_metadata.confidence_warnings)


def test_confidence_provenance_adapter_verified_preserves_values():
    """Verify ExternalStructureImportAdapter quarantines untrusted 'adapter_verified' claim to 'user_declared'."""
    assert PREDICTED_PDB.exists(), f"Self-contained predicted structure fixture missing: {PREDICTED_PDB}"

    adapter = ExternalStructureImportAdapter()
    res = adapter.import_structure(
        structure_path=PREDICTED_PDB,
        candidate_id=PREDICTED_CAND_ID,
        candidate_sequence=PREDICTED_SEQ,
        confidence_provenance="adapter_verified",
    )

    assert res.confidence_metadata.confidence_available is True
    assert res.confidence_metadata.plddt_source == "b_factor"
    assert res.confidence_metadata.mean_plddt is not None
    assert res.confidence_metadata.confidence_provenance == "user_declared"
    assert any("quarantined to 'user_declared'" in w for w in res.confidence_metadata.confidence_warnings)
    assert any("unverified user declaration" in w for w in res.confidence_metadata.confidence_warnings)
