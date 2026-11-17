"""Schemas and data models for TmProt remote batch export, inference, and import manifests."""

import math
from datetime import datetime, timezone
from typing import List, Dict, Optional, Literal, Any
from pydantic import BaseModel, Field, field_validator, model_validator

from property_prediction.thermostability.exceptions import TmProtScoreValidationError

TMPROT_MODEL_IDENTIFIER = "loschmidt/TmProt"
TMPROT_ADAPTER_REVISION = "02d4c12b39ffae8a6cde64a401210390ea9cb23f"
ESM2_BASE_MODEL_IDENTIFIER = "facebook/esm2_t33_650M_UR50D"
ESM2_BASE_MODEL_REVISION = "08e4846e537177426273712802403f7ba8261b6c"
CURRENT_MANIFEST_SCHEMA_VERSION = "1.0.0"
SUPPORTED_MANIFEST_VERSIONS = {"1.0.0"}

SCIENTIFIC_GENERALIZATION_WARNING = (
    "In silico estimate of protein melting temperature (Tm in °C). Upstream benchmark "
    "evaluations show significant generalization error (RMSE 14-15 °C, near-zero or negative R2) "
    "on independent non-proteomics enzyme datasets (FireProt, BRENDA, HLD). Environmental "
    "factors such as pH, salt concentration, and ligands are not modeled."
)

LICENSING_STATUS_NOTICE = (
    "TmProt licensing remains unresolved pending upstream clarification. "
    "IPDP-2 does not vendor TmProt source code, bundle its checkpoints, or import the TmProt package into its backend. "
    "The out-of-process batch interface provides architectural separation but does not constitute a legal determination of licensing obligations."
)

# Sequence length limits:
# Upstream cli.py checks [20, 2000] residues, but tokenizes with max_length=512 and truncation=True.
# Because ESM2 adds <s> (start) and </s> (end) tokens, any sequence > 510 residues is truncated.
# To prevent silent truncation in IPDP-2, the effective verified limit without truncation is 510 residues.
MAX_TMPROT_UNTRUNCATED_RESIDUES = 510
MIN_TMPROT_SEQUENCE_LENGTH = 20
MAX_TMPROT_UPSTREAM_FILTER = 2000


class TmProtExportCandidateItem(BaseModel):
    """Candidate representation in the TmProt export manifest."""
    candidate_id: str = Field(..., description="Unique deterministic candidate variant identifier")
    target_id: str = Field(..., description="Target protein or backbone identifier")
    sequence: str = Field(..., description="Validated canonical amino acid sequence")
    sequence_length: int = Field(..., description="Length of sequence in residues")
    sequence_sha256: str = Field(..., description="Hex SHA-256 hash of sequence")
    source_models: List[str] = Field(default_factory=list, description="Generating baseline models")
    generation_type: str = Field("baseline", description="Generation type ('baseline' or 'dgif_guided')")


class TmProtExportManifest(BaseModel):
    """Complete manifest accompanying sequences exported for Colab GPU TmProt inference."""
    manifest_version: str = Field(CURRENT_MANIFEST_SCHEMA_VERSION, description="Manifest schema version")
    job_id: str = Field(..., description="Unique job or generation batch identifier")
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 UTC timestamp of export creation"
    )
    predictor_name: str = Field(TMPROT_MODEL_IDENTIFIER, description="Upstream predictor model name")
    adapter_revision: str = Field(TMPROT_ADAPTER_REVISION, description="Pinned git commit of TmProt adapter")
    base_model: str = Field(ESM2_BASE_MODEL_IDENTIFIER, description="Pinned base ESM2 model identifier")
    base_model_revision: str = Field(ESM2_BASE_MODEL_REVISION, description="Pinned commit of base ESM2 model")
    licensing_status: str = Field("UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION", description="Legal licensing status")
    licensing_statement: str = Field(LICENSING_STATUS_NOTICE, description="Licensing and isolation explanation")
    total_candidates: int = Field(..., ge=0, description="Total candidates in this export batch")
    candidates: List[TmProtExportCandidateItem] = Field(..., description="List of exported candidate items")


class TmProtPredictionRecord(BaseModel):
    """Standardized record of an individual candidate thermostability prediction."""
    candidate_id: str = Field(..., description="Candidate identifier matching export manifest")
    target_id: Optional[str] = Field(None, description="Target protein or backbone identifier")
    sequence_sha256: str = Field(..., description="SHA-256 hash of predicted sequence")
    status: Literal["predicted", "failed", "skipped"] = Field(..., description="Prediction execution status")
    prediction_type: Literal["melting_temperature", "thermostability"] = Field(
        "melting_temperature",
        description="Target property type"
    )
    raw_score: Optional[float] = Field(
        None,
        description="Raw predicted melting temperature in °C. Full floating-point precision preserved."
    )
    units: str = Field("°C", description="Units of measurement. Strictly '°C'.")
    higher_is_better: bool = Field(True, description="Higher Tm indicates greater thermal stability")
    error_message: Optional[str] = Field(None, description="Sanitized failure description if failed")
    skip_reason: Optional[str] = Field(None, description="Explanation if skipped")
    model_name: str = Field(TMPROT_MODEL_IDENTIFIER, description="Predictor model identifier")
    adapter_revision: str = Field(TMPROT_ADAPTER_REVISION, description="Pinned adapter revision")
    base_model: str = Field(ESM2_BASE_MODEL_IDENTIFIER, description="Pinned base model identifier")
    base_model_revision: str = Field(ESM2_BASE_MODEL_REVISION, description="Pinned base model revision")
    execution_device: str = Field("cuda", description="Hardware device used for remote inference")
    predicted_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 UTC timestamp of prediction"
    )
    is_computational: bool = Field(True, description="Always True for computational estimates")
    is_experimental: bool = Field(False, description="Always False; prevents misrepresentation as assay data")
    score_interpretation: str = Field(
        "Predicted protein melting temperature (Tm) in degrees Celsius (°C). Higher values indicate greater thermal stability.",
        description="Human-readable score interpretation"
    )
    scientific_warning: str = Field(
        SCIENTIFIC_GENERALIZATION_WARNING,
        description="Warning highlighting generalization limits on non-proteomics benchmarks"
    )
    licensing_status: str = Field(
        "UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION",
        description="Licensing notice"
    )

    @field_validator("raw_score", mode="before")
    @classmethod
    def validate_finite_raw_score(cls, v: Optional[float]) -> Optional[float]:
        if v is not None:
            if not isinstance(v, (int, float)):
                raise TmProtScoreValidationError(f"raw_score must be a numeric float or int, got {type(v).__name__}")
            if math.isnan(v) or math.isinf(v):
                raise TmProtScoreValidationError(f"raw_score must be finite; NaN and Inf are rejected (got {v})")
            return float(v)
        return None

    @field_validator("units")
    @classmethod
    def validate_celsius_units(cls, v: str) -> str:
        if v != "°C":
            raise ValueError(f"TmProt prediction units must be '°C', got '{v}'")
        return v

    @field_validator("is_experimental")
    @classmethod
    def reject_experimental(cls, v: bool) -> bool:
        if v is True:
            raise ValueError("is_experimental must be False for in silico predictions.")
        return False

    @model_validator(mode="after")
    def validate_status_score_consistency(self) -> "TmProtPredictionRecord":
        if self.status == "predicted":
            if self.raw_score is None:
                raise TmProtScoreValidationError("Successful prediction (status='predicted') must have a finite raw_score.")
            if self.error_message is not None:
                raise TmProtScoreValidationError("Successful prediction cannot have an error_message.")
        elif self.status == "failed":
            if self.raw_score is not None:
                raise TmProtScoreValidationError("Failed prediction must not contain a raw_score.")
        elif self.status == "skipped":
            if self.raw_score is not None:
                raise TmProtScoreValidationError("Skipped prediction must not contain a raw_score.")
        return self


class TmProtReturnManifest(BaseModel):
    """Manifest returned by remote Colab execution session containing predictions."""
    manifest_version: str = Field(CURRENT_MANIFEST_SCHEMA_VERSION, description="Manifest schema version")
    job_id: str = Field(..., description="Job identifier matching export manifest")
    completed_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 UTC timestamp of remote completion"
    )
    environment_info: Dict[str, Any] = Field(
        default_factory=dict,
        description="Remote execution platform metadata (GPU, CUDA, PyTorch, OS)"
    )
    total_results: int = Field(..., ge=0, description="Total candidate results in manifest")
    results: List[TmProtPredictionRecord] = Field(..., description="Per-candidate prediction records")


class TmProtBatchImportResponse(BaseModel):
    """Import summary produced by TmProtBatchImporter after ingesting remote results."""
    job_id: str = Field(..., description="Job identifier")
    manifest_version: str = Field(..., description="Schema version of ingested manifest")
    total_candidates: int = Field(..., ge=0, description="Total candidates evaluated")
    predicted_count: int = Field(..., ge=0, description="Count of successful predictions")
    failed_count: int = Field(..., ge=0, description="Count of failed predictions")
    skipped_count: int = Field(..., ge=0, description="Count of skipped candidates")
    status: Literal["completed", "partially_completed", "failed"] = Field(
        ...,
        description="Aggregate import status"
    )
    predictions: List[TmProtPredictionRecord] = Field(
        default_factory=list,
        description="Imported prediction records"
    )
    imported_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 UTC timestamp of import ingestion"
    )
