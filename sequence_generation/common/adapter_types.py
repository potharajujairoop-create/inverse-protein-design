"""Shared request and result data structures for inverse-folding model adapters."""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord


class GenerationRequest(BaseModel):
    """Unified parameters for requesting candidate sequence generation from an adapter."""

    structure: ProcessedStructureResult = Field(
        ...,
        description="Phase 2 validated protein structure"
    )
    num_candidates: int = Field(
        10,
        ge=1,
        le=100,
        description="Number of candidate sequences to generate"
    )
    temperature: float = Field(
        1.0,
        gt=0.01,
        le=5.0,
        description="Sampling temperature (> 0.0)"
    )
    random_seed: Optional[int] = Field(
        42,
        description="Random seed for reproducible stochastic generation"
    )
    fixed_positions: Optional[List[int]] = Field(
        None,
        description="Optional 0-indexed residue positions to preserve as native sequence"
    )
    model_options: Dict[str, Any] = Field(
        default_factory=dict,
        description="Optional model-specific hyperparameters (e.g. cutoff_distance, backbone_noise)"
    )


class ScoringRequest(BaseModel):
    """Request payload to score an existing amino acid sequence against a target backbone."""

    structure: ProcessedStructureResult = Field(
        ...,
        description="Phase 2 validated protein structure"
    )
    sequence: str = Field(
        ...,
        description="Target amino acid sequence string (must match structure sequence length)"
    )


class ScoringResult(BaseModel):
    """Unified score response returned by models supporting standalone sequence scoring."""

    sequence: str = Field(
        ...,
        description="Evaluated amino acid sequence"
    )
    model_name: str = Field(
        ...,
        description="Model identifier that produced the score"
    )
    primary_score: float = Field(
        ...,
        description="Primary native numerical score"
    )
    scores: Dict[str, float] = Field(
        default_factory=dict,
        description="All named score metrics (e.g. {'ll_fullseq': -1.73, 'll_withcoord': -1.73, 'perplexity': 5.67})"
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Supplementary scoring telemetry"
    )
