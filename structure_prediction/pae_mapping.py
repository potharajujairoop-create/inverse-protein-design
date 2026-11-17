"""Dedicated PAE matrix indexing and biological residue mapping engine."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple
import numpy as np

from structure_evaluation.models import StructureRecord
from structure_prediction.exceptions import (
    AlignmentAmbiguityError,
    PAEValidationError,
)
from structure_prediction.models import (
    PAEIndexingConvention,
    PAEResidueMappingEntry,
)


def map_pae_to_residues(
    raw_pae: np.ndarray,
    indexing_convention: PAEIndexingConvention,
    candidate_sequence: str,
    structure_record: StructureRecord,
    residue_mapping: Dict[int, int],
    is_alignment_unique: bool = True,
) -> Tuple[List[PAEResidueMappingEntry], bool, List[int]]:
    """
    Maps rows/columns of a raw Predicted Aligned Error (PAE) matrix to biological residues.

    Guarantees:
    - Rejects ambiguous alignments (raises AlignmentAmbiguityError).
    - Validates matrix dimensions strictly against the declared indexing convention (raises PAEValidationError).
    - Preserves candidate position, chain ID, PDB residue number (resseq), insertion code (icode),
      and structure order index without collapsing or index shifting.
    - Preserves raw PAE matrix unchanged; does NOT fill missing residues with zeros or fabricate values.
    - Explicitly identifies unmapped or unresolved positions.

    Args:
        raw_pae: Square 2D numpy array containing pairwise predicted aligned errors in Angstroms.
        indexing_convention: 'candidate_sequence' or 'structure_residue_order'.
        candidate_sequence: Primary candidate amino acid sequence.
        structure_record: Parsed StructureRecord containing ordered residue records.
        residue_mapping: 0-based mapping from candidate sequence index to structure residue order index.
        is_alignment_unique: True if residue alignment is unique and unambiguous.

    Returns:
        Tuple of:
        - entries: List of PAEResidueMappingEntry records (length L).
        - is_complete: True if all matrix indices map 1:1 to resolved C-alpha residues in candidate and structure.
        - unmapped_indices: List of matrix indices that lack complete candidate or structure correspondence.
    """
    if not is_alignment_unique:
        raise AlignmentAmbiguityError(
            "Cannot map PAE matrix: multiple co-optimal sequence alignments exist with conflicting "
            "residue mappings. Biological residue correspondence cannot be deterministically resolved."
        )

    if indexing_convention not in ("candidate_sequence", "structure_residue_order"):
        raise PAEValidationError(
            f"Invalid PAE indexing convention '{indexing_convention}'. "
            "Must be explicitly declared as 'candidate_sequence' or 'structure_residue_order'."
        )

    if raw_pae.ndim != 2 or raw_pae.shape[0] != raw_pae.shape[1]:
        raise PAEValidationError(
            f"PAE matrix must be a 2D square matrix (L x L), observed shape {raw_pae.shape}."
        )

    matrix_len = raw_pae.shape[0]
    struct_residues = structure_record.residues

    # Dimension validation against declared convention
    if indexing_convention == "candidate_sequence":
        expected_len = len(candidate_sequence)
        if matrix_len != expected_len:
            raise PAEValidationError(
                f"PAE matrix dimension ({matrix_len}x{matrix_len}) does not match declared convention "
                f"'candidate_sequence' (expected candidate length {expected_len}x{expected_len}). "
                "Silent truncation, padding, or reshaping is prohibited."
            )
    elif indexing_convention == "structure_residue_order":
        expected_len = len(struct_residues)
        if matrix_len != expected_len:
            raise PAEValidationError(
                f"PAE matrix dimension ({matrix_len}x{matrix_len}) does not match declared convention "
                f"'structure_residue_order' (expected structure residue count {expected_len}x{expected_len}). "
                "Silent truncation, padding, or reshaping is prohibited."
            )

    entries: List[PAEResidueMappingEntry] = []
    unmapped_indices: List[int] = []

    if indexing_convention == "candidate_sequence":
        for i in range(matrix_len):
            cand_pos = i
            cand_aa = candidate_sequence[i]

            if i in residue_mapping:
                s_idx = residue_mapping[i]
                if s_idx < len(struct_residues):
                    res = struct_residues[s_idx]
                    has_ca = bool(res.has_ca and res.ca_coordinates is not None)
                    note = "mapped_resolved" if has_ca else "mapped_unresolved_ca"
                    if not has_ca:
                        unmapped_indices.append(i)
                    entry = PAEResidueMappingEntry(
                        pae_index=i,
                        candidate_position=cand_pos,
                        candidate_aa=cand_aa,
                        structure_order_index=s_idx,
                        structure_aa=res.one_letter_code,
                        chain_id=res.chain_id,
                        resseq=res.original_resseq,
                        insertion_code=res.insertion_code,
                        is_mapped=True,
                        is_ca_resolved=has_ca,
                        mapping_note=note,
                    )
                else:
                    unmapped_indices.append(i)
                    entry = PAEResidueMappingEntry(
                        pae_index=i,
                        candidate_position=cand_pos,
                        candidate_aa=cand_aa,
                        structure_order_index=None,
                        structure_aa=None,
                        chain_id=None,
                        resseq=None,
                        insertion_code=None,
                        is_mapped=False,
                        is_ca_resolved=False,
                        mapping_note="structure_index_out_of_bounds",
                    )
            else:
                unmapped_indices.append(i)
                entry = PAEResidueMappingEntry(
                    pae_index=i,
                    candidate_position=cand_pos,
                    candidate_aa=cand_aa,
                    structure_order_index=None,
                    structure_aa=None,
                    chain_id=None,
                    resseq=None,
                    insertion_code=None,
                    is_mapped=False,
                    is_ca_resolved=False,
                    mapping_note="unmodeled_in_structure",
                )
            entries.append(entry)

    elif indexing_convention == "structure_residue_order":
        rev_mapping = {s_idx: c_idx for c_idx, s_idx in residue_mapping.items()}

        for i in range(matrix_len):
            res = struct_residues[i]
            has_ca = bool(res.has_ca and res.ca_coordinates is not None)

            if i in rev_mapping:
                c_idx = rev_mapping[i]
                cand_aa = candidate_sequence[c_idx] if c_idx < len(candidate_sequence) else None
                note = "mapped_resolved" if has_ca else "mapped_unresolved_ca"
                if not has_ca:
                    unmapped_indices.append(i)
                entry = PAEResidueMappingEntry(
                    pae_index=i,
                    candidate_position=c_idx,
                    candidate_aa=cand_aa,
                    structure_order_index=i,
                    structure_aa=res.one_letter_code,
                    chain_id=res.chain_id,
                    resseq=res.original_resseq,
                    insertion_code=res.insertion_code,
                    is_mapped=True,
                    is_ca_resolved=has_ca,
                    mapping_note=note,
                )
            else:
                unmapped_indices.append(i)
                entry = PAEResidueMappingEntry(
                    pae_index=i,
                    candidate_position=None,
                    candidate_aa=None,
                    structure_order_index=i,
                    structure_aa=res.one_letter_code,
                    chain_id=res.chain_id,
                    resseq=res.original_resseq,
                    insertion_code=res.insertion_code,
                    is_mapped=False,
                    is_ca_resolved=has_ca,
                    mapping_note="extra_structure_residue_not_in_candidate",
                )
            entries.append(entry)

    is_complete = (len(unmapped_indices) == 0) and all(e.is_ca_resolved for e in entries)

    return entries, is_complete, unmapped_indices
