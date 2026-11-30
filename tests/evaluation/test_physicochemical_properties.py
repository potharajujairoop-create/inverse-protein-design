"""Tests for in silico physicochemical property calculations via Biopython ProtParam (Feature D)."""
import pytest
from sequence_validation.evaluator import CandidateSequenceEvaluator


@pytest.fixture
def evaluator():
    return CandidateSequenceEvaluator()


def test_standard_sequence_properties(evaluator):
    """Verifies that all 4 biophysical descriptors are calculated for a canonical sequence."""
    seq = "NLYIQWLKDGGPSSGRPPPS"  # Trp-cage TC5b
    props = evaluator.calculate_physicochemical_properties(seq)

    assert props.status == "calculated"
    assert props.error_message is None

    # Check molecular weight (expected ~2169.4 Da)
    assert props.molecular_weight_da is not None
    assert 2100.0 < props.molecular_weight_da < 2200.0

    # Check GRAVY (expected negative, hydrophilic)
    assert props.gravy is not None
    assert -1.5 < props.gravy < 0.0

    # Check pI (expected basic due to Arg, Lys: ~8.6)
    assert props.isoelectric_point is not None
    assert 7.0 < props.isoelectric_point < 10.0

    # Check instability index
    assert props.instability_index is not None
    assert props.instability_index > 0.0


def test_single_residue_properties(evaluator):
    """Verifies property calculation on a 1-residue sequence."""
    props = evaluator.calculate_physicochemical_properties("A")
    assert props.status == "calculated"
    assert props.molecular_weight_da is not None
    assert 80.0 < props.molecular_weight_da < 100.0
    assert props.gravy == 1.8
    assert props.isoelectric_point is not None


def test_empty_sequence_properties(evaluator):
    """Verifies that empty sequences return status 'failed' with None metrics rather than 0.0."""
    props = evaluator.calculate_physicochemical_properties("")
    assert props.status == "failed"
    assert props.molecular_weight_da is None
    assert props.gravy is None
    assert props.isoelectric_point is None
    assert props.instability_index is None
    assert props.error_message is not None


def test_unsupported_amino_acid_handling(evaluator):
    """Verifies that sequences with non-canonical/ambiguous residues return status 'unsupported'."""
    props = evaluator.calculate_physicochemical_properties("ACDXEF")
    assert props.status == "unsupported"
    assert props.molecular_weight_da is None
    assert props.gravy is None
    assert props.isoelectric_point is None
    assert props.instability_index is None
    assert "unsupported" in props.error_message


def test_evaluate_candidate_empty_yields_none_properties(evaluator):
    """Verifies that evaluate_candidate on invalid/empty sequence sets physicochemical_properties to None."""
    eval_res = evaluator.evaluate_candidate("")
    assert eval_res.validation_status == "invalid"
    assert eval_res.physicochemical_properties is None
    assert eval_res.alignment is None
