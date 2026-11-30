"""Unit tests for sequence-based structural residue alignment and identifier preservation."""
from pathlib import Path
import pytest

from structure_evaluation.models import StructureRecord
from structure_evaluation.residue_alignment import ResidueAligner
from structure_evaluation.structure_parser import StructureParser


def _pdb_line(idx: int, name: str, res: str, chain: str, resseq: int, x: float, y: float, z: float, icode: str = " ", elem: str = "C") -> str:
    return f"ATOM  {idx:5d}  {name:<3s} {res:3s} {chain:1s}{resseq:4d}{icode:1s}   {x:8.3f}{y:8.3f}{z:8.3f}  1.00 20.00          {elem:>2s}\n"


def test_align_identical_structures():
    """Verifies alignment between identical 1L2Y structures."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    parser = StructureParser()
    target = parser.parse(pdb_path, structure_id="target_1l2y", chain_id="A")
    candidate = parser.parse(pdb_path, structure_id="cand_1l2y", chain_id="A")

    aligner = ResidueAligner()
    result = aligner.align(target, candidate)

    assert result.sequence_identity == 1.0
    assert result.sequence_similarity == 1.0
    assert result.total_alignment_columns == 20
    assert result.matched_residue_count == 20
    assert result.identity_count == 20
    assert result.substitution_count == 0
    assert result.gap_count == 0
    assert result.is_alignment_unique is True
    assert len(result.aligned_residue_pairs) == 20

    # Verify both biological identifiers are preserved
    for i, pair in enumerate(result.aligned_residue_pairs):
        assert pair.target_sequence_index == i
        assert pair.candidate_sequence_index == i
        assert pair.target_resseq == i + 1
        assert pair.candidate_resseq == i + 1
        assert pair.target_chain_id == "A"
        assert pair.candidate_chain_id == "A"
        assert pair.target_has_ca is True
        assert pair.candidate_has_ca is True
        assert pair.coordinate_pair_available is True
        assert pair.exclusion_reason is None


def test_align_single_substitution(tmp_path):
    """Verifies that single amino acid substitution is detected and mapped."""
    # Target: ALA-GLY-VAL, Candidate: ALA-SER-VAL
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.2, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 2, 4.5, 1.2, 0.0, elem="C"),
        _pdb_line(5, "N", "VAL", "A", 3, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "VAL", "A", 3, 7.5, 2.0, 0.0, elem="C"),
        "END\n",
    ])
    pdb_c = "".join([
        _pdb_line(1, "N", "ALA", "A", 10, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 10, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "SER", "A", 11, 3.0, 1.2, 0.0, elem="N"),
        _pdb_line(4, "CA", "SER", "A", 11, 4.5, 1.2, 0.0, elem="C"),
        _pdb_line(5, "N", "VAL", "A", 12, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "VAL", "A", 12, 7.5, 2.0, 0.0, elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "target.pdb"
    f_c = tmp_path / "cand.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_c)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="A")

    aligner = ResidueAligner()
    result = aligner.align(target, candidate)

    assert result.identity_count == 2
    assert result.substitution_count == 1
    assert result.sequence_identity == round(2 / 3, 4)

    # Position 1 is GLY vs SER (substitution)
    pair_1 = result.aligned_residue_pairs[1]
    assert pair_1.target_amino_acid == "G"
    assert pair_1.candidate_amino_acid == "S"
    assert pair_1.residue_identity is False
    assert pair_1.target_resseq == 2
    assert pair_1.candidate_resseq == 11
    assert pair_1.coordinate_pair_available is True


def test_align_with_missing_ca_residue(tmp_path):
    """Verifies that missing C-alpha residues are flagged with exclusion_reason."""
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.2, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 2, 4.5, 1.2, 0.0, elem="C"),
        "END\n",
    ])
    # Candidate GLY 2 has NO C-alpha
    pdb_c = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.2, 0.0, elem="N"),
        _pdb_line(4, "C", "GLY", "A", 2, 4.5, 1.2, 0.0, elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_c)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="A")

    aligner = ResidueAligner()
    result = aligner.align(target, candidate)

    assert result.aligned_residue_pairs[0].coordinate_pair_available is True
    assert result.aligned_residue_pairs[1].coordinate_pair_available is False
    assert result.aligned_residue_pairs[1].exclusion_reason == "missing_candidate_ca"


def test_align_insertion_and_deletion(tmp_path):
    """Verifies gap handling in insertions and deletions."""
    # Target: ALA-VAL (2 residues), Candidate: ALA-GLY-VAL (3 residues)
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "VAL", "A", 2, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "VAL", "A", 2, 7.5, 2.0, 0.0, elem="C"),
        "END\n",
    ])
    pdb_c = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.4, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "GLY", "A", 2, 3.0, 1.2, 0.0, elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 2, 4.5, 1.2, 0.0, elem="C"),
        _pdb_line(5, "N", "VAL", "A", 3, 6.0, 2.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "VAL", "A", 3, 7.5, 2.0, 0.0, elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_c)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="A")

    aligner = ResidueAligner()
    result = aligner.align(target, candidate)

    assert result.total_alignment_columns == 3
    assert result.gap_count == 1

    # Check that the gap position in target has exclusion_reason='target_gap'
    gap_pairs = [p for p in result.aligned_residue_pairs if p.exclusion_reason == "target_gap"]
    assert len(gap_pairs) == 1
    assert gap_pairs[0].candidate_amino_acid == "G"
    assert gap_pairs[0].target_amino_acid is None


def test_align_insertion_codes_preserved(tmp_path):
    """Verifies that insertion codes on both target and candidate are preserved."""
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 14, 0.0, 0.0, 0.0, icode=" ", elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 14, 1.4, 0.0, 0.0, icode=" ", elem="C"),
        _pdb_line(3, "N", "GLY", "A", 14, 3.0, 1.2, 0.0, icode="A", elem="N"),
        _pdb_line(4, "CA", "GLY", "A", 14, 4.5, 1.2, 0.0, icode="A", elem="C"),
        "END\n",
    ])
    pdb_c = "".join([
        _pdb_line(1, "N", "ALA", "B", 20, 0.0, 0.0, 0.0, icode=" ", elem="N"),
        _pdb_line(2, "CA", "ALA", "B", 20, 1.4, 0.0, 0.0, icode=" ", elem="C"),
        _pdb_line(3, "N", "GLY", "B", 20, 3.0, 1.2, 0.0, icode="B", elem="N"),
        _pdb_line(4, "CA", "GLY", "B", 20, 4.5, 1.2, 0.0, icode="B", elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_c)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="B")

    aligner = ResidueAligner()
    result = aligner.align(target, candidate)

    assert result.aligned_residue_pairs[0].target_resseq == 14
    assert result.aligned_residue_pairs[0].target_icode == " "
    assert result.aligned_residue_pairs[0].candidate_resseq == 20
    assert result.aligned_residue_pairs[0].candidate_chain_id == "B"

    assert result.aligned_residue_pairs[1].target_resseq == 14
    assert result.aligned_residue_pairs[1].target_icode == "A"
    assert result.aligned_residue_pairs[1].candidate_resseq == 20
    assert result.aligned_residue_pairs[1].candidate_icode == "B"


def test_align_ambiguous_repetitive_sequences(tmp_path):
    """Verifies that multiple co-optimal alignments are flagged as ambiguous."""
    # Repetitive sequences generate multiple co-optimal alignments
    pdb_t = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.0, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "ALA", "A", 2, 2.0, 0.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "ALA", "A", 2, 3.0, 0.0, 0.0, elem="C"),
        _pdb_line(5, "N", "ALA", "A", 3, 4.0, 0.0, 0.0, elem="N"),
        _pdb_line(6, "CA", "ALA", "A", 3, 5.0, 0.0, 0.0, elem="C"),
        _pdb_line(7, "N", "ALA", "A", 4, 6.0, 0.0, 0.0, elem="N"),
        _pdb_line(8, "CA", "ALA", "A", 4, 7.0, 0.0, 0.0, elem="C"),
        "END\n",
    ])
    pdb_c = "".join([
        _pdb_line(1, "N", "ALA", "A", 1, 0.0, 0.0, 0.0, elem="N"),
        _pdb_line(2, "CA", "ALA", "A", 1, 1.0, 0.0, 0.0, elem="C"),
        _pdb_line(3, "N", "ALA", "A", 2, 2.0, 0.0, 0.0, elem="N"),
        _pdb_line(4, "CA", "ALA", "A", 2, 3.0, 0.0, 0.0, elem="C"),
        "END\n",
    ])
    f_t = tmp_path / "t.pdb"
    f_c = tmp_path / "c.pdb"
    f_t.write_text(pdb_t)
    f_c.write_text(pdb_c)

    parser = StructureParser()
    target = parser.parse(f_t, chain_id="A")
    candidate = parser.parse(f_c, chain_id="A")

    aligner = ResidueAligner()
    result = aligner.align(target, candidate)

    assert result.is_alignment_unique is False
    assert result.cooptimal_alignment_count > 1
    assert any("co-optimal alignments" in w for w in result.alignment_warnings)

