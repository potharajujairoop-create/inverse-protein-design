"""Schemas for design jobs, generation requests, and orchestration state."""

from typing import List, Dict, Optional, Any, Literal
from pydantic import BaseModel, Field
from backend.schemas.candidate import CandidateRecord


class DGIFGuidanceParameters(BaseModel):
    """Configuration for DGIF latent guidance controller."""
    num_candidates: int = Field(10, ge=1, le=100)
    thermostability_weight: float = Field(1.0, ge=0.0, le=10.0)
    solubility_weight: float = Field(1.0, ge=0.0, le=10.0)
    step_size: float = Field(0.1, gt=0.0, le=1.0)
    temperature: float = Field(0.2, gt=0.01, le=2.0)


class GenerationJobConfig(BaseModel):
    """Complete specification of a multi-model comparative inverse protein design run."""
    structure_id: str
    selected_chain: str
    num_candidates_per_ordinary_model: int = Field(10, ge=1, le=100)
    temperature: float = Field(0.2, gt=0.01, le=2.0)
    dgif_config: DGIFGuidanceParameters = Field(default_factory=DGIFGuidanceParameters)
    enable_structure_prediction: bool = Field(False)
    structure_prediction_top_k: int = Field(5, ge=1, le=20)


class StageExecutionState(BaseModel):
    """Tracking metadata for an individual pipeline execution stage."""
    status: Literal["PENDING", "IN_PROGRESS", "COMPLETED", "FAILED", "SKIPPED"] = "PENDING"
    duration_seconds: Optional[float] = None
    error_message: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)


class JobStatusResponse(BaseModel):
    """Full lifecycle tracking response for an inverse design job."""
    job_id: str
    status: Literal["QUEUED", "IN_PROGRESS", "COMPLETED", "FAILED", "PENDING_HARDWARE_APPROVAL"]
    progress_percentage: int = Field(0, ge=0, le=100)
    created_at: str
    updated_at: str
    stages: Dict[str, StageExecutionState] = Field(default_factory=dict)
    requires_user_approval: bool = False
    pending_approval_details: Optional[Dict[str, Any]] = None


class JobCandidatesResponse(BaseModel):
    """Response payload containing generated, deduplicated candidates for a job."""
    job_id: str
    total_generated: int
    total_unique: int
    candidates: List[CandidateRecord]
