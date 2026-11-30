"""Unit tests for Kabsch optimal rigid-body superposition."""
import numpy as np
import pytest

from structure_evaluation.exceptions import (
    DegenerateGeometryError,
    InsufficientCoordinatesError,
    SuperpositionError,
)
from structure_evaluation.superposition import KabschSuperposition


def test_superposition_identical_coordinates():
    """Verifies that superimposing identical coordinates yields zero translation and identity rotation."""
    P = np.array([
        [0.0, 0.0, 0.0],
        [1.0, 2.0, 3.0],
        [4.0, 1.0, 5.0],
        [2.0, 3.0, 1.0],
    ])
    Q = P.copy()

    kabsch = KabschSuperposition()
    result = kabsch.superimpose(P, Q)

    assert result.geometry_valid is True
    assert np.isclose(result.determinant_of_rotation, 1.0, atol=1e-5)
    assert np.allclose(result.per_residue_distances, 0.0, atol=1e-6)
    assert np.allclose(result.translation_vector, [0.0, 0.0, 0.0], atol=1e-6)


def test_superposition_known_translation():
    """Verifies recovery of known pure translation."""
    P = np.array([
        [0.0, 0.0, 0.0],
        [1.5, 0.0, 0.0],
        [0.0, 2.0, 0.0],
        [0.0, 0.0, 3.0],
    ])
    t_true = np.array([12.5, -7.2, 55.0])
    Q = P + t_true

    kabsch = KabschSuperposition()
    result = kabsch.superimpose(P, Q)

    assert result.geometry_valid is True
    assert np.isclose(result.determinant_of_rotation, 1.0, atol=1e-5)
    assert np.allclose(result.per_residue_distances, 0.0, atol=1e-6)
    # The optimal rotation should be identity
    R = np.array(result.rotation_matrix)
    assert np.allclose(R, np.eye(3), atol=1e-5)


def test_superposition_known_rotation_and_translation():
    """Verifies recovery of combined 3D rotation and translation."""
    P = np.array([
        [1.0, 2.0, 3.0],
        [4.0, 1.0, 0.0],
        [2.0, 5.0, 2.0],
        [0.0, 1.0, 6.0],
        [5.0, 3.0, 4.0],
    ])

    # 45-degree rotation around Y axis
    theta = np.pi / 4
    R_known = np.array([
        [np.cos(theta), 0.0, np.sin(theta)],
        [0.0, 1.0, 0.0],
        [-np.sin(theta), 0.0, np.cos(theta)],
    ])
    t_known = np.array([10.0, -20.0, 30.0])

    Q = np.dot(P, R_known.T) + t_known

    kabsch = KabschSuperposition()
    result = kabsch.superimpose(P, Q)

    assert result.geometry_valid is True
    assert np.isclose(result.determinant_of_rotation, 1.0, atol=1e-5)
    assert np.allclose(result.per_residue_distances, 0.0, atol=1e-5)


def test_superposition_reflection_prevention():
    """Verifies that reflection is strictly prevented and det(R) remains +1.0."""
    # Non-planar coordinate set
    P = np.array([
        [1.0, 2.0, 3.0],
        [4.0, 5.0, 6.0],
        [7.0, 8.0, 10.0],
        [2.0, 6.0, 8.0],
    ])
    # Pure reflection across Z plane
    Q = P.copy()
    Q[:, 2] = -Q[:, 2]

    kabsch = KabschSuperposition()
    result = kabsch.superimpose(P, Q)

    # Determinant must be +1 (a proper rotation), NOT -1 (a reflection)
    assert np.isclose(result.determinant_of_rotation, 1.0, atol=1e-5)
    # Because reflection was prevented, residual distances must be non-zero
    assert np.mean(result.per_residue_distances) > 0.1
    assert any("Reflection detected and corrected" in w for w in result.warnings)


def test_superposition_collinear_coordinates():
    """Verifies warning detection when coordinates are collinear."""
    # 4 points on the X axis
    P = np.array([
        [0.0, 0.0, 0.0],
        [1.0, 0.0, 0.0],
        [2.0, 0.0, 0.0],
        [3.0, 0.0, 0.0],
    ])
    Q = P + np.array([0.0, 5.0, 0.0])

    kabsch = KabschSuperposition(collinearity_threshold=1e-5)
    result = kabsch.superimpose(P, Q)

    # Geometry must be flagged invalid for collinearity
    assert result.geometry_valid is False
    assert any("collinear" in w.lower() for w in result.warnings)


def test_superposition_fewer_than_three_points_raises():
    """Verifies that fewer than 3 coordinate pairs raises InsufficientCoordinatesError."""
    P = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])
    Q = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])

    kabsch = KabschSuperposition()
    with pytest.raises(InsufficientCoordinatesError):
        kabsch.superimpose(P, Q)


def test_superposition_non_finite_coordinates_raises():
    """Verifies that NaN or Inf coordinates raise DegenerateGeometryError."""
    P_nan = np.array([[np.nan, 0.0, 0.0], [1.0, 1.0, 1.0], [2.0, 2.0, 2.0]])
    Q = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0], [2.0, 2.0, 2.0]])

    kabsch = KabschSuperposition()
    with pytest.raises(DegenerateGeometryError):
        kabsch.superimpose(P_nan, Q)

    P_inf = np.array([[np.inf, 0.0, 0.0], [1.0, 1.0, 1.0], [2.0, 2.0, 2.0]])
    with pytest.raises(DegenerateGeometryError):
        kabsch.superimpose(P_inf, Q)


def test_superposition_source_coordinates_not_mutated():
    """Verifies that input coordinate matrices are never mutated in-place."""
    P_orig = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    Q_orig = np.array([[5.0, 5.0, 5.0], [6.0, 7.0, 8.0], [9.0, 10.0, 11.0]])

    P_copy = P_orig.copy()
    Q_copy = Q_orig.copy()

    kabsch = KabschSuperposition()
    kabsch.superimpose(P_orig, Q_orig)

    assert np.array_equal(P_orig, P_copy)
    assert np.array_equal(Q_orig, Q_copy)
