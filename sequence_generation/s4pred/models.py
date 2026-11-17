"""Data schemas for S4PRED secondary structure predictions and target structural comparisons."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class SecondaryStructureState(str, Enum):
    """Standard 3-state secondary structure classification."""
    COIL = "C"
    HELIX = "H"
    STRAND = "E"


class ResidueSecondaryStructurePrediction(BaseModel):
    """Detailed secondary structure prediction and continuous class probabilities for an individual residue."""
    index: int = Field(..., description="0-indexed position within the candidate sequence")
    amino_acid: str = Field(..., description="Single-letter amino acid symbol")
    predicted_state: Literal["C", "H", "E"] = Field(..., description="Most probable 3-state class ('C', 'H', or 'E')")
    prob_coil: float = Field(..., ge=0.0, le=1.0, description="Continuous ensemble probability for coil (C) [0.0 - 1.0]")
    prob_helix: float = Field(..., ge=0.0, le=1.0, description="Continuous ensemble probability for helix (H) [0.0 - 1.0]")
    prob_strand: float = Field(..., ge=0.0, le=1.0, description="Continuous ensemble probability for strand (E) [0.0 - 1.0]")
    confidence: int = Field(..., ge=0, le=9, description="PSIPRED/S4PRED .horiz integer confidence digit (floor(10 * max_p), 0 - 9)")
    target_assigned_state: Optional[Literal["C", "H", "E"]] = Field(
        None,
        description="Ground-truth secondary structure assigned from target PDB backbone if mapped"
    )
    is_target_resolved: bool = Field(
        True,
        description="True if target residue backbone coordinates are resolved in target structure"
    )
    matches_target: Optional[bool] = Field(
        None,
        description="True if predicted state equals target assigned state (None if unmapped)"
    )


class TargetSecondaryStructureComparison(BaseModel):
    """Comparative structural alignment metrics between S4PRED sequence prediction and target PDB assignment."""
    structure_id: Optional[str] = Field(None, description="Identifier of reference PDB structure")
    chain_id: Optional[str] = Field(None, description="Reference chain identifier")
    assignment_method: str = Field(
        "Biotite P-SEA (Labesse et al. 1997)",
        description="Method used for reference 3D structural backbone assignment"
    )
    target_assigned_sse: str = Field(..., description="Full assigned secondary structure sequence for target")
    q3_target_agreement: Optional[float] = Field(
        None,
        description="3-state accuracy percentage [0.0 - 100.0] over resolved target residues"
    )
    comparable_residues: int = Field(0, description="Count of aligned residues where target structure was resolved")
    unresolved_residues: int = Field(0, description="Count of target residues lacking resolved backbone coordinates")
    confusion_matrix: Dict[str, Dict[str, int]] = Field(
        default_factory=dict,
        description="3x3 confusion matrix: rows = target assigned, columns = candidate predicted"
    )
    class_precision: Dict[str, float] = Field(default_factory=dict, description="Precision per state {'C': ..., 'H': ..., 'E': ...}")
    class_recall: Dict[str, float] = Field(default_factory=dict, description="Recall per state {'C': ..., 'H': ..., 'E': ...}")
    class_f1: Dict[str, float] = Field(default_factory=dict, description="F1-score per state {'C': ..., 'H': ..., 'E': ...}")


class CandidateSecondaryStructurePrediction(BaseModel):
    """
    Comprehensive sequence-based secondary structure prediction record for a candidate variant.
    
    Preserves candidate provenance, source models, and generation metadata,
    storing per-residue continuous probabilities and optional structural comparison against target.
    """
    prediction_id: str = Field(..., description="Unique deterministic prediction identifier")
    candidate_id: str = Field(..., description="Candidate variant identifier")
    sequence: str = Field(..., description="Candidate amino acid sequence")
    sequence_length: int = Field(..., description="Length of sequence in residues")
    predicted_states: str = Field(..., description="Predicted 3-state secondary structure sequence (e.g. 'CCCHHHHHHHHCCCC')")
    helix_percentage: float = Field(..., ge=0.0, le=100.0, description="Percentage of residues predicted as helix (H)")
    strand_percentage: float = Field(..., ge=0.0, le=100.0, description="Percentage of residues predicted as strand (E)")
    coil_percentage: float = Field(..., ge=0.0, le=100.0, description="Percentage of residues predicted as coil (C)")
    mean_confidence: float = Field(..., ge=0.0, le=9.0, description="Average integer confidence across all sequence positions")
    residue_predictions: List[ResidueSecondaryStructurePrediction] = Field(
        default_factory=list,
        description="Exhaustive per-residue prediction and probability annotations"
    )
    target_comparison: Optional[TargetSecondaryStructureComparison] = Field(
        None,
        description="Comparison against target PDB structural assignment if target structure was provided"
    )
    source_models: List[str] = Field(
        default_factory=list,
        description="Preserved inverse-folding generation models"
    )
    model_identifier: str = Field(
        "S4PRED-AWD-GRU-Ensemble",
        description="Model architecture and implementation name"
    )
    checkpoint_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Checkpoint paths, checksums, and version information"
    )
    status: Literal["calculated", "failed", "unavailable"] = Field(
        "calculated",
        description="Status of secondary structure prediction"
    )
    error_message: Optional[str] = Field(
        None,
        description="Error details if prediction or loading failed"
    )
    execution_time_ms: float = Field(
        0.0,
        description="Measured inference wall-clock runtime in milliseconds"
    )
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 creation timestamp"
    )


class BatchSecondaryStructurePrediction(BaseModel):
    """Consolidated secondary structure prediction payload for a batch of candidate variants."""
    batch_id: str = Field(..., description="Unique batch prediction identifier")
    total_candidates: int = Field(0, description="Total candidates evaluated in batch")
    successful_predictions: int = Field(0, description="Number of successfully predicted candidates")
    failed_predictions: int = Field(0, description="Number of failed predictions")
    predictions: List[CandidateSecondaryStructurePrediction] = Field(
        default_factory=list,
        description="Ordered list of individual candidate secondary structure predictions"
    )
    mean_helix_percentage: Optional[float] = Field(None, description="Average helix content across valid candidates")
    mean_strand_percentage: Optional[float] = Field(None, description="Average strand content across valid candidates")
    mean_coil_percentage: Optional[float] = Field(None, description="Average coil content across valid candidates")
    mean_batch_confidence: Optional[float] = Field(None, description="Average prediction confidence across batch")
    mean_q3_target_agreement: Optional[float] = Field(
        None,
        description="Average Q3 agreement against target structure if available"
    )
    total_execution_time_ms: float = Field(0.0, description="Total batch inference runtime in milliseconds")
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 creation timestamp"
    )
