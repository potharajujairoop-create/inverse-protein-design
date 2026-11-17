"""Kabsch algorithm for optimal rigid-body structural superposition using SVD with reflection correction."""
from __future__ import annotations

from typing import List, Optional, Tuple, Union
import numpy as np

from structure_evaluation.exceptions import (
    DegenerateGeometryError,
    InsufficientCoordinatesError,
    SuperpositionError,
)
from structure_evaluation.models import SuperpositionResult


class KabschSuperposition:
    """
    Computes optimal rigid-body rotation and translation between two corresponding sets of 3D C-alpha coordinates.
    
    Mathematical Formulation (Row-Vector Convention):
    Given target coordinates P in R^{N x 3} and candidate coordinates Q in R^{N x 3}:
        P_centroid = (1/N) * sum(P_i)
        Q_centroid = (1/N) * sum(Q_i)
        Centered coordinates: P_tilde = P - P_centroid, Q_tilde = Q - Q_centroid
        Cross-covariance: H = Q_tilde^T * P_tilde in R^{3 x 3}
        SVD: H = U * Sigma * V^T
        Determinant sign check: d = det(U * V^T)
        Reflection correction: D = diag(1, 1, sign(d))
        Optimal rotation: R = U * D * V^T
        Translation: t = P_centroid - Q_centroid * R
        Transformed coordinates: Q' = Q * R + t
    
    Guarantees:
    - Strict proper rotation: det(R) = +1 (reflections strictly corrected).
    - Zero in-place mutation of input coordinate matrices.
    - Robust detection of collinear and degenerate geometry.
    - Rejection of non-finite (NaN/Inf) coordinates.
    """

    def __init__(self, collinearity_threshold: float = 1e-6):
        self.collinearity_threshold = collinearity_threshold

    def superimpose(
        self,
        target_coords: Union[np.ndarray, List[List[float]]],
        candidate_coords: Union[np.ndarray, List[List[float]]],
    ) -> SuperpositionResult:
        """
        Calculates optimal superposition of candidate coordinates onto target coordinates.

        Args:
            target_coords: Array or list of shape [N, 3] target coordinates.
            candidate_coords: Array or list of shape [N, 3] candidate coordinates.

        Returns:
            SuperpositionResult containing rotation matrix, translation vector,
            transformed coordinates, per-residue distances, and stability telemetry.
            
        Raises:
            InsufficientCoordinatesError: If N < 3.
            DegenerateGeometryError: If coordinates are non-finite or collinear.
        """
        # Defensive copy to avoid any in-place modification
        P = np.array(target_coords, dtype=np.float64, copy=True)
        Q = np.array(candidate_coords, dtype=np.float64, copy=True)

        if P.ndim != 2 or P.shape[1] != 3:
            raise SuperpositionError(f"Target coordinates must have shape [N, 3], got {P.shape}")
        if Q.ndim != 2 or Q.shape[1] != 3:
            raise SuperpositionError(f"Candidate coordinates must have shape [N, 3], got {Q.shape}")
        if P.shape[0] != Q.shape[0]:
            raise SuperpositionError(f"Coordinate counts must match, got {P.shape[0]} vs {Q.shape[0]}")

        N = P.shape[0]
        if N < 3:
            raise InsufficientCoordinatesError(
                f"Superposition requires at least 3 valid coordinate pairs, got N={N}"
            )

        if not np.all(np.isfinite(P)) or not np.all(np.isfinite(Q)):
            raise DegenerateGeometryError("Coordinate arrays contain non-finite values (NaN or Inf).")

        warnings: List[str] = []

        # 1. Centroids
        p_centroid = np.mean(P, axis=0)
        q_centroid = np.mean(Q, axis=0)

        # 2. Centered coordinates
        P_tilde = P - p_centroid
        Q_tilde = Q - q_centroid

        # 3. Covariance matrix H = Q_tilde^T * P_tilde
        H = np.dot(Q_tilde.T, P_tilde)

        # 4. SVD
        try:
            U, S, Vt = np.linalg.svd(H)
        except Exception as svd_err:
            raise SuperpositionError(f"SVD decomposition failed: {str(svd_err)}") from svd_err

        # Check for collinearity / degeneracy
        # S contains singular values in descending order: S[0] >= S[1] >= S[2]
        geometry_valid = True
        if S[1] < self.collinearity_threshold:
            geometry_valid = False
            warnings.append(
                f"Degenerate collinear coordinate set detected (S[1]={S[1]:.2e} < {self.collinearity_threshold}). "
                "Rotation matrix is under-determined around the longitudinal axis."
            )

        # 5. Reflection correction
        # det(U * Vt)
        det_raw = np.linalg.det(np.dot(U, Vt))
        D = np.eye(3, dtype=np.float64)
        if det_raw < 0:
            D[2, 2] = -1.0
            warnings.append("Reflection detected and corrected to ensure a proper rotation (det(R) = +1).")

        # 6. Optimal rotation matrix
        R = np.dot(np.dot(U, D), Vt)
        det_R = float(np.linalg.det(R))

        if not np.isclose(det_R, 1.0, atol=1e-4):
            geometry_valid = False
            warnings.append(f"Rotation matrix determinant deviates from +1.0: det(R) = {det_R:.6f}")

        # 7. Translation vector: Q' = Q * R + t
        # Centered relation: Q' - P_centroid = (Q - Q_centroid) * R
        # Q' = Q * R - Q_centroid * R + P_centroid => t = P_centroid - Q_centroid * R
        t = p_centroid - np.dot(q_centroid, R)

        # 8. Transformed coordinates
        Q_prime = np.dot(Q, R) + t

        # 9. Per-residue Euclidean distances
        diff = P - Q_prime
        distances = np.sqrt(np.sum(diff ** 2, axis=1)).tolist()

        # Format tuples for immutable Pydantic model
        rotation_tuple = (
            (float(R[0, 0]), float(R[0, 1]), float(R[0, 2])),
            (float(R[1, 0]), float(R[1, 1]), float(R[1, 2])),
            (float(R[2, 0]), float(R[2, 1]), float(R[2, 2])),
        )
        translation_tuple = (float(t[0]), float(t[1]), float(t[2]))
        p_cent_tuple = (float(p_centroid[0]), float(p_centroid[1]), float(p_centroid[2]))
        q_cent_tuple = (float(q_centroid[0]), float(q_centroid[1]), float(q_centroid[2]))
        s_vals_tuple = (float(S[0]), float(S[1]), float(S[2]))

        transformed_coords_list = [
            (float(row[0]), float(row[1]), float(row[2])) for row in Q_prime
        ]

        return SuperpositionResult(
            rotation_matrix=rotation_tuple,
            translation_vector=translation_tuple,
            target_centroid=p_cent_tuple,
            candidate_centroid=q_cent_tuple,
            transformed_candidate_coordinates=transformed_coords_list,
            per_residue_distances=[round(d, 6) for d in distances],
            valid_coordinate_pair_count=N,
            determinant_of_rotation=round(det_R, 6),
            singular_values=s_vals_tuple,
            geometry_valid=geometry_valid,
            warnings=warnings,
        )
