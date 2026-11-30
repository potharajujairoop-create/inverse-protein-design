"""Tests for reference sequence comparison and mutation mapping (Feature B)."""
import pytest
from sequence_validation.evaluator import CandidateSequenceEvaluator
from input_processing.models import ResidueMapping
from input_processing.residue_mapper import ResidueMapper


@pytest.fixture
def evaluator():
    return CandidateSequenceEvaluator()


def test_identical_sequences(evaluator):
    """Verifies alignment between identical reference and candidate sequences."""
    seq = "NLYIQWLKDGGPSSGRPPPS"
    res = evaluator.align_to_reference(seq, seq)
    assert res.sequence_identity == 1.0
    assert res.sequence_similarity == 1.0
    assert res.alignment_coverage == 1.0
    assert res.num_matches == 20
    assert res.num_substitutions == 0
    assert res.num_insertions == 0
    assert res.num_deletions == 0
    assert len(res.substitutions) == 0


def test_single_substitution(evaluator):
    """Verifies detection and coordinate tracking of a single amino acid substitution."""
    ref = "NLYIQWLKDGGPSSGRPPPS"
    # Mutate position 1 (L -> A)
    cand = "NAYIQWLKDGGPSSGRPPPS"
    res = evaluator.align_to_reference(cand, ref)

    assert res.sequence_identity == 19 / 20
    assert res.num_substitutions == 1
    assert len(res.substitutions) == 1

    sub = res.substitutions[0]
    assert sub.ref_index == 1
    assert sub.cand_index == 1
    assert sub.ref_aa == "L"
    assert sub.cand_aa == "A"
    assert sub.code == "L[1]A"  # Unmapped fallback format


def test_conservative_vs_non_conservative_substitution(evaluator):
    """Verifies BLOSUM62 conservative vs non-conservative classification."""
    ref = "ACDEF"
    # I -> L is conservative in BLOSUM62 (score = 2.0 > 0)
    cand_cons = "ACDEL"
    ref_cons = "ACDEI"
    res_cons = evaluator.align_to_reference(cand_cons, ref_cons)
    assert res_cons.substitutions[0].is_conservative is True
    assert res_cons.substitutions[0].blosum62_score == 2.0

    # W -> C is non-conservative in BLOSUM62 (score = -2.0 < 0)
    cand_noncons = "ACDEC"
    ref_noncons = "ACDEW"
    res_noncons = evaluator.align_to_reference(cand_noncons, ref_noncons)
    assert res_noncons.substitutions[0].is_conservative is False
    assert res_noncons.substitutions[0].blosum62_score == -2.0


def test_multiple_substitutions(evaluator):
    """Verifies tracking of multiple non-adjacent substitutions."""
    ref = "AAAAA"
    cand = "ACAGA"
    res = evaluator.align_to_reference(cand, ref)
    assert res.num_matches == 3
    assert res.num_substitutions == 2
    assert res.sequence_identity == 0.6
    sub_indices = [s.ref_index for s in res.substitutions]
    assert sub_indices == [1, 3]


def test_insertion_detection(evaluator):
    """Verifies detection of inserted residues in candidate relative to reference."""
    ref = "ACDEF"
    cand = "ACDGEF"  # 'G' inserted between D and E
    res = evaluator.align_to_reference(cand, ref)
    assert res.num_insertions == 1
    assert len(res.insertions) == 1
    ins = res.insertions[0]
    assert ins.cand_aa == "G"
    assert ins.cand_index == 3


def test_deletion_detection(evaluator):
    """Verifies detection of deleted residues in candidate relative to reference."""
    ref = "ACDEF"
    cand = "ACEF"  # 'D' deleted
    res = evaluator.align_to_reference(cand, ref)
    assert res.num_deletions == 1
    assert len(res.deletions) == 1
    d = res.deletions[0]
    assert d.ref_aa == "D"
    assert d.ref_index == 2


def test_unequal_sequence_lengths(evaluator):
    """Verifies global alignment when candidate is substantially longer or shorter."""
    ref = "ACDEFGHIKL"
    cand_short = "ACDEF"
    res_short = evaluator.align_to_reference(cand_short, ref)
    assert res_short.sequence_identity == 5 / 10
    assert res_short.num_deletions == 5

    cand_long = "ACDEFGHIKLMNPQ"
    res_long = evaluator.align_to_reference(cand_long, ref)
    assert res_long.num_matches == 10
    assert res_long.num_insertions == 4


def test_pdb_residue_mapping_integration(evaluator):
    """
    Verifies that PDB residue numbering, insertion codes, and chain ID are accurately mapped.
    Ensures that sequence index (0-indexed) is not confused with PDB resseq.
    """
    ref = "ACD"
    cand = "AGD"  # Mutation at ref_idx 1 (C -> G)

    # Simulate PDB mapping where sequence starts at resseq=101 with chain 'B'
    mappings = [
        ResidueMapping(
            sequence_index=0, pdb_resseq=101, pdb_icode=" ", amino_acid_1="A",
            amino_acid_3="ALA", is_standard=True, has_complete_backbone=True
        ),
        ResidueMapping(
            sequence_index=1, pdb_resseq=102, pdb_icode=" ", amino_acid_1="C",
            amino_acid_3="CYS", is_standard=True, has_complete_backbone=True
        ),
        ResidueMapping(
            sequence_index=2, pdb_resseq=103, pdb_icode=" ", amino_acid_1="D",
            amino_acid_3="ASP", is_standard=True, has_complete_backbone=True
        ),
    ]
    mapper = ResidueMapper(mappings)

    res = evaluator.align_to_reference(cand, ref, residue_mappings=mapper, chain_id="B")
    assert len(res.substitutions) == 1
    sub = res.substitutions[0]
    assert sub.ref_index == 1
    assert sub.cand_index == 1
    assert sub.pdb_resseq == 102
    assert sub.pdb_icode == " "
    assert sub.chain_id == "B"
    assert sub.code == "C102G"  # Standard PDB mutation notation


def test_pdb_insertion_code_handling(evaluator):
    """Verifies that PDB insertion codes (e.g. 52A) are preserved in mutation code."""
    ref = "AC"
    cand = "AG"
    mappings = [
        ResidueMapping(
            sequence_index=0, pdb_resseq=52, pdb_icode=" ", amino_acid_1="A",
            amino_acid_3="ALA", is_standard=True, has_complete_backbone=True
        ),
        ResidueMapping(
            sequence_index=1, pdb_resseq=52, pdb_icode="A", amino_acid_1="C",
            amino_acid_3="CYS", is_standard=True, has_complete_backbone=True
        ),
    ]
    mapper = ResidueMapper(mappings)

    res = evaluator.align_to_reference(cand, ref, residue_mappings=mapper, chain_id="A")
    sub = res.substitutions[0]
    assert sub.pdb_resseq == 52
    assert sub.pdb_icode == "A"
    assert sub.code == "C52^AG"


def test_missing_or_unmapped_residue_handling(evaluator):
    """
    Verifies that unmapped or unresolved positions explicitly report None
    rather than inventing a correspondence.
    """
    ref = "ACD"
    cand = "AGD"
    # Provide mappings only for indices 0 and 2; index 1 is unmapped
    mappings = [
        ResidueMapping(
            sequence_index=0, pdb_resseq=1, pdb_icode=" ", amino_acid_1="A",
            amino_acid_3="ALA", is_standard=True, has_complete_backbone=True
        ),
        ResidueMapping(
            sequence_index=2, pdb_resseq=3, pdb_icode=" ", amino_acid_1="D",
            amino_acid_3="ASP", is_standard=True, has_complete_backbone=True
        ),
    ]
    mapper = ResidueMapper(mappings)

    res = evaluator.align_to_reference(cand, ref, residue_mappings=mapper, chain_id="A")
    sub = res.substitutions[0]
    assert sub.ref_index == 1
    assert sub.pdb_resseq is None
    assert sub.code == "C[1]G"
