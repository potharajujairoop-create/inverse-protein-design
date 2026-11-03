"""Converter transforming Phase 2 ProcessedStructureResult into ProteinMPNN tensor inputs."""

import math
from typing import List, Optional
import numpy as np

from input_processing.models import ProcessedStructureResult
from sequence_generation.proteinmpnn.models import (
    ProteinMPNNInputTensors,
    PROTEINMPNN_ALPHABET,
    AA_TO_INDEX,
    MASK_TOKEN_INDEX,
)
from sequence_generation.proteinmpnn.exceptions import InputConversionError


class ProteinMPNNInputConverter:
    """Transforms Phase 2 validated structure data into ProteinMPNN-compatible tensor structures."""

    @classmethod
    def convert_structure(
        cls,
        structure_result: ProcessedStructureResult,
        fixed_positions: Optional[List[int]] = None,
        ca_only: bool = False,
    ) -> ProteinMPNNInputTensors:
        """
        Converts ProcessedStructureResult into ProteinMPNNInputTensors.

        Args:
            structure_result: Output payload from Phase 2 preprocessing.
            fixed_positions: Optional 0-indexed residue positions to preserve as native.
            ca_only: If True, extract only Cα coordinates; if False, extract [N, CA, C, O].

        Returns:
            ProteinMPNNInputTensors populated with coordinates and masks.

        Raises:
            InputConversionError: If sequence length is zero or critical coordinates are missing.
        """
        L = structure_result.sequence_length
        if L <= 0:
            raise InputConversionError(
                "Processed structure contains no residues (sequence_length <= 0).",
                {"structure_id": structure_result.structure_id, "sequence_length": L}
            )

        coords_dict = structure_result.backbone_coordinates
        for required_atom in (["CA"] if ca_only else ["N", "CA", "C", "O"]):
            if required_atom not in coords_dict:
                raise InputConversionError(
                    f"Required backbone atom '{required_atom}' coordinate list missing from structure result.",
                    {"structure_id": structure_result.structure_id, "required_atom": required_atom}
                )

        ca_coords = coords_dict.get("CA", [])
        if len(ca_coords) != L:
            raise InputConversionError(
                f"Mismatch between Cα coordinate count ({len(ca_coords)}) and sequence length ({L}).",
                {"sequence_length": L, "ca_count": len(ca_coords)}
            )

        # Validate that all required backbone atoms have complete, finite coordinates.
        # For standard full-backbone ProteinMPNN: strictly reject missing or non-finite N, CA, C, or O coordinates.
        # Do not silently replace invalid structural coordinates with zeros.
        X: List[List[List[float]]] = []
        mask: List[float] = []

        atom_keys = ["CA"] if ca_only else ["N", "CA", "C", "O"]

        for i in range(L):
            res_atoms: List[List[float]] = []
            mapping = structure_result.residue_mappings[i] if i < len(structure_result.residue_mappings) else None
            pdb_resseq = mapping.pdb_resseq if mapping else (i + 1)
            res_name = mapping.amino_acid_1 if mapping else "?"

            for atom in atom_keys:
                atom_coord = coords_dict[atom][i]
                if atom_coord is None:
                    raise InputConversionError(
                        f"Residue {i} (PDB {pdb_resseq}:{res_name}) is missing '{atom}' backbone coordinate. "
                        "Standard ProteinMPNN requires verified, complete full-backbone coordinates (N, CA, C, O).",
                        {
                            "structure_id": structure_result.structure_id,
                            "sequence_index": i,
                            "pdb_resseq": pdb_resseq,
                            "atom": atom,
                            "reason": "MISSING_COORDINATE",
                        }
                    )

                if len(atom_coord) != 3 or any(math.isnan(v) or math.isinf(v) for v in atom_coord):
                    raise InputConversionError(
                        f"Residue {i} (PDB {pdb_resseq}:{res_name}) has non-finite or invalid '{atom}' coordinate {atom_coord}. "
                        "Invalid structural coordinates cannot be safely processed.",
                        {
                            "structure_id": structure_result.structure_id,
                            "sequence_index": i,
                            "pdb_resseq": pdb_resseq,
                            "atom": atom,
                            "coordinate": atom_coord,
                            "reason": "NON_FINITE_COORDINATE",
                        }
                    )

                res_atoms.append([float(atom_coord[0]), float(atom_coord[1]), float(atom_coord[2])])

            X.append(res_atoms)
            mask.append(1.0)

        # Native sequence tokens S
        seq_str = structure_result.extracted_sequence
        S: List[int] = []
        for aa in seq_str:
            S.append(AA_TO_INDEX.get(aa, MASK_TOKEN_INDEX))

        # Design chain mask: 1.0 = design, 0.0 = fixed
        fixed_set = set(fixed_positions or [])
        chain_M: List[float] = [
            0.0 if idx in fixed_set else 1.0
            for idx in range(L)
        ]

        # Positional residue indexing: preserve PDB numbering and gap offsets
        residue_idx: List[int] = []
        current_offset = 0
        chain_breaks = set(structure_result.chain_breaks)

        for i, mapping in enumerate(structure_result.residue_mappings):
            if i in chain_breaks:
                # Add +100 gap offset across detected chain breaks to signal physical discontinuity
                current_offset += 100
            resseq = mapping.pdb_resseq if mapping.pdb_resseq is not None else (i + 1)
            residue_idx.append(resseq + current_offset)

        # Chain encoding: 1-indexed (all ones for single chain input)
        chain_encoding_all: List[int] = [1] * L

        return ProteinMPNNInputTensors(
            structure_id=structure_result.structure_id,
            chain_id=structure_result.selected_chain,
            sequence_length=L,
            X=X,
            S=S,
            mask=mask,
            chain_M=chain_M,
            residue_idx=residue_idx,
            chain_encoding_all=chain_encoding_all,
            is_mock=False,
        )
