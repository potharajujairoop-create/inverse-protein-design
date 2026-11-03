"""Input converter transforming Phase 2 ProcessedStructureResult into official ProteinSolver contact graphs."""

from typing import List, Optional
import numpy as np

from input_processing.models import ProcessedStructureResult
from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    MASK_TOKEN_INDEX,
    AMINO_ACID_TO_IDX,
)
from sequence_generation.proteinsolver.exceptions import InputConversionError

# Normalization constants from official ProteinSolver repository
# Reference: proteinsolver/datasets/protein.py:
#   normalize_cart_distances(d) = (d - 6) / 12
#   normalize_seq_distances(s) = (s - 0) / 68.1319
CART_DIST_OFFSET = 6.0
CART_DIST_SCALE = 12.0
SEQ_DIST_SCALE = 68.1319


class ProteinSolverInputConverter:
    """Converts validated backbone structural representations into official ProteinSolver contact graphs."""

    @staticmethod
    def convert_structure(
        structure_result: ProcessedStructureResult,
        cutoff_distance: float = 12.0,
        fixed_positions: Optional[List[int]] = None,
    ) -> ProteinSolverInputGraph:
        """
        Extracts Cα coordinates from ProcessedStructureResult and constructs the contact graph
        matching official ProteinSolver conventions.
        
        Args:
            structure_result: Standardized output from Phase 2 preprocessing.
            cutoff_distance: Maximum Cα-Cα distance in Angstroms to establish an edge (default 12.0 Å).
            fixed_positions: Optional list of 0-indexed sequence positions to fix to native residue.
            
        Returns:
            ProteinSolverInputGraph instance with edge_index and 2D normalized edge_attr.
            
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
        raw_distances: List[float] = []
        edge_attr: List[List[float]] = []

        # Pairwise Euclidean distance computation
        diff = ca_array[:, np.newaxis, :] - ca_array[np.newaxis, :, :]  # [L, L, 3]
        dist_matrix = np.linalg.norm(diff, axis=-1)  # [L, L]

        for i in range(L):
            for j in range(L):
                if i != j and dist_matrix[i, j] <= cutoff_distance:
                    d = float(dist_matrix[i, j])
                    src_nodes.append(i)
                    dst_nodes.append(j)
                    raw_distances.append(round(d, 4))
                    
                    # Official ProteinSolver normalized edge features:
                    # 1. cart_distances = (d - 6) / 12
                    # 2. seq_distances = (j - i) / 68.1319
                    norm_cart = (d - CART_DIST_OFFSET) / CART_DIST_SCALE
                    norm_seq = (j - i) / SEQ_DIST_SCALE
                    edge_attr.append([round(norm_cart, 6), round(norm_seq, 6)])

        edge_index = [src_nodes, dst_nodes]

        # Initialize node features: default is all MASK (20) for inverse design
        node_features = [MASK_TOKEN_INDEX] * L
        if fixed_positions:
            fixed_set = set(fixed_positions)
            native_seq = structure_result.extracted_sequence
            for pos in fixed_set:
                if 0 <= pos < L:
                    native_aa = native_seq[pos]
                    if native_aa in AMINO_ACID_TO_IDX:
                        node_features[pos] = AMINO_ACID_TO_IDX[native_aa]

        return ProteinSolverInputGraph(
            structure_id=structure_result.structure_id,
            chain_id=structure_result.selected_chain,
            num_nodes=L,
            edge_index=edge_index,
            edge_distances=raw_distances,
            edge_attr=edge_attr,
            node_features=node_features,
            cutoff_distance=cutoff_distance,
            is_mock=False
        )
