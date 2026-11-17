"""Schemas for Google Colab ESMFold batch export and import workflows."""

from typing import List, Dict, Optional, Any, Literal
from pydantic import BaseModel, Field


class ColabExportCandidateInfo(BaseModel):
    """Metadata for an individual candidate included in the Colab export bundle."""
    candidate_id: str = Field(..., description="Deterministic candidate identifier")
    sequence: str = Field(..., description="Canonical amino acid sequence")
    sequence_sha256: str = Field(..., description="SHA-256 hash of sequence")
    sequence_length: int = Field(..., description="Sequence length in residues")
    identical_to_target: bool = Field(False, description="Whether sequence matches native target")
    source_models: List[str] = Field(default_factory=list, description="Generating baseline models")
    model_scores: Dict[str, Optional[float]] = Field(default_factory=dict, description="Native scores")


class ColabExcludedCandidateInfo(BaseModel):
    """Details on why a candidate was excluded from the Colab export bundle."""
    candidate_id: str = Field(..., description="Candidate identifier")
    sequence: Optional[str] = Field(None, description="Candidate sequence if available")
    reason: str = Field(..., description="Exclusion justification")


class ColabExportResponse(BaseModel):
    """Response payload for a successful candidate export bundle generation."""
    generation_id: str = Field(..., description="Source baseline generation job ID")
    batch_id: str = Field(..., description="Unique batch export identifier")
    target_structure_id: str = Field(..., description="Uploaded target structure ID")
    selected_chain: str = Field(..., description="Target chain ID")
    model_index: int = Field(0, description="Target structure model index")
    target_sequence_length: int = Field(..., description="Target chain length")
    total_candidates_in_job: int = Field(..., description="Total candidates in generation job")
    exported_candidates_count: int = Field(..., description="Count of validated candidates exported")
    excluded_candidates_count: int = Field(0, description="Count of invalid candidates excluded")
    export_zip_filename: str = Field(..., description="Filename of exported ZIP bundle")
    download_url: str = Field(..., description="API endpoint to download export ZIP")
    exported_candidates: List[ColabExportCandidateInfo] = Field(
        default_factory=list,
        description="List of exported candidate metadata"
    )
    excluded_candidates: List[ColabExcludedCandidateInfo] = Field(
        default_factory=list,
        description="List of candidates excluded from export"
    )
    created_at: str = Field(..., description="ISO 8601 timestamp of bundle creation")


class ColabImportItemResult(BaseModel):
    """Result of an individual candidate structure import."""
    candidate_id: str = Field(..., description="Candidate identifier")
    status: Literal["imported", "failed", "skipped"] = Field(..., description="Import outcome")
    chain_id: Optional[str] = Field(None, description="Discovered chain ID in predicted PDB")
    sequence_concordance: bool = Field(False, description="Whether predicted structure matches sequence")
    mean_plddt: Optional[float] = Field(None, description="Extracted average pLDDT confidence")
    structure_file: Optional[str] = Field(None, description="Filename of structure in results archive")
    predicted_structure_path: Optional[str] = Field(None, description="Managed local storage path")
    prediction_id: Optional[str] = Field(None, description="Persisted structure prediction record ID")
    error_message: Optional[str] = Field(None, description="Sanitized error description if failed")


class ColabImportResponse(BaseModel):
    """Response payload for Colab ESMFold structure prediction import."""
    generation_id: str = Field(..., description="Associated generation job ID")
    batch_id: str = Field(..., description="Batch identifier from results archive")
    status: Literal["completed", "partially_completed", "failed"] = Field(
        ...,
        description="Overall import batch outcome"
    )
    total_candidates_in_archive: int = Field(..., description="Total entries in import archive")
    imported_count: int = Field(..., description="Successfully imported predicted structures")
    failed_count: int = Field(..., description="Failed structure predictions")
    skipped_count: int = Field(0, description="Skipped structure predictions")
    items: List[ColabImportItemResult] = Field(
        default_factory=list,
        description="Per-candidate import outcomes"
    )
    timestamp: str = Field(..., description="ISO 8601 timestamp of import completion")


class ColabPredictionStatusResponse(BaseModel):
    """Current prediction and import status for all candidates in a generation job."""
    generation_id: str = Field(..., description="Generation job identifier")
    total_candidates: int = Field(..., description="Total candidates in generation job")
    structures_predicted: int = Field(..., description="Count of completed structure predictions")
    structures_failed: int = Field(..., description="Count of failed structure predictions")
    status: Literal["not_imported", "partially_imported", "fully_imported"] = Field(
        ...,
        description="Aggregate import status"
    )
    candidates_status: Dict[str, str] = Field(
        default_factory=dict,
        description="Mapping of candidate_id to structure_prediction_status"
    )
