"""Schemas and data models for multi-objective candidate ranking and Pareto optimization."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


OptimizationDirection = Literal["maximize", "minimize"]
PredictionStatusType = Literal["predicted", "pending", "failed", "skipped", "missing"]
EligibilityStatus = Literal["eligible", "ineligible"]
ParetoStatus = Literal["pareto_optimal", "dominated", "unranked"]
ProvenanceCompleteness = Literal["complete", "incomplete", "missing"]
ProvenanceSource = Literal["verified_pipeline", "verified_in_memory", "fallback_pipeline_default", "unverified", "none"]
StalenessStatus = Literal["current", "stale", "unknown"]


DEFAULT_MIN_ALIGNMENT_COVERAGE: float = 0.70


class ObjectiveProvenanceDetails(BaseModel):
    """Structured provenance evaluation details for a specific objective prediction."""
    completeness: ProvenanceCompleteness = Field("missing", description="Classification of provenance completeness")
    source: ProvenanceSource = Field("none", description="Origin of provenance metadata")
    verified_fields: List[str] = Field(default_factory=list, description="Mandatory fields verified directly from inference pipeline")
    missing_required_fields: List[str] = Field(default_factory=list, description="Mandatory fields that were absent from pipeline metadata")
    fallback_fields: List[str] = Field(default_factory=list, description="Fields that used pipeline defaults or fallback constants")
    raw_metadata: Optional[Dict[str, Any]] = Field(None, description="Raw underlying provenance dictionary")
    evidence_level: Optional[str] = Field(None, description="Classified structural evidence tier (e.g. 'batch_integrity_verified')")
    is_execution_authenticated: Optional[bool] = Field(None, description="True if inference execution was cryptographically authenticated")
    confidence_provenance: Optional[str] = Field(None, description="Confidence score provenance classification (e.g. 'user_declared')")
    archive_id: Optional[str] = Field(None, description="Linked structural batch archive identifier")
    candidate_verification_id: Optional[str] = Field(None, description="Persisted candidate verification record ID (primary key in structural_candidate_verifications)")


class ObjectiveDefinition(BaseModel):
    """Centralized definition of a single optimization objective."""
    model_config = ConfigDict(frozen=True)

    name: str = Field(..., description="Unique program identifier for the objective (e.g. 'solubility')")
    display_name: str = Field(..., description="Human-readable label (e.g. 'NetSolP Predicted Solubility')")
    source_metric: Optional[str] = Field(None, description="Underlying source property prediction or structural evaluation metric")
    direction: OptimizationDirection = Field("maximize", description="Optimization goal direction")
    unit: str = Field(..., description="Measurement units (e.g. 'dimensionless', '°C')")
    min_valid_value: Optional[float] = Field(None, description="Minimum acceptable finite value in predictor domain")
    max_valid_value: Optional[float] = Field(None, description="Maximum acceptable finite value in predictor domain")
    score_interpretation: Optional[str] = Field(None, description="Scientific interpretation of score magnitude and direction")
    description: str = Field(..., description="Scientific meaning and biological context of the objective")


class ObjectiveProfile(BaseModel):
    """Configuration bundle defining an active multi-objective optimization profile."""
    model_config = ConfigDict(frozen=True)

    profile_id: str = Field(..., description="Unique profile identifier (e.g. 'profile_a_biophysical')")
    name: str = Field(..., description="Human-readable profile title")
    description: str = Field(..., description="Profile scope, rationale, and recommended usage")
    objectives: List[ObjectiveDefinition] = Field(..., description="Ordered list of active optimization objectives")
    is_production_ready: bool = Field(True, description="True if profile objectives are fully validated")


class GenerationCohortMismatchError(ValueError):
    """Raised when candidate generation IDs do not match the expected cohort generation ID."""
    pass


# -----------------------------------------------------------------------------
# Standardized Single Objective Definitions
# -----------------------------------------------------------------------------

OBJECTIVE_SOLUBILITY = ObjectiveDefinition(
    name="solubility",
    display_name="NetSolP Predicted Solubility",
    source_metric="solubility",
    direction="maximize",
    unit="dimensionless",
    min_valid_value=0.0,
    max_valid_value=1.0,
    score_interpretation="Higher value indicates greater predicted aqueous solubility propensity on [0.0, 1.0] scale.",
    description="Predicted aqueous solubility propensity index [0.0, 1.0] via NetSolP-1.0.",
)

OBJECTIVE_MELTING_TEMPERATURE = ObjectiveDefinition(
    name="melting_temperature",
    display_name="TmProt Predicted Melting Temperature",
    source_metric="melting_temperature",
    direction="maximize",
    unit="°C",
    min_valid_value=None,
    max_valid_value=None,
    score_interpretation="Higher value indicates greater thermal stability (higher melting temperature in °C).",
    description="In silico predicted melting temperature Tm in °C via TmProt batch inference.",
)

OBJECTIVE_MEAN_PLDDT = ObjectiveDefinition(
    name="mean_plddt",
    display_name="ESMFold Mean pLDDT",
    source_metric="mean_plddt",
    direction="maximize",
    unit="dimensionless",
    min_valid_value=0.0,
    max_valid_value=100.0,
    score_interpretation="Higher value indicates greater per-residue local confidence on canonical [0.0, 100.0] scale (>70 confident, >90 very high confidence).",
    description=(
        "Mean predicted local distance difference test (pLDDT) confidence score on canonical "
        "[0.0, 100.0] scale extracted from C-alpha atom B-factors of ESMFold predicted 3D structures."
    ),
)

OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE = ObjectiveDefinition(
    name="fixed_alignment_tm_score",
    display_name="Fixed-Alignment TM-like Score",
    source_metric="fixed_alignment_tm_score",
    direction="maximize",
    unit="dimensionless",
    min_valid_value=0.0,
    max_valid_value=1.0,
    score_interpretation=(
        "Fixed-alignment TM-like score against target structure [0.0, 1.0] under rigid-body "
        "Kabsch superposition with 1:1 sequence index correspondence. Higher value indicates "
        "greater backbone congruence for the aligned positions. Canonical TM-align fold "
        "thresholds (e.g. >0.5) apply to sequence-independent dynamic structural alignment "
        "and cannot be assumed for fixed sequence correspondence without independent calibration."
    ),
    description=(
        "Project-specific fixed-alignment TM-like structural similarity score [0.0, 1.0] evaluated "
        "on fixed sequence-aligned residue pairs after Kabsch superposition (Zhang-Skolnick formula, "
        "d0 clamped to >=0.5 A). This metric evaluates global fold fidelity against the designated target "
        "structure under fixed sequence correspondence and is strictly distinct from standard iterative dynamic-programming TM-align."
    ),
)


# -----------------------------------------------------------------------------
# Authoritative Multi-Objective Profiles (Profiles A, B, C)
# -----------------------------------------------------------------------------

# Authoritative Profile A Definition (Biophysical)
BIOPHYSICAL_PROFILE_A = ObjectiveProfile(
    profile_id="profile_a_biophysical",
    name="Profile A: Biophysical Dual-Objective",
    description=(
        "Dual-objective optimization prioritizing aqueous solubility (NetSolP-1.0 probability) "
        "and thermal stability (TmProt predicted melting temperature in °C). Evaluated on full "
        "sequences without coordinate or structural alignment dependencies."
    ),
    is_production_ready=True,
    objectives=[
        OBJECTIVE_SOLUBILITY,
        OBJECTIVE_MELTING_TEMPERATURE,
    ],
)

# Authoritative Profile B Definition (Structural)
STRUCTURAL_PROFILE_B = ObjectiveProfile(
    profile_id="profile_b_structural",
    name="Profile B: Structural Quality Dual-Objective",
    description=(
        "Dual-objective structural optimization prioritizing local model confidence (ESMFold mean "
        "pLDDT [0.0, 100.0]) and global target fold fidelity (project-specific fixed-alignment "
        "TM-like score [0.0, 1.0] against the designated target structure). Root-mean-square "
        "deviation (RMSD) is retained strictly as a descriptive coordinate metric and is excluded "
        "from Pareto dominance."
    ),
    is_production_ready=True,
    objectives=[
        OBJECTIVE_MEAN_PLDDT,
        OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
    ],
)

# Authoritative Profile C Definition (Combined)
COMBINED_PROFILE_C = ObjectiveProfile(
    profile_id="profile_c_combined",
    name="Profile C: Combined Biophysical and Structural Quality",
    description=(
        "Four-dimensional multi-objective Pareto optimization simultaneously prioritizing aqueous "
        "solubility (NetSolP-1.0), thermal stability (TmProt Tm in °C), local structure prediction "
        "confidence (ESMFold mean pLDDT), and global target fold fidelity (fixed-alignment TM-like "
        "score). RMSD is retained strictly as a descriptive coordinate metric and is excluded from "
        "Pareto dominance."
    ),
    is_production_ready=True,
    objectives=[
        OBJECTIVE_SOLUBILITY,
        OBJECTIVE_MELTING_TEMPERATURE,
        OBJECTIVE_MEAN_PLDDT,
        OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
    ],
)

AVAILABLE_PROFILES: Dict[str, ObjectiveProfile] = {
    BIOPHYSICAL_PROFILE_A.profile_id: BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B.profile_id: STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C.profile_id: COMBINED_PROFILE_C,
}


class PredictionValueInput(BaseModel):
    """Represents a property prediction input for an individual candidate."""
    raw_score: Optional[float] = Field(None, description="Raw finite numerical prediction output")
    status: PredictionStatusType = Field("missing", description="Prediction lifecycle status")
    predictor_name: Optional[str] = Field(None, description="Name of the underlying predictor (e.g. 'netsolp', 'tmprot')")
    predictor_version: Optional[str] = Field(None, description="Version or checkpoint hash of the predictor")
    is_mock: bool = Field(False, description="True if generated by an unvalidated test double")
    error_message: Optional[str] = Field(None, description="Failure description if status is 'failed'")
    skip_reason: Optional[str] = Field(None, description="Skip explanation if status is 'skipped'")
    provenance: Optional[Dict[str, Any]] = Field(None, description="Execution metadata and checkpoint hashes")
    provenance_details: Optional[ObjectiveProvenanceDetails] = Field(
        None,
        description="Structured provenance verification details and completeness classification"
    )

    @field_validator("raw_score", mode="before")
    @classmethod
    def validate_finite_raw_score(cls, v: Any) -> Optional[float]:
        if v is None:
            return None
        if not isinstance(v, (int, float)):
            raise ValueError(f"raw_score must be a numeric float or int, got {type(v).__name__}")
        if math.isnan(v) or math.isinf(v):
            raise ValueError(f"raw_score must be finite; NaN, +Inf, and -Inf are rejected (got {v})")
        return float(v)


class RankingCandidateInput(BaseModel):
    """Input representation of a candidate sequence submitted for Pareto ranking."""
    candidate_id: str = Field(..., description="Unique stable identifier for this candidate occurrence")
    sequence: str = Field(..., description="Canonical uppercase 1-letter amino acid sequence")
    generation_id: Optional[str] = Field(None, description="Originating generation run ID")
    
    # Objective inputs for Profile A
    solubility: Optional[PredictionValueInput] = Field(
        default_factory=PredictionValueInput,
        description="NetSolP aqueous solubility prediction"
    )
    melting_temperature: Optional[PredictionValueInput] = Field(
        default_factory=PredictionValueInput,
        description="TmProt thermostability prediction"
    )
    
    # Objective inputs for Profile B and Profile C
    mean_plddt: Optional[PredictionValueInput] = Field(
        default_factory=PredictionValueInput,
        description="ESMFold mean pLDDT local model confidence prediction"
    )
    fixed_alignment_tm_score: Optional[PredictionValueInput] = Field(
        default_factory=PredictionValueInput,
        description="Fixed-alignment TM-like score against designated target structure"
    )
    
    # Provenance tracking
    source_models: List[str] = Field(default_factory=list, description="Models that produced this occurrence")
    generation_provenance: List[Dict[str, Any]] = Field(default_factory=list, description="Generator provenance entries")
    model_scores: Dict[str, Optional[float]] = Field(default_factory=dict, description="Raw model scores (ignored in Pareto)")
    is_mock: Optional[bool] = Field(None, description="True if candidate or attached property is a synthetic test double; None if unknown")
    is_service_extracted: bool = Field(False, description="True if candidate input was constructed via database-backed service extraction")


class ParetoRankingRequest(BaseModel):
    """Request payload submitting a cohort of candidates for Pareto optimization."""
    generation_id: Optional[str] = Field(None, description="Scoping generation run ID")
    profile_id: str = Field("profile_a_biophysical", description="Selected objective profile ID")
    candidates: List[RankingCandidateInput] = Field(..., description="List of candidate records to rank")
    allow_mock: bool = Field(False, description="Explicit opt-in required to process mock doubles in production")
    require_complete_provenance: bool = Field(
        False,
        description="Whether to strictly disqualify candidates with incomplete mandatory prediction provenance",
    )


class CandidateOccurrenceProvenance(BaseModel):
    """Preserved provenance for an individual candidate occurrence."""
    candidate_id: str = Field(..., description="Occurrence candidate ID")
    generation_id: Optional[str] = Field(None, description="Generation run ID")
    source_models: List[str] = Field(default_factory=list, description="Generators producing this occurrence")
    model_scores: Dict[str, Optional[float]] = Field(default_factory=dict, description="Raw generator scores")
    generation_provenance: List[Dict[str, Any]] = Field(default_factory=list, description="Generator execution details")


class RankingCandidateOutput(BaseModel):
    """Comprehensive output record for a candidate in the Pareto ranking results."""
    candidate_id: str = Field(..., description="Representative candidate ID")
    sequence: str = Field(..., description="Sanitized amino acid sequence")
    sequence_sha256: str = Field(..., description="Exact SHA-256 hash of the sequence")
    sequence_length: int = Field(..., ge=0, description="Length in amino acid residues")
    
    # Pareto and Eligibility Classification
    eligibility_status: EligibilityStatus = Field(..., description="'eligible' or 'ineligible'")
    pareto_rank: Optional[int] = Field(None, ge=1, description="Pareto front (1 = optimal, 2 = 2nd front, None = unranked)")
    pareto_status: ParetoStatus = Field(..., description="'pareto_optimal', 'dominated', or 'unranked'")
    
    # Objective Values (Raw, unweighted, unrounded for dominance)
    raw_objectives: Dict[str, Optional[float]] = Field(
        default_factory=dict,
        description="Preserved raw objective values (e.g. {'solubility': 0.85, 'melting_temperature': 65.0})"
    )
    missing_objectives: List[str] = Field(
        default_factory=list,
        description="List of required objectives that were missing, non-finite, failed, or pending"
    )
    exclusion_reason: Optional[str] = Field(
        None,
        description="Specific reason why candidate was marked ineligible/unranked, if applicable"
    )
    
    # Provenance and Duplicate Occurrence Aggregation
    occurrence_count: int = Field(1, ge=1, description="Total number of occurrences sampled for this sequence")
    is_duplicate: bool = Field(False, description="True if identical sequence appeared multiple times")
    aggregated_candidate_ids: List[str] = Field(
        default_factory=list,
        description="All candidate occurrence IDs collapsed into this unique sequence representative"
    )
    occurrences: List[CandidateOccurrenceProvenance] = Field(
        default_factory=list,
        description="Complete preserved provenance for every sampled occurrence"
    )
    source_models: List[str] = Field(
        default_factory=list,
        description="All distinct generator models that produced this sequence"
    )
    
    # Mock Quarantine Flag
    is_mock: Optional[bool] = Field(None, description="True if any occurrence or property prediction was synthetic mock; None if unknown")
    
    # Detailed Provenance Verification
    provenance_details: Dict[str, ObjectiveProvenanceDetails] = Field(
        default_factory=dict,
        description="Structured verification metadata for each objective"
    )


class RankingCohortRequest(BaseModel):
    """Request payload to execute and persist Pareto ranking for a candidate generation cohort."""
    generation_id: str = Field(..., description="Target generation run ID to rank")
    profile_id: str = Field("profile_a_biophysical", description="Objective profile identifier (Profile A)")
    allow_mock: bool = Field(False, description="Explicit opt-in to process mock property predictions")
    require_complete_provenance: bool = Field(
        True,
        description="Whether to strictly disqualify candidates with incomplete mandatory prediction provenance",
    )
    min_alignment_coverage: float = Field(
        DEFAULT_MIN_ALIGNMENT_COVERAGE,
        description="Minimum structural alignment coverage threshold required for fixed_alignment_tm_score eligibility (domain: [0.70, 1.00])",
    )

    @field_validator("min_alignment_coverage", mode="before")
    @classmethod
    def validate_min_alignment_coverage(cls, v: Any) -> float:
        if v is None:
            return DEFAULT_MIN_ALIGNMENT_COVERAGE
        try:
            val = float(v)
        except (ValueError, TypeError):
            raise ValueError("min_alignment_coverage must be a numeric float value")
        if math.isnan(val) or math.isinf(val):
            raise ValueError("min_alignment_coverage must be a finite float, not NaN or Infinity")
        if val < 0.70 or val > 1.00:
            raise ValueError("min_alignment_coverage must be between 0.70 and 1.00")
        return round(val, 4)


class ParetoRankingResponse(BaseModel):
    """Complete response payload returned by the Pareto ranking engine."""
    ranking_run_id: Optional[str] = Field(None, description="Unique persistent ranking execution run identifier")
    profile_id: str = Field(..., description="Evaluated objective profile ID")
    profile_name: str = Field(..., description="Evaluated profile display title")
    generation_id: Optional[str] = Field(None, description="Scoping generation run ID")
    algorithm_version: str = Field("deb_fast_non_dominated_sort_v1", description="Ranking engine algorithm version")
    status: str = Field("completed", description="Execution lifecycle status ('completed', 'failed', 'no_eligible_candidates')")
    allow_mock: bool = Field(False, description="Whether synthetic test doubles were permitted")
    require_complete_provenance: bool = Field(
        True,
        description="Whether strict provenance checking was enforced for candidate eligibility",
    )
    cohort_fingerprint: Optional[str] = Field(None, description="Cryptographic SHA-256 fingerprint of the evaluated candidate cohort")
    staleness_status: StalenessStatus = Field("current", description="Cohort staleness classification ('current', 'stale', 'unknown')")
    is_stale: bool = Field(False, description="True if newer property predictions were persisted after this run")
    stale_reason: Optional[str] = Field(None, description="Explanation if this ranking snapshot is stale")
    
    # Cohort Telemetry
    total_input_candidates: int = Field(..., ge=0, description="Total candidate occurrences submitted")
    unique_sequences_count: int = Field(..., ge=0, description="Number of unique amino acid sequences evaluated")
    eligible_candidates_count: int = Field(..., ge=0, description="Number of unique sequences meeting complete-case eligibility")
    ineligible_candidates_count: int = Field(..., ge=0, description="Number of unique sequences marked ineligible/unranked")
    
    # Pareto Front Distribution
    total_fronts: int = Field(0, ge=0, description="Total number of non-dominated fronts discovered")
    front_counts: Dict[int, int] = Field(
        default_factory=dict,
        description="Number of unique candidates in each front (e.g. {1: 5, 2: 3})"
    )
    
    # Ordered Candidates (Deterministic presentation ordering applied)
    candidates: List[RankingCandidateOutput] = Field(
        default_factory=list,
        description="Deterministically ordered list of all ranked and unranked candidate representatives"
    )
    
    warnings: List[str] = Field(default_factory=list, description="Audit warnings and operational notices")
    ranked_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 UTC timestamp of ranking execution"
    )
    execution_metadata: Optional[Dict[str, Any]] = Field(
        None,
        description="Persisted execution metadata including target and threshold parameters",
    )
