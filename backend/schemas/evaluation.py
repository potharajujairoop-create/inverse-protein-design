"""Schemas for candidate structural evaluation and comparison against target backbone."""

from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class CandidateStructuralEvaluationItem(BaseModel):
    """Structural evaluation outcome for an individual candidate."""
    candidate_id: str = Field(..., description="Unique candidate identifier")
    evaluation_id: Optional[str] = Field(
        None,
        description="Unique structural evaluation primary key in persistence",
    )
    status: Literal["evaluated", "skipped", "failed", "not_evaluated"] = Field(
        ..., description="Evaluation status of this candidate"
    )
    aligned_rmsd: Optional[float] = Field(
        None,
        description="C-alpha Root Mean Square Deviation in Ångströms after optimal Kabsch superposition",
        ge=0.0,
    )
    tm_score: Optional[float] = Field(
        None,
        description="Fixed-alignment TM-like score measuring fold similarity [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    tm_score_type: str = Field(
        "fixed_alignment_tm_score",
        description="Explicit methodological designation distinguishing fixed-alignment score from standard iterative TM-align",
    )
    d0_angstrom: Optional[float] = Field(
        None,
        description="Target length-dependent distance scaling factor d0 in Ångströms",
        gt=0.0,
    )
    alignment_length: Optional[int] = Field(
        None,
        description="Number of mutually resolved C-alpha coordinate pairs evaluated",
        ge=0,
    )
    sequence_identity: Optional[float] = Field(
        None,
        description="Target-normalized pairwise sequence identity: identical aligned residue pairs divided by total target sequence length (identity_count / target_sequence_length) [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    aligned_pair_identity: Optional[float] = Field(
        None,
        description="Conventional aligned-pair sequence identity: identical aligned residue pairs divided by valid alignment length (identity_count / alignment_length) [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    target_structure_id: Optional[str] = Field(None, description="Target structure identifier")
    target_chain_id: Optional[str] = Field(None, description="Target chain identifier")
    candidate_chain_id: Optional[str] = Field(None, description="Candidate chain identifier")
    prediction_id: Optional[str] = Field(
        None,
        description="Exact structure prediction identifier evaluated",
    )
    mean_plddt: Optional[float] = Field(
        None,
        description="Average predicted lDDT confidence metric [0.0 - 100.0] preserved from prediction import",
        ge=0.0,
        le=100.0,
    )
    target_coordinate_coverage: Optional[float] = Field(
        None,
        description="Fraction of target residues with resolved C-alpha coordinates in structure (coordinate availability) [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    candidate_coordinate_coverage: Optional[float] = Field(
        None,
        description="Fraction of candidate residues with resolved C-alpha coordinates in structure (coordinate availability) [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    target_alignment_coverage: Optional[float] = Field(
        None,
        description="Fraction of target residues included in mutually aligned C-alpha coordinate pairs (alignment_length / target_length) [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    candidate_alignment_coverage: Optional[float] = Field(
        None,
        description="Fraction of candidate residues included in mutually aligned C-alpha coordinate pairs (alignment_length / candidate_length) [0.0 - 1.0]",
        ge=0.0,
        le=1.0,
    )
    is_mock: bool = Field(
        False,
        description="True if structure or evaluation was produced using a synthetic test double",
    )
    error_message: Optional[str] = Field(
        None,
        description="Sanitized failure reason if structural comparison could not be performed",
    )
    skip_reason: Optional[str] = Field(
        None,
        description="Sanitized skip reason if candidate was not eligible for evaluation",
    )
    comparison_warnings: List[str] = Field(
        default_factory=list,
        description="Methodological, geometric, or alignment audit warnings",
    )
    evaluated_at: Optional[str] = Field(
        None,
        description="ISO 8601 timestamp of evaluation",
    )
    rotation_matrix: Optional[List[List[float]]] = Field(
        None,
        description="3x3 proper orthogonal Kabsch rotation matrix mapping candidate coordinates to target frame under row-vector convention (Q_target = Q_cand @ R + t).",
    )
    translation_vector: Optional[List[float]] = Field(
        None,
        description="3-element Kabsch translation vector in Angstroms mapping candidate coordinates to target frame (Q_target = Q_cand @ R + t).",
    )
    geometry_valid: Optional[bool] = Field(
        None,
        description="True if Kabsch superposition geometry and rotation matrix determinant (det(R) = +1) are verified valid.",
    )
    reconciliation_id: Optional[str] = Field(
        None,
        description="Canonical append-only structural evaluation reconciliation ledger ID when multiple evaluations were resolved.",
    )
    reconciled_evaluation_ids: Optional[List[str]] = Field(
        None,
        description="Sorted list of reconciled evaluation IDs represented by canonical selection.",
    )
    has_ambiguous_evaluations: Optional[bool] = Field(
        None,
        description="True when multiple evaluations exist for this candidate without valid canonical reconciliation.",
    )


class GenerationStructuralEvaluationResponse(BaseModel):
    """Batch summary of structural evaluations across all candidates of a generation job."""
    generation_id: str = Field(..., description="Target generation job identifier")
    target_structure_id: str = Field(..., description="Target structure identifier")
    selected_chain: str = Field(..., description="Target chain identifier evaluated")
    status: Literal["completed", "partially_completed", "failed", "no_eligible_candidates", "not_evaluated"] = Field(
        ..., description="Overall batch evaluation status"
    )
    total_candidates: int = Field(..., ge=0, description="Total candidates in generation")
    evaluated_candidates: int = Field(..., ge=0, description="Count of successfully evaluated candidates")
    skipped_candidates: int = Field(..., ge=0, description="Count of skipped candidates (no prediction)")
    not_evaluated_candidates: int = Field(
        default=0,
        ge=0,
        description="Count of unevaluated candidates without persisted structural evaluations",
    )
    failed_candidates: int = Field(..., ge=0, description="Count of failed candidates")
    items: List[CandidateStructuralEvaluationItem] = Field(
        default_factory=list,
        description="Per-candidate structural evaluation records",
    )
    timestamp: str = Field(..., description="ISO 8601 timestamp of batch evaluation")
