"""Unit tests for C-alpha RMSD calculation."""
import numpy as np
import pytest

from structure_evaluation.exceptions import StructureEvaluationError
from structure_evaluation.rmsd import calculate_ca_rmsd


def test_rmsd_zero_for_identical():
    """Verifies that all-zero distances yield exactly 0.0 RMSD."""
    distances = [0.0, 0.0, 0.0, 0.0]
    rmsd = calculate_ca_rmsd(distances)
    assert rmsd == 0.0


def test_rmsd_known_distances():
    """Verifies RMSD calculation for known distances."""
    # sqrt( (3^2 + 4^2) / 2 ) = sqrt( 25 / 2 ) = sqrt(12.5) ~= 3.5355
    distances = [3.0, 4.0]
    rmsd = calculate_ca_rmsd(distances)
    assert np.isclose(rmsd, np.sqrt(12.5), atol=1e-4)


def test_rmsd_empty_list_raises():
    """Verifies that empty distance list raises StructureEvaluationError."""
    with pytest.raises(StructureEvaluationError):
        calculate_ca_rmsd([])


def test_rmsd_non_finite_raises():
    """Verifies that NaN or Inf in distances array raises StructureEvaluationError."""
    with pytest.raises(StructureEvaluationError):
        calculate_ca_rmsd([1.0, np.nan, 2.0])

    with pytest.raises(StructureEvaluationError):
        calculate_ca_rmsd([1.0, np.inf, 2.0])
