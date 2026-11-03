"""Component 5: Backbone Validator for structural integrity and model compatibility."""

from typing import List, Dict, Optional, Tuple, Set
import numpy as np

from input_processing.models import (
    ValidationMessage,
    ModelCompatibilityStatus,
    ResidueIdentifier,
)
from input_processing.sequence_extractor import ExtractedSequenceData
from input_processing.backbone_extractor import ExtractedBackboneData


# Physical distance thresholds (Angstroms)
MAX_PEPTIDE_BOND_LENGTH = 2.5    # Ideal C-N is ~1.33 A; > 2.5 A indicates chain discontinuity
MAX_CA_CA_DISTANCE = 4.5         # Ideal consecutive Cα-Cα is ~3.8 A; > 4.5 A indicates break


class ValidationReport:
    """Consolidated validation results across general and model-specific criteria."""
    def __init__(
        self,
        messages: List[ValidationMessage],
        missing_residue_gaps: List[Tuple[int, int]],  # (after_resseq, gap_size)
        chain_breaks: List[int],                      # sequence indices i where bond to i+1 is broken
        proteinsolver_status: ModelCompatibilityStatus,
        proteinmpnn_status: ModelCompatibilityStatus,
        esmif1_status: ModelCompatibilityStatus,
    ):
        self.messages = messages
        self.missing_residue_gaps = missing_residue_gaps
        self.chain_breaks = chain_breaks
        self.proteinsolver_status = proteinsolver_status
        self.proteinmpnn_status = proteinmpnn_status
        self.esmif1_status = esmif1_status

    @property
    def critical_errors(self) -> List[ValidationMessage]:
        return [m for m in self.messages if m.level == "CRITICAL"]

    @property
    def warnings(self) -> List[ValidationMessage]:
        return [m for m in self.messages if m.level == "WARNING"]

    @property
    def info_messages(self) -> List[ValidationMessage]:
        return [m for m in self.messages if m.level == "INFO"]

    @property
    def is_valid_overall(self) -> bool:
        return len(self.critical_errors) == 0


class BackboneValidator:
    """Validates structural integrity and evaluates model-specific compatibility."""

    @staticmethod
    def validate(
        sequence_data: ExtractedSequenceData,
        backbone_data: ExtractedBackboneData,
    ) -> ValidationReport:
        """
        Executes comprehensive validation of coordinates, continuity, and model requirements.
        """
        messages: List[ValidationMessage] = []
        L = sequence_data.length
        coords = backbone_data.coordinates  # Shape [L, 4, 3] (N, CA, C, O)

        # 1. Coordinate shape and finiteness check
        if coords.shape != (L, 4, 3):
            messages.append(ValidationMessage(
                level="CRITICAL",
                code="INVALID_COORDINATE_SHAPE",
                message=f"Coordinate array shape {coords.shape} does not match expected ({L}, 4, 3)."
            ))

        # Check for non-finite values other than NaN (e.g. Inf)
        if np.isinf(coords).any():
            messages.append(ValidationMessage(
                level="CRITICAL",
                code="INFINITE_COORDINATES",
                message="Coordinate array contains infinite (Inf) values."
            ))

        # 2. Duplicate or ambiguous residue identifiers
        seen_res_ids: Set[str] = set()
        for idx, res_id in enumerate(sequence_data.residue_identifiers):
            fmt_id = res_id.formatted_id
            if fmt_id in seen_res_ids:
                messages.append(ValidationMessage(
                    level="CRITICAL",
                    code="DUPLICATE_RESIDUE_ID",
                    message=f"Duplicate residue identifier encountered: '{fmt_id}'",
                    sequence_index=idx,
                    pdb_resseq=res_id.resseq
                ))
            seen_res_ids.add(fmt_id)

        # 3. Missing atom inspection per residue
        ca_missing_indices: List[int] = []
        n_c_missing_indices: List[int] = []
        o_missing_indices: List[int] = []

        for idx in range(L):
            res_id = sequence_data.residue_identifiers[idx]
            n_coord = coords[idx, 0]
            ca_coord = coords[idx, 1]
            c_coord = coords[idx, 2]
            o_coord = coords[idx, 3]

            ca_missing = np.isnan(ca_coord).any()
            n_missing = np.isnan(n_coord).any()
            c_missing = np.isnan(c_coord).any()
            o_missing = np.isnan(o_coord).any()

            if ca_missing:
                ca_missing_indices.append(idx)
                messages.append(ValidationMessage(
                    level="CRITICAL",
                    code="MISSING_CA_ATOM",
                    message=f"Residue {res_id.formatted_id} is missing alpha carbon (CA) atom.",
                    sequence_index=idx,
                    pdb_resseq=res_id.resseq
                ))

            if n_missing or c_missing:
                n_c_missing_indices.append(idx)
                which = []
                if n_missing: which.append("N")
                if c_missing: which.append("C")
                messages.append(ValidationMessage(
                    level="CRITICAL",
                    code="MISSING_BACKBONE_CORE",
                    message=f"Residue {res_id.formatted_id} is missing core backbone atom(s): {', '.join(which)}.",
                    sequence_index=idx,
                    pdb_resseq=res_id.resseq
                ))

            if o_missing:
                o_missing_indices.append(idx)
                # Missing O in terminal residue is a common occurrence and treated as a warning
                level = "WARNING" if (idx == L - 1) else "WARNING"
                messages.append(ValidationMessage(
                    level=level,
                    code="MISSING_O_ATOM",
                    message=f"Residue {res_id.formatted_id} is missing carbonyl oxygen (O) atom.",
                    sequence_index=idx,
                    pdb_resseq=res_id.resseq
                ))

        # 4. Numbering gaps and missing residues
        missing_residue_gaps: List[Tuple[int, int]] = []
        for idx in range(L - 1):
            curr_id = sequence_data.residue_identifiers[idx]
            next_id = sequence_data.residue_identifiers[idx + 1]

            # Compare sequential residue numbers (if insertion codes are identical ' ')
            if curr_id.icode == " " and next_id.icode == " ":
                res_diff = next_id.resseq - curr_id.resseq
                if res_diff > 1:
                    gap_size = res_diff - 1
                    missing_residue_gaps.append((curr_id.resseq, gap_size))
                    messages.append(ValidationMessage(
                        level="WARNING",
                        code="RESIDUE_NUMBERING_GAP",
                        message=f"Gap of {gap_size} residue(s) in PDB numbering between {curr_id.formatted_id} and {next_id.formatted_id}.",
                        sequence_index=idx,
                        pdb_resseq=curr_id.resseq,
                        details={"gap_size": gap_size, "next_resseq": next_id.resseq}
                    ))

        # 5. Physical chain breaks and discontinuities
        chain_breaks: List[int] = []
        for idx in range(L - 1):
            curr_c = coords[idx, 2]    # C atom
            next_n = coords[idx + 1, 0]  # N atom
            curr_ca = coords[idx, 1]   # CA atom
            next_ca = coords[idx + 1, 1] # CA atom

            # Peptide bond distance check (C(i) - N(i+1))
            if not np.isnan(curr_c).any() and not np.isnan(next_n).any():
                dist_cn = float(np.linalg.norm(curr_c - next_n))
                if dist_cn > MAX_PEPTIDE_BOND_LENGTH:
                    chain_breaks.append(idx)
                    messages.append(ValidationMessage(
                        level="WARNING",
                        code="CHAIN_DISCONTINUITY_PEPTIDE",
                        message=f"Physical chain break detected between positions {idx} and {idx+1}: C-N distance is {dist_cn:.2f} A (max threshold: {MAX_PEPTIDE_BOND_LENGTH} A).",
                        sequence_index=idx,
                        details={"distance_angstroms": dist_cn}
                    ))
            elif not np.isnan(curr_ca).any() and not np.isnan(next_ca).any():
                # Fallback to CA-CA distance check if C or N is missing
                dist_caca = float(np.linalg.norm(curr_ca - next_ca))
                if dist_caca > MAX_CA_CA_DISTANCE:
                    chain_breaks.append(idx)
                    messages.append(ValidationMessage(
                        level="WARNING",
                        code="CHAIN_DISCONTINUITY_CACA",
                        message=f"Physical chain break detected between positions {idx} and {idx+1}: CA-CA distance is {dist_caca:.2f} A (max threshold: {MAX_CA_CA_DISTANCE} A).",
                        sequence_index=idx,
                        details={"distance_angstroms": dist_caca}
                    ))

        # 6. Unsupported amino acids
        for seq_idx, res_id in sequence_data.unsupported_residues:
            messages.append(ValidationMessage(
                level="WARNING",
                code="UNSUPPORTED_RESIDUE",
                message=f"Residue {res_id.formatted_id} ('{res_id.resname}') is non-standard/unsupported; mapped to 'X'.",
                sequence_index=seq_idx,
                pdb_resseq=res_id.resseq
            ))

        # 7. Model-Specific Compatibility Evaluation

        # --- ProteinSolver Compatibility ---
        ps_issues: List[str] = []
        if ca_missing_indices:
            ps_issues.append(f"Missing CA atoms at {len(ca_missing_indices)} position(s); ProteinSolver requires complete CA distance graph.")
        if np.isinf(coords).any():
            ps_issues.append("Non-finite coordinates detected.")
        ps_compat = (len(ps_issues) == 0)

        # --- ProteinMPNN Compatibility ---
        mpnn_issues: List[str] = []
        if ca_missing_indices or n_c_missing_indices:
            total_core_missing = len(set(ca_missing_indices + n_c_missing_indices))
            mpnn_issues.append(f"Missing N, CA, or C atoms at {total_core_missing} position(s); ProteinMPNN requires backbone reference frames.")
        if np.isinf(coords).any():
            mpnn_issues.append("Non-finite coordinates detected.")
        mpnn_compat = (len(mpnn_issues) == 0)

        # --- ESM-IF1 Compatibility ---
        esm_issues: List[str] = []
        if ca_missing_indices or n_c_missing_indices:
            total_missing = len(set(ca_missing_indices + n_c_missing_indices))
            esm_issues.append(f"Missing backbone coordinates at {total_missing} position(s); ESM-IF1 requires continuous SE(3) coordinate frames.")
        if np.isinf(coords).any():
            esm_issues.append("Non-finite coordinates detected.")
        esm_compat = (len(esm_issues) == 0)

        # Add summary info message
        messages.append(ValidationMessage(
            level="INFO",
            code="VALIDATION_SUMMARY",
            message=f"Validation completed for {L} residues: {len(chain_breaks)} chain break(s), {len(missing_residue_gaps)} numbering gap(s)."
        ))

        return ValidationReport(
            messages=messages,
            missing_residue_gaps=missing_residue_gaps,
            chain_breaks=chain_breaks,
            proteinsolver_status=ModelCompatibilityStatus(compatible=ps_compat, issues=ps_issues),
            proteinmpnn_status=ModelCompatibilityStatus(compatible=mpnn_compat, issues=mpnn_issues),
            esmif1_status=ModelCompatibilityStatus(compatible=esm_compat, issues=esm_issues),
        )
