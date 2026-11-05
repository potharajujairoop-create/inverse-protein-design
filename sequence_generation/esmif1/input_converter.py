"""Input converter transforming Phase 2 ProcessedStructureResult into ESM-IF1 [L, 3, 3] coordinates."""

import math
from typing import List, Dict, Any, Optional

from input_processing.models import ProcessedStructureResult
from sequence_generation.esmif1.exceptions import InputConversionError
from sequence_generation.esmif1.models import ESMIF1InputTensors


class ESMIF1InputConverter:
    """Converts validated backbone coordinates from Phase 2 into ESM-IF1 input representation."""

    REQUIRED_ATOMS = ("N", "CA", "C")

    @classmethod
    def convert_structure(
        cls,
        structure_result: ProcessedStructureResult,
        enable_span_masking: bool = False,
    ) -> ESMIF1InputTensors:
        """
        Extracts N, CA, C backbone coordinates, drops carbonyl O, and validates shapes and values.

        Args:
            structure_result: Processed and validated structure from Phase 2.
            enable_span_masking: If True, completely missing residues are masked with infinity;
                                 if False, missing residues raise InputConversionError.

        Returns:
            ESMIF1InputTensors containing [L, 3, 3] coordinates and validity masks.

        Raises:
            InputConversionError: If coordinates contain NaN, partial atoms, or unsupported missing data.
        """
        if not structure_result.extracted_sequence:
            raise InputConversionError("Target structure contains empty amino acid sequence.")

        L = structure_result.sequence_length
        backbone_coords = structure_result.backbone_coordinates

        # Check required atom keys exist in backbone dictionary
        for atom_name in cls.REQUIRED_ATOMS:
            if atom_name not in backbone_coords:
                raise InputConversionError(
                    f"Required backbone atom '{atom_name}' is missing from structure coordinates dictionary."
                )

        coords_3d: List[List[List[float]]] = []
        coord_mask: List[bool] = []
        masked_positions: List[int] = []

        n_list = backbone_coords["N"]
        ca_list = backbone_coords["CA"]
        c_list = backbone_coords["C"]

        if len(n_list) != L or len(ca_list) != L or len(c_list) != L:
            raise InputConversionError(
                f"Backbone coordinate length mismatch with sequence length ({L}): "
                f"N={len(n_list)}, CA={len(ca_list)}, C={len(c_list)}."
            )

        for i in range(L):
            pos_n = n_list[i]
            pos_ca = ca_list[i]
            pos_c = c_list[i]

            # Case 1: All 3 atoms are None (completely missing residue)
            if pos_n is None and pos_ca is None and pos_c is None:
                if not enable_span_masking:
                    resseq = structure_result.residue_mappings[i].pdb_resseq if i < len(structure_result.residue_mappings) else i
                    raise InputConversionError(
                        f"Missing complete backbone coordinates at residue index {i} (PDB resseq {resseq}). "
                        f"Span masking is disabled (enable_span_masking=False)."
                    )
                # Assign infinity coordinates for span masking
                coords_3d.append([
                    [float("inf"), float("inf"), float("inf")],
                    [float("inf"), float("inf"), float("inf")],
                    [float("inf"), float("inf"), float("inf")],
                ])
                coord_mask.append(False)
                masked_positions.append(i)
                continue

            # Case 2: Incomplete atoms within residue (some present, some None)
            missing_in_res = []
            if pos_n is None: missing_in_res.append("N")
            if pos_ca is None: missing_in_res.append("CA")
            if pos_c is None: missing_in_res.append("C")

            if missing_in_res:
                resseq = structure_result.residue_mappings[i].pdb_resseq if i < len(structure_result.residue_mappings) else i
                raise InputConversionError(
                    f"Residue index {i} (PDB resseq {resseq}) has partial backbone atoms missing: {missing_in_res}. "
                    f"ESM-IF1 requires all three N, CA, C atoms to establish local geometric coordinate frames."
                )

            # Case 3: All 3 atoms are present; inspect coordinates for NaN / Inf
            atom_positions = [pos_n, pos_ca, pos_c]
            atom_coords: List[List[float]] = []
            has_nan = False
            has_unexplained_inf = False

            for atom_idx, pos in enumerate(atom_positions):
                atom_label = cls.REQUIRED_ATOMS[atom_idx]
                if not isinstance(pos, (list, tuple)) or len(pos) != 3:
                    raise InputConversionError(
                        f"Invalid coordinate shape for residue {i}, atom '{atom_label}': expected 3D point, got {pos}."
                    )
                c_vals = []
                for val in pos:
                    f_val = float(val)
                    if math.isnan(f_val):
                        has_nan = True
                    elif math.isinf(f_val):
                        has_unexplained_inf = True
                    c_vals.append(f_val)
                atom_coords.append(c_vals)

            if has_nan:
                resseq = structure_result.residue_mappings[i].pdb_resseq if i < len(structure_result.residue_mappings) else i
                raise InputConversionError(
                    f"Non-finite NaN coordinate detected at residue {i} (PDB resseq {resseq}). "
                    f"NaN coordinates corrupt spatial distance calculation and must be rejected."
                )

            if has_unexplained_inf:
                # If individual atoms have infinity, check if intentional mask
                if not enable_span_masking:
                    resseq = structure_result.residue_mappings[i].pdb_resseq if i < len(structure_result.residue_mappings) else i
                    raise InputConversionError(
                        f"Unexplained infinity coordinate detected at residue {i} (PDB resseq {resseq}) "
                        f"with enable_span_masking=False."
                    )
                coords_3d.append([
                    [float("inf"), float("inf"), float("inf")],
                    [float("inf"), float("inf"), float("inf")],
                    [float("inf"), float("inf"), float("inf")],
                ])
                coord_mask.append(False)
                masked_positions.append(i)
                continue

            # Complete and finite
            coords_3d.append(atom_coords)
            coord_mask.append(True)

        residue_meta = [rm.model_dump() for rm in structure_result.residue_mappings]

        return ESMIF1InputTensors(
            structure_id=structure_result.structure_id,
            chain_id=structure_result.selected_chain,
            sequence=structure_result.extracted_sequence,
            sequence_length=L,
            coords=coords_3d,
            coord_mask=coord_mask,
            masked_positions=masked_positions,
            residue_mappings=residue_meta,
        )
