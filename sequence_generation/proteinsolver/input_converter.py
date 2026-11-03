"""Input converter transforming Phase 2 ProcessedStructureResult into ProteinSolver contact graphs."""

from typing import List, Tuple, Optional
import numpy as np

from input_processing.models import ProcessedStructureResult
from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    MASK_TOKEN_INDEX,
    AA_TO_INDEX,
)
from sequence_generation.proteinsolver.exceptions import InputConversionError


class ProteinSolverInputConverter:
    """Converts validated backbone structural representations into ProteinSolver contact graphs."""

    @staticmethod
    def convert_structure(
        structure_result: ProcessedStructureResult,
        cutoff_distance: float = 12.0,
        fixed_positions: Optional[List[int]] = None,
    ) -> ProteinSolverInputGraph:
        """
        Extracts Cα coordinates from ProcessedStructureResult and constructs the contact graph.
        
        Args:
            structure_result: Standardized output from Phase 2 preprocessing.
            cutoff_distance: Maximum Cα-Cα distance in Angstroms to establish an edge.
            fixed_positions: Optional list of 0-indexed sequence positions to fix to native residue.
            
        Returns:
            ProteinSolverInputGraph instance.
            
        Raises:
            InputConversionError: If structure is incompatible or Cα coordinates are missing/corrupted.
        """
        if not structure_result.proteinsolver_compatible:
            issues = structure_result.proteinsolver_status.issues
            raise InputConversionError(
                f"Structure '{structure_result.structure_id}' is marked incompatible with ProteinSolver: {'; '.join(issues)}",
                {"issues": issues}
            )

        L = structure_result.sequence_length
        ca_coords_raw = structure_result.backbone_coordinates.get("CA", [])

        if len(ca_coords_raw) != L:
            raise InputConversionError(
                f"Length mismatch: sequence length is {L}, but CA coordinate list has {len(ca_coords_raw)} items.",
                {"expected_length": L, "actual_coords_length": len(ca_coords_raw)}
            )

        # Build numpy array of CA coordinates and verify no missing values
        ca_array = np.zeros((L, 3), dtype=np.float64)
        for i, coord in enumerate(ca_coords_raw):
            if coord is None:
                raise InputConversionError(
                    f"Residue at index {i} has missing CA coordinates; ProteinSolver requires complete CA graph.",
                    {"missing_index": i}
                )
            if len(coord) != 3 or not np.all(np.isfinite(coord)):
                raise InputConversionError(
                    f"Residue at index {i} has invalid/non-finite CA coordinates: {coord}",
                    {"invalid_index": i, "coord": coord}
                )
            ca_array[i] = coord

        # Construct contact edges (pairs i, j where distance <= cutoff_distance and i != j)
        src_nodes: List[int] = []
        dst_nodes: List[int] = []
        distances: List[float] = []

        # Vectorized pairwise Euclidean distance computation
        diff = ca_array[:, np.newaxis, :] - ca_array[np.newaxis, :, :]  # [L, L, 3]
        dist_matrix = np.linalg.norm(diff, axis=-1)  # [L, L]

        for i in range(L):
            for j in range(L):
                if i != j and dist_matrix[i, j] <= cutoff_distance:
                    src_nodes.append(i)
                    dst_nodes.append(j)
                    distances.append(round(float(dist_matrix[i, j]), 4))

        edge_index = [src_nodes, dst_nodes]

        # Initialize node features: default is all MASK (20) for inverse design
        node_features = [MASK_TOKEN_INDEX] * L
        if fixed_positions:
            fixed_set = set(fixed_positions)
            native_seq = structure_result.extracted_sequence
            for pos in fixed_set:
                if 0 <= pos < L:
                    native_aa = native_seq[pos]
                    if native_aa in AA_TO_INDEX:
                        node_features[pos] = AA_TO_INDEX[native_aa]

        return ProteinSolverInputGraph(
            structure_id=structure_result.structure_id,
            chain_id=structure_result.selected_chain,
            num_nodes=L,
            edge_index=edge_index,
            edge_distances=distances,
            node_features=node_features,
            cutoff_distance=cutoff_distance,
            is_mock=False
        )
