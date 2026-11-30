"""Core multi-objective Pareto ranking service implementing non-dominated sorting."""

from __future__ import annotations

import hashlib
import logging
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.persistence.models.generation import CandidateModel
from backend.persistence.models.ranking import RankingRunModel, CandidateRankingResultModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.property_repo import PropertyPredictionRepository
from backend.persistence.repositories.ranking_repo import RankingRepository
from backend.persistence.session import session_scope, get_session_factory
from backend.schemas.candidate import CandidateRecord
from backend.schemas.property import CandidatePropertyPredictionResult, PropertyScoreResult
from backend.schemas.ranking import (
    AVAILABLE_PROFILES,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,  # Stage 5B-4F-6D-4D-5A: STRUCTURAL_PROFILE_B.is_production_ready = True
    COMBINED_PROFILE_C,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    CandidateOccurrenceProvenance,
    EligibilityStatus,
    GenerationCohortMismatchError,
    ObjectiveDefinition,
    ObjectiveProfile,
    ObjectiveProvenanceDetails,
    ParetoRankingRequest,
    ParetoRankingResponse,
    ParetoStatus,
    PredictionStatusType,
    PredictionValueInput,
    ProvenanceCompleteness,
    ProvenanceSource,
    RankingCandidateInput,
    RankingCandidateOutput,
    StalenessStatus,
)

logger = logging.getLogger(__name__)

CANONICAL_AMINO_ACIDS: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")

NETSOLP_MANDATORY_PROVENANCE: Set[str] = {"predictor_name", "predictor_version", "model_variant"}
TMPROT_MANDATORY_PROVENANCE: Set[str] = {"predictor_name", "adapter_revision", "base_model"}
STRUCTURAL_PLDDT_MANDATORY_PROVENANCE: Set[str] = {"predictor_name", "prediction_id", "evidence_level"}
STRUCTURAL_TM_SCORE_MANDATORY_PROVENANCE: Set[str] = {"predictor_name", "evaluation_id", "prediction_id", "evidence_level"}

# Stage 5B-4F-6D-4F-4: Authoritative original property prediction IDs for historical Profile C run rr_a6fe27dbbfa24f60
# Encodes all 24 authorized predictions (12 NetSolP solubility + 12 TmProt thermostability)
# for generation gen_4cb21ac2da85. Mapped by both short (16-char) and canonical (64-char) candidate IDs.
HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS: Dict[str, Dict[str, str]] = {
    # cand_00ea61fa8c0f
    "cand_00ea61fa8c0f": {
        "solubility": "ppred_sol_c83f9a57958b4ec78a35273578709f6f",
        "thermostability": "ppred_tm_7c0179d959ff4d38863860db1cb8e442",
    },
    "cand_00ea61fa8c0f1eddb4b96d35aeca5e4a73b49735119b832b67f698f63d7147bb": {
        "solubility": "ppred_sol_c83f9a57958b4ec78a35273578709f6f",
        "thermostability": "ppred_tm_7c0179d959ff4d38863860db1cb8e442",
    },
    # cand_05f49a2aa487
    "cand_05f49a2aa487": {
        "solubility": "ppred_sol_0c3d51f50acd446687640db4d0f65e8c",
        "thermostability": "ppred_tm_0a5031c0d67a49ad95d063ec71ab7156",
    },
    "cand_05f49a2aa487801e1a7787442018ca8211fb0a91bf2d447821be57df3eee2849": {
        "solubility": "ppred_sol_0c3d51f50acd446687640db4d0f65e8c",
        "thermostability": "ppred_tm_0a5031c0d67a49ad95d063ec71ab7156",
    },
    # cand_0d61f16c0539
    "cand_0d61f16c0539": {
        "solubility": "ppred_sol_014299ef7c0e429985c7dc88baac0bd4",
        "thermostability": "ppred_tm_e2ef25cc2aa34427998b41a08e234338",
    },
    "cand_0d61f16c0539a06ebe18fec00900d9f1b7bd3b0903d828c041d5217d36ec2535": {
        "solubility": "ppred_sol_014299ef7c0e429985c7dc88baac0bd4",
        "thermostability": "ppred_tm_e2ef25cc2aa34427998b41a08e234338",
    },
    # cand_2393c2d99b3e
    "cand_2393c2d99b3e": {
        "solubility": "ppred_sol_2f1cf41efef24a67a0d4bcc14984e4b4",
        "thermostability": "ppred_tm_a492f87d0f624879b83fdae4807fbfbf",
    },
    "cand_2393c2d99b3e41aa28a02057eaefc6869f8161185f7a441d5277ef6c1854618f": {
        "solubility": "ppred_sol_2f1cf41efef24a67a0d4bcc14984e4b4",
        "thermostability": "ppred_tm_a492f87d0f624879b83fdae4807fbfbf",
    },
    # cand_30bec766fb13
    "cand_30bec766fb13": {
        "solubility": "ppred_sol_bad0dc5088be4ca580552a95b521bd4b",
        "thermostability": "ppred_tm_de1b870b7557449a8d0fcf05d5c916b7",
    },
    "cand_30bec766fb13d7e9d995a1c165cd11b68241f4537286e00e399eba17918bbdf0": {
        "solubility": "ppred_sol_bad0dc5088be4ca580552a95b521bd4b",
        "thermostability": "ppred_tm_de1b870b7557449a8d0fcf05d5c916b7",
    },
    # cand_81e767a3d563
    "cand_81e767a3d563": {
        "solubility": "ppred_sol_d54573351d894638bcf9a4687e71dee7",
        "thermostability": "ppred_tm_345a415a6f1c4685a81d1e0078275723",
    },
    "cand_81e767a3d563954fd875f3820915577b0a880466c5048f698e6f0a4dc879e55f": {
        "solubility": "ppred_sol_d54573351d894638bcf9a4687e71dee7",
        "thermostability": "ppred_tm_345a415a6f1c4685a81d1e0078275723",
    },
    # cand_99fb2842c652
    "cand_99fb2842c652": {
        "solubility": "ppred_sol_8d79bb4d04794282b9b74f8888b72631",
        "thermostability": "ppred_tm_d17f76b84731401095e4a0383d579764",
    },
    "cand_99fb2842c6525dd20743d2141d807bff41f3435d5cc24b18fb584eebc782b512": {
        "solubility": "ppred_sol_8d79bb4d04794282b9b74f8888b72631",
        "thermostability": "ppred_tm_d17f76b84731401095e4a0383d579764",
    },
    # cand_ac9a0677e5a8
    "cand_ac9a0677e5a8": {
        "solubility": "ppred_sol_f497ed4bc92f4e518fd4a2d1fcdedd44",
        "thermostability": "ppred_tm_5e491cc28ca844cb8d5b63c19d42077a",
    },
    "cand_ac9a0677e5a8542f2ae4bd640176d697610c50be414c3aa84cece662356d1bf8": {
        "solubility": "ppred_sol_f497ed4bc92f4e518fd4a2d1fcdedd44",
        "thermostability": "ppred_tm_5e491cc28ca844cb8d5b63c19d42077a",
    },
    # cand_b15eb4a3dc46
    "cand_b15eb4a3dc46": {
        "solubility": "ppred_sol_59bfb167493b484bbbd71347952fb19e",
        "thermostability": "ppred_tm_23586d7d00724038bd9ba8373b3c64ad",
    },
    "cand_b15eb4a3dc46478d4b4f754314b4f5e5d83a1b21d646023a2bc0629cafbe3019": {
        "solubility": "ppred_sol_59bfb167493b484bbbd71347952fb19e",
        "thermostability": "ppred_tm_23586d7d00724038bd9ba8373b3c64ad",
    },
    # cand_cffba7dce0e5
    "cand_cffba7dce0e5": {
        "solubility": "ppred_sol_95f05fb45a51475aa8945f9509ca0881",
        "thermostability": "ppred_tm_6dc022e6b0dc4b3f905c1a7d02800926",
    },
    "cand_cffba7dce0e530f695d7e5cc7d199fa74cc1bfcc964e59d86c3cebf4341ff46b": {
        "solubility": "ppred_sol_95f05fb45a51475aa8945f9509ca0881",
        "thermostability": "ppred_tm_6dc022e6b0dc4b3f905c1a7d02800926",
    },
    # cand_eb1beba0cc15
    "cand_eb1beba0cc15": {
        "solubility": "ppred_sol_f539349910254ddf8814703166e46f77",
        "thermostability": "ppred_tm_7eca924df4334c71a46e50e99408cbb5",
    },
    "cand_eb1beba0cc15f4be84316a38b57d48c77db0b495d4be278a8ee9b5ac9b7abcc3": {
        "solubility": "ppred_sol_f539349910254ddf8814703166e46f77",
        "thermostability": "ppred_tm_7eca924df4334c71a46e50e99408cbb5",
    },
    # cand_f38d4bc898d3
    "cand_f38d4bc898d3": {
        "solubility": "ppred_sol_03c54b427a8a462dadd79e7dade13b7f",
        "thermostability": "ppred_tm_3238dd8465df4d66a3f819164642e2e0",
    },
    "cand_f38d4bc898d32d6ff3f5d9068499dd10b6761411b778752ff68677a6644d9023": {
        "solubility": "ppred_sol_03c54b427a8a462dadd79e7dade13b7f",
        "thermostability": "ppred_tm_3238dd8465df4d66a3f819164642e2e0",
    },
}


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalizes naive or timezone-aware datetime to timezone-aware UTC datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def evaluate_objective_provenance(
    objective_name: str,
    raw_provenance: Optional[Dict[str, Any]],
    predictor_name: Optional[str] = None,
    predictor_version: Optional[str] = None,
) -> ObjectiveProvenanceDetails:
    """
    Evaluates prediction provenance against pipeline standards.
    Distinguishes verified pipeline provenance from fallback/incomplete metadata.
    Enforces objective-specific mandatory keys for biophysical and structural objectives.
    """
    if objective_name == "solubility":
        required_keys = NETSOLP_MANDATORY_PROVENANCE
    elif objective_name == "melting_temperature":
        required_keys = TMPROT_MANDATORY_PROVENANCE
    elif objective_name == "mean_plddt":
        required_keys = STRUCTURAL_PLDDT_MANDATORY_PROVENANCE
    elif objective_name == "fixed_alignment_tm_score":
        required_keys = STRUCTURAL_TM_SCORE_MANDATORY_PROVENANCE
    else:
        required_keys = {"predictor_name"}

    if not raw_provenance or not isinstance(raw_provenance, dict):
        fallback_fields: List[str] = []
        if predictor_name:
            fallback_fields.append("predictor_name")
        if predictor_version:
            fallback_fields.append("predictor_version")

        return ObjectiveProvenanceDetails(
            completeness="missing",
            source="fallback_pipeline_default" if fallback_fields else "none",
            verified_fields=[],
            missing_required_fields=sorted(list(required_keys)),
            fallback_fields=fallback_fields,
            raw_metadata=None,
        )

    # For structural objectives, validate structural evidence tiers and execution attestation
    if objective_name in ("mean_plddt", "fixed_alignment_tm_score"):
        ev_level = raw_provenance.get("evidence_level")
        is_verified = bool(raw_provenance.get("is_verified", False))
        is_exec_auth = bool(raw_provenance.get("is_execution_authenticated", False))
        conf_prov = raw_provenance.get("confidence_provenance")
        arch_id = raw_provenance.get("archive_id")
        cand_ver_id = raw_provenance.get("candidate_verification_id") or raw_provenance.get("verification_id")
        is_service_extracted = bool(raw_provenance.get("is_service_extracted", False))

        verified_fields: List[str] = []
        missing_fields: List[str] = []

        for k in sorted(required_keys):
            val = raw_provenance.get(k)
            if val is not None and str(val).strip() != "":
                verified_fields.append(k)
            else:
                missing_fields.append(k)

        # Attested execution requires genuine independent cryptographic attestation
        if ev_level == "attested_execution" and not is_exec_auth:
            missing_fields.append("cryptographic_hardware_attestation")

        # Unverified or rejected evidence cannot be complete
        if missing_fields or not is_verified or ev_level in ("unverified", None):
            completeness = "incomplete" if verified_fields else "missing"
            source = "unverified"
        else:
            completeness = "complete"
            source = "verified_pipeline"

        return ObjectiveProvenanceDetails(
            completeness=completeness,
            source=source,
            verified_fields=verified_fields,
            missing_required_fields=missing_fields,
            fallback_fields=[],
            raw_metadata=raw_provenance,
            evidence_level=str(ev_level) if ev_level else None,
            is_execution_authenticated=is_exec_auth,
            confidence_provenance=str(conf_prov) if conf_prov else None,
            archive_id=str(arch_id) if arch_id else None,
            candidate_verification_id=str(cand_ver_id) if cand_ver_id else None,
        )

    verified_fields: List[str] = []
    missing_fields: List[str] = []

    for k in sorted(required_keys):
        val = raw_provenance.get(k)
        if val is None and k == "predictor_name":
            val = raw_provenance.get("model_name")
        if val is None and k == "adapter_revision":
            val = raw_provenance.get("checkpoint_version") or raw_provenance.get("predictor_version")

        if val is not None and str(val).strip() != "":
            verified_fields.append(k)
        else:
            missing_fields.append(k)

    if not missing_fields:
        return ObjectiveProvenanceDetails(
            completeness="complete",
            source="verified_pipeline",
            verified_fields=verified_fields,
            missing_required_fields=[],
            fallback_fields=[],
            raw_metadata=raw_provenance,
        )
    else:
        return ObjectiveProvenanceDetails(
            completeness="incomplete",
            source="unverified",
            verified_fields=verified_fields,
            missing_required_fields=missing_fields,
            fallback_fields=[],
            raw_metadata=raw_provenance,
        )

IRRELEVANT_PROVENANCE_KEYS: Set[str] = {
    "timestamp",
    "timestamp_utc",
    "predicted_at",
    "evaluated_at",
    "created_at",
    "completed_at",
    "execution_device",
    "device",
    "device_str",
    "gpu",
    "cuda_version",
    "num_threads",
    "hostname",
    "machine",
    "environment_info",
    "python_version",
    "host_python_version",
    "inference_python_version",
    "onnxruntime_version",
    "python_executable",
    "source_dir",
    "checkpoint_dir",
    "candidate_id",
    "target_id",
    "job_id",
    "sequence_sha256",
    "sequence_length",
    "duration_seconds",
    "elapsed_time",
    "score_interpretation",
    "scientific_warning",
    "licensing_status",
    "licensing_statement",
}


class MockQuarantineError(ValueError):
    """Raised when synthetic test double structures/properties contaminate production ranking."""
    pass


class RepresentativeCandidate:
    """Internal working container for a unique sequence representative during Pareto sorting."""

    def __init__(
        self,
        sequence: str,
        sequence_sha256: str,
        representative_candidate_id: str,
        occurrences: List[RankingCandidateInput],
    ):
        self.sequence = sequence
        self.sequence_sha256 = sequence_sha256
        self.candidate_id = representative_candidate_id
        self.occurrences = occurrences
        self.occurrence_count = len(occurrences)
        self.is_duplicate = len(occurrences) > 1

        # Aggregated provenance
        self.aggregated_candidate_ids = [occ.candidate_id for occ in occurrences]
        seen_models: List[str] = []
        for occ in occurrences:
            for sm in occ.source_models:
                if sm not in seen_models:
                    seen_models.append(sm)
        self.source_models = seen_models

        self.occurrence_provenance: List[CandidateOccurrenceProvenance] = [
            CandidateOccurrenceProvenance(
                candidate_id=occ.candidate_id,
                generation_id=occ.generation_id,
                source_models=occ.source_models,
                model_scores=occ.model_scores,
                generation_provenance=occ.generation_provenance,
            )
            for occ in occurrences
        ]

        if any(occ.is_mock is None for occ in occurrences):
            self.is_mock = None
        elif any(occ.is_mock is True for occ in occurrences):
            self.is_mock = True
        else:
            self.is_mock = False

        # Classification fields populated during evaluation
        self.eligibility_status: EligibilityStatus = "ineligible"
        self.exclusion_reason: Optional[str] = None
        self.missing_objectives: List[str] = []
        self.raw_objectives: Dict[str, Optional[float]] = {}
        self.provenance_details: Dict[str, ObjectiveProvenanceDetails] = {}
        self.pareto_rank: Optional[int] = None
        self.pareto_status: ParetoStatus = "unranked"


def _format_exact_float(val: Any, field_name: str) -> str:
    """
    Formats a floating-point value into a deterministic canonical string representation
    preserving the exact IEEE-754 value without arbitrary rounding or truncation.
    
    Rejects NaN and Infinity before serialization. Normalizes -0.0 to 0.0.
    """
    if val is None:
        return "null"
    if isinstance(val, (int, float)):
        num = float(val)
    else:
        try:
            num = float(val)
        except (ValueError, TypeError):
            raise ValueError(f"Invalid non-numeric value for {field_name}: {val!r}")

    if math.isnan(num) or math.isinf(num):
        raise ValueError(
            f"Invalid floating-point value for {field_name}: NaN and Infinity are strictly rejected in structural fingerprint computation (got {num!r})"
        )
    if num == 0.0:
        num = 0.0
    return repr(num)


class RankingService:
    """
    Deterministic, mathematically rigorous multi-objective Pareto ranking service.

    Key Scientific Guarantees:
    1. Complete-Case Cohort Filtering: Missing or invalid metrics disqualify candidates
       from the active front without imputation, zero-filling, or artificial penalties.
    2. Strict Pareto Dominance: Evaluated directly on unweighted, unrounded raw prediction
       values using Deb's Fast Non-Dominated Sorting algorithm (O(M * N^2)).
    3. Duplicate Sequence Coalescence: Evaluates unique sequences in objective space
       while aggregating and preserving all candidate IDs, models, seeds, and occurrences.
    4. Conflicting Prediction Quarantine: Incompatible predictions across duplicate occurrences
       are flagged and excluded from ranking rather than silently averaged.
    5. Isolated Presentation Sorting: Sequence hashes are strictly used for display/serialization
       stability and never alter dominance comparisons, equality, or Pareto front assignments.
    6. Mock Isolation: Synthetic test doubles are quarantined unless allow_mock=True.
    """

    def __init__(
        self,
        profiles: Optional[Dict[str, ObjectiveProfile]] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
    ):
        self.profiles = profiles or AVAILABLE_PROFILES
        self._session_factory = session_factory

    def set_session_factory(self, session_factory: Optional[sessionmaker[Session]]) -> None:
        """Sets or updates the session factory used for database persistence."""
        self._session_factory = session_factory

    # -------------------------------------------------------------------------
    # 1. Validation Helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def validate_sequence(sequence: str) -> Tuple[bool, str, Optional[str]]:
        """
        Validates amino-acid sequence against the 20 standard canonical amino acids.

        Returns:
            Tuple of (is_valid, cleaned_sequence, error_message).
        """
        if not isinstance(sequence, str):
            return False, "", f"Sequence must be a string, got {type(sequence).__name__}"

        cleaned = sequence.strip().upper()
        if not cleaned:
            return False, "", "Sequence cannot be empty or whitespace-only."

        invalid_chars = set(cleaned) - CANONICAL_AMINO_ACIDS
        if invalid_chars:
            sorted_invalid = sorted(list(invalid_chars))
            return (
                False,
                cleaned,
                f"Sequence contains non-canonical amino acid characters: {sorted_invalid}. "
                f"Only standard 20 canonical amino acids are permitted.",
            )

        return True, cleaned, None

    @staticmethod
    def validate_objective_value(
        value: Optional[float],
        objective: ObjectiveDefinition,
    ) -> Tuple[bool, Optional[str]]:
        """
        Validates that an objective numerical value is finite and falls within the predictor's documented domain.

        Returns:
            Tuple of (is_valid, error_message).
        """
        if value is None:
            return False, f"Required objective '{objective.name}' is missing (value is None)."

        if not isinstance(value, (int, float)):
            return False, f"Objective '{objective.name}' must be numeric, got {type(value).__name__}."

        float_val = float(value)
        if not math.isfinite(float_val):
            return False, f"Objective '{objective.name}' must be finite (rejected NaN, +Inf, -Inf; got {value})."

        if objective.min_valid_value is not None and float_val < objective.min_valid_value:
            return (
                False,
                f"Objective '{objective.name}' value {float_val} is below predictor domain minimum ({objective.min_valid_value}).",
            )

        if objective.max_valid_value is not None and float_val > objective.max_valid_value:
            return (
                False,
                f"Objective '{objective.name}' value {float_val} exceeds predictor domain maximum ({objective.max_valid_value}).",
            )

        return True, None

    # -------------------------------------------------------------------------
    # 2. Sequence Deduplication & Occurrence Grouping
    # -------------------------------------------------------------------------

    def group_and_deduplicate(
        self,
        candidates: List[RankingCandidateInput],
    ) -> List[RepresentativeCandidate]:
        """
        Groups candidate occurrences by exact amino acid sequence.

        Preserves all individual occurrence IDs, generator models, and provenance
        under a single deterministic sequence representative.
        """
        groups: Dict[str, List[RankingCandidateInput]] = {}
        cleaned_seqs: Dict[str, str] = {}

        for cand in candidates:
            # Normalize sequence whitespace/casing for grouping
            raw_seq = cand.sequence if cand.sequence is not None else ""
            cleaned = raw_seq.strip().upper()
            seq_sha = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()

            if seq_sha not in groups:
                groups[seq_sha] = []
                cleaned_seqs[seq_sha] = cleaned
            groups[seq_sha].append(cand)

        representatives: List[RepresentativeCandidate] = []
        for seq_sha, occ_list in groups.items():
            # Deterministic representative ID selection: lexicographically smallest candidate_id
            rep_id = sorted([occ.candidate_id for occ in occ_list])[0]
            rep = RepresentativeCandidate(
                sequence=cleaned_seqs[seq_sha],
                sequence_sha256=seq_sha,
                representative_candidate_id=rep_id,
                occurrences=occ_list,
            )
            representatives.append(rep)

        return representatives

    # -------------------------------------------------------------------------
    # 3. Profile-Specific Complete-Case Eligibility & Property Resolution
    # -------------------------------------------------------------------------

    def evaluate_eligibility(
        self,
        representative: RepresentativeCandidate,
        profile: ObjectiveProfile,
        allow_mock: bool = False,
        require_complete_provenance: bool = False,
    ) -> None:
        """
        Evaluates complete-case eligibility for a unique sequence representative.

        Checks:
        1. Sequence validity.
        2. Mock quarantine enforcement.
        3. Property prediction consistency and conflict detection across occurrences.
        4. Prediction status (must be 'predicted'; 'pending', 'failed', 'skipped', 'missing' are excluded).
        5. Objective domain bounds and finiteness.
        """
        # 1. Sequence validity check
        is_seq_valid, cleaned_seq, seq_err = self.validate_sequence(representative.sequence)
        if not is_seq_valid:
            representative.eligibility_status = "ineligible"
            representative.exclusion_reason = f"Invalid sequence: {seq_err}"
            representative.pareto_rank = None
            representative.pareto_status = "unranked"
            return

        representative.sequence = cleaned_seq

        # 2. Mock quarantine check
        if representative.is_mock is None:
            representative.eligibility_status = "ineligible"
            representative.exclusion_reason = (
                "UNKNOWN_MOCK_STATUS: Candidate contains undefined or non-boolean is_mock metadata. "
                "Strict production eligibility requires explicit boolean mock classification."
            )
            representative.pareto_rank = None
            representative.pareto_status = "unranked"
            return

        if representative.is_mock and not allow_mock:
            representative.eligibility_status = "ineligible"
            representative.exclusion_reason = (
                "Mock quarantine: Candidate contains synthetic test double data. "
                "Explicit allow_mock=True is required for test execution."
            )
            representative.pareto_rank = None
            representative.pareto_status = "unranked"
            return

        # 3. Objective property extraction and duplicate reconciliation
        resolved_objectives: Dict[str, Optional[float]] = {}
        missing_objectives: List[str] = []
        exclusion_reasons: List[str] = []

        is_duplicate = representative.occurrence_count > 1

        for obj in profile.objectives:
            # Collect prediction inputs for this objective across all occurrences
            inputs: List[Tuple[RankingCandidateInput, Optional[PredictionValueInput]]] = []
            for occ in representative.occurrences:
                pred = getattr(occ, obj.name, None)
                inputs.append((occ, pred))

            if not is_duplicate:
                # Single candidate occurrence (no duplicates)
                occ, pred_input = inputs[0]
                if pred_input is None or pred_input.status == "missing":
                    missing_objectives.append(obj.name)
                    # DEF-4A-03: Preserve valid computed score in raw_objectives for diagnostic visibility
                    if pred_input and pred_input.raw_score is not None:
                        is_valid_val, _ = self.validate_objective_value(pred_input.raw_score, obj)
                        resolved_objectives[obj.name] = pred_input.raw_score if is_valid_val else None
                    else:
                        resolved_objectives[obj.name] = None
                    missing_err = f" ({pred_input.error_message})" if (pred_input and pred_input.error_message) else ""
                    exclusion_reasons.append(f"Objective '{obj.name}' prediction is missing{missing_err}")
                elif pred_input.status == "failed":
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    err_msg = f" ({pred_input.error_message})" if pred_input.error_message else ""
                    exclusion_reasons.append(f"Objective '{obj.name}' prediction failed{err_msg}")
                elif pred_input.status == "pending":
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(f"Objective '{obj.name}' prediction is pending")
                elif pred_input.status == "skipped":
                    missing_objectives.append(obj.name)
                    # DEF-4A-03: Preserve valid computed score in raw_objectives for diagnostic visibility
                    if pred_input.raw_score is not None:
                        is_valid_val, _ = self.validate_objective_value(pred_input.raw_score, obj)
                        resolved_objectives[obj.name] = pred_input.raw_score if is_valid_val else None
                    else:
                        resolved_objectives[obj.name] = None
                    skip_msg = f" ({pred_input.skip_reason})" if pred_input.skip_reason else ""
                    exclusion_reasons.append(f"Objective '{obj.name}' prediction was skipped{skip_msg}")
                elif pred_input.status == "predicted":
                    is_valid_val, val_err = self.validate_objective_value(pred_input.raw_score, obj)
                    if not is_valid_val or pred_input.raw_score is None:
                        missing_objectives.append(obj.name)
                        resolved_objectives[obj.name] = None
                        exclusion_reasons.append(val_err or f"Invalid value for objective '{obj.name}'")
                    else:
                        # Enforce alignment coverage eligibility policy for structural alignment metric
                        if obj.name == "fixed_alignment_tm_score":
                            raw_prov = pred_input.provenance or {}
                            aln_cov = raw_prov.get("alignment_coverage")
                            cand_cov = raw_prov.get("candidate_alignment_coverage")
                            v_pairs = raw_prov.get("valid_coordinate_pair_count", "N/A")

                            if aln_cov is None:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = pred_input.raw_score
                                exclusion_reasons.append(
                                    "MISSING_ALIGNMENT_COVERAGE: Objective 'fixed_alignment_tm_score' requires valid alignment coverage, but none was provided."
                                )
                                continue
                            elif not isinstance(aln_cov, (int, float)) or math.isnan(aln_cov) or math.isinf(aln_cov) or aln_cov < 0.0 or aln_cov > 1.0:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = pred_input.raw_score
                                exclusion_reasons.append(
                                    f"INVALID_ALIGNMENT_COVERAGE: Objective 'fixed_alignment_tm_score' alignment coverage ({aln_cov}) is non-finite or outside domain [0.0, 1.0]."
                                )
                                continue
                            elif aln_cov < DEFAULT_MIN_ALIGNMENT_COVERAGE:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = pred_input.raw_score
                                exclusion_reasons.append(
                                    f"LOW_ALIGNMENT_COVERAGE: Alignment coverage {aln_cov:.2f} ({v_pairs} valid Cα pairs) "
                                    f"is below minimum threshold {DEFAULT_MIN_ALIGNMENT_COVERAGE:.2f}"
                                )
                                continue

                            if cand_cov is not None:
                                if not isinstance(cand_cov, (int, float)) or math.isnan(cand_cov) or math.isinf(cand_cov) or cand_cov < 0.0 or cand_cov > 1.0:
                                    missing_objectives.append(obj.name)
                                    resolved_objectives[obj.name] = pred_input.raw_score
                                    exclusion_reasons.append(
                                        f"INVALID_CANDIDATE_ALIGNMENT_COVERAGE: Objective 'fixed_alignment_tm_score' candidate alignment coverage ({cand_cov}) is non-finite or outside domain [0.0, 1.0]."
                                    )
                                    continue
                                elif cand_cov < DEFAULT_MIN_ALIGNMENT_COVERAGE:
                                    missing_objectives.append(obj.name)
                                    resolved_objectives[obj.name] = pred_input.raw_score
                                    exclusion_reasons.append(
                                        f"LOW_CANDIDATE_ALIGNMENT_COVERAGE: Candidate alignment coverage {cand_cov:.2f} ({v_pairs} valid Cα pairs) "
                                        f"is below minimum threshold {DEFAULT_MIN_ALIGNMENT_COVERAGE:.2f}"
                                    )
                                    continue

                        # Evaluate provenance completeness
                        prov_det = pred_input.provenance_details
                        if prov_det is None:
                            prov_det = evaluate_objective_provenance(
                                objective_name=obj.name,
                                raw_provenance=pred_input.provenance,
                                predictor_name=pred_input.predictor_name,
                                predictor_version=pred_input.predictor_version,
                            )
                            pred_input.provenance_details = prov_det

                        if (
                            prov_det is None
                            or prov_det.completeness in ("incomplete", "missing")
                            or prov_det.source in ("fallback_pipeline_default", "unverified", "none")
                        ):
                            representative.provenance_details[obj.name] = prov_det if prov_det is not None else evaluate_objective_provenance(obj.name, None)
                            if require_complete_provenance:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = pred_input.raw_score
                                if obj.name in ("mean_plddt", "fixed_alignment_tm_score"):
                                    ev_str = (pred_input.provenance or {}).get("evidence_level", "unverified")
                                    exclusion_reasons.append(
                                        f"Unverified structural provenance for objective '{obj.name}' (evidence_level='{ev_str}'). "
                                        "Verified structural batch archive or adapter provenance is required."
                                    )
                                else:
                                    missing_fields = prov_det.missing_required_fields if prov_det else sorted(list(NETSOLP_MANDATORY_PROVENANCE if obj.name == "solubility" else TMPROT_MANDATORY_PROVENANCE))
                                    missing_fields_str = ", ".join(missing_fields)
                                    if not pred_input.provenance:
                                        exclusion_reasons.append(
                                            f"Missing prediction provenance for objective '{obj.name}': "
                                            f"missing mandatory fields [{missing_fields_str}]. "
                                            "Complete verified provenance is required."
                                        )
                                    else:
                                        exclusion_reasons.append(
                                            f"Incomplete prediction provenance for objective '{obj.name}': "
                                            f"missing mandatory fields [{missing_fields_str}]. "
                                            "Fallback metadata cannot substitute for verified pipeline provenance."
                                        )
                            else:
                                resolved_objectives[obj.name] = pred_input.raw_score
                        else:
                            resolved_objectives[obj.name] = pred_input.raw_score
                            if prov_det is not None:
                                representative.provenance_details[obj.name] = prov_det
                else:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(f"Objective '{obj.name}' has unrecognized status '{pred_input.status}'")
            else:
                # Duplicate occurrences: Apply strict status and provenance reconciliation
                statuses = [p.status if p is not None else "missing" for _, p in inputs]
                has_predicted = any(s == "predicted" for s in statuses)
                has_failed = any(s == "failed" for s in statuses)
                has_pending = any(s == "pending" for s in statuses)
                has_skipped = any(s == "skipped" for s in statuses)
                has_missing = any(s == "missing" for s in statuses)

                # Rule 3.3: Never silently ignore failed, pending, skipped, or missing occurrences
                if has_predicted and has_failed:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    failed_details = [p.error_message for _, p in inputs if p and p.status == "failed" and p.error_message]
                    detail_str = f" ({'; '.join(failed_details)})" if failed_details else ""
                    exclusion_reasons.append(
                        f"Ambiguous prediction status across duplicate occurrences for objective '{obj.name}': "
                        f"one occurrence completed while another failed{detail_str}. Inconsistent outcomes across "
                        "identical sequences require quarantine."
                    )
                    continue
                elif has_predicted and has_pending:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Ambiguous prediction status across duplicate occurrences for objective '{obj.name}': "
                        "one occurrence completed while another is pending. All occurrences must complete before ranking."
                    )
                    continue
                elif has_predicted and has_skipped:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    skip_details = [p.skip_reason for _, p in inputs if p and p.status == "skipped" and p.skip_reason]
                    detail_str = f" ({'; '.join(skip_details)})" if skip_details else ""
                    exclusion_reasons.append(
                        f"Ambiguous prediction status across duplicate occurrences for objective '{obj.name}': "
                        f"one occurrence completed while another was skipped{detail_str}. Inconsistent outcomes require quarantine."
                    )
                    continue
                elif has_predicted and has_missing:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Incomplete cohort evaluation for duplicate sequence on objective '{obj.name}': "
                        "prediction was evaluated on some occurrences but is missing on others."
                    )
                    continue

                # All non-predicted cases
                if not has_predicted:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    if all(s == "failed" for s in statuses):
                        failed_details = list(dict.fromkeys([p.error_message for _, p in inputs if p and p.error_message]))
                        detail_str = f" ({'; '.join(failed_details)})" if failed_details else ""
                        exclusion_reasons.append(f"Objective '{obj.name}' prediction failed across all duplicate occurrences{detail_str}")
                    elif all(s == "pending" for s in statuses):
                        exclusion_reasons.append(f"Objective '{obj.name}' prediction is pending across all duplicate occurrences")
                    elif all(s == "skipped" for s in statuses):
                        scores = [p.raw_score for _, p in inputs if p and p.raw_score is not None]
                        if len(scores) == len(inputs) and all(s == scores[0] for s in scores):
                            is_valid_val, _ = self.validate_objective_value(scores[0], obj)
                            if is_valid_val:
                                resolved_objectives[obj.name] = scores[0]
                        skip_details = list(dict.fromkeys([p.skip_reason for _, p in inputs if p and p.skip_reason]))
                        detail_str = f" ({'; '.join(skip_details)})" if skip_details else ""
                        exclusion_reasons.append(f"Objective '{obj.name}' prediction was skipped across all duplicate occurrences{detail_str}")
                    elif all(s == "missing" for s in statuses):
                        scores = [p.raw_score for _, p in inputs if p and p.raw_score is not None]
                        if len(scores) == len(inputs) and all(s == scores[0] for s in scores):
                            is_valid_val, _ = self.validate_objective_value(scores[0], obj)
                            if is_valid_val:
                                resolved_objectives[obj.name] = scores[0]
                        missing_details = list(dict.fromkeys([p.error_message for _, p in inputs if p and p.error_message]))
                        detail_str = f" ({'; '.join(missing_details)})" if missing_details else ""
                        exclusion_reasons.append(f"Objective '{obj.name}' prediction is missing across all duplicate occurrences{detail_str}")
                    else:
                        diag_details: List[str] = []
                        for _, p in inputs:
                            if p:
                                if p.status == "failed" and p.error_message:
                                    diag_details.append(p.error_message)
                                elif p.status == "skipped" and p.skip_reason:
                                    diag_details.append(p.skip_reason)
                                elif p.status == "missing" and p.error_message:
                                    diag_details.append(p.error_message)
                        diag_unique = list(dict.fromkeys(diag_details))
                        detail_str = f" ({'; '.join(diag_unique)})" if diag_unique else ""
                        exclusion_reasons.append(
                            f"Objective '{obj.name}' predictions are incomplete across duplicate occurrences "
                            f"(statuses: {sorted(list(set(statuses)))}){detail_str}"
                        )
                    continue

                # All occurrences have status == "predicted"
                pred_list = [p for _, p in inputs if p is not None and p.status == "predicted"]

                # 0. Check alignment coverage across duplicate occurrences
                if obj.name == "fixed_alignment_tm_score":
                    dup_cov_fail = False
                    for occ, p in inputs:
                        if p:
                            raw_prov = p.provenance or {}
                            aln_cov = raw_prov.get("alignment_coverage")
                            cand_cov = raw_prov.get("candidate_alignment_coverage")
                            v_pairs = raw_prov.get("valid_coordinate_pair_count", "N/A")

                            if aln_cov is None:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = p.raw_score
                                exclusion_reasons.append(
                                    f"MISSING_ALIGNMENT_COVERAGE: Objective 'fixed_alignment_tm_score' requires valid alignment coverage on occurrence '{occ.candidate_id}', but none was provided."
                                )
                                dup_cov_fail = True
                                break
                            elif not isinstance(aln_cov, (int, float)) or math.isnan(aln_cov) or math.isinf(aln_cov) or aln_cov < 0.0 or aln_cov > 1.0:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = p.raw_score
                                exclusion_reasons.append(
                                    f"INVALID_ALIGNMENT_COVERAGE: Alignment coverage ({aln_cov}) on occurrence '{occ.candidate_id}' is non-finite or outside domain [0.0, 1.0]."
                                )
                                dup_cov_fail = True
                                break
                            elif aln_cov < DEFAULT_MIN_ALIGNMENT_COVERAGE:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = p.raw_score
                                exclusion_reasons.append(
                                    f"LOW_ALIGNMENT_COVERAGE: Alignment coverage {aln_cov:.2f} ({v_pairs} valid Cα pairs) on occurrence '{occ.candidate_id}' "
                                    f"is below minimum threshold {DEFAULT_MIN_ALIGNMENT_COVERAGE:.2f}"
                                )
                                dup_cov_fail = True
                                break

                            if cand_cov is not None:
                                if not isinstance(cand_cov, (int, float)) or math.isnan(cand_cov) or math.isinf(cand_cov) or cand_cov < 0.0 or cand_cov > 1.0:
                                    missing_objectives.append(obj.name)
                                    resolved_objectives[obj.name] = p.raw_score
                                    exclusion_reasons.append(
                                        f"INVALID_CANDIDATE_ALIGNMENT_COVERAGE: Candidate alignment coverage ({cand_cov}) on occurrence '{occ.candidate_id}' is non-finite or outside domain [0.0, 1.0]."
                                    )
                                    dup_cov_fail = True
                                    break
                                elif cand_cov < DEFAULT_MIN_ALIGNMENT_COVERAGE:
                                    missing_objectives.append(obj.name)
                                    resolved_objectives[obj.name] = p.raw_score
                                    exclusion_reasons.append(
                                        f"LOW_CANDIDATE_ALIGNMENT_COVERAGE: Candidate alignment coverage {cand_cov:.2f} ({v_pairs} valid Cα pairs) on occurrence '{occ.candidate_id}' "
                                        f"is below minimum threshold {DEFAULT_MIN_ALIGNMENT_COVERAGE:.2f}"
                                    )
                                    dup_cov_fail = True
                                    break
                    if dup_cov_fail:
                        continue

                # 0. Check provenance completeness across all duplicate occurrences
                dup_prov_incomplete = False
                for occ, p in inputs:
                    if p is not None and p.status == "predicted":
                        p_det = p.provenance_details
                        if p_det is None:
                            p_det = evaluate_objective_provenance(
                                objective_name=obj.name,
                                raw_provenance=p.provenance,
                                predictor_name=p.predictor_name,
                                predictor_version=p.predictor_version,
                            )
                            p.provenance_details = p_det
                        if p_det is None or p_det.completeness in ("incomplete", "missing") or p_det.source in ("fallback_pipeline_default", "unverified", "none"):
                            representative.provenance_details[obj.name] = p_det if p_det is not None else evaluate_objective_provenance(obj.name, None)
                            if require_complete_provenance:
                                missing_objectives.append(obj.name)
                                resolved_objectives[obj.name] = p.raw_score
                                if obj.name in ("mean_plddt", "fixed_alignment_tm_score"):
                                    ev_str = (p.provenance or {}).get("evidence_level", "unverified")
                                    exclusion_reasons.append(
                                        f"Unverified structural provenance for objective '{obj.name}' on occurrence '{occ.candidate_id}' (evidence_level='{ev_str}'). "
                                        "Incomplete provenance on duplicate occurrences requires quarantine."
                                    )
                                else:
                                    missing_fields = p_det.missing_required_fields if p_det else sorted(list(NETSOLP_MANDATORY_PROVENANCE if obj.name == "solubility" else TMPROT_MANDATORY_PROVENANCE))
                                    missing_fields_str = ", ".join(missing_fields)
                                    exclusion_reasons.append(
                                        f"Incomplete prediction provenance for objective '{obj.name}' on occurrence '{occ.candidate_id}': "
                                        f"missing mandatory fields [{missing_fields_str}]. "
                                        "Incomplete provenance on duplicate occurrences requires quarantine."
                                    )
                                dup_prov_incomplete = True
                                break
                            else:
                                representative.provenance_details[obj.name] = p_det
                if dup_prov_incomplete:
                    continue

                # 1. Validate numerical values and conflict detection
                scores = [p.raw_score for p in pred_list if p.raw_score is not None]
                if len(scores) != len(pred_list):
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(f"Missing numeric raw_score on completed prediction for objective '{obj.name}'.")
                    continue

                # 1. Exact Objective-Value Equality Check
                first_score = scores[0]
                has_num_conflict = any(s != first_score for s in scores)
                if has_num_conflict:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Conflicting predictions across duplicate occurrences for objective '{obj.name}': {scores}. "
                        "Averaging, rounding, or guessing conflicting values is prohibited."
                    )
                    continue

                # 2. Validate Predictor Identity
                pred_names = [p.predictor_name for p in pred_list]
                if any(not name or name.strip() == "" for name in pred_names):
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Missing predictor name on duplicate occurrences for objective '{obj.name}': names={pred_names}. "
                        "Predictor identity must be established to verify compatibility."
                    )
                    continue
                if len(set(pred_names)) > 1:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Incompatible predictor identities across duplicate occurrences for objective '{obj.name}': {sorted(list(set(pred_names)))}. "
                        "Predictions from different predictors cannot be merged."
                    )
                    continue

                # 3. Validate Predictor Version
                pred_versions = [p.predictor_version for p in pred_list]
                if any(not ver or ver.strip() == "" for ver in pred_versions):
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Unavailable predictor version for objective '{obj.name}' on duplicate occurrences: versions={pred_versions}. "
                        "A missing predictor version cannot establish provenance compatibility."
                    )
                    continue
                if len(set(pred_versions)) > 1:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(
                        f"Incompatible predictor versions across duplicate occurrences for objective '{obj.name}': {sorted(list(set(pred_versions)))}. "
                        "Predictions from different model versions cannot be merged."
                    )
                    continue

                # 4. Validate Detailed Inference Configuration & Provenance Consistency
                cleaned_provenances: List[Dict[str, Any]] = []
                for p in pred_list:
                    if p.provenance and isinstance(p.provenance, dict):
                        clean_dict = {
                            k: v for k, v in p.provenance.items()
                            if k not in IRRELEVANT_PROVENANCE_KEYS
                        }
                        cleaned_provenances.append(clean_dict)
                    else:
                        cleaned_provenances.append({})

                all_config_keys: Set[str] = set()
                for c_prov in cleaned_provenances:
                    all_config_keys.update(c_prov.keys())

                config_conflict = False
                for k in sorted(all_config_keys):
                    # Check if key is missing on some occurrences (conservative missing configuration check)
                    occurrences_with_key = [c_prov for c_prov in cleaned_provenances if k in c_prov]
                    if len(occurrences_with_key) < len(cleaned_provenances):
                        missing_objectives.append(obj.name)
                        resolved_objectives[obj.name] = None
                        exclusion_reasons.append(
                            f"Missing configuration metadata across duplicate occurrences for objective '{obj.name}': "
                            f"'{k}' is specified on some occurrences but missing on others. "
                            "Inference compatibility cannot be established."
                        )
                        config_conflict = True
                        break

                    # Check if values for key are identical across occurrences
                    vals = [c_prov[k] for c_prov in cleaned_provenances]
                    first_val = vals[0]
                    has_val_mismatch = any(v != first_val for v in vals)
                    if has_val_mismatch:
                        missing_objectives.append(obj.name)
                        resolved_objectives[obj.name] = None

                        k_lower = k.lower()
                        if "preprocessing" in k_lower:
                            exclusion_reasons.append(
                                f"Incompatible preprocessing configuration across duplicate occurrences for objective '{obj.name}': "
                                f"distinct '{k}' configurations ({vals})."
                            )
                        elif "normalization" in k_lower:
                            exclusion_reasons.append(
                                f"Incompatible normalization configuration across duplicate occurrences for objective '{obj.name}': "
                                f"distinct '{k}' configurations ({vals})."
                            )
                        elif "inference" in k_lower or "param" in k_lower or "setting" in k_lower or k_lower in {"temperature", "batch_chunk_size"}:
                            exclusion_reasons.append(
                                f"Incompatible inference configuration across duplicate occurrences for objective '{obj.name}': "
                                f"distinct '{k}' parameters ({vals})."
                            )
                        elif any(sub in k_lower for sub in ["checkpoint", "revision", "model_variant", "base_model"]):
                            exclusion_reasons.append(
                                f"Incompatible checkpoint or model revisions in provenance across duplicate occurrences for objective '{obj.name}': "
                                f"distinct '{k}' values ({vals})."
                            )
                        else:
                            exclusion_reasons.append(
                                f"Incompatible configuration for '{k}' across duplicate occurrences for objective '{obj.name}': "
                                f"values={vals}."
                            )
                        config_conflict = True
                        break

                if config_conflict:
                    continue

                # 5. All compatibility checks passed: validate domain bounds
                is_valid_val, val_err = self.validate_objective_value(first_score, obj)
                if is_valid_val:
                    resolved_objectives[obj.name] = first_score
                    if pred_list and pred_list[0].provenance_details is not None:
                        representative.provenance_details[obj.name] = pred_list[0].provenance_details
                else:
                    missing_objectives.append(obj.name)
                    resolved_objectives[obj.name] = None
                    exclusion_reasons.append(val_err or f"Invalid value for objective '{obj.name}'")

        representative.raw_objectives = resolved_objectives
        representative.missing_objectives = missing_objectives

        if missing_objectives or exclusion_reasons:
            representative.eligibility_status = "ineligible"
            representative.exclusion_reason = "; ".join(exclusion_reasons)
            representative.pareto_rank = None
            representative.pareto_status = "unranked"
        else:
            representative.eligibility_status = "eligible"
            representative.exclusion_reason = None

    # -------------------------------------------------------------------------
    # 4. Strict Pareto Dominance Comparison
    # -------------------------------------------------------------------------

    @staticmethod
    def check_dominance(
        u: Dict[str, float],
        v: Dict[str, float],
        objectives: List[ObjectiveDefinition],
    ) -> bool:
        """
        Determines whether candidate u strictly dominates candidate v (u ≻ v).

        Mathematical Definition:
        u ≻ v  iff  (∀ m: u_m ≥ v_m) ∧ (∃ m: u_m > v_m)  for maximization objectives.
        (For minimization objectives, inequality is reversed).

        Guarantees:
        - Evaluated on exact raw floating-point values without rounding or arbitrary tolerance.
        - Sequence hashes are NEVER accessed or evaluated.
        - Exact ties (u ≡ v) return False.
        """
        at_least_as_good_all = True
        strictly_better_any = False

        for obj in objectives:
            val_u = u[obj.name]
            val_v = v[obj.name]

            if obj.direction == "maximize":
                if val_u < val_v:
                    at_least_as_good_all = False
                    break
                elif val_u > val_v:
                    strictly_better_any = True
            elif obj.direction == "minimize":
                if val_u > val_v:
                    at_least_as_good_all = False
                    break
                elif val_u < val_v:
                    strictly_better_any = True

        return at_least_as_good_all and strictly_better_any

    # -------------------------------------------------------------------------
    # 5. Fast Non-Dominated Sorting (Deb et al.)
    # -------------------------------------------------------------------------

    def compute_non_dominated_sort(
        self,
        eligible_candidates: List[RepresentativeCandidate],
        objectives: List[ObjectiveDefinition],
    ) -> List[List[RepresentativeCandidate]]:
        """
        Executes Deb's Fast Non-Dominated Sorting algorithm across eligible unique sequences.

        Complexity:
        - Time: O(M * N^2) where M is number of objectives (M=2 for Profile A) and N is eligible candidate count.
        - Space: O(N^2) for dominance sets S_p and counters n_p.

        Returns:
            Ordered list of Pareto fronts: [Front 1, Front 2, ...].
        """
        if not eligible_candidates:
            return []

        # S_p: list of indices of candidates that candidate p dominates
        S: Dict[int, List[int]] = {i: [] for i in range(len(eligible_candidates))}
        # n_p: number of candidates that dominate candidate p
        n: Dict[int, int] = {i: 0 for i in range(len(eligible_candidates))}

        # Pairwise dominance evaluations
        for p_idx in range(len(eligible_candidates)):
            cand_p = eligible_candidates[p_idx]
            u = {k: v for k, v in cand_p.raw_objectives.items() if v is not None}

            for q_idx in range(p_idx + 1, len(eligible_candidates)):
                cand_q = eligible_candidates[q_idx]
                v = {k: v for k, v in cand_q.raw_objectives.items() if v is not None}

                if self.check_dominance(u, v, objectives):
                    S[p_idx].append(q_idx)
                    n[q_idx] += 1
                elif self.check_dominance(v, u, objectives):
                    S[q_idx].append(p_idx)
                    n[p_idx] += 1

        # Front 1: All candidates with n_p == 0
        fronts: List[List[RepresentativeCandidate]] = []
        current_front_indices = [i for i, count in n.items() if count == 0]

        while current_front_indices:
            front_candidates = [eligible_candidates[i] for i in current_front_indices]
            fronts.append(front_candidates)

            next_front_indices: List[int] = []
            for p_idx in current_front_indices:
                for q_idx in S[p_idx]:
                    n[q_idx] -= 1
                    if n[q_idx] == 0:
                        next_front_indices.append(q_idx)

            current_front_indices = next_front_indices

        return fronts

    # -------------------------------------------------------------------------
    # 6. Public Orchestrator: rank_cohort
    # -------------------------------------------------------------------------

    def rank_cohort(self, request: ParetoRankingRequest) -> ParetoRankingResponse:
        """
        Executes complete multi-objective Pareto ranking across a candidate cohort.

        Trust Boundary Note:
        rank_cohort is an in-memory optimization and sorting engine. It validates input
        data models, complete-case eligibility criteria, and non-dominated Pareto fronts.
        It does NOT connect to SQLite or perform independent database verification of
        caller-supplied dictionaries. Authoritative cryptographic provenance verification
        and persistence closure are enforced by StructuralMetricExtractor and
        rank_and_persist_generation(). Production persistence paths reject inputs that
        are not verified by the database-backed service extraction flow.

        Steps:
        0. Validates generation cohort isolation.
        1. Resolves and validates requested objective profile.
        2. Groups and coalesces duplicate sequences into unique representatives.
        3. Evaluates profile-specific complete-case eligibility for every representative.
        4. Partitions eligible representatives into Pareto fronts using non-dominated sorting.
        5. Assigns deterministic presentation ordering (profile objectives, sequence_sha256) for serialization.
        6. Constructs and returns immutable ParetoRankingResponse.
        """
        # Step 0: Generation Cohort Validation & Isolation
        if not request.candidates:
            resolved_gen_id = request.generation_id
        elif request.generation_id is not None:
            for cand in request.candidates:
                if cand.generation_id is None or cand.generation_id.strip() == "":
                    raise GenerationCohortMismatchError(
                        f"Candidate '{cand.candidate_id}' has missing generation_id; expected '{request.generation_id}'."
                    )
                if cand.generation_id != request.generation_id:
                    raise GenerationCohortMismatchError(
                        f"Candidate '{cand.candidate_id}' belongs to generation '{cand.generation_id}', "
                        f"which does not match request generation_id '{request.generation_id}'. "
                        "Mixed-generation cohorts are strictly prohibited."
                    )
            resolved_gen_id = request.generation_id
        else:
            distinct_gens = {c.generation_id for c in request.candidates}
            if None in distinct_gens or any(g is None or g.strip() == "" for g in distinct_gens):
                raise GenerationCohortMismatchError(
                    "Missing generation_id in cohort: All candidates must possess an explicit generation_id "
                    "when request generation_id is omitted."
                )
            if len(distinct_gens) > 1:
                sorted_gens = sorted(list(str(g) for g in distinct_gens))
                raise GenerationCohortMismatchError(
                    f"Mixed generation cohort submitted: Multiple distinct generation IDs found ({sorted_gens}). "
                    "All candidates in a ranking cohort must belong to the exact same generation."
                )
            resolved_gen_id = next(iter(distinct_gens))

        # Step 1: Resolve Profile
        profile = self.profiles.get(request.profile_id)
        if profile is None:
            raise ValueError(
                f"Unknown objective profile '{request.profile_id}'. "
                f"Available profiles: {list(self.profiles.keys())}"
            )

        warnings: List[str] = []
        total_inputs = len(request.candidates)

        # Step 2: Sequence Deduplication & Occurrence Grouping
        representatives = self.group_and_deduplicate(request.candidates)
        unique_count = len(representatives)

        if total_inputs > unique_count:
            dups = total_inputs - unique_count
            warnings.append(
                f"Identified {dups} duplicate candidate occurrence(s). "
                "Coalesced identical sequences to evaluate unique points in objective space."
            )

        # Step 3: Eligibility Evaluation
        eligible_candidates: List[RepresentativeCandidate] = []
        ineligible_candidates: List[RepresentativeCandidate] = []
        require_complete_prov = getattr(request, "require_complete_provenance", False)

        for rep in representatives:
            self.evaluate_eligibility(
                rep,
                profile,
                allow_mock=request.allow_mock,
                require_complete_provenance=require_complete_prov,
            )
            if rep.eligibility_status == "eligible":
                eligible_candidates.append(rep)
            else:
                ineligible_candidates.append(rep)

        # Step 4: Non-Dominated Sorting
        fronts = self.compute_non_dominated_sort(eligible_candidates, profile.objectives)
        front_counts: Dict[int, int] = {}

        for front_idx, front_candidates in enumerate(fronts, start=1):
            front_counts[front_idx] = len(front_candidates)
            for cand in front_candidates:
                cand.pareto_rank = front_idx
                cand.pareto_status = "pareto_optimal" if front_idx == 1 else "dominated"

        # Step 5: Deterministic Presentation Sorting (Display / Serialization ONLY)
        # Invariant: Presentation sorting is performed exclusively after front assignment
        # and has zero influence on dominance relations or front membership.
        def presentation_sort_key_eligible(c: RepresentativeCandidate) -> Tuple:
            # Rank ascending
            rank = c.pareto_rank if c.pareto_rank is not None else 999999
            # Dynamic objective values according to profile.objectives
            obj_vals = []
            for obj in profile.objectives:
                val = c.raw_objectives.get(obj.name)
                if val is not None:
                    obj_vals.append(-float(val) if obj.direction == "maximize" else float(val))
                else:
                    obj_vals.append(float("inf"))
            # Sequence hash ascending
            sha = c.sequence_sha256
            # Candidate ID ascending
            cid = c.candidate_id
            return (rank, *obj_vals, sha, cid)

        def presentation_sort_key_ineligible(c: RepresentativeCandidate) -> Tuple[str, str, str]:
            reason = c.exclusion_reason or ""
            sha = c.sequence_sha256
            cid = c.candidate_id
            return (reason, sha, cid)

        sorted_eligible = sorted(eligible_candidates, key=presentation_sort_key_eligible)
        sorted_ineligible = sorted(ineligible_candidates, key=presentation_sort_key_ineligible)

        all_sorted = sorted_eligible + sorted_ineligible

        # Step 6: Construct Output Records
        output_records: List[RankingCandidateOutput] = []
        for rep in all_sorted:
            rec = RankingCandidateOutput(
                candidate_id=rep.candidate_id,
                sequence=rep.sequence,
                sequence_sha256=rep.sequence_sha256,
                sequence_length=len(rep.sequence),
                eligibility_status=rep.eligibility_status,
                pareto_rank=rep.pareto_rank,
                pareto_status=rep.pareto_status,
                raw_objectives=rep.raw_objectives,
                missing_objectives=rep.missing_objectives,
                exclusion_reason=rep.exclusion_reason,
                occurrence_count=rep.occurrence_count,
                is_duplicate=rep.is_duplicate,
                aggregated_candidate_ids=rep.aggregated_candidate_ids,
                occurrences=rep.occurrence_provenance,
                source_models=rep.source_models,
                is_mock=rep.is_mock,
                provenance_details=rep.provenance_details,
            )
            output_records.append(rec)

        return ParetoRankingResponse(
            profile_id=profile.profile_id,
            profile_name=profile.name,
            generation_id=resolved_gen_id,
            allow_mock=request.allow_mock,
            require_complete_provenance=require_complete_prov,
            cohort_fingerprint=None,
            staleness_status="current",
            total_input_candidates=total_inputs,
            unique_sequences_count=unique_count,
            eligible_candidates_count=len(eligible_candidates),
            ineligible_candidates_count=len(ineligible_candidates),
            total_fronts=len(fronts),
            front_counts=front_counts,
            candidates=output_records,
            warnings=warnings,
        )

    # -------------------------------------------------------------------------
    # 7. Bridge Adapters from Existing Schemas
    # -------------------------------------------------------------------------

    @staticmethod
    def from_candidate_records(
        candidates: List[CandidateRecord],
        property_results: Optional[Dict[str, CandidatePropertyPredictionResult]] = None,
        generation_id: Optional[str] = None,
        structural_results: Optional[Dict[str, Any]] = None,
    ) -> List[RankingCandidateInput]:
        """
        Convenience adapter transforming existing backend CandidateRecord instances into
        RankingCandidateInput structures.

        Extracts NetSolP solubility and TmProt melting temperature from CandidateRecord
        or attached CandidatePropertyPredictionResult records. Optionally incorporates
        structural metrics (mean pLDDT, fixed-alignment TM-like score) from structural_results.
        """
        ranking_inputs: List[RankingCandidateInput] = []

        for cand in candidates:
            cid = cand.candidate_id
            prop_res = property_results.get(cid) if property_results else None

            # 1. Resolve NetSolP Solubility
            sol_input = PredictionValueInput(status="missing")
            if prop_res and prop_res.solubility:
                sol_res = prop_res.solubility
                sol_input = PredictionValueInput(
                    raw_score=sol_res.raw_score,
                    status=sol_res.status,
                    predictor_name=sol_res.predictor_name,
                    predictor_version=sol_res.predictor_version,
                    is_mock=sol_res.is_mock,
                    error_message=sol_res.error_message,
                    skip_reason=sol_res.skip_reason,
                    provenance=sol_res.provenance,
                )
            elif cand.property_predictions and cand.property_predictions.solubility_score is not None:
                pred_str = cand.property_predictions.solubility_predictor or ""
                p_name, sep, p_ver = pred_str.partition(":")
                if not sep and "-" in pred_str:
                    p_name, sep, p_ver = pred_str.partition("-")
                prov = cand.property_predictions.solubility_provenance
                sol_ver = p_ver if sep else (prov.get("predictor_version") if isinstance(prov, dict) else None)
                sol_input = PredictionValueInput(
                    raw_score=cand.property_predictions.solubility_score,
                    status="predicted",
                    predictor_name=p_name if sep else (pred_str or "netsolp"),
                    predictor_version=sol_ver,
                    is_mock=cand.property_predictions.is_mock,
                    provenance=prov,
                )

            # 2. Resolve TmProt Thermostability
            tm_input = PredictionValueInput(status="missing")
            if prop_res and prop_res.thermostability:
                tm_res = prop_res.thermostability
                tm_input = PredictionValueInput(
                    raw_score=tm_res.raw_score,
                    status=tm_res.status,
                    predictor_name=tm_res.predictor_name,
                    predictor_version=tm_res.predictor_version,
                    is_mock=tm_res.is_mock,
                    error_message=tm_res.error_message,
                    skip_reason=tm_res.skip_reason,
                    provenance=tm_res.provenance,
                )
            elif cand.property_predictions and cand.property_predictions.thermostability_score is not None:
                pred_str = cand.property_predictions.thermostability_predictor or ""
                p_name, sep, p_ver = pred_str.partition(":")
                if not sep and "-" in pred_str:
                    p_name, sep, p_ver = pred_str.partition("-")
                prov = cand.property_predictions.thermostability_provenance
                tm_ver = p_ver if sep else (prov.get("predictor_version") or prov.get("adapter_revision") if isinstance(prov, dict) else None)
                tm_input = PredictionValueInput(
                    raw_score=cand.property_predictions.thermostability_score,
                    status="predicted",
                    predictor_name=p_name if sep else (pred_str or "tmprot"),
                    predictor_version=tm_ver,
                    is_mock=cand.property_predictions.is_mock,
                    provenance=prov,
                )

            # 3. Resolve ESMFold pLDDT
            plddt_input = PredictionValueInput(status="missing")
            # 4. Resolve Fixed-Alignment TM-like Score
            tm_score_input = PredictionValueInput(status="missing")
            struct_ext = None

            if structural_results:
                struct_ext = structural_results.get(cid)
                if struct_ext is None:
                    # Fallback lookup: match by canonical sequence SHA ID or prefix
                    clean_seq = (cand.sequence or "").strip().upper()
                    if clean_seq:
                        seq_sha = hashlib.sha256(clean_seq.encode("utf-8")).hexdigest()
                        canonical_cid = f"cand_{seq_sha}"
                        struct_ext = structural_results.get(canonical_cid)
                    if struct_ext is None:
                        matching_structs = [v for k, v in structural_results.items() if k.startswith(cid) or cid.startswith(k)]
                        if len(matching_structs) == 1:
                            struct_ext = matching_structs[0]
                        elif len(matching_structs) > 1:
                            struct_ext = None
                            matched_keys = sorted([
                                getattr(v, "canonical_candidate_id", None) or getattr(v, "candidate_id", str(k))
                                for k, v in structural_results.items()
                                if k.startswith(cid) or cid.startswith(k)
                            ])
                            ambig_msg = (
                                f"AMBIGUOUS_CANDIDATE_PREFIX: Candidate prefix '{cid}' matches multiple structural results: "
                                f"{matched_keys}. Explicit canonical candidate ID required."
                            )
                            plddt_input = PredictionValueInput(
                                raw_score=None,
                                status="missing",
                                predictor_name="esmfold",
                                error_message=ambig_msg,
                            )
                            tm_score_input = PredictionValueInput(
                                raw_score=None,
                                status="missing",
                                predictor_name="fixed_alignment_tm_score",
                                error_message=ambig_msg,
                            )

                if struct_ext is not None:
                    struct_pred_mock = bool(getattr(struct_ext, "prediction_is_mock", False) or getattr(struct_ext, "is_mock", False))
                    struct_eval_mock = bool(getattr(struct_ext, "evaluation_is_mock", False) or getattr(struct_ext, "is_mock", False))

                    plddt_prov = {
                        "predictor_name": "esmfold",
                        "prediction_id": getattr(struct_ext, "plddt_prediction_id", None),
                        "evidence_level": (struct_ext.evidence_level.value if hasattr(struct_ext.evidence_level, "value") else str(struct_ext.evidence_level)) if getattr(struct_ext, "evidence_level", None) else None,
                        "is_verified": getattr(struct_ext, "is_provenance_verified", False),
                        "is_execution_authenticated": getattr(struct_ext.provenance_verification, "is_execution_authenticated", False) if getattr(struct_ext, "provenance_verification", None) else False,
                        "confidence_provenance": getattr(struct_ext, "confidence_provenance", "user_declared"),
                        "candidate_artifact_sha256": getattr(struct_ext, "candidate_pdb_sha256", None) or (getattr(struct_ext.provenance_verification, "candidate_artifact_sha256", None) if getattr(struct_ext, "provenance_verification", None) else None),
                        "batch_archive_sha256": getattr(struct_ext, "archive_sha256", None) or (getattr(struct_ext.provenance_verification, "batch_archive_sha256", None) if getattr(struct_ext, "provenance_verification", None) else None),
                        "archive_id": getattr(struct_ext, "archive_id", None),
                        "archive_sha256": getattr(struct_ext, "archive_sha256", None),
                        "candidate_pdb_sha256": getattr(struct_ext, "candidate_pdb_sha256", None),
                        "candidate_verification_id": getattr(struct_ext, "candidate_verification_id", None),
                        "is_service_extracted": bool(getattr(struct_ext, "is_provenance_verified", False)),
                    }

                    tm_score_prov = {
                        "predictor_name": "fixed_alignment_tm_score",
                        "evaluation_id": getattr(struct_ext, "evaluation_id", None),
                        "prediction_id": getattr(struct_ext, "plddt_prediction_id", None),
                        "target_structure_id": getattr(struct_ext, "target_structure_id", None),
                        "target_chain_id": getattr(struct_ext, "target_chain_id", None),
                        "target_pdb_sha256": getattr(struct_ext, "target_pdb_sha256", None),
                        "evidence_level": (struct_ext.evidence_level.value if hasattr(struct_ext.evidence_level, "value") else str(struct_ext.evidence_level)) if getattr(struct_ext, "evidence_level", None) else None,
                        "is_verified": getattr(struct_ext, "is_provenance_verified", False),
                        "is_execution_authenticated": getattr(struct_ext.provenance_verification, "is_execution_authenticated", False) if getattr(struct_ext, "provenance_verification", None) else False,
                        "valid_coordinate_pair_count": getattr(struct_ext.quality_metadata, "valid_coordinate_pair_count", None) if getattr(struct_ext, "quality_metadata", None) else None,
                        "alignment_coverage": getattr(struct_ext.quality_metadata, "alignment_coverage", None) if getattr(struct_ext, "quality_metadata", None) else None,
                        "target_alignment_coverage": getattr(struct_ext.quality_metadata, "target_alignment_coverage", None) if getattr(struct_ext, "quality_metadata", None) else (getattr(struct_ext.quality_metadata, "alignment_coverage", None) if getattr(struct_ext, "quality_metadata", None) else None),
                        "candidate_alignment_coverage": getattr(struct_ext.quality_metadata, "candidate_alignment_coverage", None) if getattr(struct_ext, "quality_metadata", None) else None,
                        "candidate_artifact_sha256": getattr(struct_ext, "candidate_pdb_sha256", None) or (getattr(struct_ext.provenance_verification, "candidate_artifact_sha256", None) if getattr(struct_ext, "provenance_verification", None) else None),
                        "batch_archive_sha256": getattr(struct_ext, "archive_sha256", None) or (getattr(struct_ext.provenance_verification, "batch_archive_sha256", None) if getattr(struct_ext, "provenance_verification", None) else None),
                        "archive_id": getattr(struct_ext, "archive_id", None),
                        "archive_sha256": getattr(struct_ext, "archive_sha256", None),
                        "candidate_pdb_sha256": getattr(struct_ext, "candidate_pdb_sha256", None),
                        "candidate_verification_id": getattr(struct_ext, "candidate_verification_id", None),
                        "is_service_extracted": bool(getattr(struct_ext, "is_provenance_verified", False)),
                    }

                    if struct_ext.plddt_status == "extracted" and struct_ext.mean_plddt is not None:
                        plddt_input = PredictionValueInput(
                            raw_score=struct_ext.mean_plddt,
                            status="predicted",
                            predictor_name="esmfold",
                            predictor_version="v1",
                            is_mock=struct_pred_mock,
                            provenance=plddt_prov,
                        )
                    else:
                        st_val = struct_ext.plddt_status.value if hasattr(struct_ext.plddt_status, "value") else str(struct_ext.plddt_status)
                        plddt_code = getattr(struct_ext, "plddt_exclusion_code", None)
                        code_str = plddt_code.value if hasattr(plddt_code, "value") else (str(plddt_code) if plddt_code else None)
                        plddt_err = struct_ext.plddt_exclusion_reason
                        if code_str and plddt_err and code_str not in plddt_err:
                            plddt_err = f"{code_str}: {plddt_err}"
                        elif code_str and not plddt_err:
                            plddt_err = code_str

                        plddt_input = PredictionValueInput(
                            raw_score=None,
                            status=st_val if st_val in ("pending", "failed", "skipped") else "missing",
                            predictor_name="esmfold",
                            error_message=plddt_err,
                            skip_reason=plddt_err if st_val == "skipped" else None,
                            is_mock=struct_pred_mock,
                            provenance=plddt_prov,
                        )

                    # DEF-4A-03: Validate and preserve computed fixed_alignment_tm_score even when ineligible/skipped
                    raw_tm_val = None
                    if struct_ext.fixed_alignment_tm_score is not None:
                        try:
                            f_val = float(struct_ext.fixed_alignment_tm_score)
                            if not math.isnan(f_val) and not math.isinf(f_val) and 0.0 <= f_val <= 1.0:
                                raw_tm_val = f_val
                        except (ValueError, TypeError):
                            raw_tm_val = None

                    if struct_ext.tm_score_status == "extracted" and raw_tm_val is not None:
                        tm_score_input = PredictionValueInput(
                            raw_score=raw_tm_val,
                            status="predicted",
                            predictor_name="fixed_alignment_tm_score",
                            is_mock=struct_eval_mock,
                            provenance=tm_score_prov,
                        )
                    else:
                        st_val_tm = struct_ext.tm_score_status.value if hasattr(struct_ext.tm_score_status, "value") else str(struct_ext.tm_score_status)
                        tm_code = getattr(struct_ext, "tm_score_exclusion_code", None)
                        tm_code_str = tm_code.value if hasattr(tm_code, "value") else (str(tm_code) if tm_code else None)
                        tm_err = struct_ext.tm_score_exclusion_reason
                        if tm_code_str and tm_err and tm_code_str not in tm_err:
                            tm_err = f"{tm_code_str}: {tm_err}"
                        elif tm_code_str and not tm_err:
                            tm_err = tm_code_str

                        if struct_ext.fixed_alignment_tm_score is not None and raw_tm_val is None and not tm_err:
                            tm_err = f"INVALID_NUMERICAL_SCORE: Fixed alignment TM score ({struct_ext.fixed_alignment_tm_score}) is non-finite or outside domain [0.0, 1.0]."

                        is_cov_excl = tm_code_str in (
                            "LOW_ALIGNMENT_COVERAGE",
                            "LOW_TARGET_ALIGNMENT_COVERAGE",
                            "LOW_CANDIDATE_ALIGNMENT_COVERAGE",
                            "MISSING_ALIGNMENT_COVERAGE",
                            "MISSING_TARGET_ALIGNMENT_COVERAGE",
                            "MISSING_CANDIDATE_ALIGNMENT_COVERAGE",
                            "INVALID_ALIGNMENT_COVERAGE",
                            "INVALID_TARGET_ALIGNMENT_COVERAGE",
                            "INVALID_CANDIDATE_ALIGNMENT_COVERAGE",
                        )
                        status_resolved = "skipped" if (st_val_tm in ("skipped", "ineligible") or is_cov_excl) else (
                            st_val_tm if st_val_tm in ("pending", "failed") else "missing"
                        )

                        tm_score_input = PredictionValueInput(
                            raw_score=raw_tm_val,
                            status=status_resolved,
                            predictor_name="fixed_alignment_tm_score",
                            error_message=tm_err,
                            skip_reason=tm_err if status_resolved == "skipped" else None,
                            is_mock=struct_eval_mock,
                            provenance=tm_score_prov,
                        )

            # Evaluate objective provenance without fabricating fallback fields into raw_provenance
            if sol_input.status == "predicted":
                sol_input.provenance_details = evaluate_objective_provenance(
                    objective_name="solubility",
                    raw_provenance=sol_input.provenance,
                    predictor_name=sol_input.predictor_name,
                    predictor_version=sol_input.predictor_version,
                )

            if tm_input.status == "predicted":
                tm_input.provenance_details = evaluate_objective_provenance(
                    objective_name="melting_temperature",
                    raw_provenance=tm_input.provenance,
                    predictor_name=tm_input.predictor_name,
                    predictor_version=tm_input.predictor_version,
                )

            if plddt_input.status == "predicted":
                plddt_input.provenance_details = evaluate_objective_provenance(
                    objective_name="mean_plddt",
                    raw_provenance=plddt_input.provenance,
                    predictor_name=plddt_input.predictor_name,
                    predictor_version=plddt_input.predictor_version,
                )

            if tm_score_input.status == "predicted":
                tm_score_input.provenance_details = evaluate_objective_provenance(
                    objective_name="fixed_alignment_tm_score",
                    raw_provenance=tm_score_input.provenance,
                    predictor_name=tm_score_input.predictor_name,
                )

            # Resolve mock status strictly with source-data backing (fail-closed if unknown)
            if struct_ext is not None and getattr(struct_ext, "is_mock", None) is None:
                is_mock_cand = None
            elif (
                (cand.property_predictions and cand.property_predictions.is_mock is None)
                or (prop_res and prop_res.is_mock is None)
            ):
                is_mock_cand = None
            elif cand.property_predictions is not None or prop_res is not None or struct_ext is not None:
                is_mock_cand = (
                    (bool(cand.property_predictions.is_mock) if cand.property_predictions else False)
                    or (bool(prop_res.is_mock) if prop_res else False)
                    or (bool(getattr(struct_ext, "is_mock", False)) if struct_ext is not None else False)
                    or bool(plddt_input.is_mock)
                    or bool(tm_score_input.is_mock)
                )
            else:
                is_mock_cand = None

            gen_prov = [prov.model_dump() for prov in cand.generation_provenance]

            ranking_inputs.append(
                RankingCandidateInput(
                    candidate_id=cid,
                    sequence=cand.sequence,
                    generation_id=generation_id,
                    solubility=sol_input,
                    melting_temperature=tm_input,
                    mean_plddt=plddt_input,
                    fixed_alignment_tm_score=tm_score_input,
                    source_models=cand.source_models,
                    generation_provenance=gen_prov,
                    model_scores=cand.model_scores,
                    is_mock=is_mock_cand,
                    is_service_extracted=bool(struct_ext and struct_ext.is_provenance_verified),
                )
            )

        return ranking_inputs

    # -------------------------------------------------------------------------
    # 8. Persistent Generation Ranking Orchestration
    # -------------------------------------------------------------------------

    @staticmethod
    def compute_cohort_fingerprint(
        generation_id: str,
        candidates: List[Any],
    ) -> str:
        """
        Computes a deterministic cryptographic fingerprint of a candidate generation cohort.

        Serialization Rules:
        - Scoped to generation_id: 'cohort:{clean_generation_id}\n'
        - Candidate entries formatted as:
          '{generation_id}|{candidate_id}|{sequence_sha256}|{sequence_length}|{sorted_source_models_csv}|{duplicate_ids_csv}'
        - Entries sorted lexicographically to ensure query-order invariance.
        - Volatile timestamps, display notes, and non-identifying metadata are excluded.
        - Sequence normalization matches group_and_deduplicate (strip and upper).
        - Result is SHA-256 hex digest of the canonical UTF-8 payload.
        """
        clean_gen_id = str(generation_id).strip()
        entries: List[str] = []

        for cand in candidates:
            if isinstance(cand, dict):
                cid = str(cand.get("candidate_id", "")).strip()
                seq = str(cand.get("sequence", "") or "").strip().upper()
                models = cand.get("source_models", []) or []
                cand_gen = cand.get("generation_id", clean_gen_id) or clean_gen_id
                gen_id_cand = str(cand_gen).strip()
                agg_ids = cand.get("aggregated_candidate_ids", []) or []
                if not agg_ids and "occurrences" in cand:
                    agg_ids = [
                        getattr(occ, "candidate_id", "") or (occ.get("candidate_id", "") if isinstance(occ, dict) else "")
                        for occ in cand.get("occurrences", [])
                    ]
            else:
                cid = str(getattr(cand, "candidate_id", "")).strip()
                seq = str(getattr(cand, "sequence", "") or "").strip().upper()
                models = getattr(cand, "source_models", []) or []
                cand_gen = getattr(cand, "generation_id", None)
                gen_id_cand = str(cand_gen if cand_gen else clean_gen_id).strip()
                agg_ids = getattr(cand, "aggregated_candidate_ids", []) or []
                if not agg_ids and hasattr(cand, "occurrences"):
                    agg_ids = [
                        getattr(occ, "candidate_id", "") or (occ.get("candidate_id", "") if isinstance(occ, dict) else "")
                        for occ in getattr(cand, "occurrences", [])
                    ]

            seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
            seq_len = len(seq)
            clean_models = sorted(list({str(m).strip() for m in models if str(m).strip()}))
            models_csv = ",".join(clean_models)
            clean_agg_ids = sorted(list({str(a).strip() for a in agg_ids if str(a).strip()}))
            agg_csv = ",".join(clean_agg_ids)
            entries.append(f"{gen_id_cand}|{cid}|{seq_sha}|{seq_len}|{models_csv}|{agg_csv}")

        entries.sort()
        payload = f"cohort:{clean_gen_id}\n" + "\n".join(entries)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    @staticmethod
    def compute_structural_cohort_fingerprint(
        generation_id: str,
        candidates: List[Any],
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
        target_pdb_sha256: Optional[str] = None,
        archive_id: Optional[str] = None,
        archive_sha256: Optional[str] = None,
        evaluation_method_version: str = "tm_score_v1",
        ranking_algorithm_version: str = "deb_fast_non_dominated_sort_v1",
        min_alignment_coverage: Optional[float] = None,
        structural_results: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Computes a strictly deterministic, cryptographic cohort fingerprint for Profile B structural ranking.

        Mandatory vs Optional Field Classification:
        ------------------------------------------
        Header Fields:
          - generation_id: Mandatory (non-empty string)
          - target_structure_id: Mandatory (non-empty string)
          - target_chain_id: Mandatory (non-empty string)
          - target_pdb_sha256: Mandatory (64-character lowercase hex)
          - archive_id: Mandatory (non-empty string)
          - archive_sha256: Mandatory (64-character lowercase hex)
          - evaluation_method_version: Mandatory (non-empty string)
          - ranking_algorithm_version: Mandatory (non-empty string)

        Candidate Entry Fields (for each candidate):
          - canonical_candidate_id: Mandatory (non-empty string)
          - candidate_id: Mandatory (non-empty string)
          - sequence_sha256: Mandatory (64-character lowercase hex)
          - sequence_length: Mandatory (integer >= 1)
          - is_eligible: Mandatory ("true" or "false")
          - is_provenance_verified: Mandatory ("true" or "false")
          - exclusion_code: Mandatory code if ineligible; "null" if eligible
          - prediction_id: Mandatory for eligible; string or "null" for ineligible
          - candidate_pdb_sha256: Mandatory for eligible; 64-char hex or "null" for ineligible
          - mean_plddt: Mandatory for eligible; exact IEEE-754 float repr or "null" for ineligible
          - evaluation_id: Mandatory for eligible; string or "null" for ineligible
          - fixed_alignment_tm_score: Mandatory for eligible; exact IEEE-754 float repr or "null" for ineligible
          - valid_coordinate_pair_count: Mandatory for eligible; int or "null" for ineligible
          - alignment_coverage: Mandatory for eligible; exact IEEE-754 float repr or "null" for ineligible
          - candidate_verification_id: Mandatory for eligible; string or "null" for ineligible
          - evidence_level: Mandatory for eligible; string or "null" for ineligible
          - archive_id: Mandatory for eligible; non-empty string or "null" for ineligible
          - archive_sha256: Mandatory for eligible; 64-char lowercase hex or "null" for ineligible
          - is_mock: Mandatory tri-state ("true", "false", or "null")
          - source_models: Optional metadata (comma-separated sorted models or "null")
          - aggregated_candidate_ids: Optional metadata (comma-separated sorted IDs or "null")

        Exact Float Formatting:
          Floating-point values are formatted using Python's round-trip-safe repr(float(v))
          without any arbitrary rounding, truncating, or tolerance.
          NaN and Infinity are strictly rejected before serialization.
        """
        clean_gen_id = str(generation_id).strip()

        # Resolve target structure metadata and archive identity from structural_results if not explicitly provided
        struct_res = structural_results or {}
        resolved_tid = (target_structure_id or "").strip()
        resolved_tchain = (target_chain_id or "").strip()
        resolved_arch_id = (archive_id or "").strip()
        resolved_arch_sha = (archive_sha256 or "").strip().lower()
        resolved_tpdb_sha = (target_pdb_sha256 or "").strip().lower()

        # Deterministic header resolution independent of dict/candidate iteration order
        arch_pairs = []
        for ext_key in sorted(struct_res.keys()):
            ext = struct_res[ext_key]
            if not resolved_tid and getattr(ext, "target_structure_id", None):
                resolved_tid = str(getattr(ext, "target_structure_id")).strip()
            if not resolved_tchain and getattr(ext, "target_chain_id", None):
                resolved_tchain = str(getattr(ext, "target_chain_id")).strip()
            if not resolved_tpdb_sha and getattr(ext, "target_pdb_sha256", None):
                resolved_tpdb_sha = str(getattr(ext, "target_pdb_sha256")).strip().lower()
            ext_aid = str(getattr(ext, "archive_id", "") or "").strip()
            ext_asha = str(getattr(ext, "archive_sha256", "") or "").strip().lower()
            if ext_aid or ext_asha:
                arch_pairs.append((ext_aid, ext_asha))

        if arch_pairs:
            arch_pairs.sort()
            if not resolved_arch_id:
                for aid, _ in arch_pairs:
                    if aid:
                        resolved_arch_id = aid
                        break
            if not resolved_arch_sha:
                for _, asha in arch_pairs:
                    if asha:
                        resolved_arch_sha = asha
                        break

        # If target PDB SHA-256 not explicitly provided, attempt to resolve from provenance_verification or structure_service
        if not resolved_tpdb_sha:
            for ext in struct_res.values():
                pv = getattr(ext, "provenance_verification", None)
                if pv and getattr(pv, "target_pdb_sha256", None):
                    resolved_tpdb_sha = str(pv.target_pdb_sha256).strip().lower()
                    break

        if not resolved_tpdb_sha and resolved_tid:
            try:
                from backend.services.structure_service import structure_service
                from pathlib import Path
                up_dir = getattr(structure_service, "upload_dir", None)
                if up_dir:
                    pdb_path = Path(up_dir) / f"{resolved_tid}.pdb"
                    if pdb_path.is_file():
                        resolved_tpdb_sha = hashlib.sha256(pdb_path.read_bytes()).hexdigest().lower()
            except Exception:
                pass

        if not resolved_tpdb_sha and resolved_tid:
            try:
                from backend.services.structural_provenance_verifier import structural_provenance_verifier
                t_sha = structural_provenance_verifier.resolve_target_artifact_sha256(resolved_tid)
                if t_sha:
                    resolved_tpdb_sha = t_sha.strip().lower()
            except Exception:
                pass

        # Validate mandatory header inputs
        if not clean_gen_id:
            raise ValueError("Missing mandatory structural fingerprint input: generation_id")
        if not resolved_tid:
            raise ValueError("Missing mandatory structural fingerprint input: target_structure_id")
        if not resolved_tchain:
            raise ValueError("Missing mandatory structural fingerprint input: target_chain_id")
        if not resolved_tpdb_sha or len(resolved_tpdb_sha) != 64 or any(c not in "0123456789abcdef" for c in resolved_tpdb_sha):
            raise ValueError(
                f"Missing or invalid mandatory structural fingerprint input: target_pdb_sha256 "
                f"(must be 64-character lowercase hexadecimal string, got {resolved_tpdb_sha!r})"
            )
        if not resolved_arch_id:
            raise ValueError("Missing mandatory structural fingerprint input: archive_id")
        if not resolved_arch_sha or len(resolved_arch_sha) != 64 or any(c not in "0123456789abcdef" for c in resolved_arch_sha):
            raise ValueError(
                f"Missing or invalid mandatory structural fingerprint input: archive_sha256 "
                f"(must be 64-character lowercase hexadecimal string, got {resolved_arch_sha!r})"
            )

        eval_ver = str(evaluation_method_version).strip() or "1.0.0"
        algo_ver = str(ranking_algorithm_version).strip() or "1.0.0"

        cov_val = float(min_alignment_coverage) if min_alignment_coverage is not None else DEFAULT_MIN_ALIGNMENT_COVERAGE
        if math.isnan(cov_val) or math.isinf(cov_val) or cov_val < 0.70 or cov_val > 1.00:
            raise ValueError(
                f"Invalid min_alignment_coverage in structural fingerprint: {cov_val} (must be in [0.70, 1.00])"
            )
        if cov_val != DEFAULT_MIN_ALIGNMENT_COVERAGE:
            cov_str = f"{cov_val:.4f}"
            header = f"profile_b_structural:{clean_gen_id}|{resolved_tid}|{resolved_tchain}|{resolved_tpdb_sha}|{resolved_arch_id}|{resolved_arch_sha}|{eval_ver}|{algo_ver}|min_cov={cov_str}"
        else:
            header = f"profile_b_structural:{clean_gen_id}|{resolved_tid}|{resolved_tchain}|{resolved_tpdb_sha}|{resolved_arch_id}|{resolved_arch_sha}|{eval_ver}|{algo_ver}"

        entries: List[str] = []
        for cand in candidates:
            # 1. Base sequence and candidate identifiers
            if isinstance(cand, dict):
                cid = str(cand.get("candidate_id", "")).strip()
                seq = str(cand.get("sequence", "") or "").strip().upper()
                models = cand.get("source_models", []) or []
                agg_ids = cand.get("aggregated_candidate_ids", []) or []
                if not agg_ids and "occurrences" in cand:
                    agg_ids = [
                        getattr(occ, "candidate_id", "") or (occ.get("candidate_id", "") if isinstance(occ, dict) else "")
                        for occ in cand.get("occurrences", [])
                    ]
                is_mock_cand = cand.get("is_mock")
                input_plddt = cand.get("mean_plddt")
                input_tm = cand.get("fixed_alignment_tm_score")
                cand_is_eligible = cand.get("is_eligible")
                cand_excl_code = cand.get("exclusion_code")
                cand_is_prov = cand.get("is_provenance_verified")
                cand_arch_id = cand.get("archive_id")
                cand_arch_sha = cand.get("archive_sha256")
            else:
                cid = str(getattr(cand, "candidate_id", "")).strip()
                seq = str(getattr(cand, "sequence", "") or "").strip().upper()
                models = getattr(cand, "source_models", []) or []
                agg_ids = getattr(cand, "aggregated_candidate_ids", []) or []
                if not agg_ids and hasattr(cand, "occurrences"):
                    agg_ids = [
                        getattr(occ, "candidate_id", "") or (occ.get("candidate_id", "") if isinstance(occ, dict) else "")
                        for occ in getattr(cand, "occurrences", [])
                    ]
                is_mock_cand = getattr(cand, "is_mock", None)
                input_plddt = getattr(cand, "mean_plddt", None)
                input_tm = getattr(cand, "fixed_alignment_tm_score", None)
                cand_is_eligible = getattr(cand, "is_eligible", None)
                cand_excl_code = getattr(cand, "exclusion_code", None)
                cand_is_prov = getattr(cand, "is_provenance_verified", None)
                cand_arch_id = getattr(cand, "archive_id", None)
                cand_arch_sha = getattr(cand, "archive_sha256", None)

            seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
            seq_len = len(seq)
            canonical_cid = f"cand_{seq_sha}"

            # 2. Structural extraction lookup
            ext = struct_res.get(cid) or struct_res.get(canonical_cid)

            pred_id_val = None
            cand_pdb_sha_val = None
            plddt_num = None
            eval_id_val = None
            tm_num = None
            valid_pairs_val = None
            aln_cov_val = None
            cand_cov_val = None
            ver_id_val = None
            ev_level_val = None
            arch_id_val = None
            arch_sha_val = None
            is_eligible = None
            is_prov_verified = None
            exclusion_code = None

            if ext is not None:
                if getattr(ext, "canonical_candidate_id", None):
                    canonical_cid = str(getattr(ext, "canonical_candidate_id")).strip()
                pred_id_val = getattr(ext, "plddt_prediction_id", None)
                cand_pdb_sha_val = getattr(ext, "candidate_pdb_sha256", None) or (
                    getattr(ext.provenance_verification, "candidate_artifact_sha256", None)
                    if getattr(ext, "provenance_verification", None) else None
                )
                plddt_num = getattr(ext, "mean_plddt", None)
                eval_id_val = getattr(ext, "evaluation_id", None)
                tm_num = getattr(ext, "fixed_alignment_tm_score", None)
                qm = getattr(ext, "quality_metadata", None)
                if qm is not None:
                    valid_pairs_val = getattr(qm, "valid_coordinate_pair_count", None)
                    aln_cov_val = getattr(qm, "target_alignment_coverage", None) or getattr(qm, "alignment_coverage", None)
                    cand_cov_val = getattr(qm, "candidate_alignment_coverage", None)
                ver_id_val = getattr(ext, "candidate_verification_id", None)
                ev_lev = getattr(ext, "evidence_level", None)
                if ev_lev is not None:
                    ev_level_val = ev_lev.value if hasattr(ev_lev, "value") else str(ev_lev)
                arch_id_val = getattr(ext, "archive_id", None)
                arch_sha_val = getattr(ext, "archive_sha256", None)

                pv = getattr(ext, "provenance_verification", None)
                if pv is not None:
                    pv_arch_sha = getattr(pv, "batch_archive_sha256", None)
                    if arch_sha_val and pv_arch_sha and str(arch_sha_val).strip().lower() != str(pv_arch_sha).strip().lower():
                        raise ValueError(
                            f"Candidate '{cid}' has conflicting archive_sha256 between extraction ({arch_sha_val!r}) "
                            f"and provenance_verification ({pv_arch_sha!r})"
                        )
                    pv_cand_sha = getattr(pv, "candidate_artifact_sha256", None)
                    if cand_pdb_sha_val and pv_cand_sha and str(cand_pdb_sha_val).strip().lower() != str(pv_cand_sha).strip().lower():
                        raise ValueError(
                            f"Candidate '{cid}' has conflicting candidate_pdb_sha256 between extraction ({cand_pdb_sha_val!r}) "
                            f"and provenance_verification ({pv_cand_sha!r})"
                        )

                if cand_arch_id and arch_id_val and str(cand_arch_id).strip() != str(arch_id_val).strip():
                    raise ValueError(
                        f"Candidate '{cid}' has conflicting archive_id between candidate ({cand_arch_id!r}) "
                        f"and structural extraction ({arch_id_val!r})"
                    )
                if cand_arch_sha and arch_sha_val and str(cand_arch_sha).strip().lower() != str(arch_sha_val).strip().lower():
                    raise ValueError(
                        f"Candidate '{cid}' has conflicting archive_sha256 between candidate ({cand_arch_sha!r}) "
                        f"and structural extraction ({arch_sha_val!r})"
                    )

                if getattr(ext, "is_mock", None) is not None:
                    is_mock_cand = getattr(ext, "is_mock")

                is_eligible = bool(getattr(ext, "is_eligible_for_profile_b", False))
                is_prov_verified = bool(getattr(ext, "is_provenance_verified", False))
                plddt_code = getattr(ext, "plddt_exclusion_code", None)
                tm_code = getattr(ext, "tm_score_exclusion_code", None)
                if not is_eligible:
                    if plddt_code is not None:
                        exclusion_code = plddt_code.value if hasattr(plddt_code, "value") else str(plddt_code)
                    elif tm_code is not None:
                        exclusion_code = tm_code.value if hasattr(tm_code, "value") else str(tm_code)
                    else:
                        exclusion_code = "INELIGIBLE"
                else:
                    exclusion_code = "null"

            # Fallbacks from PredictionValueInput or standalone candidate dict
            if input_plddt is not None:
                if isinstance(input_plddt, (int, float)):
                    if plddt_num is None:
                        plddt_num = float(input_plddt)
                else:
                    p_prov = getattr(input_plddt, "provenance", {}) or {}
                    if pred_id_val is None:
                        pred_id_val = p_prov.get("prediction_id")
                    if cand_pdb_sha_val is None:
                        cand_pdb_sha_val = p_prov.get("candidate_pdb_sha256") or p_prov.get("candidate_artifact_sha256")
                    if plddt_num is None:
                        plddt_num = getattr(input_plddt, "raw_score", None)
                    if ver_id_val is None:
                        ver_id_val = p_prov.get("candidate_verification_id")
                    if ev_level_val is None:
                        ev_level_val = p_prov.get("evidence_level")
                    if arch_id_val is None:
                        arch_id_val = p_prov.get("archive_id")
                    if arch_sha_val is None:
                        arch_sha_val = p_prov.get("archive_sha256") or p_prov.get("batch_archive_sha256")

            if input_tm is not None:
                if isinstance(input_tm, (int, float)):
                    if tm_num is None:
                        tm_num = float(input_tm)
                else:
                    tm_prov = getattr(input_tm, "provenance", {}) or {}
                    if eval_id_val is None:
                        eval_id_val = tm_prov.get("evaluation_id")
                    if pred_id_val is None:
                        pred_id_val = tm_prov.get("prediction_id")
                    if cand_pdb_sha_val is None:
                        cand_pdb_sha_val = tm_prov.get("candidate_pdb_sha256") or tm_prov.get("candidate_artifact_sha256")
                    if tm_num is None:
                        tm_num = getattr(input_tm, "raw_score", None)
                    if valid_pairs_val is None:
                        valid_pairs_val = tm_prov.get("valid_coordinate_pair_count")
                    if aln_cov_val is None:
                        aln_cov_val = tm_prov.get("target_alignment_coverage") or tm_prov.get("alignment_coverage")
                    if cand_cov_val is None:
                        cand_cov_val = tm_prov.get("candidate_alignment_coverage")
                    if ver_id_val is None:
                        ver_id_val = tm_prov.get("candidate_verification_id")
                    if ev_level_val is None:
                        ev_level_val = tm_prov.get("evidence_level")
                    if tm_prov.get("archive_id"):
                        if arch_id_val is None:
                            arch_id_val = tm_prov.get("archive_id")
                        elif str(arch_id_val).strip() != str(tm_prov.get("archive_id")).strip():
                            raise ValueError(
                                f"Candidate '{cid}' has conflicting archive_id in structural provenance ({arch_id_val!r} != {tm_prov.get('archive_id')!r})"
                            )
                    tm_arch_sha = tm_prov.get("archive_sha256") or tm_prov.get("batch_archive_sha256")
                    if tm_arch_sha:
                        if arch_sha_val is None:
                            arch_sha_val = tm_arch_sha
                        elif str(arch_sha_val).strip().lower() != str(tm_arch_sha).strip().lower():
                            raise ValueError(
                                f"Candidate '{cid}' has conflicting archive_sha256 in structural provenance ({arch_sha_val!r} != {tm_arch_sha!r})"
                            )

            if arch_id_val is None and cand_arch_id is not None:
                arch_id_val = cand_arch_id
            if arch_sha_val is None and cand_arch_sha is not None:
                arch_sha_val = cand_arch_sha

            if cand_cov_val is None and isinstance(cand, dict):
                cand_cov_val = cand.get("candidate_alignment_coverage")
            if cand_cov_val is None and valid_pairs_val is not None and seq_len > 0:
                cand_cov_val = round(valid_pairs_val / seq_len, 4)

            # Resolve candidate eligibility if not provided via structural_results
            if is_eligible is None:
                if cand_is_eligible is not None:
                    is_eligible = bool(cand_is_eligible)
                    is_prov_verified = bool(cand_is_prov) if cand_is_prov is not None else is_eligible
                    exclusion_code = str(cand_excl_code) if (cand_excl_code and not is_eligible) else ("null" if is_eligible else "INELIGIBLE")
                else:
                    has_all_evidence = (
                        pred_id_val is not None
                        and cand_pdb_sha_val is not None
                        and plddt_num is not None
                        and eval_id_val is not None
                        and tm_num is not None
                        and valid_pairs_val is not None
                        and aln_cov_val is not None
                        and float(aln_cov_val) >= (cov_val or DEFAULT_MIN_ALIGNMENT_COVERAGE)
                        and cand_cov_val is not None
                        and float(cand_cov_val) >= (cov_val or DEFAULT_MIN_ALIGNMENT_COVERAGE)
                        and ver_id_val is not None
                        and ev_level_val is not None
                        and arch_id_val is not None
                        and arch_sha_val is not None
                        and is_mock_cand is False
                    )
                    if has_all_evidence:
                        is_eligible = True
                        is_prov_verified = True
                        exclusion_code = "null"
                    else:
                        is_eligible = False
                        is_prov_verified = False
                        exclusion_code = str(cand_excl_code or "INCOMPLETE_EVIDENCE")

            # Validate mandatory evidence when candidate is claimed eligible
            if is_eligible:
                missing = []
                if not pred_id_val:
                    missing.append("prediction_id")
                if not cand_pdb_sha_val:
                    missing.append("candidate_pdb_sha256")
                if plddt_num is None:
                    missing.append("mean_plddt")
                if not eval_id_val:
                    missing.append("evaluation_id")
                if tm_num is None:
                    missing.append("fixed_alignment_tm_score")
                if valid_pairs_val is None:
                    missing.append("valid_coordinate_pair_count")
                if aln_cov_val is None:
                    missing.append("alignment_coverage")
                elif cov_val is not None and float(aln_cov_val) < cov_val:
                    missing.append(f"alignment_coverage ({aln_cov_val}) below minimum threshold ({cov_val})")
                if cand_cov_val is None:
                    missing.append("candidate_alignment_coverage")
                elif cov_val is not None and float(cand_cov_val) < cov_val:
                    missing.append(f"candidate_alignment_coverage ({cand_cov_val}) below minimum threshold ({cov_val})")
                if not ver_id_val:
                    missing.append("candidate_verification_id")
                if not ev_level_val:
                    missing.append("evidence_level")
                clean_cand_arch_id = str(arch_id_val).strip() if arch_id_val is not None else ""
                if not clean_cand_arch_id:
                    missing.append("archive_id")
                clean_cand_arch_sha = str(arch_sha_val).strip() if arch_sha_val is not None else ""
                if (
                    not clean_cand_arch_sha
                    or len(clean_cand_arch_sha) != 64
                    or any(c not in "0123456789abcdef" for c in clean_cand_arch_sha)
                ):
                    missing.append("archive_sha256 (must be valid 64-character lowercase hex)")
                if not is_prov_verified:
                    missing.append("is_provenance_verified must be True")
                if is_mock_cand is not False:
                    missing.append(f"is_mock must be explicitly False (got {is_mock_cand!r})")
                if missing:
                    raise ValueError(
                        f"Candidate '{cid}' is classified eligible for Profile B ranking but missing mandatory structural evidence: {', '.join(missing)}"
                    )

            # Formatting
            elig_str = "true" if is_eligible else "false"
            prov_str = "true" if is_prov_verified else "false"
            excl_str = str(exclusion_code).strip() if (exclusion_code and exclusion_code != "null") else "null"
            pred_id_str = str(pred_id_val).strip() if pred_id_val else "null"
            cand_pdb_sha_str = str(cand_pdb_sha_val).strip().lower() if cand_pdb_sha_val else "null"
            plddt_str = _format_exact_float(plddt_num, "mean_plddt") if plddt_num is not None else "null"
            eval_id_str = str(eval_id_val).strip() if eval_id_val else "null"
            tm_str = _format_exact_float(tm_num, "fixed_alignment_tm_score") if tm_num is not None else "null"
            pairs_str = str(int(valid_pairs_val)) if valid_pairs_val is not None else "null"
            aln_cov_str = _format_exact_float(aln_cov_val, "alignment_coverage") if aln_cov_val is not None else "null"
            cand_cov_str = _format_exact_float(cand_cov_val, "candidate_alignment_coverage") if cand_cov_val is not None else "null"
            ver_id_str = str(ver_id_val).strip() if ver_id_val else "null"
            ev_level_str = str(ev_level_val).strip().lower() if ev_level_val else "null"
            arch_id_str = str(arch_id_val).strip() if (arch_id_val and str(arch_id_val).strip()) else "null"
            arch_sha_str = str(arch_sha_val).strip() if (arch_sha_val and str(arch_sha_val).strip()) else "null"

            if is_mock_cand is True:
                mock_str = "true"
            elif is_mock_cand is False:
                mock_str = "false"
            else:
                mock_str = "null"

            clean_models = sorted(list({str(m).strip() for m in models if str(m).strip()}))
            models_str = ",".join(clean_models) if clean_models else "null"
            clean_agg_ids = sorted(list({str(a).strip() for a in agg_ids if str(a).strip()}))
            agg_str = ",".join(clean_agg_ids) if clean_agg_ids else "null"

            entry = (
                f"{canonical_cid}|{cid}|{seq_sha}|{seq_len}|{elig_str}|{prov_str}|{excl_str}|"
                f"{pred_id_str}|{cand_pdb_sha_str}|{plddt_str}|{eval_id_str}|{tm_str}|"
                f"{pairs_str}|{aln_cov_str}|{cand_cov_str}|{ver_id_str}|{ev_level_str}|{arch_id_str}|{arch_sha_str}|"
                f"{mock_str}|{models_str}|{agg_str}"
            )
            entries.append(entry)

        entries.sort()
        payload = f"{header}\n" + "\n".join(entries)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _normalize_property_results_for_combined_fingerprint(
        session: Session,
        candidates: List[Any],
        property_results: Optional[Dict[str, Any]] = None,
        include_prediction_ids: bool = True,
    ) -> Dict[str, Any]:
        """
        Produces a canonical, non-mutating property mapping for Profile C combined fingerprinting.

        Guarantees:
        1. Cached property objects in property_service are NEVER mutated in place.
        2. When include_prediction_ids=True, canonical property prediction IDs from the database
           are deterministically attached to each candidate's property provenance.
        3. When include_prediction_ids=False, legacy un-augmented provenance (without prediction IDs)
           is produced for backward-compatible verification of historical Profile C runs.
        4. Reconstructs missing candidate property records to prevent cache blindness.
        """
        from backend.schemas.property import build_candidate_property_prediction
        from backend.services.property_service import property_service

        prop_repo = PropertyPredictionRepository(session)
        source_dict = property_results or {}
        normalized: Dict[str, Any] = {}

        for cand in candidates:
            if isinstance(cand, dict):
                cid = str(cand.get("candidate_id", "")).strip()
                seq = str(cand.get("sequence", "") or "").strip().upper()
            else:
                cid = str(getattr(cand, "candidate_id", "")).strip()
                seq = str(getattr(cand, "sequence", "") or "").strip().upper()

            seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
            canonical_cid = f"cand_{seq_sha}"
            cids_to_check = [cid, canonical_cid]

            preds_sol: List[Any] = []
            preds_tm: List[Any] = []
            for c_id in cids_to_check:
                if c_id:
                    preds_sol.extend(prop_repo.filter_by_type(c_id, "solubility"))
                    preds_tm.extend(
                        prop_repo.filter_by_type(c_id, "thermostability")
                        + prop_repo.filter_by_type(c_id, "melting_temperature")
                    )

            if preds_sol:
                preds_sol.sort(
                    key=lambda p: _to_utc(p.created_at) or datetime.min.replace(tzinfo=timezone.utc),
                    reverse=True,
                )
            if preds_tm:
                preds_tm.sort(
                    key=lambda p: _to_utc(p.created_at) or datetime.min.replace(tzinfo=timezone.utc),
                    reverse=True,
                )

            orig_item = source_dict.get(cid) or source_dict.get(canonical_cid)
            s_res: Optional[PropertyScoreResult] = None
            t_res: Optional[PropertyScoreResult] = None

            if orig_item:
                orig_s = getattr(orig_item, "solubility", None)
                if orig_s:
                    s_prov = dict(getattr(orig_s, "provenance", {}) or {})
                    if include_prediction_ids and "prediction_id" not in s_prov and preds_sol and preds_sol[0].property_prediction_id:
                        s_prov["prediction_id"] = preds_sol[0].property_prediction_id
                    elif not include_prediction_ids:
                        s_prov.pop("prediction_id", None)
                        s_prov.pop("property_prediction_id", None)

                    s_res = PropertyScoreResult(
                        predictor_name=orig_s.predictor_name,
                        predictor_version=orig_s.predictor_version,
                        prediction_type=orig_s.prediction_type,
                        raw_score=orig_s.raw_score,
                        normalized_score=orig_s.normalized_score,
                        units=orig_s.units,
                        score_interpretation=orig_s.score_interpretation,
                        higher_is_better=orig_s.higher_is_better,
                        method_category=orig_s.method_category,
                        status=orig_s.status,
                        error_message=orig_s.error_message,
                        skip_reason=orig_s.skip_reason,
                        is_mock=orig_s.is_mock,
                        is_computational=orig_s.is_computational,
                        is_experimental=orig_s.is_experimental,
                        predicted_at=orig_s.predicted_at,
                        provenance=s_prov,
                    )

                orig_t = getattr(orig_item, "thermostability", None)
                if orig_t:
                    t_prov = dict(getattr(orig_t, "provenance", {}) or {})
                    if include_prediction_ids and "prediction_id" not in t_prov and preds_tm and preds_tm[0].property_prediction_id:
                        t_prov["prediction_id"] = preds_tm[0].property_prediction_id
                    elif not include_prediction_ids:
                        t_prov.pop("prediction_id", None)
                        t_prov.pop("property_prediction_id", None)

                    t_res = PropertyScoreResult(
                        predictor_name=orig_t.predictor_name,
                        predictor_version=orig_t.predictor_version,
                        prediction_type=orig_t.prediction_type,
                        raw_score=orig_t.raw_score,
                        normalized_score=orig_t.normalized_score,
                        units=orig_t.units,
                        score_interpretation=orig_t.score_interpretation,
                        higher_is_better=orig_t.higher_is_better,
                        method_category=orig_t.method_category,
                        status=orig_t.status,
                        error_message=orig_t.error_message,
                        skip_reason=orig_t.skip_reason,
                        is_mock=orig_t.is_mock,
                        is_computational=orig_t.is_computational,
                        is_experimental=orig_t.is_experimental,
                        predicted_at=orig_t.predicted_at,
                        provenance=t_prov,
                    )
            else:
                if preds_sol:
                    s_res = property_service._score_result_from_model(preds_sol[0])
                    if s_res:
                        s_prov = dict(getattr(s_res, "provenance", {}) or {})
                        if include_prediction_ids and preds_sol[0].property_prediction_id:
                            s_prov["prediction_id"] = preds_sol[0].property_prediction_id
                        elif not include_prediction_ids:
                            s_prov.pop("prediction_id", None)
                        s_res.provenance = s_prov

                if preds_tm:
                    t_res = property_service._score_result_from_model(preds_tm[0])
                    if t_res:
                        t_prov = dict(getattr(t_res, "provenance", {}) or {})
                        if include_prediction_ids and preds_tm[0].property_prediction_id:
                            t_prov["prediction_id"] = preds_tm[0].property_prediction_id
                        elif not include_prediction_ids:
                            t_prov.pop("prediction_id", None)
                        t_res.provenance = t_prov

            eval_time = getattr(orig_item, "evaluated_at", None) if orig_item else datetime.now(timezone.utc).isoformat()
            new_item = build_candidate_property_prediction(
                candidate_id=cid,
                thermostability_result=t_res,
                solubility_result=s_res,
                evaluated_at=eval_time,
            )
            normalized[cid] = new_item

        return normalized

    @staticmethod
    def _verify_historical_profile_c_prediction_identity(
        candidates: List[Any],
        property_results: Dict[str, Any],
    ) -> Tuple[bool, Optional[str]]:
        """
        Stage 5B-4F-6D-4F-4 Historical Compatibility Guard:
        Verifies that the active property predictions in property_results for the given candidates
        strictly and exactly match the authoritative original 24 property prediction IDs
        (12 NetSolP solubility + 12 TmProt thermostability) from the authorized Profile C run rr_a6fe27dbbfa24f60.

        Returns:
            Tuple[bool, Optional[str]]: (is_valid, rejection_reason)
        """
        if not candidates or len(candidates) != 12:
            return False, f"Expected exactly 12 candidates in historical cohort, found {len(candidates) if candidates else 0}"

        matched_cids: Set[str] = set()

        for cand in candidates:
            if isinstance(cand, dict):
                cid = str(cand.get("candidate_id", "")).strip()
                seq = str(cand.get("sequence", "") or "").strip().upper()
            else:
                cid = str(getattr(cand, "candidate_id", "")).strip()
                seq = str(getattr(cand, "sequence", "") or "").strip().upper()

            seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest() if seq else ""
            canonical_cid = f"cand_{seq_sha}" if seq_sha else ""

            expected = (
                HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS.get(cid)
                or (HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS.get(canonical_cid) if canonical_cid else None)
                or HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS.get(cid[:17])
            )
            if not expected:
                return False, f"Candidate '{cid}' is not recognized in historical Profile C cohort"

            c_prop = property_results.get(cid) or (property_results.get(canonical_cid) if canonical_cid else None)
            if not c_prop:
                return False, f"Missing property prediction results for candidate '{cid}'"

            # 1. Solubility check
            sol_obj = getattr(c_prop, "solubility", None) if not isinstance(c_prop, dict) else c_prop.get("solubility")
            if not sol_obj:
                return False, f"Missing solubility prediction for candidate '{cid}'"
            sol_prov = getattr(sol_obj, "provenance", {}) if not isinstance(sol_obj, dict) else sol_obj.get("provenance", {})
            sol_pred_id = (sol_prov or {}).get("prediction_id") or (sol_prov or {}).get("property_prediction_id")
            if sol_pred_id != expected["solubility"]:
                return (
                    False,
                    f"Candidate '{cid}' solubility prediction ID mismatch: expected '{expected['solubility']}', got '{sol_pred_id}'",
                )

            # 2. Thermostability check
            tm_obj = getattr(c_prop, "thermostability", None) if not isinstance(c_prop, dict) else c_prop.get("thermostability")
            if not tm_obj:
                return False, f"Missing thermostability prediction for candidate '{cid}'"
            tm_prov = getattr(tm_obj, "provenance", {}) if not isinstance(tm_obj, dict) else tm_obj.get("provenance", {})
            tm_pred_id = (tm_prov or {}).get("prediction_id") or (tm_prov or {}).get("property_prediction_id")
            if tm_pred_id != expected["thermostability"]:
                return (
                    False,
                    f"Candidate '{cid}' thermostability prediction ID mismatch: expected '{expected['thermostability']}', got '{tm_pred_id}'",
                )

            # Record matched candidate key (canonical 17-character prefix e.g. cand_81e767a3d563)
            matched_cids.add(cid[:17])

        if len(matched_cids) != 12:
            return False, f"Expected 12 unique historical candidates verified, got {len(matched_cids)}"

        return True, None

    @staticmethod
    def compute_combined_cohort_fingerprint(
        generation_id: str,
        candidates: List[Any],
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
        target_pdb_sha256: Optional[str] = None,
        archive_id: Optional[str] = None,
        archive_sha256: Optional[str] = None,
        evaluation_method_version: str = "tm_score_v1",
        ranking_algorithm_version: str = "deb_fast_non_dominated_sort_v1",
        min_alignment_coverage: Optional[float] = None,
        structural_results: Optional[Dict[str, Any]] = None,
        property_results: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Computes a strictly deterministic, cryptographic cohort fingerprint for Profile C
        combined four-objective ranking (solubility, melting temperature, mean pLDDT, and
        fixed-alignment TM-like score).

        Encodes both biophysical predictions and structural evidence into a canonical,
        query-order-invariant SHA-256 digest.

        Mandatory vs Optional Field Classification:
        ------------------------------------------
        Header Fields:
          - generation_id: Mandatory (non-empty string)
          - target_structure_id: Mandatory (non-empty string)
          - target_chain_id: Mandatory (non-empty string)
          - target_pdb_sha256: Mandatory (64-character lowercase hex)
          - archive_id: Mandatory (non-empty string)
          - archive_sha256: Mandatory (64-character lowercase hex)
          - evaluation_method_version: Mandatory (non-empty string)
          - ranking_algorithm_version: Mandatory (non-empty string)

        Candidate Entry Fields (for each candidate):
          - canonical_candidate_id: Mandatory (non-empty string)
          - candidate_id: Mandatory (non-empty string)
          - sequence_sha256: Mandatory (64-character lowercase hex)
          - sequence_length: Mandatory (positive integer)
          - is_eligible: Mandatory boolean ("true" or "false")
          - is_provenance_verified: Mandatory boolean ("true" or "false")
          - exclusion_code: Mandatory code string or "null"
          - solubility: Exact float or "null"
          - solubility_status: Mandatory status string
          - solubility_prediction_id: string or "null"
          - solubility_is_mock: "true", "false", or "null"
          - melting_temperature: Exact float or "null"
          - melting_temperature_status: Mandatory status string
          - melting_temperature_prediction_id: string or "null"
          - melting_temperature_is_mock: "true", "false", or "null"
          - mean_plddt: Exact float or "null"
          - plddt_status: Mandatory status string
          - plddt_prediction_id: string or "null"
          - candidate_pdb_sha256: 64-char lowercase hex or "null"
          - plddt_is_mock: "true", "false", or "null"
          - fixed_alignment_tm_score: Exact float or "null"
          - tm_score_status: Mandatory status string
          - evaluation_id: string or "null"
          - valid_coordinate_pair_count: integer or "null"
          - alignment_coverage: Exact float or "null"
          - candidate_alignment_coverage: Exact float or "null"
          - tm_score_is_mock: "true", "false", or "null"
          - candidate_verification_id: string or "null"
          - evidence_level: string or "null"
          - archive_id: string or "null"
          - archive_sha256: 64-char lowercase hex or "null"
          - is_mock: Mandatory tri-state ("true", "false", or "null")
          - source_models: comma-separated sorted models or "null"
          - aggregated_candidate_ids: comma-separated sorted IDs or "null"

        Exact Float Formatting:
          Floating-point values are formatted using Python's round-trip-safe repr(float(v))
          without any arbitrary rounding, truncating, or tolerance.
          NaN and Infinity are strictly rejected before serialization.
        """
        clean_gen_id = str(generation_id).strip()

        # Resolve target structure metadata and archive identity from structural_results if not explicitly provided
        struct_res = structural_results or {}
        prop_dict = property_results or {}

        resolved_tid = (target_structure_id or "").strip()
        resolved_tchain = (target_chain_id or "").strip()
        resolved_arch_id = (archive_id or "").strip()
        resolved_arch_sha = (archive_sha256 or "").strip().lower()
        resolved_tpdb_sha = (target_pdb_sha256 or "").strip().lower()

        # Deterministic header resolution independent of dict/candidate iteration order
        arch_pairs = []
        for ext_key in sorted(struct_res.keys()):
            ext = struct_res[ext_key]
            if not resolved_tid and getattr(ext, "target_structure_id", None):
                resolved_tid = str(getattr(ext, "target_structure_id")).strip()
            if not resolved_tchain and getattr(ext, "target_chain_id", None):
                resolved_tchain = str(getattr(ext, "target_chain_id")).strip()
            if not resolved_tpdb_sha and getattr(ext, "target_pdb_sha256", None):
                resolved_tpdb_sha = str(getattr(ext, "target_pdb_sha256")).strip().lower()
            ext_aid = str(getattr(ext, "archive_id", "") or "").strip()
            ext_asha = str(getattr(ext, "archive_sha256", "") or "").strip().lower()
            if ext_aid or ext_asha:
                arch_pairs.append((ext_aid, ext_asha))

        if arch_pairs:
            arch_pairs.sort()
            if not resolved_arch_id:
                for aid, _ in arch_pairs:
                    if aid:
                        resolved_arch_id = aid
                        break
            if not resolved_arch_sha:
                for _, asha in arch_pairs:
                    if asha:
                        resolved_arch_sha = asha
                        break

        # Fallback to candidate-level attributes if not yet resolved
        if not resolved_arch_id or not resolved_arch_sha or not resolved_tid or not resolved_tchain or not resolved_tpdb_sha:
            for cand in candidates:
                if isinstance(cand, dict):
                    c_aid = cand.get("archive_id")
                    c_asha = cand.get("archive_sha256")
                    c_tid = cand.get("target_structure_id")
                    c_tchain = cand.get("target_chain_id")
                    c_tsha = cand.get("target_pdb_sha256")
                else:
                    c_aid = getattr(cand, "archive_id", None)
                    c_asha = getattr(cand, "archive_sha256", None)
                    c_tid = getattr(cand, "target_structure_id", None)
                    c_tchain = getattr(cand, "target_chain_id", None)
                    c_tsha = getattr(cand, "target_pdb_sha256", None)
                if not resolved_arch_id and c_aid:
                    resolved_arch_id = str(c_aid).strip()
                if not resolved_arch_sha and c_asha:
                    resolved_arch_sha = str(c_asha).strip().lower()
                if not resolved_tid and c_tid:
                    resolved_tid = str(c_tid).strip()
                if not resolved_tchain and c_tchain:
                    resolved_tchain = str(c_tchain).strip()
                if not resolved_tpdb_sha and c_tsha:
                    resolved_tpdb_sha = str(c_tsha).strip().lower()

        # If target PDB SHA-256 not explicitly provided, attempt to resolve from provenance_verification or structure_service
        if not resolved_tpdb_sha:
            for ext in struct_res.values():
                pv = getattr(ext, "provenance_verification", None)
                if pv and getattr(pv, "target_pdb_sha256", None):
                    resolved_tpdb_sha = str(pv.target_pdb_sha256).strip().lower()
                    break

        if not resolved_tpdb_sha and resolved_tid:
            try:
                from backend.services.structure_service import structure_service
                from pathlib import Path
                up_dir = getattr(structure_service, "upload_dir", None)
                if up_dir:
                    pdb_path = Path(up_dir) / f"{resolved_tid}.pdb"
                    if pdb_path.is_file():
                        resolved_tpdb_sha = hashlib.sha256(pdb_path.read_bytes()).hexdigest().lower()
            except Exception:
                pass

        if not resolved_tpdb_sha and resolved_tid:
            try:
                from backend.services.structural_provenance_verifier import structural_provenance_verifier
                t_sha = structural_provenance_verifier.resolve_target_artifact_sha256(resolved_tid)
                if t_sha:
                    resolved_tpdb_sha = t_sha.strip().lower()
            except Exception:
                pass

        # Validate mandatory header inputs
        if not clean_gen_id:
            raise ValueError("Missing mandatory combined fingerprint input: generation_id")
        if not resolved_tid:
            raise ValueError("Missing mandatory combined fingerprint input: target_structure_id")
        if not resolved_tchain:
            raise ValueError("Missing mandatory combined fingerprint input: target_chain_id")
        if not resolved_tpdb_sha or len(resolved_tpdb_sha) != 64 or any(c not in "0123456789abcdef" for c in resolved_tpdb_sha):
            raise ValueError(
                f"Missing or invalid mandatory combined fingerprint input: target_pdb_sha256 "
                f"(must be 64-character lowercase hexadecimal string, got {resolved_tpdb_sha!r})"
            )
        if not resolved_arch_id:
            raise ValueError("Missing mandatory combined fingerprint input: archive_id")
        if not resolved_arch_sha or len(resolved_arch_sha) != 64 or any(c not in "0123456789abcdef" for c in resolved_arch_sha):
            raise ValueError(
                f"Missing or invalid mandatory combined fingerprint input: archive_sha256 "
                f"(must be 64-character lowercase hexadecimal string, got {resolved_arch_sha!r})"
            )

        eval_ver = str(evaluation_method_version).strip() or "tm_score_v1"
        algo_ver = str(ranking_algorithm_version).strip() or "deb_fast_non_dominated_sort_v1"

        cov_val = float(min_alignment_coverage) if min_alignment_coverage is not None else DEFAULT_MIN_ALIGNMENT_COVERAGE
        if math.isnan(cov_val) or math.isinf(cov_val) or cov_val < 0.70 or cov_val > 1.00:
            raise ValueError(
                f"Invalid min_alignment_coverage in combined fingerprint: {cov_val} (must be in [0.70, 1.00])"
            )
        if cov_val != DEFAULT_MIN_ALIGNMENT_COVERAGE:
            cov_str = f"{cov_val:.4f}"
            header = f"profile_c_combined:{clean_gen_id}|{resolved_tid}|{resolved_tchain}|{resolved_tpdb_sha}|{resolved_arch_id}|{resolved_arch_sha}|{eval_ver}|{algo_ver}|min_cov={cov_str}"
        else:
            header = f"profile_c_combined:{clean_gen_id}|{resolved_tid}|{resolved_tchain}|{resolved_tpdb_sha}|{resolved_arch_id}|{resolved_arch_sha}|{eval_ver}|{algo_ver}"

        entries: List[str] = []
        for cand in candidates:
            # 1. Base sequence and candidate identifiers
            if isinstance(cand, dict):
                cid = str(cand.get("candidate_id", "")).strip()
                seq = str(cand.get("sequence", "") or "").strip().upper()
                models = cand.get("source_models", []) or []
                agg_ids = cand.get("aggregated_candidate_ids", []) or []
                if not agg_ids and "occurrences" in cand:
                    agg_ids = [
                        getattr(occ, "candidate_id", "") or (occ.get("candidate_id", "") if isinstance(occ, dict) else "")
                        for occ in cand.get("occurrences", [])
                    ]
                is_mock_cand = cand.get("is_mock")
                cand_is_eligible = cand.get("is_eligible")
                cand_excl_code = cand.get("exclusion_code") or cand.get("exclusion_reason")
                cand_is_prov = cand.get("is_provenance_verified")
                cand_arch_id = cand.get("archive_id")
                cand_arch_sha = cand.get("archive_sha256")

                raw_sol = cand.get("solubility")
                raw_tmprot = cand.get("melting_temperature") if "melting_temperature" in cand else cand.get("thermostability")
                raw_plddt = cand.get("mean_plddt")
                raw_tm = cand.get("fixed_alignment_tm_score")
                cand_prop_preds = cand.get("property_predictions")

                # Top-level standalone candidate dict overrides
                dict_pred_id = cand.get("prediction_id") or cand.get("plddt_prediction_id")
                dict_cand_pdb_sha = cand.get("candidate_pdb_sha256") or cand.get("candidate_artifact_sha256")
                dict_eval_id = cand.get("evaluation_id")
                dict_valid_pairs = cand.get("valid_coordinate_pair_count") or cand.get("valid_pairs")
                dict_aln_cov = cand.get("alignment_coverage")
                dict_cand_cov = cand.get("candidate_alignment_coverage")
                dict_ver_id = cand.get("candidate_verification_id") or cand.get("verification_id")
                dict_ev_level = cand.get("evidence_level")
                dict_sol_pred_id = cand.get("solubility_prediction_id")
                dict_tmprot_pred_id = cand.get("thermostability_prediction_id") or cand.get("melting_temperature_prediction_id")
            else:
                cid = str(getattr(cand, "candidate_id", "")).strip()
                seq = str(getattr(cand, "sequence", "") or "").strip().upper()
                models = getattr(cand, "source_models", []) or []
                agg_ids = getattr(cand, "aggregated_candidate_ids", []) or []
                if not agg_ids and hasattr(cand, "occurrences"):
                    agg_ids = [
                        getattr(occ, "candidate_id", "") or (occ.get("candidate_id", "") if isinstance(occ, dict) else "")
                        for occ in getattr(cand, "occurrences", [])
                    ]
                is_mock_cand = getattr(cand, "is_mock", None)
                cand_is_eligible = getattr(cand, "is_eligible", None)
                cand_excl_code = getattr(cand, "exclusion_code", None) or getattr(cand, "exclusion_reason", None)
                cand_is_prov = getattr(cand, "is_provenance_verified", None)
                cand_arch_id = getattr(cand, "archive_id", None)
                cand_arch_sha = getattr(cand, "archive_sha256", None)

                raw_sol = getattr(cand, "solubility", None)
                raw_tmprot = getattr(cand, "melting_temperature", None) if hasattr(cand, "melting_temperature") else getattr(cand, "thermostability", None)
                raw_plddt = getattr(cand, "mean_plddt", None)
                raw_tm = getattr(cand, "fixed_alignment_tm_score", None)
                cand_prop_preds = getattr(cand, "property_predictions", None)

                dict_pred_id = getattr(cand, "prediction_id", None) or getattr(cand, "plddt_prediction_id", None)
                dict_cand_pdb_sha = getattr(cand, "candidate_pdb_sha256", None) or getattr(cand, "candidate_artifact_sha256", None)
                dict_eval_id = getattr(cand, "evaluation_id", None)
                dict_valid_pairs = getattr(cand, "valid_coordinate_pair_count", None) or getattr(cand, "valid_pairs", None)
                dict_aln_cov = getattr(cand, "alignment_coverage", None)
                dict_cand_cov = getattr(cand, "candidate_alignment_coverage", None)
                dict_ver_id = getattr(cand, "candidate_verification_id", None) or getattr(cand, "verification_id", None)
                dict_ev_level = getattr(cand, "evidence_level", None)
                dict_sol_pred_id = getattr(cand, "solubility_prediction_id", None)
                dict_tmprot_pred_id = getattr(cand, "thermostability_prediction_id", None) or getattr(cand, "melting_temperature_prediction_id", None)

            seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
            seq_len = len(seq)
            canonical_cid = f"cand_{seq_sha}"

            # 2. Objective 1: Solubility (NetSolP)
            sol_num = None
            sol_status = "missing"
            sol_pred_name = None
            sol_pred_ver = None
            sol_pred_id = dict_sol_pred_id
            sol_mock = None

            prop_item = prop_dict.get(cid) or prop_dict.get(canonical_cid)
            if prop_item:
                sol_score_res = getattr(prop_item, "solubility", None) or (prop_item.get("solubility") if isinstance(prop_item, dict) else None)
                if sol_score_res:
                    if isinstance(sol_score_res, dict):
                        sol_num = sol_score_res.get("raw_score")
                        sol_status = sol_score_res.get("status", "predicted")
                        sol_pred_name = sol_score_res.get("predictor_name")
                        sol_pred_ver = sol_score_res.get("predictor_version")
                        sol_mock = sol_score_res.get("is_mock")
                        sol_prov = sol_score_res.get("provenance") or {}
                    else:
                        sol_num = getattr(sol_score_res, "raw_score", None)
                        sol_status = getattr(sol_score_res, "status", "predicted")
                        sol_pred_name = getattr(sol_score_res, "predictor_name", None)
                        sol_pred_ver = getattr(sol_score_res, "predictor_version", None)
                        sol_mock = getattr(sol_score_res, "is_mock", None)
                        sol_prov = getattr(sol_score_res, "provenance", None) or {}
                    if isinstance(sol_prov, dict) and not sol_pred_id:
                        sol_pred_id = sol_prov.get("prediction_id") or sol_prov.get("property_prediction_id")

            if sol_num is None:
                if isinstance(raw_sol, (int, float)):
                    sol_num = float(raw_sol)
                    sol_status = "predicted"
                elif raw_sol is not None:
                    if isinstance(raw_sol, dict):
                        sol_num = raw_sol.get("raw_score")
                        sol_status = raw_sol.get("status", "missing" if sol_num is None else "predicted")
                        sol_pred_name = raw_sol.get("predictor_name")
                        sol_pred_ver = raw_sol.get("predictor_version")
                        sol_mock = raw_sol.get("is_mock")
                        s_prov = raw_sol.get("provenance") or {}
                    else:
                        sol_num = getattr(raw_sol, "raw_score", None)
                        sol_status = getattr(raw_sol, "status", "missing" if sol_num is None else "predicted")
                        sol_pred_name = getattr(raw_sol, "predictor_name", None)
                        sol_pred_ver = getattr(raw_sol, "predictor_version", None)
                        sol_mock = getattr(raw_sol, "is_mock", None)
                        s_prov = getattr(raw_sol, "provenance", None) or {}
                    if isinstance(s_prov, dict) and not sol_pred_id:
                        sol_pred_id = s_prov.get("prediction_id") or s_prov.get("property_prediction_id")

            if sol_num is None and cand_prop_preds:
                if isinstance(cand_prop_preds, dict):
                    sol_num = cand_prop_preds.get("solubility_score")
                    if sol_num is not None:
                        sol_status = "predicted"
                        sol_pred_str = cand_prop_preds.get("solubility_predictor") or "netsolp"
                        p_name, sep, p_ver = sol_pred_str.partition(":")
                        if not sep and "-" in sol_pred_str:
                            p_name, sep, p_ver = sol_pred_str.partition("-")
                        sol_pred_name = p_name
                        sol_pred_ver = p_ver if sep else None
                        sol_mock = cand_prop_preds.get("is_mock")
                        c_prov = cand_prop_preds.get("solubility_provenance") or {}
                        if isinstance(c_prov, dict) and not sol_pred_id:
                            sol_pred_id = c_prov.get("prediction_id") or c_prov.get("property_prediction_id")
                else:
                    sol_num = getattr(cand_prop_preds, "solubility_score", None)
                    if sol_num is not None:
                        sol_status = "predicted"
                        sol_pred_str = getattr(cand_prop_preds, "solubility_predictor", None) or "netsolp"
                        p_name, sep, p_ver = sol_pred_str.partition(":")
                        if not sep and "-" in sol_pred_str:
                            p_name, sep, p_ver = sol_pred_str.partition("-")
                        sol_pred_name = p_name
                        sol_pred_ver = p_ver if sep else None
                        sol_mock = getattr(cand_prop_preds, "is_mock", None)
                        c_prov = getattr(cand_prop_preds, "solubility_provenance", None) or {}
                        if isinstance(c_prov, dict) and not sol_pred_id:
                            sol_pred_id = c_prov.get("prediction_id") or c_prov.get("property_prediction_id")

            # 3. Objective 2: Melting Temperature (TmProt)
            tmprot_num = None
            tmprot_status = "missing"
            tmprot_pred_name = None
            tmprot_pred_ver = None
            tmprot_pred_id = dict_tmprot_pred_id
            tmprot_mock = None

            if prop_item:
                tm_score_res = getattr(prop_item, "thermostability", None) or (prop_item.get("thermostability") if isinstance(prop_item, dict) else None)
                if tm_score_res:
                    if isinstance(tm_score_res, dict):
                        tmprot_num = tm_score_res.get("raw_score")
                        tmprot_status = tm_score_res.get("status", "predicted")
                        tmprot_pred_name = tm_score_res.get("predictor_name")
                        tmprot_pred_ver = tm_score_res.get("predictor_version")
                        tmprot_mock = tm_score_res.get("is_mock")
                        tm_prov = tm_score_res.get("provenance") or {}
                    else:
                        tmprot_num = getattr(tm_score_res, "raw_score", None)
                        tmprot_status = getattr(tm_score_res, "status", "predicted")
                        tmprot_pred_name = getattr(tm_score_res, "predictor_name", None)
                        tmprot_pred_ver = getattr(tm_score_res, "predictor_version", None)
                        tmprot_mock = getattr(tm_score_res, "is_mock", None)
                        tm_prov = getattr(tm_score_res, "provenance", None) or {}
                    if isinstance(tm_prov, dict) and not tmprot_pred_id:
                        tmprot_pred_id = tm_prov.get("prediction_id") or tm_prov.get("property_prediction_id")

            if tmprot_num is None:
                if isinstance(raw_tmprot, (int, float)):
                    tmprot_num = float(raw_tmprot)
                    tmprot_status = "predicted"
                elif raw_tmprot is not None:
                    if isinstance(raw_tmprot, dict):
                        tmprot_num = raw_tmprot.get("raw_score")
                        tmprot_status = raw_tmprot.get("status", "missing" if tmprot_num is None else "predicted")
                        tmprot_pred_name = raw_tmprot.get("predictor_name")
                        tmprot_pred_ver = raw_tmprot.get("predictor_version")
                        tmprot_mock = raw_tmprot.get("is_mock")
                        t_prov = raw_tmprot.get("provenance") or {}
                    else:
                        tmprot_num = getattr(raw_tmprot, "raw_score", None)
                        tmprot_status = getattr(raw_tmprot, "status", "missing" if tmprot_num is None else "predicted")
                        tmprot_pred_name = getattr(raw_tmprot, "predictor_name", None)
                        tmprot_pred_ver = getattr(raw_tmprot, "predictor_version", None)
                        tmprot_mock = getattr(raw_tmprot, "is_mock", None)
                        t_prov = getattr(raw_tmprot, "provenance", None) or {}
                    if isinstance(t_prov, dict) and not tmprot_pred_id:
                        tmprot_pred_id = t_prov.get("prediction_id") or t_prov.get("property_prediction_id")

            if tmprot_num is None and cand_prop_preds:
                if isinstance(cand_prop_preds, dict):
                    tmprot_num = cand_prop_preds.get("thermostability_score")
                    if tmprot_num is not None:
                        tmprot_status = "predicted"
                        tm_pred_str = cand_prop_preds.get("thermostability_predictor") or "tmprot"
                        p_name, sep, p_ver = tm_pred_str.partition(":")
                        if not sep and "-" in tm_pred_str:
                            p_name, sep, p_ver = tm_pred_str.partition("-")
                        tmprot_pred_name = p_name
                        tmprot_pred_ver = p_ver if sep else None
                        tmprot_mock = cand_prop_preds.get("is_mock")
                        c_prov = cand_prop_preds.get("thermostability_provenance") or {}
                        if isinstance(c_prov, dict) and not tmprot_pred_id:
                            tmprot_pred_id = c_prov.get("prediction_id") or c_prov.get("property_prediction_id")
                else:
                    tmprot_num = getattr(cand_prop_preds, "thermostability_score", None)
                    if tmprot_num is not None:
                        tmprot_status = "predicted"
                        tm_pred_str = getattr(cand_prop_preds, "thermostability_predictor", None) or "tmprot"
                        p_name, sep, p_ver = tm_pred_str.partition(":")
                        if not sep and "-" in tm_pred_str:
                            p_name, sep, p_ver = tm_pred_str.partition("-")
                        tmprot_pred_name = p_name
                        tmprot_pred_ver = p_ver if sep else None
                        tmprot_mock = getattr(cand_prop_preds, "is_mock", None)
                        c_prov = getattr(cand_prop_preds, "thermostability_provenance", None) or {}
                        if isinstance(c_prov, dict) and not tmprot_pred_id:
                            tmprot_pred_id = c_prov.get("prediction_id") or c_prov.get("property_prediction_id")

            # 4. Objectives 3 & 4: Structural Metrics and Provenance
            ext = struct_res.get(cid) or struct_res.get(canonical_cid)

            pred_id_val = dict_pred_id
            cand_pdb_sha_val = dict_cand_pdb_sha
            plddt_num = None
            plddt_status = "missing"
            eval_id_val = dict_eval_id
            tm_num = None
            tm_status = "missing"
            valid_pairs_val = dict_valid_pairs
            aln_cov_val = dict_aln_cov
            cand_cov_val = dict_cand_cov
            ver_id_val = dict_ver_id
            ev_level_val = dict_ev_level
            arch_id_val = None
            arch_sha_val = None
            is_struct_eligible = None
            is_prov_verified = None
            struct_exclusion_code = None
            plddt_mock = None
            tm_mock = None

            if ext is not None:
                if getattr(ext, "canonical_candidate_id", None):
                    canonical_cid = str(getattr(ext, "canonical_candidate_id")).strip()
                if pred_id_val is None:
                    pred_id_val = getattr(ext, "plddt_prediction_id", None)
                if cand_pdb_sha_val is None:
                    cand_pdb_sha_val = getattr(ext, "candidate_pdb_sha256", None) or (
                        getattr(ext.provenance_verification, "candidate_artifact_sha256", None)
                        if getattr(ext, "provenance_verification", None) else None
                    )
                plddt_num = getattr(ext, "mean_plddt", None)
                st_plddt = getattr(ext, "plddt_status", None)
                plddt_status = (st_plddt.value if hasattr(st_plddt, "value") else str(st_plddt)) if st_plddt else ("predicted" if plddt_num is not None else "missing")

                if eval_id_val is None:
                    eval_id_val = getattr(ext, "evaluation_id", None)
                tm_num = getattr(ext, "fixed_alignment_tm_score", None)
                st_tm = getattr(ext, "tm_score_status", None)
                tm_status = (st_tm.value if hasattr(st_tm, "value") else str(st_tm)) if st_tm else ("predicted" if tm_num is not None else "missing")

                if getattr(ext, "quality_metadata", None):
                    if valid_pairs_val is None:
                        valid_pairs_val = getattr(ext.quality_metadata, "valid_coordinate_pair_count", None)
                    if aln_cov_val is None:
                        aln_cov_val = getattr(ext.quality_metadata, "target_alignment_coverage", None) or getattr(ext.quality_metadata, "alignment_coverage", None)
                    if cand_cov_val is None:
                        cand_cov_val = getattr(ext.quality_metadata, "candidate_alignment_coverage", None)
                if ver_id_val is None:
                    ver_id_val = getattr(ext, "candidate_verification_id", None)
                if ev_level_val is None and getattr(ext, "evidence_level", None):
                    ev_level_val = ext.evidence_level.value if hasattr(ext.evidence_level, "value") else str(ext.evidence_level)
                arch_id_val = getattr(ext, "archive_id", None)
                arch_sha_val = getattr(ext, "archive_sha256", None)

                # Conflicting archive assertions between candidate and structural extraction
                if cand_arch_id and arch_id_val and str(cand_arch_id).strip() != str(arch_id_val).strip():
                    raise ValueError(
                        f"Candidate '{cid}' has conflicting archive_id between candidate ({cand_arch_id!r}) "
                        f"and structural extraction ({arch_id_val!r})"
                    )
                if cand_arch_sha and arch_sha_val and str(cand_arch_sha).strip().lower() != str(arch_sha_val).strip().lower():
                    raise ValueError(
                        f"Candidate '{cid}' has conflicting archive_sha256 between candidate ({cand_arch_sha!r}) "
                        f"and structural extraction ({arch_sha_val!r})"
                    )

                if getattr(ext, "is_mock", None) is not None:
                    is_mock_cand = getattr(ext, "is_mock")
                plddt_mock = getattr(ext, "prediction_is_mock", is_mock_cand)
                tm_mock = getattr(ext, "evaluation_is_mock", is_mock_cand)

                is_struct_eligible = bool(getattr(ext, "is_eligible_for_profile_b", False))
                is_prov_verified = bool(getattr(ext, "is_provenance_verified", False))
                plddt_code = getattr(ext, "plddt_exclusion_code", None)
                tm_code = getattr(ext, "tm_score_exclusion_code", None)
                if not is_struct_eligible:
                    if plddt_code is not None:
                        struct_exclusion_code = plddt_code.value if hasattr(plddt_code, "value") else str(plddt_code)
                    elif tm_code is not None:
                        struct_exclusion_code = tm_code.value if hasattr(tm_code, "value") else str(tm_code)
                    else:
                        struct_exclusion_code = "INELIGIBLE"
                else:
                    struct_exclusion_code = "null"

            # Fallbacks from raw_plddt (e.g. PredictionValueInput or float)
            if raw_plddt is not None:
                if isinstance(raw_plddt, (int, float)):
                    if plddt_num is None:
                        plddt_num = float(raw_plddt)
                        plddt_status = "predicted"
                else:
                    p_prov = getattr(raw_plddt, "provenance", {}) or (raw_plddt.get("provenance") if isinstance(raw_plddt, dict) else {}) or {}
                    if pred_id_val is None:
                        pred_id_val = p_prov.get("prediction_id")
                    if cand_pdb_sha_val is None:
                        cand_pdb_sha_val = p_prov.get("candidate_pdb_sha256") or p_prov.get("candidate_artifact_sha256")
                    if plddt_num is None:
                        plddt_num = getattr(raw_plddt, "raw_score", None) if not isinstance(raw_plddt, dict) else raw_plddt.get("raw_score")
                    if plddt_status == "missing":
                        st_p = getattr(raw_plddt, "status", None) if not isinstance(raw_plddt, dict) else raw_plddt.get("status")
                        if st_p:
                            plddt_status = st_p
                    if ver_id_val is None:
                        ver_id_val = p_prov.get("candidate_verification_id")
                    if ev_level_val is None:
                        ev_level_val = p_prov.get("evidence_level")
                    if arch_id_val is None:
                        arch_id_val = p_prov.get("archive_id")
                    if arch_sha_val is None:
                        arch_sha_val = p_prov.get("archive_sha256") or p_prov.get("batch_archive_sha256")
                    if plddt_mock is None:
                        plddt_mock = getattr(raw_plddt, "is_mock", None) if not isinstance(raw_plddt, dict) else raw_plddt.get("is_mock")

            # Fallbacks from raw_tm (e.g. PredictionValueInput or float)
            if raw_tm is not None:
                if isinstance(raw_tm, (int, float)):
                    if tm_num is None:
                        tm_num = float(raw_tm)
                        tm_status = "predicted"
                else:
                    tm_prov = getattr(raw_tm, "provenance", {}) or (raw_tm.get("provenance") if isinstance(raw_tm, dict) else {}) or {}
                    if eval_id_val is None:
                        eval_id_val = tm_prov.get("evaluation_id")
                    if pred_id_val is None:
                        pred_id_val = tm_prov.get("prediction_id")
                    if cand_pdb_sha_val is None:
                        cand_pdb_sha_val = tm_prov.get("candidate_pdb_sha256") or tm_prov.get("candidate_artifact_sha256")
                    if tm_num is None:
                        tm_num = getattr(raw_tm, "raw_score", None) if not isinstance(raw_tm, dict) else raw_tm.get("raw_score")
                    if tm_status == "missing":
                        st_t = getattr(raw_tm, "status", None) if not isinstance(raw_tm, dict) else raw_tm.get("status")
                        if st_t:
                            tm_status = st_t
                    if valid_pairs_val is None:
                        valid_pairs_val = tm_prov.get("valid_coordinate_pair_count")
                    if aln_cov_val is None:
                        aln_cov_val = tm_prov.get("target_alignment_coverage") or tm_prov.get("alignment_coverage")
                    if cand_cov_val is None:
                        cand_cov_val = tm_prov.get("candidate_alignment_coverage")
                    if ver_id_val is None:
                        ver_id_val = tm_prov.get("candidate_verification_id")
                    if ev_level_val is None:
                        ev_level_val = tm_prov.get("evidence_level")
                    if tm_prov.get("archive_id"):
                        if arch_id_val is None:
                            arch_id_val = tm_prov.get("archive_id")
                        elif str(arch_id_val).strip() != str(tm_prov.get("archive_id")).strip():
                            raise ValueError(
                                f"Candidate '{cid}' has conflicting archive_id in structural provenance ({arch_id_val!r} != {tm_prov.get('archive_id')!r})"
                            )
                    tm_arch_sha = tm_prov.get("archive_sha256") or tm_prov.get("batch_archive_sha256")
                    if tm_arch_sha:
                        if arch_sha_val is None:
                            arch_sha_val = tm_arch_sha
                        elif str(arch_sha_val).strip().lower() != str(tm_arch_sha).strip().lower():
                            raise ValueError(
                                f"Candidate '{cid}' has conflicting archive_sha256 in structural provenance ({arch_sha_val!r} != {tm_arch_sha!r})"
                            )
                    if tm_mock is None:
                        tm_mock = getattr(raw_tm, "is_mock", None) if not isinstance(raw_tm, dict) else raw_tm.get("is_mock")

            if arch_id_val is None and cand_arch_id is not None:
                arch_id_val = cand_arch_id
            if arch_sha_val is None and cand_arch_sha is not None:
                arch_sha_val = cand_arch_sha

            if cand_cov_val is None and dict_cand_cov is not None:
                cand_cov_val = dict_cand_cov
            if cand_cov_val is None and valid_pairs_val is not None and seq_len > 0:
                cand_cov_val = round(valid_pairs_val / seq_len, 4)

            # 5. Overall Mock Aggregation
            mock_flags = [is_mock_cand, sol_mock, tmprot_mock, plddt_mock, tm_mock]
            if any(m is True for m in mock_flags):
                overall_mock = True
            elif all(m is False for m in mock_flags if m is not None) and any(m is not None for m in mock_flags):
                overall_mock = False
            else:
                overall_mock = None

            # 6. Profile C Eligibility Evaluation
            if cand_is_eligible is not None:
                is_eligible = bool(cand_is_eligible)
                is_prov_verified = bool(cand_is_prov) if cand_is_prov is not None else is_eligible
                exclusion_code = str(cand_excl_code) if (cand_excl_code and not is_eligible) else ("null" if is_eligible else "INELIGIBLE")
            else:
                has_biophysical = (
                    sol_num is not None
                    and tmprot_num is not None
                    and sol_status == "predicted"
                    and tmprot_status == "predicted"
                )
                has_structural = (
                    pred_id_val is not None
                    and cand_pdb_sha_val is not None
                    and plddt_num is not None
                    and eval_id_val is not None
                    and tm_num is not None
                    and valid_pairs_val is not None
                    and aln_cov_val is not None
                    and float(aln_cov_val) >= (cov_val or DEFAULT_MIN_ALIGNMENT_COVERAGE)
                    and cand_cov_val is not None
                    and float(cand_cov_val) >= (cov_val or DEFAULT_MIN_ALIGNMENT_COVERAGE)
                    and ver_id_val is not None
                    and ev_level_val is not None
                    and arch_id_val is not None
                    and arch_sha_val is not None
                    and (is_prov_verified is True or is_struct_eligible is True)
                )
                is_not_mock = (overall_mock is False)

                if has_biophysical and has_structural and is_not_mock:
                    is_eligible = True
                    is_prov_verified = True
                    exclusion_code = "null"
                else:
                    is_eligible = False
                    if is_prov_verified is None:
                        is_prov_verified = False
                    if not has_biophysical:
                        exclusion_code = "INCOMPLETE_BIOPHYSICAL_EVIDENCE"
                    elif not has_structural:
                        exclusion_code = struct_exclusion_code or "INCOMPLETE_STRUCTURAL_EVIDENCE"
                    elif not is_not_mock:
                        exclusion_code = "MOCK_QUARANTINE"
                    else:
                        exclusion_code = "INELIGIBLE"

            # Validate mandatory evidence when candidate is claimed eligible
            if is_eligible:
                missing = []
                if sol_num is None:
                    missing.append("solubility")
                if sol_status != "predicted":
                    missing.append(f"solubility_status must be 'predicted' (got {sol_status!r})")
                if tmprot_num is None:
                    missing.append("melting_temperature")
                if tmprot_status != "predicted":
                    missing.append(f"melting_temperature_status must be 'predicted' (got {tmprot_status!r})")
                if not pred_id_val:
                    missing.append("prediction_id")
                if not cand_pdb_sha_val:
                    missing.append("candidate_pdb_sha256")
                if plddt_num is None:
                    missing.append("mean_plddt")
                if not eval_id_val:
                    missing.append("evaluation_id")
                if tm_num is None:
                    missing.append("fixed_alignment_tm_score")
                if valid_pairs_val is None:
                    missing.append("valid_coordinate_pair_count")
                if aln_cov_val is None:
                    missing.append("alignment_coverage")
                elif cov_val is not None and float(aln_cov_val) < cov_val:
                    missing.append(f"alignment_coverage ({aln_cov_val}) below minimum threshold ({cov_val})")
                if cand_cov_val is None:
                    missing.append("candidate_alignment_coverage")
                elif cov_val is not None and float(cand_cov_val) < cov_val:
                    missing.append(f"candidate_alignment_coverage ({cand_cov_val}) below minimum threshold ({cov_val})")
                if not ver_id_val:
                    missing.append("candidate_verification_id")
                if not ev_level_val:
                    missing.append("evidence_level")
                clean_cand_arch_id = str(arch_id_val).strip() if arch_id_val is not None else ""
                if not clean_cand_arch_id:
                    missing.append("archive_id")
                clean_cand_arch_sha = str(arch_sha_val).strip() if arch_sha_val is not None else ""
                if (
                    not clean_cand_arch_sha
                    or len(clean_cand_arch_sha) != 64
                    or any(c not in "0123456789abcdef" for c in clean_cand_arch_sha)
                ):
                    missing.append("archive_sha256 (must be valid 64-character lowercase hex)")
                if not is_prov_verified:
                    missing.append("is_provenance_verified must be True")
                if overall_mock is not False:
                    missing.append(f"is_mock must be explicitly False (got {overall_mock!r})")
                if missing:
                    raise ValueError(
                        f"Candidate '{cid}' is classified eligible for Profile C ranking but missing mandatory combined evidence: {', '.join(missing)}"
                    )

            # 7. Canonical string formatting for candidate entry
            elig_str = "true" if is_eligible else "false"
            prov_str = "true" if is_prov_verified else "false"
            excl_str = str(exclusion_code).strip() if (exclusion_code and exclusion_code != "null") else "null"

            sol_val_str = _format_exact_float(sol_num, "solubility") if sol_num is not None else "null"
            sol_status_str = str(sol_status).strip().lower() if sol_status else "missing"
            sol_pred_id_str = str(sol_pred_id).strip() if sol_pred_id else "null"
            sol_mock_str = "true" if sol_mock is True else ("false" if sol_mock is False else "null")

            tmprot_val_str = _format_exact_float(tmprot_num, "melting_temperature") if tmprot_num is not None else "null"
            tmprot_status_str = str(tmprot_status).strip().lower() if tmprot_status else "missing"
            tmprot_pred_id_str = str(tmprot_pred_id).strip() if tmprot_pred_id else "null"
            tmprot_mock_str = "true" if tmprot_mock is True else ("false" if tmprot_mock is False else "null")

            plddt_val_str = _format_exact_float(plddt_num, "mean_plddt") if plddt_num is not None else "null"
            plddt_status_str = str(plddt_status).strip().lower() if plddt_status else "missing"
            pred_id_str = str(pred_id_val).strip() if pred_id_val else "null"
            cand_pdb_sha_str = str(cand_pdb_sha_val).strip().lower() if cand_pdb_sha_val else "null"
            plddt_mock_str = "true" if plddt_mock is True else ("false" if plddt_mock is False else "null")

            tm_val_str = _format_exact_float(tm_num, "fixed_alignment_tm_score") if tm_num is not None else "null"
            tm_status_str = str(tm_status).strip().lower() if tm_status else "missing"
            eval_id_str = str(eval_id_val).strip() if eval_id_val else "null"
            pairs_str = str(int(valid_pairs_val)) if valid_pairs_val is not None else "null"
            aln_cov_str = _format_exact_float(aln_cov_val, "alignment_coverage") if aln_cov_val is not None else "null"
            cand_cov_str = _format_exact_float(cand_cov_val, "candidate_alignment_coverage") if cand_cov_val is not None else "null"
            tm_mock_str = "true" if tm_mock is True else ("false" if tm_mock is False else "null")

            ver_id_str = str(ver_id_val).strip() if ver_id_val else "null"
            ev_level_str = str(ev_level_val).strip().lower() if ev_level_val else "null"
            arch_id_str = str(arch_id_val).strip() if (arch_id_val and str(arch_id_val).strip()) else "null"
            arch_sha_str = str(arch_sha_val).strip().lower() if (arch_sha_val and str(arch_sha_val).strip()) else "null"

            if overall_mock is True:
                overall_mock_str = "true"
            elif overall_mock is False:
                overall_mock_str = "false"
            else:
                overall_mock_str = "null"

            clean_models = sorted(list({str(m).strip() for m in models if str(m).strip()}))
            models_str = ",".join(clean_models) if clean_models else "null"
            clean_agg_ids = sorted(list({str(a).strip() for a in agg_ids if str(a).strip()}))
            agg_str = ",".join(clean_agg_ids) if clean_agg_ids else "null"

            entry = (
                f"{canonical_cid}|{cid}|{seq_sha}|{seq_len}|{elig_str}|{prov_str}|{excl_str}|"
                f"{sol_val_str}|{sol_status_str}|{sol_pred_id_str}|{sol_mock_str}|"
                f"{tmprot_val_str}|{tmprot_status_str}|{tmprot_pred_id_str}|{tmprot_mock_str}|"
                f"{plddt_val_str}|{plddt_status_str}|{pred_id_str}|{cand_pdb_sha_str}|{plddt_mock_str}|"
                f"{tm_val_str}|{tm_status_str}|{eval_id_str}|{pairs_str}|{aln_cov_str}|{cand_cov_str}|{tm_mock_str}|"
                f"{ver_id_str}|{ev_level_str}|{arch_id_str}|{arch_sha_str}|"
                f"{overall_mock_str}|{models_str}|{agg_str}"
            )
            entries.append(entry)

        entries.sort()
        payload = f"{header}\n" + "\n".join(entries)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


    @staticmethod
    def _validate_generation_id(generation_id: str) -> str:
        """Sanitizes and validates input generation_id against invalid characters and path traversal."""
        if not isinstance(generation_id, str):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"generation_id must be a string, got {type(generation_id).__name__}.",
            )
        clean = generation_id.strip()
        if not clean:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="generation_id cannot be empty or whitespace.",
            )
        if any(c in clean for c in "/\\..\x00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid generation_id characters.",
            )
        return clean

    @staticmethod
    def _resolve_authoritative_target_from_generation(
        gen_resp: Any,
        gen_model: Optional[Any] = None,
    ) -> Tuple[Optional[str], Optional[str], Optional[int]]:
        """
        Authoritatively resolves (target_structure_id, target_chain_id, target_chain_length)
        exclusively from generation metadata and prompt_source.
        """
        target_structure_id = None
        target_chain_id = None
        target_chain_length = None

        if gen_resp:
            target_structure_id = getattr(gen_resp, "structure_id", None)
            target_chain_id = getattr(gen_resp, "selected_chain", None)
            target_chain_length = getattr(gen_resp, "target_sequence_length", None)

        if gen_model and getattr(gen_model, "prompt_source", None) and ":" in gen_model.prompt_source:
            parts = gen_model.prompt_source.split(":")
            if len(parts) >= 2:
                s_id, c_id = parts[0].strip(), parts[1].strip()
                if not target_structure_id and s_id:
                    target_structure_id = s_id
                if not target_chain_id and c_id:
                    target_chain_id = c_id

        return (
            target_structure_id.strip() if target_structure_id else None,
            target_chain_id.strip() if target_chain_id else None,
            target_chain_length if (target_chain_length and target_chain_length > 0) else None,
        )

    def rank_and_persist_generation(
        self,
        generation_id: str,
        profile_id: str = "profile_a_biophysical",
        allow_mock: bool = False,
        require_complete_provenance: bool = True,
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
        target_chain_length: Optional[int] = None,
        min_alignment_coverage: float = DEFAULT_MIN_ALIGNMENT_COVERAGE,
    ) -> ParetoRankingResponse:
        """
        Loads generation candidates and property predictions from persistence, executes
        Pareto ranking under the requested profile, atomically persists the ranking run
        and candidate-level results to SQLite, and returns the persisted response.
        """
        clean_gen_id = self._validate_generation_id(generation_id)

        # 1. Profile Validation
        if profile_id not in self.profiles:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unsupported objective profile '{profile_id}'. Supported: {list(self.profiles.keys())}",
            )

        profile = self.profiles[profile_id]
        if not profile.is_production_ready:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Profile '{profile_id}' is not approved for production ranking (is_production_ready=False). "
                    "Multi-objective Pareto ranking under Profiles B and C requires completion of Phase 1 implementation stages."
                ),
            )

        # 2. Retrieve generation
        from backend.services.generation_service import generation_service
        from backend.services.property_service import property_service

        gen_resp = generation_service.get_generation(clean_gen_id)

        # 2b. Authoritative Target Resolution and Target Substitution Protection
        auth_tid, auth_tchain, auth_tlen = self._resolve_authoritative_target_from_generation(gen_resp)

        if target_structure_id is not None:
            clean_tgt_id = str(target_structure_id).strip()
            if auth_tid is not None and clean_tgt_id != auth_tid:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"Target structure mismatch: Requested target structure '{clean_tgt_id}' does not match "
                        f"authoritative generation target structure '{auth_tid}'. "
                        "Target substitution is strictly prohibited."
                    ),
                )

        if target_chain_id is not None:
            clean_tgt_chain = str(target_chain_id).strip()
            if auth_tchain is not None and clean_tgt_chain != auth_tchain:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"Target chain mismatch: Requested target chain '{clean_tgt_chain}' does not match "
                        f"authoritative generation target chain '{auth_tchain}'. "
                        "Target substitution is strictly prohibited."
                    ),
                )

        effective_target_structure_id = auth_tid or (str(target_structure_id).strip() if target_structure_id else None)
        effective_target_chain_id = auth_tchain or (str(target_chain_id).strip() if target_chain_id else None)
        effective_target_chain_length = auth_tlen or target_chain_length

        # 3. Retrieve property prediction statuses
        prop_resp = property_service.get_generation_property_status(clean_gen_id)
        prop_dict = {item.candidate_id: item for item in prop_resp.items}

        # 3b. Retrieve structural metrics if required by the profile
        needs_structural = any(
            obj.name in ("mean_plddt", "fixed_alignment_tm_score")
            for obj in profile.objectives
        )
        structural_dict = None
        if needs_structural:
            if not effective_target_structure_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"MISSING_TARGET_STRUCTURE: Unable to authoritatively resolve target structure for generation '{clean_gen_id}'.",
                )
            if not effective_target_chain_id:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"MISSING_TARGET_CHAIN: Unable to authoritatively resolve target chain for generation '{clean_gen_id}'.",
                )

            # Resolve target chain length from structure_service if still None
            if effective_target_chain_length is None and effective_target_structure_id is not None:
                try:
                    from backend.services.structure_service import structure_service
                    chain_disc = structure_service.get_structure_chains(effective_target_structure_id)
                    chains_list = chain_disc.chains if hasattr(chain_disc, "chains") else chain_disc
                    for c in chains_list:
                        if effective_target_chain_id is None or c.chain_id == effective_target_chain_id:
                            effective_target_chain_length = c.num_residues or c.sequence_length
                            break
                except Exception as e:
                    logger.warning(f"Could not resolve target chain length: {e}")

            from backend.services.structural_metric_extractor import structural_metric_extractor

            with session_scope(self._session_factory) as session:
                cand_lens = {c.candidate_id: len(c.sequence.strip()) for c in gen_resp.candidates if getattr(c, "sequence", None)}
                structural_dict = structural_metric_extractor.extract_for_generation(
                    session=session,
                    generation_id=clean_gen_id,
                    candidate_ids=[c.candidate_id for c in gen_resp.candidates],
                    target_structure_id=effective_target_structure_id,
                    target_chain_id=effective_target_chain_id,
                    target_chain_length=effective_target_chain_length,
                    candidate_sequence_lengths=cand_lens,
                    min_alignment_coverage=min_alignment_coverage,
                    verify_provenance=require_complete_provenance,
                )

        # 4. Construct ranking candidate inputs
        ranking_inputs = self.from_candidate_records(
            candidates=gen_resp.candidates,
            property_results=prop_dict,
            generation_id=clean_gen_id,
            structural_results=structural_dict,
        )

        # Enforce candidate-level structural trust boundary on production ranking persistence (DEF-4A-04)
        if needs_structural and require_complete_provenance:
            for r_in in ranking_inputs:
                if not getattr(r_in, "is_service_extracted", False) and not allow_mock:
                    diag_reasons: List[str] = []
                    if r_in.fixed_alignment_tm_score and r_in.fixed_alignment_tm_score.error_message:
                        diag_reasons.append(r_in.fixed_alignment_tm_score.error_message)
                    if r_in.mean_plddt and r_in.mean_plddt.error_message:
                        diag_reasons.append(r_in.mean_plddt.error_message)

                    unique_diags = list(dict.fromkeys(diag_reasons))
                    if unique_diags:
                        diag_str = "; ".join(unique_diags)
                        if "UNVERIFIED_STRUCTURAL_PROVENANCE" in diag_str:
                            quarantine_reason = diag_str
                        else:
                            quarantine_reason = f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag_str}"
                    else:
                        quarantine_reason = (
                            "UNVERIFIED_STRUCTURAL_PROVENANCE: Candidate lacks verified database-backed "
                            "structural provenance extraction."
                        )

                    # Quarantine mean_plddt
                    prev_plddt = r_in.mean_plddt
                    plddt_prov = dict(getattr(prev_plddt, "provenance", {}) or {})
                    plddt_prov["is_verified"] = False
                    plddt_prov["evidence_level"] = "unverified"
                    plddt_prov["is_service_extracted"] = False

                    r_in.mean_plddt = PredictionValueInput(
                        raw_score=None,
                        status="missing",
                        predictor_name="esmfold",
                        predictor_version=getattr(prev_plddt, "predictor_version", "v1") if prev_plddt else "v1",
                        error_message=quarantine_reason,
                        is_mock=getattr(prev_plddt, "is_mock", None) if prev_plddt else None,
                        provenance=plddt_prov,
                    )

                    # Quarantine fixed_alignment_tm_score, preserving finite valid score if present (DEF-4A-03)
                    prev_tm = r_in.fixed_alignment_tm_score
                    raw_tm_score = None
                    if prev_tm and prev_tm.raw_score is not None:
                        try:
                            f_val = float(prev_tm.raw_score)
                            if not math.isnan(f_val) and not math.isinf(f_val) and 0.0 <= f_val <= 1.0:
                                raw_tm_score = f_val
                        except (ValueError, TypeError):
                            raw_tm_score = None

                    tm_prov = dict(getattr(prev_tm, "provenance", {}) or {})
                    tm_prov["is_verified"] = False
                    tm_prov["evidence_level"] = "unverified"
                    tm_prov["is_service_extracted"] = False

                    r_in.fixed_alignment_tm_score = PredictionValueInput(
                        raw_score=raw_tm_score,
                        status="skipped" if raw_tm_score is not None else "missing",
                        predictor_name="fixed_alignment_tm_score",
                        error_message=quarantine_reason,
                        skip_reason=quarantine_reason if raw_tm_score is not None else None,
                        is_mock=getattr(prev_tm, "is_mock", None) if prev_tm else None,
                        provenance=tm_prov,
                    )
                    r_in.is_service_extracted = False

        # 5. Execute ranking cohort
        req = ParetoRankingRequest(
            generation_id=clean_gen_id,
            profile_id=profile_id,
            candidates=ranking_inputs,
            allow_mock=allow_mock,
            require_complete_provenance=require_complete_provenance,
        )
        ranking_resp = self.rank_cohort(req)

        # Compute deterministic cohort fingerprint
        if profile_id == STRUCTURAL_PROFILE_B.profile_id:
            try:
                cohort_fingerprint = self.compute_structural_cohort_fingerprint(
                    generation_id=clean_gen_id,
                    candidates=gen_resp.candidates,
                    target_structure_id=effective_target_structure_id,
                    target_chain_id=effective_target_chain_id,
                    min_alignment_coverage=min_alignment_coverage,
                    structural_results=structural_dict,
                )
            except ValueError as ve:
                logger.warning(
                    "Structural cohort fingerprint computation failed for generation '%s': %s. "
                    "Falling back to unanchored fingerprint (eligible candidates: %d).",
                    clean_gen_id,
                    ve,
                    ranking_resp.eligible_candidates_count,
                )
                base_fp = self.compute_cohort_fingerprint(clean_gen_id, gen_resp.candidates)
                cohort_fingerprint = f"profile_b_structural:unanchored:{base_fp}"
        elif profile_id == COMBINED_PROFILE_C.profile_id:
            try:
                with session_scope(self._session_factory) as session:
                    canon_prop_dict = self._normalize_property_results_for_combined_fingerprint(
                        session=session,
                        candidates=gen_resp.candidates,
                        property_results=prop_dict,
                        include_prediction_ids=True,
                    )
                cohort_fingerprint = self.compute_combined_cohort_fingerprint(
                    generation_id=clean_gen_id,
                    candidates=gen_resp.candidates,
                    target_structure_id=effective_target_structure_id,
                    target_chain_id=effective_target_chain_id,
                    min_alignment_coverage=min_alignment_coverage,
                    structural_results=structural_dict,
                    property_results=canon_prop_dict,
                )
            except ValueError as ve:
                logger.warning(
                    "Combined cohort fingerprint computation failed for generation '%s': %s. "
                    "Falling back to unanchored fingerprint (eligible candidates: %d).",
                    clean_gen_id,
                    ve,
                    ranking_resp.eligible_candidates_count,
                )
                base_fp = self.compute_cohort_fingerprint(clean_gen_id, gen_resp.candidates)
                cohort_fingerprint = f"profile_c_combined:unanchored:{base_fp}"
        else:
            cohort_fingerprint = self.compute_cohort_fingerprint(clean_gen_id, gen_resp.candidates)

        # 6. Atomic persistence of ranking run and all candidate results
        ranking_run_id = f"rr_{uuid.uuid4().hex[:16]}"
        run_status = "completed" if ranking_resp.eligible_candidates_count > 0 else (
            "no_eligible_candidates" if ranking_resp.total_input_candidates > 0 else "completed"
        )
        with session_scope(self._session_factory) as session:
            ranking_repo = RankingRepository(session)
            cand_repo = CandidateRepository(session)

            # Persist run record with full execution metadata
            front_counts_str = {str(k): v for k, v in ranking_resp.front_counts.items()}
            exec_meta: Dict[str, Any] = {
                "generation_id": clean_gen_id,
                "profile_id": profile_id,
                "allow_mock": allow_mock,
                "require_complete_provenance": require_complete_provenance,
                "ranked_at": ranking_resp.ranked_at,
                "cohort_fingerprint": cohort_fingerprint,
            }
            if needs_structural:
                exec_meta["target_structure_id"] = effective_target_structure_id
                exec_meta["target_chain_id"] = effective_target_chain_id
                exec_meta["target_chain_length"] = effective_target_chain_length
                exec_meta["min_alignment_coverage"] = min_alignment_coverage

            ranking_repo.create_run(
                ranking_run_id=ranking_run_id,
                generation_id=clean_gen_id,
                profile_id=ranking_resp.profile_id,
                profile_name=ranking_resp.profile_name,
                algorithm_version="deb_fast_non_dominated_sort_v1",
                cohort_fingerprint=cohort_fingerprint,
                status=run_status,
                total_candidates=ranking_resp.total_input_candidates,
                unique_sequences=ranking_resp.unique_sequences_count,
                eligible_candidates=ranking_resp.eligible_candidates_count,
                ineligible_candidates=ranking_resp.ineligible_candidates_count,
                total_fronts=ranking_resp.total_fronts,
                front_counts=front_counts_str,
                allow_mock=allow_mock,
                warnings=ranking_resp.warnings,
                execution_metadata=exec_meta,
            )

            # Persist candidate-level results
            for cand_out in ranking_resp.candidates:
                # Resolve canonical candidate ID for foreign key constraint
                canonical_cid = f"cand_{cand_out.sequence_sha256}"
                resolved_cand = cand_repo.get_by_id(canonical_cid)
                if resolved_cand is None:
                    resolved_cand = cand_repo.get_by_id(cand_out.candidate_id)

                db_cand_id = resolved_cand.candidate_id if resolved_cand is not None else canonical_cid

                # Ensure candidate exists in candidates table
                if resolved_cand is None:
                    resolved_cand = CandidateModel(
                        candidate_id=db_cand_id,
                        sequence_sha256=cand_out.sequence_sha256,
                        sequence_text=cand_out.sequence,
                        sequence_length=cand_out.sequence_length,
                    )
                    session.add(resolved_cand)
                    session.flush()

                res_id = f"cr_{uuid.uuid4().hex[:16]}"
                sol_val = cand_out.raw_objectives.get("solubility")
                tm_val = cand_out.raw_objectives.get("melting_temperature")

                prov_snap = {
                    "source_models": cand_out.source_models,
                    "occurrences": [occ.model_dump() for occ in cand_out.occurrences],
                    "raw_objectives": cand_out.raw_objectives,
                    "provenance_details": {
                        k: v.model_dump() for k, v in cand_out.provenance_details.items()
                    },
                }

                ranking_repo.add_candidate_result(
                    ranking_result_id=res_id,
                    ranking_run_id=ranking_run_id,
                    generation_id=clean_gen_id,
                    candidate_id=db_cand_id,
                    sequence_sha256=cand_out.sequence_sha256,
                    sequence_length=cand_out.sequence_length,
                    pareto_rank=cand_out.pareto_rank,
                    pareto_status=cand_out.pareto_status,
                    eligibility_status=cand_out.eligibility_status,
                    exclusion_reason=cand_out.exclusion_reason,
                    solubility_score=sol_val,
                    melting_temperature_score=tm_val,
                    raw_objectives=cand_out.raw_objectives,
                    missing_objectives=cand_out.missing_objectives,
                    occurrence_count=cand_out.occurrence_count,
                    is_duplicate=cand_out.is_duplicate,
                    aggregated_candidate_ids=cand_out.aggregated_candidate_ids,
                    source_models=cand_out.source_models,
                    is_mock=cand_out.is_mock,
                    provenance_snapshot=prov_snap,
                )

        ranking_resp.ranking_run_id = ranking_run_id
        ranking_resp.status = run_status
        ranking_resp.allow_mock = allow_mock
        ranking_resp.require_complete_provenance = require_complete_provenance
        ranking_resp.cohort_fingerprint = cohort_fingerprint
        ranking_resp.staleness_status = "current"
        ranking_resp.execution_metadata = exec_meta
        return ranking_resp

    def get_latest_ranking_for_generation(
        self,
        generation_id: str,
        profile_id: Optional[str] = None,
    ) -> ParetoRankingResponse:
        """
        Retrieves the latest persisted ranking run for a generation without re-executing ranking,
        optionally filtered by objective profile.
        
        Evaluates whether:
        1. Historical run lacks a cohort fingerprint ('unknown' staleness).
        2. Candidate cohort membership has changed ('stale').
        3. Newer property predictions or structural evidence have been stored since ranking ('stale').
        """
        clean_gen_id = self._validate_generation_id(generation_id)

        clean_pid: Optional[str] = None
        if profile_id is not None:
            if not isinstance(profile_id, str):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"profile_id must be a string, got {type(profile_id).__name__}.",
                )
            clean_pid = profile_id.strip()
            if not clean_pid or clean_pid not in self.profiles:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Unsupported objective profile '{profile_id}'. Supported: {list(self.profiles.keys())}",
                )

        # 1. Verify generation exists
        from backend.services.generation_service import generation_service

        gen_resp = generation_service.get_generation(clean_gen_id)

        # 2. Query latest ranking run
        with session_scope(self._session_factory) as session:
            ranking_repo = RankingRepository(session)
            latest_run = ranking_repo.get_latest_run_for_generation(clean_gen_id, profile_id=clean_pid)
            if latest_run is None:
                if clean_pid:
                    detail = f"No ranking run found for generation '{clean_gen_id}' under profile '{clean_pid}'."
                else:
                    detail = f"No ranking run found for generation '{clean_gen_id}'."
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=detail,
                )

            # 3. Staleness Evaluation
            is_stale = False
            stale_reason = None
            staleness_status: StalenessStatus = "current"

            if latest_run.cohort_fingerprint is None:
                staleness_status = "unknown"
                is_stale = False
                stale_reason = (
                    "Historical ranking run lacks a cohort fingerprint. "
                    "Staleness relative to current generation candidate membership cannot be verified."
                )
            elif latest_run.profile_id == STRUCTURAL_PROFILE_B.profile_id:
                run_created_utc = _to_utc(latest_run.created_at)

                from backend.persistence.models.structural_provenance import (
                    StructuralBatchArchiveHistoryModel,
                    StructuralCandidateVerificationModel,
                )
                from backend.persistence.models.structure import StructurePredictionModel
                from backend.persistence.models.structural_evaluation import StructuralEvaluationModel

                cand_ids = [c.candidate_id for c in gen_resp.candidates]
                all_check_cids = set(cand_ids)
                for c in gen_resp.candidates:
                    if c.sequence:
                        s_clean = c.sequence.strip().upper()
                        s_sha = hashlib.sha256(s_clean.encode("utf-8")).hexdigest()
                        all_check_cids.add(f"cand_{s_sha}")

                # 1. Check archive re-anchoring history for archives referenced by candidates
                ref_arch_stmt = select(StructuralCandidateVerificationModel.archive_id).where(
                    StructuralCandidateVerificationModel.generation_id == clean_gen_id,
                    StructuralCandidateVerificationModel.candidate_id.in_(list(all_check_cids)),
                )
                referenced_archive_ids = set(session.scalars(ref_arch_stmt).all())

                if referenced_archive_ids:
                    hist_stmt = (
                        select(StructuralBatchArchiveHistoryModel)
                        .where(
                            StructuralBatchArchiveHistoryModel.generation_id == clean_gen_id,
                            StructuralBatchArchiveHistoryModel.archive_id.in_(list(referenced_archive_ids)),
                        )
                        .order_by(
                            StructuralBatchArchiveHistoryModel.reanchored_at.desc(),
                            StructuralBatchArchiveHistoryModel.history_id.desc(),
                        )
                    )
                    reanchors = list(session.scalars(hist_stmt).all())
                    for hist in reanchors:
                        h_utc = _to_utc(hist.reanchored_at)
                        if h_utc and run_created_utc and h_utc > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Structural batch archive '{hist.archive_id}' was re-anchored at {h_utc.isoformat()} "
                                f"after ranking execution at {run_created_utc.isoformat()}. "
                                "Re-run ranking to incorporate updated archive evidence."
                            )
                            break

                if not is_stale:
                    # 2. Check for newer structural records

                    # Check StructurePredictionModel
                    preds_stmt = select(StructurePredictionModel).where(
                        StructurePredictionModel.candidate_id.in_(list(all_check_cids))
                    )
                    for p in session.scalars(preds_stmt).all():
                        p_time = max(
                            [t for t in (_to_utc(p.created_at), _to_utc(p.completed_at)) if t is not None],
                            default=None,
                        )
                        if p_time and run_created_utc and p_time > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Newer structure predictions were persisted after this ranking execution "
                                f"(prediction update at {p_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                "Re-run ranking to incorporate updated structural values."
                            )
                            break

                if not is_stale:
                    # Check StructuralEvaluationModel
                    evals_stmt = select(StructuralEvaluationModel).where(
                        StructuralEvaluationModel.candidate_id.in_(list(all_check_cids))
                    )
                    for e in session.scalars(evals_stmt).all():
                        e_time = _to_utc(getattr(e, "created_at", None))
                        if e_time and run_created_utc and e_time > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Newer structural evaluations were persisted after this ranking execution "
                                f"(evaluation update at {e_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                "Re-run ranking to incorporate updated structural evaluations."
                            )
                            break

                if not is_stale:
                    # Check StructuralCandidateVerificationModel
                    scv_stmt = select(StructuralCandidateVerificationModel).where(
                        StructuralCandidateVerificationModel.generation_id == clean_gen_id,
                        StructuralCandidateVerificationModel.candidate_id.in_(list(all_check_cids)),
                    )
                    for scv in session.scalars(scv_stmt).all():
                        scv_time = max(
                            [t for t in (_to_utc(scv.created_at), _to_utc(scv.verified_at)) if t is not None],
                            default=None,
                        )
                        if scv_time and run_created_utc and scv_time > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Newer structural candidate verifications were persisted after this ranking execution "
                                f"(verification update at {scv_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                "Re-run ranking to incorporate updated provenance verification."
                            )
                            break

                if not is_stale:
                    # 3. Exact structural cohort fingerprint reconstruction
                    try:
                        hist_meta = latest_run.execution_metadata if isinstance(latest_run.execution_metadata, dict) else {}
                        hist_min_cov: Optional[float] = None
                        if "min_alignment_coverage" in hist_meta:
                            try:
                                hist_min_cov = float(hist_meta["min_alignment_coverage"])
                            except (ValueError, TypeError):
                                hist_min_cov = None

                        auth_tid, auth_tchain, auth_tlen = self._resolve_authoritative_target_from_generation(gen_resp)
                        if (not auth_tlen or auth_tlen <= 0) and hist_meta.get("target_chain_length"):
                            try:
                                auth_tlen = int(hist_meta["target_chain_length"])
                            except (ValueError, TypeError):
                                pass

                        cand_lens = {c.candidate_id: len(c.sequence.strip()) for c in gen_resp.candidates if getattr(c, "sequence", None)}
                        from backend.services.structural_metric_extractor import structural_metric_extractor
                        curr_struct_dict = structural_metric_extractor.extract_for_generation(
                            session=session,
                            generation_id=clean_gen_id,
                            candidate_ids=cand_ids,
                            target_structure_id=auth_tid,
                            target_chain_id=auth_tchain,
                            target_chain_length=auth_tlen,
                            candidate_sequence_lengths=cand_lens,
                            min_alignment_coverage=hist_min_cov,
                            verify_provenance=True,
                        )
                        try:
                            curr_struct_fp = self.compute_structural_cohort_fingerprint(
                                generation_id=clean_gen_id,
                                candidates=gen_resp.candidates,
                                target_structure_id=auth_tid,
                                target_chain_id=auth_tchain,
                                min_alignment_coverage=hist_min_cov,
                                structural_results=curr_struct_dict,
                            )
                        except ValueError as ve:
                            if latest_run.cohort_fingerprint.startswith("profile_b_structural:unanchored:"):
                                base_fp = self.compute_cohort_fingerprint(clean_gen_id, gen_resp.candidates)
                                curr_struct_fp = f"profile_b_structural:unanchored:{base_fp}"
                            else:
                                raise
                        if latest_run.cohort_fingerprint != curr_struct_fp:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                "Structural cohort evidence, metrics, or target configuration have changed "
                                f"since ranking execution (run fingerprint '{latest_run.cohort_fingerprint[:12]}...' != "
                                f"current '{curr_struct_fp[:12]}...'). "
                                "Re-run ranking to incorporate updated structural metrics and provenance."
                            )
                        else:
                            is_stale = False
                            staleness_status = "current"
                    except Exception as exc:
                        is_stale = True
                        staleness_status = "stale"
                        stale_reason = (
                            f"Failed to reconstruct structural cohort fingerprint for staleness verification: {exc}. "
                            "Marking ranking run as stale (fail-closed)."
                        )
            elif latest_run.profile_id == COMBINED_PROFILE_C.profile_id:
                # Profile C (combined biophysical + structural) staleness evaluation
                run_created_utc = _to_utc(latest_run.created_at)

                from backend.persistence.models.structural_provenance import (
                    StructuralBatchArchiveHistoryModel,
                    StructuralCandidateVerificationModel,
                )
                from backend.persistence.models.structure import StructurePredictionModel
                from backend.persistence.models.structural_evaluation import StructuralEvaluationModel

                cand_ids = [c.candidate_id for c in gen_resp.candidates]
                all_check_cids = set(cand_ids)
                for c in gen_resp.candidates:
                    if c.sequence:
                        s_clean = c.sequence.strip().upper()
                        s_sha = hashlib.sha256(s_clean.encode("utf-8")).hexdigest()
                        all_check_cids.add(f"cand_{s_sha}")

                # 1. Check archive re-anchoring history for archives referenced by candidates
                ref_arch_stmt = select(StructuralCandidateVerificationModel.archive_id).where(
                    StructuralCandidateVerificationModel.generation_id == clean_gen_id,
                    StructuralCandidateVerificationModel.candidate_id.in_(list(all_check_cids)),
                )
                referenced_archive_ids = set(session.scalars(ref_arch_stmt).all())

                if referenced_archive_ids:
                    hist_stmt = (
                        select(StructuralBatchArchiveHistoryModel)
                        .where(
                            StructuralBatchArchiveHistoryModel.generation_id == clean_gen_id,
                            StructuralBatchArchiveHistoryModel.archive_id.in_(list(referenced_archive_ids)),
                        )
                        .order_by(
                            StructuralBatchArchiveHistoryModel.reanchored_at.desc(),
                            StructuralBatchArchiveHistoryModel.history_id.desc(),
                        )
                    )
                    reanchors = list(session.scalars(hist_stmt).all())
                    for hist in reanchors:
                        h_utc = _to_utc(hist.reanchored_at)
                        if h_utc and run_created_utc and h_utc > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Structural batch archive '{hist.archive_id}' was re-anchored at {h_utc.isoformat()} "
                                f"after ranking execution at {run_created_utc.isoformat()}. "
                                "Re-run ranking to incorporate updated archive evidence."
                            )
                            break

                if not is_stale:
                    # 2. Check for newer structural records (predictions, evaluations, verifications)
                    preds_stmt = select(StructurePredictionModel).where(
                        StructurePredictionModel.candidate_id.in_(list(all_check_cids))
                    )
                    for p in session.scalars(preds_stmt).all():
                        p_time = max(
                            [t for t in (_to_utc(p.created_at), _to_utc(p.completed_at)) if t is not None],
                            default=None,
                        )
                        if p_time and run_created_utc and p_time > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Newer structure predictions were persisted after this ranking execution "
                                f"(prediction update at {p_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                "Re-run ranking to incorporate updated structural values."
                            )
                            break

                if not is_stale:
                    evals_stmt = select(StructuralEvaluationModel).where(
                        StructuralEvaluationModel.candidate_id.in_(list(all_check_cids))
                    )
                    for e in session.scalars(evals_stmt).all():
                        e_time = _to_utc(getattr(e, "created_at", None))
                        if e_time and run_created_utc and e_time > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Newer structural evaluations were persisted after this ranking execution "
                                f"(evaluation update at {e_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                "Re-run ranking to incorporate updated structural evaluations."
                            )
                            break

                if not is_stale:
                    scv_stmt = select(StructuralCandidateVerificationModel).where(
                        StructuralCandidateVerificationModel.generation_id == clean_gen_id,
                        StructuralCandidateVerificationModel.candidate_id.in_(list(all_check_cids)),
                    )
                    for scv in session.scalars(scv_stmt).all():
                        scv_time = max(
                            [t for t in (_to_utc(scv.created_at), _to_utc(scv.verified_at)) if t is not None],
                            default=None,
                        )
                        if scv_time and run_created_utc and scv_time > run_created_utc:
                            is_stale = True
                            staleness_status = "stale"
                            stale_reason = (
                                f"Newer structural candidate verifications were persisted after this ranking execution "
                                f"(verification update at {scv_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                "Re-run ranking to incorporate updated provenance verification."
                            )
                            break

                if not is_stale:
                    # 3. Check for newer biophysical property predictions or in-place updates
                    prop_repo = PropertyPredictionRepository(session)
                    persisted_by_sha = {r.sequence_sha256: r for r in latest_run.results}
                    persisted_by_cid = {r.candidate_id: r for r in latest_run.results}

                    for cand in gen_resp.candidates:
                        seq_cleaned = cand.sequence.strip().upper() if cand.sequence else ""
                        seq_sha = hashlib.sha256(seq_cleaned.encode("utf-8")).hexdigest()
                        canonical_cid = f"cand_{seq_sha}"
                        candidate_ids_to_check = {cand.candidate_id, canonical_cid}

                        # Check timestamp staleness for property predictions
                        for cid_to_check in candidate_ids_to_check:
                            preds = prop_repo.list_history(cid_to_check)
                            for p in preds:
                                p_created_utc = _to_utc(p.created_at)
                                p_completed_utc = _to_utc(p.completed_at)
                                latest_p_time = max(
                                    [t for t in (p_created_utc, p_completed_utc) if t is not None],
                                    default=None,
                                )
                                if latest_p_time and run_created_utc and latest_p_time > run_created_utc:
                                    is_stale = True
                                    staleness_status = "stale"
                                    stale_reason = (
                                        f"Newer property predictions were persisted after this ranking execution "
                                        f"(property update at {latest_p_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                        "Re-run ranking to incorporate updated prediction values."
                                    )
                                    break
                            if is_stale:
                                break
                        if is_stale:
                            break

                        # Check objective value staleness (in-place updates to existing predictions)
                        persisted_res = persisted_by_sha.get(seq_sha) or persisted_by_cid.get(cand.candidate_id)
                        if persisted_res is not None:
                            for ptype in ("solubility", "thermostability"):
                                preds_type = []
                                for cid_to_check in candidate_ids_to_check:
                                    preds_type.extend(prop_repo.filter_by_type(cid_to_check, ptype))
                                if preds_type:
                                    preds_type.sort(
                                        key=lambda p: _to_utc(p.created_at) or datetime.min.replace(tzinfo=timezone.utc),
                                        reverse=True,
                                    )
                                    latest_p = preds_type[0]
                                    expected_val = (
                                        persisted_res.solubility_score
                                        if ptype == "solubility"
                                        else persisted_res.melting_temperature_score
                                    )
                                    if latest_p.status == "predicted" and latest_p.raw_score is not None:
                                        if expected_val is None or latest_p.raw_score != expected_val:
                                            is_stale = True
                                            staleness_status = "stale"
                                            stale_reason = (
                                                f"Property prediction value for objective '{ptype}' on candidate '{cand.candidate_id}' "
                                                f"was modified since ranking execution (persisted {expected_val} != current {latest_p.raw_score}). "
                                                "Re-run ranking to incorporate updated prediction values."
                                            )
                                            break
                                    elif latest_p.status != "predicted" and expected_val is not None:
                                        is_stale = True
                                        staleness_status = "stale"
                                        stale_reason = (
                                            f"Property prediction status for objective '{ptype}' on candidate '{cand.candidate_id}' "
                                            f"changed to '{latest_p.status}' since ranking execution. "
                                            "Re-run ranking to incorporate updated prediction values."
                                        )
                                        break
                        if is_stale:
                            break

                if not is_stale:
                    # 4. Exact combined cohort fingerprint reconstruction
                    try:
                        from backend.services.property_service import property_service
                        from backend.services.structural_metric_extractor import structural_metric_extractor
                        from backend.schemas.property import build_candidate_property_prediction

                        curr_prop_dict = {}
                        try:
                            curr_prop_resp = property_service.get_generation_property_status(clean_gen_id)
                            curr_prop_dict = {item.candidate_id: item for item in curr_prop_resp.items}
                        except Exception:
                            curr_prop_dict = {}

                        # Normalize property results cleanly without mutating cached objects
                        canon_prop_dict = self._normalize_property_results_for_combined_fingerprint(
                            session=session,
                            candidates=gen_resp.candidates,
                            property_results=curr_prop_dict,
                            include_prediction_ids=True,
                        )

                        hist_meta = latest_run.execution_metadata if isinstance(latest_run.execution_metadata, dict) else {}
                        hist_min_cov: Optional[float] = None
                        if "min_alignment_coverage" in hist_meta:
                            try:
                                hist_min_cov = float(hist_meta["min_alignment_coverage"])
                            except (ValueError, TypeError):
                                hist_min_cov = None

                        auth_tid, auth_tchain, auth_tlen = self._resolve_authoritative_target_from_generation(gen_resp)
                        if (not auth_tlen or auth_tlen <= 0) and hist_meta.get("target_chain_length"):
                            try:
                                auth_tlen = int(hist_meta["target_chain_length"])
                            except (ValueError, TypeError):
                                pass

                        cand_lens = {c.candidate_id: len(c.sequence.strip()) for c in gen_resp.candidates if getattr(c, "sequence", None)}
                        curr_struct_dict = structural_metric_extractor.extract_for_generation(
                            session=session,
                            generation_id=clean_gen_id,
                            candidate_ids=cand_ids,
                            target_structure_id=auth_tid,
                            target_chain_id=auth_tchain,
                            target_chain_length=auth_tlen,
                            candidate_sequence_lengths=cand_lens,
                            min_alignment_coverage=hist_min_cov,
                            verify_provenance=True,
                        )

                        try:
                            curr_combined_fp = self.compute_combined_cohort_fingerprint(
                                generation_id=clean_gen_id,
                                candidates=gen_resp.candidates,
                                target_structure_id=auth_tid,
                                target_chain_id=auth_tchain,
                                min_alignment_coverage=hist_min_cov,
                                structural_results=curr_struct_dict,
                                property_results=canon_prop_dict,
                            )
                        except ValueError as ve:
                            if latest_run.cohort_fingerprint.startswith("profile_c_combined:unanchored:"):
                                base_fp = self.compute_cohort_fingerprint(clean_gen_id, gen_resp.candidates)
                                curr_combined_fp = f"profile_c_combined:unanchored:{base_fp}"
                            else:
                                raise

                        if latest_run.cohort_fingerprint == curr_combined_fp:
                            is_stale = False
                            staleness_status = "current"
                        else:
                            # Stage 5B-4F-6D-4F-4: Historical Profile C Compatibility Guard
                            # Strictly restrict legacy un-augmented property fingerprint compatibility to:
                            # 1. Historical run ID 'rr_a6fe27dbbfa24f60'
                            # 2. Generation 'gen_4cb21ac2da85'
                            # 3. Profile 'profile_c_combined'
                            # 4. Strict identity verification of all 24 original property predictions
                            is_historical_run = (
                                latest_run.ranking_run_id == "rr_a6fe27dbbfa24f60"
                                and clean_gen_id == "gen_4cb21ac2da85"
                                and latest_run.profile_id == COMBINED_PROFILE_C.profile_id
                            )
                            if is_historical_run:
                                id_guard_passed, id_guard_reason = self._verify_historical_profile_c_prediction_identity(
                                    candidates=gen_resp.candidates,
                                    property_results=canon_prop_dict,
                                )
                                if id_guard_passed:
                                    legacy_prop_dict = self._normalize_property_results_for_combined_fingerprint(
                                        session=session,
                                        candidates=gen_resp.candidates,
                                        property_results=curr_prop_dict,
                                        include_prediction_ids=False,
                                    )
                                    legacy_combined_fp = self.compute_combined_cohort_fingerprint(
                                        generation_id=clean_gen_id,
                                        candidates=gen_resp.candidates,
                                        target_structure_id=auth_tid,
                                        target_chain_id=auth_tchain,
                                        min_alignment_coverage=hist_min_cov,
                                        structural_results=curr_struct_dict,
                                        property_results=legacy_prop_dict,
                                    )
                                    if latest_run.cohort_fingerprint == legacy_combined_fp:
                                        is_stale = False
                                        staleness_status = "current"
                                        stale_reason = None
                                    else:
                                        is_stale = True
                                        staleness_status = "stale"
                                        stale_reason = (
                                            "Combined biophysical and structural cohort evidence, metrics, or target configuration "
                                            f"have changed since ranking execution (run fingerprint '{latest_run.cohort_fingerprint[:12]}...' != "
                                            f"current legacy '{legacy_combined_fp[:12]}...'). "
                                            "Re-run ranking to incorporate updated biophysical properties, structural metrics, and provenance."
                                        )
                                else:
                                    is_stale = True
                                    staleness_status = "stale"
                                    stale_reason = (
                                        f"Historical Profile C prediction identity guard rejected legacy fallback: {id_guard_reason}. "
                                        "Active property prediction IDs have diverged from the authoritative original execution evidence. "
                                        "Re-run ranking to incorporate updated property prediction evidence."
                                    )
                            else:
                                is_stale = True
                                staleness_status = "stale"
                                stale_reason = (
                                    "Combined biophysical and structural cohort evidence, metrics, or target configuration "
                                    f"have changed since ranking execution (run fingerprint '{latest_run.cohort_fingerprint[:12]}...' != "
                                    f"current '{curr_combined_fp[:12]}...'). "
                                    "Re-run ranking to incorporate updated biophysical properties, structural metrics, and provenance."
                                )
                    except Exception as exc:
                        is_stale = True
                        staleness_status = "stale"
                        stale_reason = (
                            f"Failed to reconstruct combined cohort fingerprint for staleness verification: {exc}. "
                            "Marking ranking run as stale (fail-closed)."
                        )
            else:
                # Profile A (biophysical) staleness evaluation
                current_fingerprint = self.compute_cohort_fingerprint(clean_gen_id, gen_resp.candidates)
                if latest_run.cohort_fingerprint != current_fingerprint:
                    staleness_status = "stale"
                    is_stale = True
                    stale_reason = (
                        "Generation candidate cohort has changed since ranking execution "
                        f"(run fingerprint '{latest_run.cohort_fingerprint[:12]}...' != "
                        f"current cohort '{current_fingerprint[:12]}...'). "
                        "Re-run ranking to incorporate updated generation cohort membership."
                    )
                else:
                    # Check for newer property predictions with UTC normalization
                    prop_repo = PropertyPredictionRepository(session)
                    run_created_utc = _to_utc(latest_run.created_at)

                    # Index persisted candidate results by candidate_id and sequence_sha256
                    persisted_by_sha = {r.sequence_sha256: r for r in latest_run.results}
                    persisted_by_cid = {r.candidate_id: r for r in latest_run.results}

                    for cand in gen_resp.candidates:
                        seq_cleaned = cand.sequence.strip().upper() if cand.sequence else ""
                        seq_sha = hashlib.sha256(seq_cleaned.encode("utf-8")).hexdigest()
                        canonical_cid = f"cand_{seq_sha}"
                        candidate_ids_to_check = {cand.candidate_id, canonical_cid}

                        # 1. Check timestamp staleness (later predictions or imports)
                        for cid_to_check in candidate_ids_to_check:
                            preds = prop_repo.list_history(cid_to_check)
                            for p in preds:
                                p_created_utc = _to_utc(p.created_at)
                                p_completed_utc = _to_utc(p.completed_at)
                                latest_p_time = max(
                                    [t for t in (p_created_utc, p_completed_utc) if t is not None],
                                    default=None,
                                )
                                if latest_p_time and run_created_utc and latest_p_time > run_created_utc:
                                    is_stale = True
                                    staleness_status = "stale"
                                    stale_reason = (
                                        f"Newer property predictions were persisted after this ranking execution "
                                        f"(property update at {latest_p_time.isoformat()} > ranking at {run_created_utc.isoformat()}). "
                                        "Re-run ranking to incorporate updated prediction values."
                                    )
                                    break
                            if is_stale:
                                break
                        if is_stale:
                            break

                        # 2. Check objective value staleness (in-place updates to existing predictions)
                        persisted_res = persisted_by_sha.get(seq_sha) or persisted_by_cid.get(cand.candidate_id)
                        if persisted_res is not None:
                            for ptype in ("solubility", "thermostability"):
                                preds_type = []
                                for cid_to_check in candidate_ids_to_check:
                                    preds_type.extend(prop_repo.filter_by_type(cid_to_check, ptype))
                                if preds_type:
                                    preds_type.sort(
                                        key=lambda p: _to_utc(p.created_at) or datetime.min.replace(tzinfo=timezone.utc),
                                        reverse=True,
                                    )
                                    latest_p = preds_type[0]
                                    expected_val = (
                                        persisted_res.solubility_score
                                        if ptype == "solubility"
                                        else persisted_res.melting_temperature_score
                                    )
                                    if latest_p.status == "predicted" and latest_p.raw_score is not None:
                                        if expected_val is None or latest_p.raw_score != expected_val:
                                            is_stale = True
                                            staleness_status = "stale"
                                            stale_reason = (
                                                f"Property prediction value for objective '{ptype}' on candidate '{cand.candidate_id}' "
                                                f"was modified since ranking execution (persisted {expected_val} != current {latest_p.raw_score}). "
                                                "Re-run ranking to incorporate updated prediction values."
                                            )
                                            break
                                    elif latest_p.status != "predicted" and expected_val is not None:
                                        is_stale = True
                                        staleness_status = "stale"
                                        stale_reason = (
                                            f"Property prediction status for objective '{ptype}' on candidate '{cand.candidate_id}' "
                                            f"changed to '{latest_p.status}' since ranking execution. "
                                            "Re-run ranking to incorporate updated prediction values."
                                        )
                                        break
                        if is_stale:
                            break

            return self._reconstruct_response_from_model(
                latest_run,
                session=session,
                is_stale=is_stale,
                stale_reason=stale_reason,
                staleness_status=staleness_status,
            )

    def get_ranking_run_by_id(self, ranking_run_id: str) -> ParetoRankingResponse:
        """Retrieves a specific immutable historical ranking run by its ID."""
        clean_run_id = ranking_run_id.strip()
        if not clean_run_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="ranking_run_id cannot be empty.",
            )

        with session_scope(self._session_factory) as session:
            ranking_repo = RankingRepository(session)
            run_model = ranking_repo.get_run_by_id(clean_run_id)
            if run_model is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Ranking run '{clean_run_id}' not found.",
                )
            return self._reconstruct_response_from_model(run_model, session=session)

    def _reconstruct_response_from_model(
        self,
        run_model: RankingRunModel,
        session: Optional[Session] = None,
        is_stale: bool = False,
        stale_reason: Optional[str] = None,
        staleness_status: StalenessStatus = "current",
    ) -> ParetoRankingResponse:
        """Reconstructs typed ParetoRankingResponse from persisted RankingRunModel."""
        cand_repo = CandidateRepository(session) if session else None

        candidate_outputs: List[RankingCandidateOutput] = []
        for r in run_model.results:
            seq_text = ""
            if r.candidate and r.candidate.sequence_text:
                seq_text = r.candidate.sequence_text
            elif cand_repo is not None:
                cm = cand_repo.get_by_id(r.candidate_id)
                if cm:
                    seq_text = cm.sequence_text

            prov_details_dict: Dict[str, ObjectiveProvenanceDetails] = {}
            if r.provenance_snapshot and isinstance(r.provenance_snapshot, dict):
                p_det_raw = r.provenance_snapshot.get("provenance_details")
                if p_det_raw and isinstance(p_det_raw, dict):
                    for k, v in p_det_raw.items():
                        try:
                            prov_details_dict[k] = ObjectiveProvenanceDetails(**v)
                        except Exception:
                            pass

            cand_out = RankingCandidateOutput(
                candidate_id=r.candidate_id,
                sequence=seq_text,
                sequence_sha256=r.sequence_sha256,
                sequence_length=r.sequence_length,
                eligibility_status=r.eligibility_status,  # type: ignore[arg-type]
                pareto_rank=r.pareto_rank,
                pareto_status=r.pareto_status,  # type: ignore[arg-type]
                raw_objectives=r.raw_objectives or {},
                missing_objectives=r.missing_objectives or [],
                exclusion_reason=r.exclusion_reason,
                occurrence_count=r.occurrence_count,
                is_duplicate=r.is_duplicate,
                aggregated_candidate_ids=r.aggregated_candidate_ids or [],
                occurrences=[],
                source_models=r.source_models or [],
                is_mock=r.is_mock,
                provenance_details=prov_details_dict,
            )
            candidate_outputs.append(cand_out)

        # Presentation sorting: dynamic objective sorting based on profile objectives
        active_profile = self.profiles.get(run_model.profile_id)
        active_objectives = active_profile.objectives if active_profile else []

        def sort_key(c: RankingCandidateOutput) -> Tuple:
            rank = c.pareto_rank if c.pareto_rank is not None else 999999
            obj_vals = []
            if active_objectives:
                for obj in active_objectives:
                    val = c.raw_objectives.get(obj.name)
                    if val is not None:
                        obj_vals.append(-float(val) if obj.direction == "maximize" else float(val))
                    else:
                        obj_vals.append(float("inf"))
            else:
                sol = c.raw_objectives.get("solubility")
                tm = c.raw_objectives.get("melting_temperature")
                obj_vals = [-float(sol) if sol is not None else float("inf"), -float(tm) if tm is not None else float("inf")]
            return (rank, *obj_vals, c.sequence_sha256, c.candidate_id)

        candidate_outputs.sort(key=sort_key)

        front_counts_int: Dict[int, int] = {}
        if run_model.front_counts:
            for k, v in run_model.front_counts.items():
                try:
                    front_counts_int[int(k)] = int(v)
                except (ValueError, TypeError):
                    pass

        ranked_at_str = (
            run_model.created_at.isoformat()
            if run_model.created_at
            else datetime.now(timezone.utc).isoformat()
        )

        effective_strict_prov = False
        if run_model.execution_metadata and isinstance(run_model.execution_metadata, dict):
            effective_strict_prov = bool(run_model.execution_metadata.get("require_complete_provenance", False))

        return ParetoRankingResponse(
            ranking_run_id=run_model.ranking_run_id,
            profile_id=run_model.profile_id,
            profile_name=run_model.profile_name,
            generation_id=run_model.generation_id,
            algorithm_version=run_model.algorithm_version,
            status=run_model.status,
            allow_mock=run_model.allow_mock,
            require_complete_provenance=effective_strict_prov,
            cohort_fingerprint=run_model.cohort_fingerprint,
            is_stale=is_stale,
            stale_reason=stale_reason,
            staleness_status=staleness_status,
            total_input_candidates=run_model.total_candidates,
            unique_sequences_count=run_model.unique_sequences,
            eligible_candidates_count=run_model.eligible_candidates,
            ineligible_candidates_count=run_model.ineligible_candidates,
            total_fronts=run_model.total_fronts,
            front_counts=front_counts_int,
            candidates=candidate_outputs,
            warnings=run_model.warnings or [],
            ranked_at=ranked_at_str,
            execution_metadata=run_model.execution_metadata,
        )


# Default singleton instance
ranking_service = RankingService()
