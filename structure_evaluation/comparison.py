"""Structural comparison engine combining residue alignment, Kabsch superposition, RMSD, and TM-score."""
from __future__ import annotations

from typing import List, Optional, Tuple
import numpy as np

from structure_evaluation.exceptions import (
    DegenerateGeometryError,
    InsufficientCoordinatesError,
    MockContaminationError,
    StructureEvaluationError,
)
from structure_evaluation.models import (
    AlignedResiduePair,
    ResidueAlignmentResult,
    StructuralComparisonResult,
    StructureRecord,
)
from structure_evaluation.residue_alignment import ResidueAligner
from structure_evaluation.rmsd import calculate_ca_rmsd
from structure_evaluation.superposition import KabschSuperposition
from structure_evaluation.tm_score import calculate_fixed_alignment_tm_score, compute_d0


class StructuralComparator:
    """
    Executes comprehensive structural comparison between a target and candidate structure.
    
    Steps:
    1. Computes sequence-based residue alignment and explicit residue-pair mapping.
    2. Filters mutually resolved C-alpha coordinate pairs.
    3. Evaluates optimal Kabsch rigid-body superposition with reflection correction.
    4. Calculates C-alpha RMSD in Ångströms across superposed pairs.
    5. Calculates fixed-alignment TM-like score with target-length normalization.
    6. Assembles an immutable StructuralComparisonResult preserving provenance and audit warnings.
    """

    def __init__(
        self,
        residue_aligner: Optional[ResidueAligner] = None,
        superimposer: Optional[KabschSuperposition] = None,
    ):
        self.aligner = residue_aligner or ResidueAligner()
        self.superimposer = superimposer or KabschSuperposition()

    def compare(
        self,
        target_record: StructureRecord,
        candidate_record: StructureRecord,
        allow_mock: bool = False,
    ) -> StructuralComparisonResult:
        """
        Compares two structures and returns a complete StructuralComparisonResult.

        Args:
            target_record: Parsed target StructureRecord.
            candidate_record: Parsed candidate StructureRecord.
            allow_mock: Explicit opt-in required to allow comparisons involving synthetic mock doubles.

        Returns:
            StructuralComparisonResult containing alignment, superposition, RMSD, and TM-score.
        """
        # 0. Scientific Mock Quarantine Guard
        if not allow_mock and (target_record.metadata.is_mock or candidate_record.metadata.is_mock):
            culprits = []
            if target_record.metadata.is_mock:
                culprits.append(f"target structure '{target_record.metadata.structure_id}'")
            if candidate_record.metadata.is_mock:
                culprits.append(f"candidate structure '{candidate_record.metadata.structure_id}'")
            raise MockContaminationError(
                f"Scientific structural comparison rejected due to mock quarantine: {', '.join(culprits)} "
                "is flagged as a synthetic test double (mock). Isolated synthetic comparisons require explicit 'allow_mock=True'."
            )

        # 1. Residue Alignment
        aln_res: ResidueAlignmentResult = self.aligner.align(target_record, candidate_record)

        target_len = target_record.sequence_length
        cand_len = candidate_record.sequence_length

        target_resolved_ca = target_record.validation_result.resolved_ca_count
        cand_resolved_ca = candidate_record.validation_result.resolved_ca_count

        target_cov = target_record.validation_result.coordinate_coverage
        cand_cov = candidate_record.validation_result.coordinate_coverage

        mapped_pairs = aln_res.matched_residue_count

        # 2. Extract mutually resolved coordinate pairs
        valid_t_coords: List[List[float]] = []
        valid_c_coords: List[List[float]] = []
        excluded_count = 0

        target_res_dict = {
            r.sequence_index: r.ca_coordinates for r in target_record.residues if r.has_ca and r.ca_coordinates
        }
        cand_res_dict = {
            r.sequence_index: r.ca_coordinates for r in candidate_record.residues if r.has_ca and r.ca_coordinates
        }

        for pair in aln_res.aligned_residue_pairs:
            if pair.coordinate_pair_available:
                t_idx = pair.target_sequence_index
                c_idx = pair.candidate_sequence_index
                if t_idx in target_res_dict and c_idx in cand_res_dict:
                    valid_t_coords.append(target_res_dict[t_idx])
                    valid_c_coords.append(cand_res_dict[c_idx])
                else:
                    excluded_count += 1
            else:
                if pair.target_sequence_index is not None and pair.candidate_sequence_index is not None:
                    excluded_count += 1

        valid_pair_count = len(valid_t_coords)

        # 3. Superposition & Metrics
        rmsd_val: Optional[float] = None
        tm_score_val: Optional[float] = None
        d0_val: Optional[float] = None
        rot_matrix: Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]] = None
        trans_vector: Optional[Tuple[float, float, float]] = None
        geom_valid = True

        comp_warnings: List[str] = list(aln_res.alignment_warnings)
        comp_errors: List[str] = []

        if target_record.metadata.is_mock or candidate_record.metadata.is_mock:
            comp_warnings.append(
                "QUARANTINE WARNING: Comparison was performed with allow_mock=True on synthetic mock structure(s). "
                "This result is strictly quarantined from production scientific ranking."
            )

        if valid_pair_count >= 3:
            try:
                super_res = self.superimposer.superimpose(valid_t_coords, valid_c_coords)
                rot_matrix = super_res.rotation_matrix
                trans_vector = super_res.translation_vector
                geom_valid = super_res.geometry_valid
                comp_warnings.extend(super_res.warnings)

                # RMSD calculation
                rmsd_val = calculate_ca_rmsd(super_res.per_residue_distances)

                # TM-score calculation
                tm_res = calculate_fixed_alignment_tm_score(
                    distances=super_res.per_residue_distances,
                    target_length=target_len,
                    candidate_length=cand_len,
                    alignment_unique=aln_res.is_alignment_unique,
                )
                tm_score_val = tm_res.fixed_alignment_tm_score
                d0_val = tm_res.d0
                comp_warnings.extend(tm_res.score_warnings)

            except InsufficientCoordinatesError as err:
                geom_valid = False
                comp_warnings.append(str(err))
            except DegenerateGeometryError as err:
                geom_valid = False
                comp_warnings.append(f"Degenerate geometry: {str(err)}")
            except Exception as err:
                geom_valid = False
                comp_errors.append(f"Superposition failed: {str(err)}")
        else:
            geom_valid = False
            comp_warnings.append(
                f"Insufficient mutually resolved C-alpha pairs (N={valid_pair_count} < 3). "
                "3D rigid-body superposition, RMSD, and TM-score cannot be calculated."
            )
            d0_val = compute_d0(target_len)

        return StructuralComparisonResult(
            target_structure_id=target_record.metadata.structure_id,
            candidate_structure_id=candidate_record.metadata.structure_id,
            target_chain_id=target_record.selected_chain,
            candidate_chain_id=candidate_record.selected_chain,
            alignment_result=aln_res,
            sequence_identity=aln_res.sequence_identity,
            alignment_unique=aln_res.is_alignment_unique,
            alignment_warnings=aln_res.alignment_warnings,
            target_residue_count=target_len,
            candidate_residue_count=cand_len,
            target_resolved_ca_count=target_resolved_ca,
            candidate_resolved_ca_count=cand_resolved_ca,
            target_coordinate_coverage=target_cov,
            candidate_coordinate_coverage=cand_cov,
            mapped_residue_pair_count=mapped_pairs,
            valid_coordinate_pair_count=valid_pair_count,
            excluded_coordinate_pair_count=excluded_count,
            ca_rmsd_angstrom=rmsd_val,
            fixed_alignment_tm_score=tm_score_val,
            d0_angstrom=d0_val,
            rotation_matrix=rot_matrix,
            translation_vector=trans_vector,
            geometry_valid=geom_valid,
            target_provenance=target_record.metadata.provenance,
            candidate_provenance=candidate_record.metadata.provenance,
            target_is_mock=target_record.metadata.is_mock,
            candidate_is_mock=candidate_record.metadata.is_mock,
            comparison_warnings=comp_warnings,
            comparison_errors=comp_errors,
        )
