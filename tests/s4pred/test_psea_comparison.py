"""Tests for Biotite P-SEA target backbone secondary structure assignment and comparison."""
from pathlib import Path
import pytest

from sequence_generation.s4pred.psea_evaluator import (
    assign_target_psea,
    compare_prediction_to_target,
)


def test_assign_target_psea_1l2y():
    """Verifies that P-SEA assigns the expected Trp-cage secondary structure on sample_data/1L2Y.pdb."""
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        pytest.skip("sample_data/1L2Y.pdb not found")

    assigned_sse, is_resolved, res_ids = assign_target_psea(pdb_path, chain_id="A")

    assert len(assigned_sse) == 20
    assert len(is_resolved) == 20
    assert all(is_resolved)
    assert len(res_ids) == 20

    # Trp-cage N-terminal alpha helix spans residues 2 to 9 (0-indexed 1..8)
    assert assigned_sse == "CHHHHHHHHCCCCCCCCCCC"
    assert assigned_sse.count("H") == 8
    assert assigned_sse.count("C") == 12
    assert assigned_sse.count("E") == 0


def test_compare_prediction_to_target_perfect_match():
    """Verifies Q3 agreement is 100.0% when prediction exactly matches target."""
    target_sse = "CHHHHHHHHCCCCCCCCCCC"
    pred_sse   = "CHHHHHHHHCCCCCCCCCCC"

    comp = compare_prediction_to_target(
        predicted_sse=pred_sse,
        target_assigned_sse=target_sse,
        structure_id="1L2Y",
        chain_id="A"
    )

    assert comp.q3_target_agreement == 100.0
    assert comp.comparable_residues == 20
    assert comp.unresolved_residues == 0
    assert comp.confusion_matrix["H"]["H"] == 8
    assert comp.confusion_matrix["C"]["C"] == 12
    assert comp.class_precision["H"] == 1.0
    assert comp.class_recall["H"] == 1.0
    assert comp.class_f1["H"] == 1.0


def test_compare_prediction_to_target_with_mismatches():
    """Verifies confusion matrix and metrics with known mismatches."""
    target_sse = "HHHHCCCC"
    pred_sse   = "HHCCCCEE"  # 2 H match, 2 H predicted as C, 2 C match, 2 C predicted as E

    comp = compare_prediction_to_target(
        predicted_sse=pred_sse,
        target_assigned_sse=target_sse
    )

    # 4 matches out of 8 = 50.0%
    assert comp.q3_target_agreement == 50.0
    assert comp.comparable_residues == 8
    assert comp.confusion_matrix["H"]["H"] == 2
    assert comp.confusion_matrix["H"]["C"] == 2
    assert comp.confusion_matrix["C"]["C"] == 2
    assert comp.confusion_matrix["C"]["E"] == 2
    # H: TP=2, FP=0 -> Precision=1.0, Recall=2/4=0.5, F1 = 2*1*0.5 / 1.5 = 0.6667
    assert comp.class_precision["H"] == 1.0
    assert comp.class_recall["H"] == 0.5
    assert comp.class_f1["H"] == 0.6667


def test_compare_prediction_to_target_unresolved_exclusion():
    """Verifies that unresolved target residues are excluded from Q3 denominator."""
    target_sse = "HHHHCCCC"
    pred_sse   = "CCCCCCCC"
    # Residues 0, 1, 2, 3 are unresolved (False)
    resolved   = [False, False, False, False, True, True, True, True]

    comp = compare_prediction_to_target(
        predicted_sse=pred_sse,
        target_assigned_sse=target_sse,
        is_resolved=resolved
    )

    # Only residues 4..7 evaluated: all target C and predicted C -> 4 matches out of 4 = 100%
    assert comp.comparable_residues == 4
    assert comp.unresolved_residues == 4
    assert comp.q3_target_agreement == 100.0
