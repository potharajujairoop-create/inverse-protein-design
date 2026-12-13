"""
Structural Metric Extractor for Multi-Objective Pareto Ranking (Profiles B & C).

Provides scoped, reliable, and verified extraction of 3D structural metrics:
1. `mean_plddt` from completed `structure_predictions` records (ESMFold local confidence).
2. `fixed_alignment_tm_score` from evaluated `structural_evaluations` records (global fold congruence).

Enforces:
- Strict generation scoping (ignores records from other generations).
- Candidate generation membership validation via `generation_candidates`.
- Prediction-to-evaluation referential linkage (`evaluation.prediction_id == prediction.prediction_id`).
- Target structure and chain verification (`target_structure_id`, `target_chain_id`).
- Ambiguity and conflict detection (rejects multiple distinct/conflicting records without choosing merely by timestamp).
- Scale and domain validation: pLDDT on canonical [0.0, 100.0], TM-like score on [0.0, 1.0].
- Rejection of non-finite (NaN, Inf) and out-of-domain values.
- Explicit machine-readable exclusion reasons.
- Preservation of auxiliary structural metadata (valid coordinate pairs, coordinate coverage, RMSD) without substituting RMSD for Pareto objectives.
- Zero silent imputation: missing values are never coalesced to zero or substituted across candidates.
"""

import hashlib
import json
import math
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.persistence.models.generation import GenerationCandidateModel, CandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralBatchArchiveHistoryModel,
)
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
    StructuralProvenanceVerificationResult,
    structural_provenance_verifier,
)

DEFAULT_MIN_ALIGNMENT_COVERAGE: float = 0.70


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalizes naive or timezone-aware datetime to timezone-aware UTC datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class StructuralExclusionReason(str, Enum):
    """Machine-readable exclusion reason codes for structural metric extraction failures."""
    CANDIDATE_NOT_IN_GENERATION = "CANDIDATE_NOT_IN_GENERATION"
    AMBIGUOUS_CANDIDATE_PREFIX = "AMBIGUOUS_CANDIDATE_PREFIX"
    MISSING_STRUCTURE_PREDICTION = "MISSING_STRUCTURE_PREDICTION"
    PREDICTION_NOT_COMPLETED = "PREDICTION_NOT_COMPLETED"
    PREDICTION_FAILED = "PREDICTION_FAILED"
    PREDICTION_SKIPPED = "PREDICTION_SKIPPED"
    PREDICTION_PENDING = "PREDICTION_PENDING"
    AMBIGUOUS_STRUCTURE_PREDICTIONS = "AMBIGUOUS_STRUCTURE_PREDICTIONS"
    WRONG_GENERATION_RECORD = "WRONG_GENERATION_RECORD"
    NULL_PLDDT_VALUE = "NULL_PLDDT_VALUE"
    NON_FINITE_PLDDT_VALUE = "NON_FINITE_PLDDT_VALUE"
    OUT_OF_BOUNDS_PLDDT = "OUT_OF_BOUNDS_PLDDT"
    MISSING_STRUCTURAL_EVALUATION = "MISSING_STRUCTURAL_EVALUATION"
    EVALUATION_NOT_COMPLETED = "EVALUATION_NOT_COMPLETED"
    EVALUATION_FAILED = "EVALUATION_FAILED"
    EVALUATION_SKIPPED = "EVALUATION_SKIPPED"
    AMBIGUOUS_STRUCTURAL_EVALUATIONS = "AMBIGUOUS_STRUCTURAL_EVALUATIONS"
    WRONG_TARGET_STRUCTURE = "WRONG_TARGET_STRUCTURE"
    WRONG_TARGET_CHAIN = "WRONG_TARGET_CHAIN"
    EVALUATION_PREDICTION_MISMATCH = "EVALUATION_PREDICTION_MISMATCH"
    NULL_TM_SCORE_VALUE = "NULL_TM_SCORE_VALUE"
    NON_FINITE_TM_SCORE_VALUE = "NON_FINITE_TM_SCORE_VALUE"
    OUT_OF_BOUNDS_TM_SCORE = "OUT_OF_BOUNDS_TM_SCORE"
    LOW_TARGET_ALIGNMENT_COVERAGE = "LOW_TARGET_ALIGNMENT_COVERAGE"
    LOW_ALIGNMENT_COVERAGE = "LOW_TARGET_ALIGNMENT_COVERAGE"
    LOW_CANDIDATE_ALIGNMENT_COVERAGE = "LOW_CANDIDATE_ALIGNMENT_COVERAGE"
    MISSING_ALIGNMENT_COVERAGE = "MISSING_ALIGNMENT_COVERAGE"
    MISSING_TARGET_ALIGNMENT_COVERAGE = "MISSING_TARGET_ALIGNMENT_COVERAGE"
    MISSING_CANDIDATE_ALIGNMENT_COVERAGE = "MISSING_CANDIDATE_ALIGNMENT_COVERAGE"
    INVALID_ALIGNMENT_COVERAGE = "INVALID_ALIGNMENT_COVERAGE"
    INVALID_TARGET_ALIGNMENT_COVERAGE = "INVALID_TARGET_ALIGNMENT_COVERAGE"
    INVALID_CANDIDATE_ALIGNMENT_COVERAGE = "INVALID_CANDIDATE_ALIGNMENT_COVERAGE"
    UNKNOWN_MOCK_STATUS = "UNKNOWN_MOCK_STATUS"
    MISSING_TARGET_STRUCTURE = "MISSING_TARGET_STRUCTURE"
    CONFLICTING_TARGET_STRUCTURES = "CONFLICTING_TARGET_STRUCTURES"
    AMBIGUOUS_TARGET_CHAINS = "AMBIGUOUS_TARGET_CHAINS"
    MISSING_TARGET_CHAIN_LENGTH = "MISSING_TARGET_CHAIN_LENGTH"
    UNVERIFIED_PROVENANCE = "UNVERIFIED_PROVENANCE"
    PROVENANCE_RECORD_MISMATCH = "PROVENANCE_RECORD_MISMATCH"


class StructuralExtractionStatus(str, Enum):
    """Lifecycle extraction status for structural objectives."""
    EXTRACTED = "extracted"
    MISSING = "missing"
    PENDING = "pending"
    FAILED = "failed"
    SKIPPED = "skipped"
    AMBIGUOUS = "ambiguous"
    INVALID = "invalid"
    INELIGIBLE = "ineligible"


class StructuralMetricQuality(BaseModel):
    """Descriptive structural metadata preserved alongside objective values."""
    model_config = ConfigDict(frozen=True)

    valid_coordinate_pair_count: Optional[int] = Field(None, description="Number of aligned coordinate pairs evaluated")
    target_coordinate_coverage: Optional[float] = Field(None, description="Fraction of target coordinates with valid C-alpha")
    candidate_coordinate_coverage: Optional[float] = Field(None, description="Fraction of candidate coordinates with valid C-alpha")
    alignment_coverage: Optional[float] = Field(None, description="Target alignment coverage ratio (valid pairs / target chain length)")
    target_alignment_coverage: Optional[float] = Field(None, description="Ratio of evaluated coordinate pairs to target sequence length")
    candidate_alignment_coverage: Optional[float] = Field(None, description="Ratio of evaluated coordinate pairs to candidate sequence length")
    ca_rmsd_angstrom: Optional[float] = Field(None, description="C-alpha RMSD in Angstroms (descriptive only; excluded from Pareto)")
    geometry_valid: Optional[bool] = Field(None, description="True if Kabsch rotation matrix is proper with det(R) = +1")


class CandidateStructuralMetricExtraction(BaseModel):
    """Complete extraction result for an individual candidate within a generation cohort."""
    model_config = ConfigDict(frozen=True)

    candidate_id: str = Field(..., description="Candidate identifier")
    canonical_candidate_id: Optional[str] = Field(None, description="Resolved full canonical candidate identifier")
    generation_id: str = Field(..., description="Target generation ID")
    
    # Extracted numeric objectives
    mean_plddt: Optional[float] = Field(None, description="ESMFold mean pLDDT on [0.0, 100.0]")
    fixed_alignment_tm_score: Optional[float] = Field(None, description="Fixed-alignment TM-like score on [0.0, 1.0]")
    
    # Extraction lifecycle status
    plddt_status: StructuralExtractionStatus = Field(..., description="Status of pLDDT extraction")
    tm_score_status: StructuralExtractionStatus = Field(..., description="Status of TM-like score extraction")
    
    # Machine-readable exclusion reasons
    plddt_exclusion_reason: Optional[str] = Field(None, description="Human/machine explanation if pLDDT extraction failed")
    tm_score_exclusion_reason: Optional[str] = Field(None, description="Human/machine explanation if TM-score extraction failed")
    plddt_exclusion_code: Optional[StructuralExclusionReason] = Field(None, description="Machine-readable code for pLDDT exclusion")
    tm_score_exclusion_code: Optional[StructuralExclusionReason] = Field(None, description="Machine-readable code for TM-score exclusion")
    
    # Underlying record provenance
    plddt_prediction_id: Optional[str] = Field(None, description="ID of source StructurePredictionModel record")
    evaluation_id: Optional[str] = Field(None, description="ID of source StructuralEvaluationModel record")
    
    # Non-objective structural quality metadata
    quality_metadata: Optional[StructuralMetricQuality] = Field(None, description="Auxiliary coordinate and alignment quality")
    
    # Profile eligibility flags
    is_eligible_for_profile_b: bool = Field(False, description="True if both structural metrics were successfully extracted and valid")
    is_eligible_for_profile_c: bool = Field(False, description="True if structural prerequisites for Profile C are satisfied")

    # Provenance verification metadata (Stage 5B-4F-5A-3)
    provenance_verification: Optional[StructuralProvenanceVerificationResult] = Field(None, description="Deterministic provenance verification outcome")
    evidence_level: Optional[StructuralEvidenceLevel] = Field(None, description="Classified structural evidence tier")
    is_provenance_verified: bool = Field(False, description="True if structural provenance satisfies verified evidence tier")
    candidate_verification_id: Optional[str] = Field(None, description="Persisted candidate verification record ID (primary key in structural_candidate_verifications)")
    is_mock: Optional[bool] = Field(False, description="True if structure prediction or evaluation is marked as mock; None if unknown")
    prediction_is_mock: Optional[bool] = Field(False, description="True if structure prediction is marked as mock; None if unknown")
    evaluation_is_mock: Optional[bool] = Field(False, description="True if structural evaluation is marked as mock; None if unknown")
    confidence_provenance: Optional[str] = Field(None, description="Confidence score provenance classification (e.g. 'user_declared')")
    target_structure_id: Optional[str] = Field(None, description="Target structure identifier")
    target_chain_id: Optional[str] = Field(None, description="Target chain identifier")
    archive_id: Optional[str] = Field(None, description="Linked structural batch archive ID")
    archive_sha256: Optional[str] = Field(None, description="SHA-256 digest of linked structural batch archive")
    candidate_pdb_sha256: Optional[str] = Field(None, description="SHA-256 digest of candidate PDB structure file")
    target_pdb_sha256: Optional[str] = Field(None, description="SHA-256 digest of target PDB structure file")
    reconciliation_id: Optional[str] = Field(None, description="ID of verified append-only evaluation reconciliation ledger row, if resolved via reconciliation")
    reconciled_from_evaluation_ids: Optional[List[str]] = Field(None, description="Sorted list of duplicate evaluation IDs reconciled into evaluation_id")
    reconciliation_classification: Optional[str] = Field(None, description="Reconciliation proof classification (EXACT_EQUIVALENCE_PROVEN or LEGACY_REPRODUCED_EQUIVALENT)")


class StructuralMetricExtractor:
    """Service adapter responsible for extracting and validating structural ranking objectives."""

    def __init__(self, session_factory: Optional[sessionmaker] = None):
        self._session_factory = session_factory

    def set_session_factory(self, session_factory: sessionmaker) -> None:
        """Configures or updates the session factory."""
        self._session_factory = session_factory

    @staticmethod
    def _parse_execution_metadata(raw_metadata: Any) -> Dict[str, Any]:
        """Safely parses execution metadata JSON into a dictionary."""
        if raw_metadata is None:
            return {}
        if isinstance(raw_metadata, dict):
            return raw_metadata
        if isinstance(raw_metadata, str):
            try:
                parsed = json.loads(raw_metadata)
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}
        return {}

    def extract_for_candidate(
        self,
        session: Session,
        generation_id: str,
        candidate_id: str,
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
        target_chain_length: Optional[int] = None,
        candidate_sequence_length: Optional[int] = None,
        min_alignment_coverage: Optional[float] = None,
        verify_provenance: bool = False,
    ) -> CandidateStructuralMetricExtraction:
        """
        Extracts verified structural metrics for a specific candidate within a generation run.

        Args:
            session: Active SQLAlchemy session.
            generation_id: Originating generation identifier.
            candidate_id: Candidate identifier (canonical 69-character ID or prefix).
            target_structure_id: Expected target structure identifier (e.g. 'struct_1c99d862e9c1').
            target_chain_id: Expected target chain identifier (e.g. 'A').
            target_chain_length: Target sequence length in residues (for target alignment coverage).
            candidate_sequence_length: Candidate sequence length in residues (for candidate alignment coverage).
            min_alignment_coverage: Minimum valid aligned residue coverage threshold (default 0.70).
            verify_provenance: If True, evaluates structural provenance verification.

        Returns:
            CandidateStructuralMetricExtraction containing values, statuses, and exclusion reasons.
        """
        clean_gen_id = (generation_id or "").strip()
        clean_cid = (candidate_id or "").strip()

        # 1. Candidate membership verification and unambiguous prefix resolution in generation
        cand_stmt = (
            select(GenerationCandidateModel.candidate_id)
            .where(
                GenerationCandidateModel.generation_id == clean_gen_id,
                (GenerationCandidateModel.candidate_id == clean_cid)
                | (GenerationCandidateModel.candidate_id.startswith(clean_cid)),
            )
            .distinct()
        )
        matched_cids = list(session.scalars(cand_stmt).all())

        if not matched_cids:
            return CandidateStructuralMetricExtraction(
                candidate_id=clean_cid,
                canonical_candidate_id=None,
                generation_id=clean_gen_id,
                plddt_status=StructuralExtractionStatus.INELIGIBLE,
                tm_score_status=StructuralExtractionStatus.INELIGIBLE,
                plddt_exclusion_reason=f"Candidate '{clean_cid}' is not a member of generation '{clean_gen_id}'",
                tm_score_exclusion_reason=f"Candidate '{clean_cid}' is not a member of generation '{clean_gen_id}'",
                plddt_exclusion_code=StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION,
                tm_score_exclusion_code=StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION,
                is_eligible_for_profile_b=False,
                is_eligible_for_profile_c=False,
                provenance_verification=None,
                evidence_level=StructuralEvidenceLevel.UNVERIFIED if verify_provenance else None,
                is_provenance_verified=False,
            )

        if len(matched_cids) > 1:
            sorted_matches = sorted(matched_cids)
            ambig_msg = (
                f"Candidate prefix '{clean_cid}' is ambiguous in generation '{clean_gen_id}': "
                f"matches {len(matched_cids)} candidates ({sorted_matches}). "
                "Explicit canonical candidate ID required."
            )
            return CandidateStructuralMetricExtraction(
                candidate_id=clean_cid,
                canonical_candidate_id=None,
                generation_id=clean_gen_id,
                plddt_status=StructuralExtractionStatus.AMBIGUOUS,
                tm_score_status=StructuralExtractionStatus.AMBIGUOUS,
                plddt_exclusion_reason=ambig_msg,
                tm_score_exclusion_reason=ambig_msg,
                plddt_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
                tm_score_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
                is_eligible_for_profile_b=False,
                is_eligible_for_profile_c=False,
                provenance_verification=None,
                evidence_level=StructuralEvidenceLevel.UNVERIFIED if verify_provenance else None,
                is_provenance_verified=False,
            )

        canonical_cid = matched_cids[0]

        cand_rec_model = session.scalars(
            select(CandidateModel).where(
                (CandidateModel.candidate_id == canonical_cid)
                | (CandidateModel.candidate_id == clean_cid)
            )
        ).first()

        if candidate_sequence_length is None and cand_rec_model:
            candidate_sequence_length = (
                cand_rec_model.sequence_length
                or (len(cand_rec_model.sequence_text.strip()) if cand_rec_model.sequence_text else None)
            )

        # 2. Extract and validate structure prediction
        pred_stmt = select(StructurePredictionModel).where(
            (StructurePredictionModel.candidate_id == canonical_cid)
            | (StructurePredictionModel.candidate_id == clean_cid)
        )
        all_preds = list(session.scalars(pred_stmt).all())

        # Generation scoping: separate predictions for this generation from others
        gen_preds: List[StructurePredictionModel] = []
        other_gen_preds: List[StructurePredictionModel] = []

        for p in all_preds:
            meta = self._parse_execution_metadata(p.execution_metadata)
            rec_gen_id = meta.get("generation_id")
            if rec_gen_id == clean_gen_id:
                gen_preds.append(p)
            else:
                other_gen_preds.append(p)

        plddt_status = StructuralExtractionStatus.MISSING
        mean_plddt: Optional[float] = None
        plddt_exclusion: Optional[str] = None
        plddt_code: Optional[StructuralExclusionReason] = None
        selected_pred: Optional[StructurePredictionModel] = None

        if not gen_preds:
            plddt_status = StructuralExtractionStatus.MISSING
            if other_gen_preds:
                plddt_exclusion = (
                    f"Structure prediction is missing for generation '{clean_gen_id}'; "
                    f"{len(other_gen_preds)} record(s) belonging to other generation(s) were rejected"
                )
                plddt_code = StructuralExclusionReason.WRONG_GENERATION_RECORD
            else:
                plddt_exclusion = f"Structure prediction record is missing for candidate in generation '{clean_gen_id}'"
                plddt_code = StructuralExclusionReason.MISSING_STRUCTURE_PREDICTION
        else:
            completed_preds = [p for p in gen_preds if p.status == "completed"]
            pending_preds = [p for p in gen_preds if p.status == "pending"]
            failed_preds = [p for p in gen_preds if p.status == "failed"]
            skipped_preds = [p for p in gen_preds if p.status == "skipped"]

            if len(completed_preds) > 1:
                # Ambiguity detection: check if multiple completed records conflict or are redundant
                distinct_plddt_vals = {p.mean_plddt for p in completed_preds}
                distinct_pred_ids = {p.prediction_id for p in completed_preds}
                if len(distinct_plddt_vals) > 1 or len(distinct_pred_ids) > 1:
                    plddt_status = StructuralExtractionStatus.AMBIGUOUS
                    plddt_exclusion = (
                        f"Ambiguous structure prediction: {len(completed_preds)} completed records found "
                        f"for candidate in generation '{clean_gen_id}'. Records must not be selected merely by newest timestamp."
                    )
                    plddt_code = StructuralExclusionReason.AMBIGUOUS_STRUCTURE_PREDICTIONS
            elif len(completed_preds) == 1:
                cand_p = completed_preds[0]
                raw_val = cand_p.mean_plddt
                if raw_val is None:
                    plddt_status = StructuralExtractionStatus.INVALID
                    plddt_exclusion = f"Structure prediction '{cand_p.prediction_id}' has completed status but null mean_plddt"
                    plddt_code = StructuralExclusionReason.NULL_PLDDT_VALUE
                elif not isinstance(raw_val, (int, float)) or math.isnan(raw_val) or math.isinf(raw_val):
                    plddt_status = StructuralExtractionStatus.INVALID
                    plddt_exclusion = f"Structure prediction '{cand_p.prediction_id}' has non-finite mean_plddt ({raw_val})"
                    plddt_code = StructuralExclusionReason.NON_FINITE_PLDDT_VALUE
                elif raw_val < 0.0 or raw_val > 100.0:
                    plddt_status = StructuralExtractionStatus.INVALID
                    plddt_exclusion = (
                        f"Structure prediction '{cand_p.prediction_id}' mean_plddt {raw_val} "
                        f"is out of canonical domain [0.0, 100.0]"
                    )
                    plddt_code = StructuralExclusionReason.OUT_OF_BOUNDS_PLDDT
                else:
                    plddt_status = StructuralExtractionStatus.EXTRACTED
                    mean_plddt = float(raw_val)
                    selected_pred = cand_p
            elif pending_preds:
                plddt_status = StructuralExtractionStatus.PENDING
                plddt_exclusion = f"Structure prediction is pending for candidate in generation '{clean_gen_id}'"
                plddt_code = StructuralExclusionReason.PREDICTION_PENDING
            elif failed_preds:
                plddt_status = StructuralExtractionStatus.FAILED
                plddt_exclusion = f"Structure prediction failed: {failed_preds[0].error_message or 'Unknown error'}"
                plddt_code = StructuralExclusionReason.PREDICTION_FAILED
            elif skipped_preds:
                plddt_status = StructuralExtractionStatus.SKIPPED
                plddt_exclusion = "Structure prediction was skipped"
                plddt_code = StructuralExclusionReason.PREDICTION_SKIPPED

        # 3. Extract and validate structural evaluation
        tm_score_status = StructuralExtractionStatus.MISSING
        fixed_alignment_tm_score: Optional[float] = None
        tm_score_exclusion: Optional[str] = None
        tm_score_code: Optional[StructuralExclusionReason] = None
        selected_eval: Optional[StructuralEvaluationModel] = None
        quality_meta: Optional[StructuralMetricQuality] = None

        eval_stmt = select(StructuralEvaluationModel).where(
            (StructuralEvaluationModel.candidate_id == canonical_cid)
            | (StructuralEvaluationModel.candidate_id == clean_cid)
        )
        all_evals = list(session.scalars(eval_stmt).all())

        # Target structure and chain verification
        target_matched_evals: List[StructuralEvaluationModel] = []
        other_target_evals: List[StructuralEvaluationModel] = []

        for e in all_evals:
            match = True
            if target_structure_id is not None and e.target_structure_id != target_structure_id:
                match = False
            if target_chain_id is not None and e.target_chain_id != target_chain_id:
                match = False
            if match:
                target_matched_evals.append(e)
            else:
                other_target_evals.append(e)

        # Prediction-to-evaluation referential linkage
        linked_evals: List[StructuralEvaluationModel] = []
        for e in target_matched_evals:
            if selected_pred is not None:
                if e.prediction_id == selected_pred.prediction_id:
                    linked_evals.append(e)
            else:
                linked_evals.append(e)

        if not linked_evals:
            tm_score_status = StructuralExtractionStatus.MISSING
            if other_target_evals and not target_matched_evals:
                tm_score_exclusion = (
                    f"Structural evaluation record for target structure '{target_structure_id}' (chain '{target_chain_id}') "
                    f"is missing; evaluations against other target structures/chains were rejected"
                )
                tm_score_code = StructuralExclusionReason.WRONG_TARGET_STRUCTURE
            elif selected_pred is not None and target_matched_evals:
                tm_score_exclusion = (
                    f"Structural evaluation for prediction '{selected_pred.prediction_id}' is missing; "
                    f"evaluations referring to other predictions were rejected"
                )
                tm_score_code = StructuralExclusionReason.EVALUATION_PREDICTION_MISMATCH
            else:
                tm_score_exclusion = (
                    f"Structural evaluation record is missing for candidate against target structure '{target_structure_id}'"
                )
                tm_score_code = StructuralExclusionReason.MISSING_STRUCTURAL_EVALUATION
        else:
            evaluated_records = [e for e in linked_evals if e.evaluation_status == "evaluated"]
            failed_evals = [e for e in linked_evals if e.evaluation_status == "failed"]
            skipped_evals = [e for e in linked_evals if e.evaluation_status == "skipped"]
            reconciliation_outcome = None

            if len(evaluated_records) > 1:
                distinct_tids = {e.target_structure_id for e in evaluated_records}
                distinct_chains = {e.target_chain_id for e in evaluated_records}
                if selected_pred is not None and len(distinct_tids) == 1 and len(distinct_chains) == 1:
                    eff_tid = target_structure_id or evaluated_records[0].target_structure_id
                    eff_chain = target_chain_id or evaluated_records[0].target_chain_id
                    from backend.services.structural_reconciliation_service import (
                        resolve_target_artifact_path_and_sha256,
                        structural_reconciliation_service,
                    )

                    _, eff_target_sha = resolve_target_artifact_path_and_sha256(
                        eff_tid,
                        target_structures_dir=structural_provenance_verifier.target_structures_dir,
                    )
                    rec_res = structural_reconciliation_service.resolve_reconciled_evaluation(
                        session=session,
                        generation_id=clean_gen_id,
                        candidate_id=canonical_cid,
                        prediction_id=selected_pred.prediction_id,
                        target_structure_id=eff_tid,
                        target_chain_id=eff_chain,
                        evaluated_records=evaluated_records,
                        prediction_record=selected_pred,
                        target_artifact_sha256=eff_target_sha,
                        target_structures_dir=structural_provenance_verifier.target_structures_dir,
                    )
                    if rec_res.reconciled and rec_res.selected_evaluation_id:
                        matched_canonical = [
                            e for e in evaluated_records if e.evaluation_id == rec_res.selected_evaluation_id
                        ]
                        if len(matched_canonical) == 1:
                            reconciliation_outcome = rec_res
                            evaluated_records = matched_canonical

                if reconciliation_outcome is None:
                    tm_score_status = StructuralExtractionStatus.AMBIGUOUS
                    tm_score_exclusion = (
                        f"Ambiguous structural evaluation: {len(evaluated_records)} evaluated records found "
                        f"for candidate and target structure '{target_structure_id}'. Records must not be selected merely by newest timestamp."
                    )
                    tm_score_code = StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

            if len(evaluated_records) == 1 and tm_score_status != StructuralExtractionStatus.AMBIGUOUS:
                cand_e = evaluated_records[0]
                raw_tm = cand_e.fixed_alignment_tm_score
                if raw_tm is None:
                    tm_score_status = StructuralExtractionStatus.INVALID
                    tm_score_exclusion = (
                        f"Structural evaluation '{cand_e.evaluation_id}' has evaluated status but null fixed_alignment_tm_score"
                    )
                    tm_score_code = StructuralExclusionReason.NULL_TM_SCORE_VALUE
                elif not isinstance(raw_tm, (int, float)) or math.isnan(raw_tm) or math.isinf(raw_tm):
                    tm_score_status = StructuralExtractionStatus.INVALID
                    tm_score_exclusion = (
                        f"Structural evaluation '{cand_e.evaluation_id}' has non-finite fixed_alignment_tm_score ({raw_tm})"
                    )
                    tm_score_code = StructuralExclusionReason.NON_FINITE_TM_SCORE_VALUE
                elif raw_tm < 0.0 or raw_tm > 1.0:
                    tm_score_status = StructuralExtractionStatus.INVALID
                    tm_score_exclusion = (
                        f"Structural evaluation '{cand_e.evaluation_id}' fixed_alignment_tm_score {raw_tm} "
                        f"is out of domain [0.0, 1.0]"
                    )
                    tm_score_code = StructuralExclusionReason.OUT_OF_BOUNDS_TM_SCORE
                else:
                    tm_score_status = StructuralExtractionStatus.EXTRACTED
                    fixed_alignment_tm_score = float(raw_tm)
                    selected_eval = cand_e

                    # Populate quality metadata without substituting RMSD for TM-score
                    valid_pairs = cand_e.valid_coordinate_pair_count
                    target_aln_cov = (
                        round(valid_pairs / target_chain_length, 4)
                        if (valid_pairs is not None and target_chain_length and target_chain_length > 0)
                        else None
                    )
                    candidate_aln_cov = (
                        round(valid_pairs / candidate_sequence_length, 4)
                        if (valid_pairs is not None and candidate_sequence_length and candidate_sequence_length > 0)
                        else None
                    )

                    quality_meta = StructuralMetricQuality(
                        valid_coordinate_pair_count=valid_pairs,
                        target_coordinate_coverage=cand_e.target_coordinate_coverage,
                        candidate_coordinate_coverage=cand_e.candidate_coordinate_coverage,
                        alignment_coverage=target_aln_cov,
                        target_alignment_coverage=target_aln_cov,
                        candidate_alignment_coverage=candidate_aln_cov,
                        ca_rmsd_angstrom=cand_e.ca_rmsd_angstrom,
                        geometry_valid=bool(cand_e.geometry_valid) if cand_e.geometry_valid is not None else None,
                    )

                    # Enforce alignment coverage eligibility policy for both target and candidate
                    if min_alignment_coverage is not None:
                        # 1. Target-side alignment coverage
                        if valid_pairs is None or target_chain_length is None or target_chain_length <= 0:
                            tm_score_status = StructuralExtractionStatus.INELIGIBLE
                            tm_score_code = StructuralExclusionReason.MISSING_ALIGNMENT_COVERAGE
                            tm_score_exclusion = (
                                f"MISSING_TARGET_ALIGNMENT_COVERAGE: Objective 'fixed_alignment_tm_score' requires valid target alignment coverage, "
                                f"but coverage could not be evaluated (valid_pairs={valid_pairs}, target_chain_length={target_chain_length})"
                            )
                        elif target_aln_cov is None or not isinstance(target_aln_cov, (int, float)) or math.isnan(target_aln_cov) or math.isinf(target_aln_cov) or target_aln_cov < 0.0 or target_aln_cov > 1.0:
                            tm_score_status = StructuralExtractionStatus.INELIGIBLE
                            tm_score_code = StructuralExclusionReason.INVALID_ALIGNMENT_COVERAGE
                            tm_score_exclusion = (
                                f"INVALID_TARGET_ALIGNMENT_COVERAGE: Target alignment coverage ({target_aln_cov}) is non-finite or outside domain [0.0, 1.0]"
                            )
                        elif target_aln_cov < min_alignment_coverage:
                            tm_score_status = StructuralExtractionStatus.INELIGIBLE
                            tm_score_code = StructuralExclusionReason.LOW_TARGET_ALIGNMENT_COVERAGE
                            tm_score_exclusion = (
                                f"LOW_TARGET_ALIGNMENT_COVERAGE: Target alignment coverage {target_aln_cov:.2f} "
                                f"({valid_pairs}/{target_chain_length} valid Cα pairs) is below minimum threshold {min_alignment_coverage:.2f} (LOW_ALIGNMENT_COVERAGE)"
                            )

                        # 2. Candidate-side alignment coverage (if target-side passed)
                        if tm_score_status != StructuralExtractionStatus.INELIGIBLE:
                            if candidate_sequence_length is None or not isinstance(candidate_sequence_length, int) or candidate_sequence_length <= 0:
                                tm_score_status = StructuralExtractionStatus.INELIGIBLE
                                tm_score_code = StructuralExclusionReason.MISSING_CANDIDATE_ALIGNMENT_COVERAGE
                                tm_score_exclusion = (
                                    f"MISSING_CANDIDATE_ALIGNMENT_COVERAGE: Objective 'fixed_alignment_tm_score' requires valid candidate alignment coverage, "
                                    f"but candidate sequence length could not be evaluated (valid_pairs={valid_pairs}, candidate_sequence_length={candidate_sequence_length})"
                                )
                            elif candidate_aln_cov is None or not isinstance(candidate_aln_cov, (int, float)) or math.isnan(candidate_aln_cov) or math.isinf(candidate_aln_cov) or candidate_aln_cov < 0.0 or candidate_aln_cov > 1.0:
                                tm_score_status = StructuralExtractionStatus.INELIGIBLE
                                tm_score_code = StructuralExclusionReason.INVALID_CANDIDATE_ALIGNMENT_COVERAGE
                                tm_score_exclusion = (
                                    f"INVALID_CANDIDATE_ALIGNMENT_COVERAGE: Candidate alignment coverage ({candidate_aln_cov}) is non-finite or outside domain [0.0, 1.0]"
                                )
                            elif candidate_aln_cov < min_alignment_coverage:
                                tm_score_status = StructuralExtractionStatus.INELIGIBLE
                                tm_score_code = StructuralExclusionReason.LOW_CANDIDATE_ALIGNMENT_COVERAGE
                                tm_score_exclusion = (
                                    f"LOW_CANDIDATE_ALIGNMENT_COVERAGE: Candidate alignment coverage {candidate_aln_cov:.2f} "
                                    f"({valid_pairs}/{candidate_sequence_length} valid Cα pairs) is below minimum threshold {min_alignment_coverage:.2f}"
                                )
            elif failed_evals:
                tm_score_status = StructuralExtractionStatus.FAILED
                tm_score_exclusion = f"Structural evaluation failed: {failed_evals[0].error_message or 'Unknown error'}"
                tm_score_code = StructuralExclusionReason.EVALUATION_FAILED
            elif skipped_evals:
                tm_score_status = StructuralExtractionStatus.SKIPPED
                tm_score_exclusion = f"Structural evaluation was skipped: {skipped_evals[0].skip_reason or 'Unknown reason'}"
                tm_score_code = StructuralExclusionReason.EVALUATION_SKIPPED

        # Determine overall structural eligibility
        is_struct_eligible = (
            plddt_status == StructuralExtractionStatus.EXTRACTED
            and tm_score_status == StructuralExtractionStatus.EXTRACTED
            and mean_plddt is not None
            and fixed_alignment_tm_score is not None
        )

        pred_mock_raw = getattr(selected_pred, "is_mock", None) if selected_pred else None
        eval_mock_raw = getattr(selected_eval, "is_mock", None) if selected_eval else None

        mock_status_unknown = False
        unknown_mock_reasons: List[str] = []

        if selected_pred is not None:
            if pred_mock_raw is None or not isinstance(pred_mock_raw, bool):
                mock_status_unknown = True
                unknown_mock_reasons.append(
                    f"Structure prediction '{selected_pred.prediction_id}' has missing or non-boolean is_mock ({pred_mock_raw!r})"
                )
        if selected_eval is not None:
            if eval_mock_raw is None or not isinstance(eval_mock_raw, bool):
                mock_status_unknown = True
                unknown_mock_reasons.append(
                    f"Structural evaluation '{selected_eval.evaluation_id}' has missing or non-boolean is_mock ({eval_mock_raw!r})"
                )

        if mock_status_unknown:
            pred_mock = None
            eval_mock = None
            is_mock_record = None
            plddt_status = StructuralExtractionStatus.INELIGIBLE
            tm_score_status = StructuralExtractionStatus.INELIGIBLE
            plddt_code = StructuralExclusionReason.UNKNOWN_MOCK_STATUS
            tm_score_code = StructuralExclusionReason.UNKNOWN_MOCK_STATUS
            mock_err = "UNKNOWN_MOCK_STATUS: " + "; ".join(unknown_mock_reasons)
            plddt_exclusion = mock_err
            tm_score_exclusion = mock_err
            is_struct_eligible = False
        else:
            pred_mock = bool(pred_mock_raw) if pred_mock_raw is not None else False
            eval_mock = bool(eval_mock_raw) if eval_mock_raw is not None else False
            is_mock_record = pred_mock or eval_mock

        conf_prov = getattr(selected_pred, "confidence_provenance", "user_declared") if selected_pred else None
        resolved_tid = target_structure_id or (selected_eval.target_structure_id if selected_eval else None)
        resolved_tchain = target_chain_id or (selected_eval.target_chain_id if selected_eval else None)
        if resolved_tid:
            from backend.services.structural_reconciliation_service import resolve_target_artifact_path_and_sha256

            _, resolved_tpdb_sha = resolve_target_artifact_path_and_sha256(
                resolved_tid,
                target_structures_dir=structural_provenance_verifier.target_structures_dir,
            )
        else:
            resolved_tpdb_sha = None

        cand_ver_id: Optional[str] = None
        archive_id: Optional[str] = None
        archive_sha256_val: Optional[str] = None
        candidate_pdb_sha256_val: Optional[str] = None
        ev_level: Optional[StructuralEvidenceLevel] = None
        is_prov_verified: bool = False
        prov_res: Optional[StructuralProvenanceVerificationResult] = None

        if verify_provenance:
            # Strictly require a persisted StructuralCandidateVerificationModel record matching this candidate and generation
            scv_stmt = select(StructuralCandidateVerificationModel).where(
                StructuralCandidateVerificationModel.generation_id == clean_gen_id,
                (StructuralCandidateVerificationModel.candidate_id == canonical_cid)
                | (StructuralCandidateVerificationModel.candidate_id == clean_cid),
            )
            scv_records = list(session.scalars(scv_stmt).all())

            if not scv_records:
                ev_level = StructuralEvidenceLevel.UNVERIFIED
                is_prov_verified = False
                plddt_exclusion = (
                    f"UNVERIFIED_PROVENANCE: No persisted verification record found in structural_candidate_verifications "
                    f"for candidate '{clean_cid}' in generation '{clean_gen_id}'"
                )
                plddt_code = StructuralExclusionReason.UNVERIFIED_PROVENANCE
                plddt_status = StructuralExtractionStatus.INELIGIBLE
                tm_score_status = StructuralExtractionStatus.INELIGIBLE
                is_struct_eligible = False
                prov_res = StructuralProvenanceVerificationResult(
                    evidence_level=StructuralEvidenceLevel.UNVERIFIED,
                    is_verified=False,
                    is_eligible_for_profile_b=False,
                    is_eligible_for_profile_c=False,
                    verification_timestamp=datetime.now(timezone.utc).isoformat(),
                    candidate_id=clean_cid,
                    canonical_candidate_id=canonical_cid,
                    generation_id=clean_gen_id,
                    failed_checks=["No persisted structural_candidate_verifications record found"],
                    machine_readable_exclusion_codes=["UNVERIFIED_PROVENANCE"],
                    evidence_summary="Candidate lacks persisted structural verification record.",
                )
            elif len(scv_records) > 1:
                ev_level = StructuralEvidenceLevel.UNVERIFIED
                is_prov_verified = False
                plddt_exclusion = (
                    f"PROVENANCE_RECORD_MISMATCH: Multiple ({len(scv_records)}) conflicting verification records found "
                    f"for candidate '{clean_cid}' in generation '{clean_gen_id}'"
                )
                plddt_code = StructuralExclusionReason.PROVENANCE_RECORD_MISMATCH
                plddt_status = StructuralExtractionStatus.INELIGIBLE
                tm_score_status = StructuralExtractionStatus.INELIGIBLE
                is_struct_eligible = False
                prov_res = StructuralProvenanceVerificationResult(
                    evidence_level=StructuralEvidenceLevel.UNVERIFIED,
                    is_verified=False,
                    is_eligible_for_profile_b=False,
                    is_eligible_for_profile_c=False,
                    verification_timestamp=datetime.now(timezone.utc).isoformat(),
                    candidate_id=clean_cid,
                    canonical_candidate_id=canonical_cid,
                    generation_id=clean_gen_id,
                    failed_checks=[f"Multiple ({len(scv_records)}) conflicting verification records found"],
                    machine_readable_exclusion_codes=["PROVENANCE_RECORD_MISMATCH"],
                    evidence_summary="Candidate has multiple conflicting verification records.",
                )
            else:
                scv_rec = scv_records[0]
                mismatches: List[str] = []

                if scv_rec.generation_id != clean_gen_id:
                    mismatches.append(f"generation_id mismatch ({scv_rec.generation_id} != {clean_gen_id})")

                if selected_pred and scv_rec.prediction_id != selected_pred.prediction_id:
                    mismatches.append(f"prediction_id mismatch ({scv_rec.prediction_id} != {selected_pred.prediction_id})")

                if selected_eval and scv_rec.structural_evaluation_id != selected_eval.evaluation_id:
                    mismatches.append(f"structural_evaluation_id mismatch ({scv_rec.structural_evaluation_id} != {selected_eval.evaluation_id})")

                if resolved_tid and scv_rec.target_structure_id != resolved_tid:
                    mismatches.append(f"target_structure_id mismatch ({scv_rec.target_structure_id} != {resolved_tid})")

                if resolved_tchain and scv_rec.target_chain_id != resolved_tchain:
                    mismatches.append(f"target_chain_id mismatch ({scv_rec.target_chain_id} != {resolved_tchain})")

                cand_rec_model = session.scalars(
                    select(CandidateModel).where(
                        (CandidateModel.candidate_id == canonical_cid)
                        | (CandidateModel.candidate_id == clean_cid)
                    )
                ).first()
                if cand_rec_model and cand_rec_model.sequence_text:
                    expected_seq_sha = hashlib.sha256(cand_rec_model.sequence_text.strip().upper().encode("utf-8")).hexdigest()
                    if scv_rec.sequence_sha256 != expected_seq_sha:
                        mismatches.append(f"sequence_sha256 mismatch ({scv_rec.sequence_sha256} != {expected_seq_sha})")

                if not scv_rec.is_verified or scv_rec.verification_status != "verified":
                    mismatches.append(f"record verification_status='{scv_rec.verification_status}', is_verified={scv_rec.is_verified}")

                accepted_tiers = {
                    StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED.value,
                    StructuralEvidenceLevel.ADAPTER_VERIFIED.value,
                    StructuralEvidenceLevel.ATTESTED_EXECUTION.value,
                }
                if scv_rec.evidence_level not in accepted_tiers:
                    mismatches.append(f"unaccepted evidence_level='{scv_rec.evidence_level}'")

                if scv_rec.evidence_level == StructuralEvidenceLevel.ATTESTED_EXECUTION.value and not scv_rec.is_execution_authenticated:
                    mismatches.append("attested_execution lacks hardware attestation (is_execution_authenticated=False)")

                # Exact archive identity and active-anchor verification
                clean_scv_arch_id = (scv_rec.archive_id or "").strip()
                archive_rec = session.get(StructuralBatchArchiveModel, clean_scv_arch_id) if clean_scv_arch_id else None
                archive_sha256_val = None
                candidate_pdb_sha256_val = scv_rec.candidate_pdb_sha256

                if not clean_scv_arch_id:
                    mismatches.append("candidate verification record has empty archive_id")
                elif archive_rec is None:
                    mismatches.append(f"referenced archive_id '{scv_rec.archive_id}' not found in structural_batch_archives")
                else:
                    if (archive_rec.archive_id or "").strip() != clean_scv_arch_id:
                        mismatches.append(
                            f"archive_id mismatch ({archive_rec.archive_id!r} != {scv_rec.archive_id!r})"
                        )
                    if archive_rec.generation_id != clean_gen_id:
                        mismatches.append(f"archive generation_id mismatch ({archive_rec.generation_id} != {clean_gen_id})")
                    if archive_rec.verification_status != "verified":
                        mismatches.append(f"archive verification_status is '{archive_rec.verification_status}', expected 'verified'")
                    clean_arch_sha = (archive_rec.archive_sha256 or "").strip().lower()
                    if len(clean_arch_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_arch_sha):
                        mismatches.append("archive record has missing or invalid archive_sha256 digest")
                    else:
                        archive_sha256_val = clean_arch_sha

                    # Scoped to exact archive_id and ordered deterministically
                    hist_stmt = (
                        select(StructuralBatchArchiveHistoryModel)
                        .where(StructuralBatchArchiveHistoryModel.archive_id == scv_rec.archive_id)
                        .order_by(
                            StructuralBatchArchiveHistoryModel.reanchored_at.desc(),
                            StructuralBatchArchiveHistoryModel.history_id.desc(),
                        )
                    )
                    histories = list(session.scalars(hist_stmt).all())

                    # Check generation scoping on all history records
                    for h in histories:
                        if h.generation_id != clean_gen_id:
                            mismatches.append(
                                f"archive re-anchor history record '{h.history_id}' has generation_id mismatch "
                                f"({h.generation_id} != {clean_gen_id})"
                            )

                    if histories:
                        latest_history = histories[0]
                        latest_new_sha = (latest_history.new_archive_sha256 or "").strip().lower()
                        if archive_sha256_val and latest_new_sha != archive_sha256_val:
                            mismatches.append(
                                f"current archive digest '{archive_sha256_val}' is inconsistent with latest re-anchor history "
                                f"new_archive_sha256 '{latest_new_sha}'"
                            )

                        # Validate chronological chain consistency
                        histories_asc = sorted(
                            histories,
                            key=lambda h: (_to_utc(h.reanchored_at) or datetime.min.replace(tzinfo=timezone.utc), h.history_id),
                        )
                        for i in range(len(histories_asc) - 1):
                            curr_h = histories_asc[i]
                            next_h = histories_asc[i + 1]
                            c_new = (curr_h.new_archive_sha256 or "").strip().lower()
                            n_prev = (next_h.previous_archive_sha256 or "").strip().lower()
                            if c_new != n_prev:
                                mismatches.append(
                                    f"broken archive re-anchor history chain: history '{curr_h.history_id}' new digest '{c_new}' "
                                    f"!= subsequent history '{next_h.history_id}' previous digest '{n_prev}'"
                                )
                                break

                        # Check if candidate verification was superseded by any re-anchor
                        scv_utc = _to_utc(scv_rec.verified_at)
                        if not scv_utc:
                            mismatches.append(
                                f"candidate verification record '{scv_rec.verification_id}' has missing or invalid verified_at timestamp"
                            )
                        else:
                            for h in histories:
                                h_utc = _to_utc(h.reanchored_at)
                                if not h_utc:
                                    mismatches.append(
                                        f"archive re-anchor history record '{h.history_id}' has missing or invalid reanchored_at timestamp"
                                    )
                                    break
                                if h_utc > scv_utc:
                                    mismatches.append(
                                        f"verification record is stale; archive was re-anchored at {h_utc.isoformat()} "
                                        f"after candidate verification at {scv_utc.isoformat()}"
                                    )
                                    break

                ver_ts = (
                    scv_rec.verified_at.isoformat()
                    if hasattr(scv_rec.verified_at, "isoformat")
                    else str(scv_rec.verified_at)
                )

                if mismatches:
                    ev_level = StructuralEvidenceLevel.UNVERIFIED
                    is_prov_verified = False
                    plddt_exclusion = f"PROVENANCE_RECORD_MISMATCH: {'; '.join(mismatches)}"
                    plddt_code = StructuralExclusionReason.PROVENANCE_RECORD_MISMATCH
                    plddt_status = StructuralExtractionStatus.INELIGIBLE
                    tm_score_status = StructuralExtractionStatus.INELIGIBLE
                    is_struct_eligible = False
                    prov_res = StructuralProvenanceVerificationResult(
                        evidence_level=ev_level,
                        is_verified=False,
                        is_eligible_for_profile_b=False,
                        is_eligible_for_profile_c=False,
                        verification_timestamp=ver_ts,
                        candidate_id=clean_cid,
                        canonical_candidate_id=canonical_cid,
                        generation_id=clean_gen_id,
                        prediction_id=scv_rec.prediction_id,
                        structural_evaluation_id=scv_rec.structural_evaluation_id,
                        target_structure_id=scv_rec.target_structure_id,
                        target_chain=scv_rec.target_chain_id,
                        candidate_artifact_sha256=scv_rec.candidate_pdb_sha256,
                        batch_archive_sha256=archive_sha256_val,
                        failed_checks=mismatches,
                        machine_readable_exclusion_codes=["PROVENANCE_RECORD_MISMATCH"],
                        evidence_summary=f"Persisted database provenance record mismatch: {'; '.join(mismatches)}",
                    )
                else:
                    is_prov_verified = True
                    ev_level = StructuralEvidenceLevel(scv_rec.evidence_level)
                    cand_ver_id = scv_rec.verification_id
                    archive_id = archive_rec.archive_id
                    prov_res = StructuralProvenanceVerificationResult(
                        evidence_level=ev_level,
                        is_verified=scv_rec.is_verified,
                        is_eligible_for_profile_b=True,
                        is_eligible_for_profile_c=True,
                        verification_timestamp=ver_ts,
                        candidate_id=clean_cid,
                        canonical_candidate_id=canonical_cid,
                        generation_id=clean_gen_id,
                        prediction_id=scv_rec.prediction_id,
                        structural_evaluation_id=scv_rec.structural_evaluation_id,
                        target_structure_id=scv_rec.target_structure_id,
                        target_chain=scv_rec.target_chain_id,
                        candidate_artifact_sha256=candidate_pdb_sha256_val,
                        batch_archive_sha256=archive_sha256_val,
                        is_execution_authenticated=scv_rec.is_execution_authenticated,
                        execution_authenticity_notes=scv_rec.execution_authenticity_notes,
                        verified_checks=scv_rec.verified_checks or [],
                        failed_checks=scv_rec.failed_checks or [],
                        machine_readable_exclusion_codes=scv_rec.machine_readable_exclusion_codes or [],
                        evidence_summary=f"Persisted database provenance verification record '{scv_rec.verification_id}'.",
                        reconciliation_id=reconciliation_outcome.reconciliation_id if reconciliation_outcome else None,
                        reconciled_from_evaluation_ids=list(reconciliation_outcome.reconciled_evaluation_ids) if reconciliation_outcome else None,
                        reconciliation_classification=reconciliation_outcome.classification if reconciliation_outcome else None,
                    )

        if (
            "reconciliation_outcome" in locals()
            and reconciliation_outcome is not None
            and prov_res is not None
            and prov_res.reconciliation_id is None
        ):
            prov_res = prov_res.model_copy(
                update={
                    "reconciliation_id": reconciliation_outcome.reconciliation_id,
                    "reconciled_from_evaluation_ids": list(reconciliation_outcome.reconciled_evaluation_ids),
                    "reconciliation_classification": reconciliation_outcome.classification,
                }
            )

        rec_id_out = (
            reconciliation_outcome.reconciliation_id
            if "reconciliation_outcome" in locals() and reconciliation_outcome is not None
            else None
        )
        rec_from_out = (
            list(reconciliation_outcome.reconciled_evaluation_ids)
            if "reconciliation_outcome" in locals() and reconciliation_outcome is not None
            else None
        )
        rec_class_out = (
            reconciliation_outcome.classification
            if "reconciliation_outcome" in locals() and reconciliation_outcome is not None
            else None
        )

        return CandidateStructuralMetricExtraction(
            candidate_id=clean_cid,
            canonical_candidate_id=canonical_cid,
            generation_id=clean_gen_id,
            mean_plddt=mean_plddt,
            fixed_alignment_tm_score=fixed_alignment_tm_score,
            plddt_status=plddt_status,
            tm_score_status=tm_score_status,
            plddt_exclusion_reason=plddt_exclusion,
            tm_score_exclusion_reason=tm_score_exclusion,
            plddt_exclusion_code=plddt_code,
            tm_score_exclusion_code=tm_score_code,
            plddt_prediction_id=selected_pred.prediction_id if selected_pred else None,
            evaluation_id=selected_eval.evaluation_id if selected_eval else None,
            quality_metadata=quality_meta,
            is_eligible_for_profile_b=is_struct_eligible,
            is_eligible_for_profile_c=is_struct_eligible,
            provenance_verification=prov_res,
            evidence_level=ev_level,
            is_provenance_verified=is_prov_verified,
            candidate_verification_id=cand_ver_id,
            is_mock=is_mock_record,
            prediction_is_mock=pred_mock,
            evaluation_is_mock=eval_mock,
            confidence_provenance=conf_prov,
            target_structure_id=resolved_tid,
            target_chain_id=resolved_tchain,
            archive_id=archive_id if is_prov_verified else None,
            archive_sha256=archive_sha256_val if is_prov_verified else None,
            candidate_pdb_sha256=candidate_pdb_sha256_val if is_prov_verified else None,
            target_pdb_sha256=resolved_tpdb_sha,
            reconciliation_id=rec_id_out,
            reconciled_from_evaluation_ids=rec_from_out,
            reconciliation_classification=rec_class_out,
        )

    def extract_for_generation(
        self,
        session: Session,
        generation_id: str,
        candidate_ids: Optional[List[str]] = None,
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
        target_chain_length: Optional[int] = None,
        candidate_sequence_lengths: Optional[Dict[str, int]] = None,
        min_alignment_coverage: Optional[float] = None,
        verify_provenance: bool = False,
    ) -> Dict[str, CandidateStructuralMetricExtraction]:
        """
        Batch extracts verified structural metrics for all candidates in a generation run.

        Args:
            session: Active SQLAlchemy session.
            generation_id: Originating generation identifier.
            candidate_ids: Optional explicit candidate ID list; if omitted, queries all generation members.
            target_structure_id: Optional target structure ID (resolved from generation if None).
            target_chain_id: Optional target chain ID.
            target_chain_length: Optional target chain length in residues.
            candidate_sequence_lengths: Optional mapping of candidate_id to sequence length in residues.
            min_alignment_coverage: Minimum valid aligned residue coverage threshold (default 0.70).
            verify_provenance: If True, evaluates deterministic structural provenance.

        Returns:
            Dict mapping candidate_id to CandidateStructuralMetricExtraction.
        """
        clean_gen_id = (generation_id or "").strip()

        # Resolve candidate list if not provided
        if candidate_ids is None:
            cand_stmt = (
                select(GenerationCandidateModel.candidate_id)
                .where(GenerationCandidateModel.generation_id == clean_gen_id)
                .distinct()
            )
            cids = list(session.scalars(cand_stmt).all())
        else:
            cids = candidate_ids

        # Authoritative target structure ID, target chain ID, and target chain length resolution
        from backend.persistence.models.generation import GenerationModel

        gen_model = session.get(GenerationModel, clean_gen_id)
        conflicting_targets_error: Optional[str] = None
        exclusion_error_code: Optional[StructuralExclusionReason] = None

        if target_structure_id is None or target_chain_id is None or target_chain_length is None:
            if gen_model and gen_model.prompt_source and ":" in gen_model.prompt_source:
                gen_tid, _, gen_tchain = gen_model.prompt_source.partition(":")
                target_structure_id = target_structure_id or gen_tid.strip()
                target_chain_id = target_chain_id or (gen_tchain.strip() if gen_tchain else None)

            gc_metas = list(session.scalars(
                select(GenerationCandidateModel.raw_metadata)
                .where(GenerationCandidateModel.generation_id == clean_gen_id)
            ).all())
            run_tids = set()
            run_chains = set()
            run_lengths = set()
            for m in gc_metas:
                if isinstance(m, dict):
                    rm = m.get("run_metadata") or {}
                    if rm.get("structure_id"):
                        run_tids.add(rm.get("structure_id"))
                    if rm.get("selected_chain"):
                        run_chains.add(rm.get("selected_chain"))
                    if rm.get("target_sequence_length"):
                        run_lengths.add(rm.get("target_sequence_length"))

            if not target_structure_id:
                if len(run_tids) == 1:
                    target_structure_id = list(run_tids)[0]
                elif len(run_tids) > 1:
                    conflicting_targets_error = (
                        f"CONFLICTING_TARGET_STRUCTURES: Generation metadata references conflicting target structures: {sorted(list(run_tids))}."
                    )
                    exclusion_error_code = StructuralExclusionReason.CONFLICTING_TARGET_STRUCTURES

            if not target_chain_id and not conflicting_targets_error:
                if len(run_chains) == 1:
                    target_chain_id = list(run_chains)[0]
                elif len(run_chains) > 1:
                    conflicting_targets_error = (
                        f"AMBIGUOUS_TARGET_CHAINS: Generation metadata references multiple selected chains: {sorted(list(run_chains))}."
                    )
                    exclusion_error_code = StructuralExclusionReason.AMBIGUOUS_TARGET_CHAINS

            if not target_chain_length and not conflicting_targets_error:
                if len(run_lengths) == 1:
                    target_chain_length = list(run_lengths)[0]

        # Query distinct target structures and chains from evaluated records to detect conflicts
        eval_targets_stmt = select(
            StructuralEvaluationModel.target_structure_id,
            StructuralEvaluationModel.target_chain_id,
        ).where(
            StructuralEvaluationModel.candidate_id.in_(cids),
            StructuralEvaluationModel.evaluation_status == "evaluated",
        ).distinct()
        distinct_targets = list(session.execute(eval_targets_stmt).all())

        distinct_tids = {row[0] for row in distinct_targets if row[0]}

        if target_structure_id is None:
            if len(distinct_tids) > 1:
                conflicting_targets_error = (
                    f"CONFLICTING_TARGET_STRUCTURES: Candidate evaluations reference multiple distinct target structures: "
                    f"{sorted(list(distinct_tids))}. Explicit target_structure_id required."
                )
                exclusion_error_code = StructuralExclusionReason.CONFLICTING_TARGET_STRUCTURES
            else:
                conflicting_targets_error = (
                    f"MISSING_TARGET_STRUCTURE: Unable to resolve target structure authoritatively for generation '{clean_gen_id}'."
                )
                exclusion_error_code = StructuralExclusionReason.MISSING_TARGET_STRUCTURE

        if target_chain_id is None and not conflicting_targets_error:
            if target_structure_id:
                chains_for_target = {row[1] for row in distinct_targets if row[0] == target_structure_id and row[1]}
                if len(chains_for_target) > 1:
                    conflicting_targets_error = (
                        f"AMBIGUOUS_TARGET_CHAINS: Multiple chains found for target structure '{target_structure_id}': "
                        f"{sorted(list(chains_for_target))}. Explicit target_chain_id required."
                    )
                    exclusion_error_code = StructuralExclusionReason.AMBIGUOUS_TARGET_CHAINS
                elif len(chains_for_target) == 1:
                    target_chain_id = list(chains_for_target)[0]
                else:
                    conflicting_targets_error = (
                        f"MISSING_TARGET_CHAIN: Unable to resolve target chain authoritatively for generation '{clean_gen_id}'."
                    )
                    exclusion_error_code = StructuralExclusionReason.AMBIGUOUS_TARGET_CHAINS

        # Authoritatively resolve target_chain_length from structure_service if still None
        if target_chain_length is None and target_structure_id is not None and not conflicting_targets_error:
            try:
                from backend.services.structure_service import structure_service
                chain_disc = structure_service.get_structure_chains(target_structure_id)
                for c in chain_disc.chains:
                    if target_chain_id is None or c.chain_id == target_chain_id:
                        target_chain_length = c.num_residues or c.sequence_length
                        break
            except Exception:
                pass

        if conflicting_targets_error:
            results: Dict[str, CandidateStructuralMetricExtraction] = {}
            for cid in cids:
                results[cid] = CandidateStructuralMetricExtraction(
                    candidate_id=cid,
                    canonical_candidate_id=None,
                    generation_id=clean_gen_id,
                    plddt_status=StructuralExtractionStatus.INELIGIBLE,
                    tm_score_status=StructuralExtractionStatus.INELIGIBLE,
                    plddt_exclusion_reason=conflicting_targets_error,
                    tm_score_exclusion_reason=conflicting_targets_error,
                    plddt_exclusion_code=exclusion_error_code or StructuralExclusionReason.MISSING_TARGET_STRUCTURE,
                    tm_score_exclusion_code=exclusion_error_code or StructuralExclusionReason.MISSING_TARGET_STRUCTURE,
                    is_eligible_for_profile_b=False,
                    is_eligible_for_profile_c=False,
                    is_provenance_verified=False,
                    evidence_level=StructuralEvidenceLevel.UNVERIFIED if verify_provenance else None,
                )
            return results

        cand_len_map: Dict[str, int] = dict(candidate_sequence_lengths or {})
        missing_len_cids = [cid for cid in cids if cid not in cand_len_map]
        if missing_len_cids:
            c_models = session.scalars(
                select(CandidateModel).where(CandidateModel.candidate_id.in_(missing_len_cids))
            ).all()
            for cm in c_models:
                l_val = cm.sequence_length or (len(cm.sequence_text.strip()) if cm.sequence_text else None)
                if l_val:
                    cand_len_map[cm.candidate_id] = l_val

        results: Dict[str, CandidateStructuralMetricExtraction] = {}
        for cid in cids:
            ext = self.extract_for_candidate(
                session=session,
                generation_id=clean_gen_id,
                candidate_id=cid,
                target_structure_id=target_structure_id,
                target_chain_id=target_chain_id,
                target_chain_length=target_chain_length,
                candidate_sequence_length=cand_len_map.get(cid),
                min_alignment_coverage=min_alignment_coverage,
                verify_provenance=verify_provenance,
            )
            results[cid] = ext

        return results


# Global singleton instance
structural_metric_extractor = StructuralMetricExtractor()
