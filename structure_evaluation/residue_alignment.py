"""Sequence-based residue alignment engine preserving target and candidate biological identifiers."""
from __future__ import annotations

import itertools
from typing import Dict, List, Optional, Tuple

from Bio.Align import PairwiseAligner, substitution_matrices

from structure_evaluation.exceptions import AlignmentError
from structure_evaluation.models import (
    AlignedResiduePair,
    ResidueAlignmentResult,
    StructureRecord,
    StructureResidue,
)


class ResidueAligner:
    """
    Establishes biological residue correspondence between target and candidate structures
    using global Needleman-Wunsch sequence alignment with BLOSUM62 and affine gap penalties.
    
    Guarantees:
    - Preserves both target and candidate residue numbers, insertion codes, and chain IDs.
    - Never assumes identical array indices between target and candidate.
    - Detects and documents sequence alignment ambiguity (co-optimal alignments).
    - Categorizes coordinate availability and exclusion causes for every aligned position.
    """

    def __init__(
        self,
        gap_open_score: float = -10.0,
        gap_extend_score: float = -0.5,
        matrix_name: str = "BLOSUM62",
    ):
        self.gap_open_score = gap_open_score
        self.gap_extend_score = gap_extend_score
        self.matrix_name = matrix_name
        self._matrix = substitution_matrices.load(matrix_name)

        self._aligner = PairwiseAligner()
        self._aligner.mode = "global"
        self._aligner.substitution_matrix = self._matrix
        self._aligner.open_gap_score = self.gap_open_score
        self._aligner.extend_gap_score = self.gap_extend_score

    def align(
        self,
        target_record: StructureRecord,
        candidate_record: StructureRecord,
    ) -> ResidueAlignmentResult:
        """
        Computes pairwise alignment and maps corresponding residue records.

        Args:
            target_record: Parsed target StructureRecord.
            candidate_record: Parsed candidate StructureRecord.

        Returns:
            ResidueAlignmentResult containing per-residue mapping and alignment statistics.
        """
        target_seq = target_record.extracted_sequence
        cand_seq = candidate_record.extracted_sequence

        if not target_seq or not cand_seq:
            raise AlignmentError("Cannot align structures with empty extracted amino acid sequences.")

        try:
            alignments_iter = self._aligner.align(target_seq, cand_seq)
            # Sample up to 101 alignments to detect ambiguity without excessive memory use
            sample_alignments = list(itertools.islice(alignments_iter, 101))
        except Exception as e:
            raise AlignmentError(f"Pairwise alignment execution failed: {str(e)}") from e

        if not sample_alignments:
            raise AlignmentError(f"No valid alignment could be constructed between target and candidate.")

        cooptimal_count = len(sample_alignments)
        is_unique = (cooptimal_count == 1)
        primary_alignment = sample_alignments[0]
        alignment_score = float(primary_alignment.score)

        alignment_warnings: List[str] = []
        if not is_unique:
            count_str = "100+" if cooptimal_count > 100 else str(cooptimal_count)
            alignment_warnings.append(
                f"Multiple co-optimal alignments detected ({count_str} optimal variants). "
                "Primary deterministic alignment was selected; biological residue correspondence is ambiguous."
            )

        # Align strings from primary alignment
        aligned_target_str = str(primary_alignment[0])
        aligned_cand_str = str(primary_alignment[1])
        total_cols = len(aligned_target_str)

        target_residues = target_record.residues
        cand_residues = candidate_record.residues

        aligned_pairs: List[AlignedResiduePair] = []
        t_seq_idx = 0
        c_seq_idx = 0
        identity_count = 0
        positive_score_count = 0
        matched_residue_count = 0
        gap_count = 0

        for col_idx in range(total_cols):
            t_char = aligned_target_str[col_idx]
            c_char = aligned_cand_str[col_idx]

            t_res: Optional[StructureResidue] = None
            c_res: Optional[StructureResidue] = None

            if t_char != "-":
                if t_seq_idx < len(target_residues):
                    t_res = target_residues[t_seq_idx]
                t_seq_idx += 1
            else:
                gap_count += 1

            if c_char != "-":
                if c_seq_idx < len(cand_residues):
                    c_res = cand_residues[c_seq_idx]
                c_seq_idx += 1
            else:
                gap_count += 1

            is_identical = False
            sub_score: Optional[float] = None
            coord_available = False
            exclusion_reason: Optional[str] = None

            if t_char != "-" and c_char != "-":
                matched_residue_count += 1
                is_identical = (t_char == c_char)
                if is_identical:
                    identity_count += 1

                # BLOSUM62 score lookup
                try:
                    score_val = float(self._matrix.get((t_char, c_char), self._matrix.get((c_char, t_char), 0.0)))
                    sub_score = score_val
                    if score_val > 0.0:
                        positive_score_count += 1
                except Exception:
                    sub_score = None

                # Coordinate availability check
                t_has_ca = t_res.has_ca if t_res else False
                c_has_ca = c_res.has_ca if c_res else False

                if t_has_ca and c_has_ca:
                    coord_available = True
                elif not t_has_ca and not c_has_ca:
                    exclusion_reason = "missing_both_ca"
                elif not t_has_ca:
                    exclusion_reason = "missing_target_ca"
                else:
                    exclusion_reason = "missing_candidate_ca"
            else:
                # Gap position
                if t_char == "-":
                    exclusion_reason = "target_gap"
                else:
                    exclusion_reason = "candidate_gap"

            pair_record = AlignedResiduePair(
                alignment_column=col_idx,
                target_sequence_index=t_res.sequence_index if t_res else None,
                target_chain_id=t_res.chain_id if t_res else None,
                target_resseq=t_res.original_resseq if t_res else None,
                target_icode=t_res.insertion_code if t_res else " ",
                target_amino_acid=t_char if t_char != "-" else None,
                target_has_ca=t_res.has_ca if t_res else False,
                candidate_sequence_index=c_res.sequence_index if c_res else None,
                candidate_chain_id=c_res.chain_id if c_res else None,
                candidate_resseq=c_res.original_resseq if c_res else None,
                candidate_icode=c_res.insertion_code if c_res else " ",
                candidate_amino_acid=c_char if c_char != "-" else None,
                candidate_has_ca=c_res.has_ca if c_res else False,
                residue_identity=is_identical,
                substitution_score=sub_score,
                coordinate_pair_available=coord_available,
                exclusion_reason=exclusion_reason,
            )
            aligned_pairs.append(pair_record)

        target_len = len(target_seq)
        seq_identity = round(float(identity_count) / float(target_len), 4) if target_len > 0 else 0.0
        seq_similarity = round(float(positive_score_count) / float(target_len), 4) if target_len > 0 else 0.0
        substitution_count = matched_residue_count - identity_count

        return ResidueAlignmentResult(
            target_sequence=target_seq,
            candidate_sequence=cand_seq,
            alignment_score=alignment_score,
            sequence_identity=seq_identity,
            sequence_similarity=seq_similarity,
            aligned_residue_pairs=aligned_pairs,
            total_alignment_columns=total_cols,
            matched_residue_count=matched_residue_count,
            identity_count=identity_count,
            substitution_count=substitution_count,
            gap_count=gap_count,
            cooptimal_alignment_count=cooptimal_count,
            is_alignment_unique=is_unique,
            alignment_warnings=alignment_warnings,
        )
