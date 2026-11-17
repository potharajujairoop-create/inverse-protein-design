"""Data models for structure prediction framework."""
from __future__ import annotations

from datetime import datetime
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PredictionStatus = Literal["pending", "running", "completed", "failed", "cancelled"]
StructureFormat = Literal["pdb", "mmcif"]
ConfidenceSource = Literal["b_factor", "separate_file", "direct_output", "none"]
ConfidenceProvenance = Literal["adapter_verified", "user_declared", "unverified"]
PAEIndexingConvention = Literal["candidate_sequence", "structure_residue_order"]


class PAEResidueMappingEntry(BaseModel):
    """
    Biological residue correspondence for a specific row/column index in a PAE matrix.

    Preserves candidate position, chain, PDB residue number (resseq), insertion code (icode),
    structure residue order index, and amino acid character without collapsing or renumbering.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    pae_index: int = Field(..., ge=0, description="0-based row/column index in raw PAE matrix")
    candidate_position: Optional[int] = Field(default=None, ge=0, description="0-based position in candidate sequence")
    candidate_aa: Optional[str] = Field(default=None, description="Candidate amino acid one-letter code")
    structure_order_index: Optional[int] = Field(default=None, ge=0, description="0-based index in structure's ordered residue list")
    structure_aa: Optional[str] = Field(default=None, description="Structure residue amino acid one-letter code")
    chain_id: Optional[str] = Field(default=None, description="PDB chain identifier")
    resseq: Optional[int] = Field(default=None, description="PDB residue sequence number")
    insertion_code: Optional[str] = Field(default=None, description="PDB insertion code (e.g. ' ', 'A')")
    is_mapped: bool = Field(..., description="True if this PAE index maps to a biological residue in the structure")
    is_ca_resolved: bool = Field(default=False, description="True if C-alpha 3D coordinates are resolved")
    mapping_note: Optional[str] = Field(default=None, description="Status diagnostic (e.g. 'mapped_resolved', 'unmodeled_in_structure')")


CANONICAL_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")


class StructurePredictionRequest(BaseModel):
    """
    Immutable request for protein structure prediction.
    
    Guarantees strict input validation without silent mutation, truncation, or padding.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(..., min_length=1, description="Unique candidate identifier")
    input_sequence: str = Field(..., min_length=1, description="Primary amino acid sequence")
    sequence_sha256: str = Field(..., description="SHA-256 hash of input_sequence")
    predictor_name: str = Field(..., min_length=1, description="Target predictor name")
    prediction_parameters: Dict[str, Any] = Field(default_factory=dict, description="Backend-specific parameters")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Pipeline provenance metadata")

    @field_validator("candidate_id")
    @classmethod
    def validate_candidate_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("candidate_id cannot be empty or whitespace-only")
        return v.strip()

    @field_validator("input_sequence")
    @classmethod
    def validate_sequence(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("input_sequence cannot be empty or whitespace-only")
        if any(c.isspace() for c in v):
            raise ValueError("input_sequence cannot contain whitespace or line breaks")
        invalid_chars = [c for c in v if c not in CANONICAL_AMINO_ACIDS]
        if invalid_chars:
            unique_invalid = sorted(set(invalid_chars))
            raise ValueError(
                f"input_sequence contains non-canonical amino acid character(s): {unique_invalid}. "
                "Only standard 20 canonical amino acids are supported without silent mutation."
            )
        return v

    @model_validator(mode="after")
    def verify_sequence_hash(self) -> StructurePredictionRequest:
        expected_hash = hashlib.sha256(self.input_sequence.encode("utf-8")).hexdigest()
        if self.sequence_sha256 != expected_hash:
            raise ValueError(
                f"sequence_sha256 mismatch: provided '{self.sequence_sha256}' does not match "
                f"computed SHA-256 '{expected_hash}' for input_sequence."
            )
        return self

    @classmethod
    def create(
        cls,
        candidate_id: str,
        input_sequence: str,
        predictor_name: str,
        prediction_parameters: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> StructurePredictionRequest:
        """Convenience constructor that automatically computes sequence_sha256."""
        computed_hash = hashlib.sha256(input_sequence.encode("utf-8")).hexdigest()
        return cls(
            candidate_id=candidate_id,
            input_sequence=input_sequence,
            sequence_sha256=computed_hash,
            predictor_name=predictor_name,
            prediction_parameters=prediction_parameters or {},
            metadata=metadata or {},
        )


class ConfidenceMetadata(BaseModel):
    """
    Immutable representation of prediction confidence.
    
    Strictly separates per-residue pLDDT, domain-level PAE, confidence provenance,
    and methodological warnings.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    plddt_values: Optional[List[float]] = Field(default=None, description="Per-residue pLDDT values in [0, 100]")
    plddt_source: ConfidenceSource = Field(default="none", description="Source of pLDDT values")
    mean_plddt: Optional[float] = Field(default=None, description="Global mean pLDDT")
    pae_matrix_path: Optional[Path] = Field(default=None, description="Path to PAE matrix file")
    pae_source: Optional[str] = Field(default=None, description="Source/provenance of PAE matrix")
    confidence_method: Optional[str] = Field(default=None, description="Confidence estimation algorithm")
    confidence_available: bool = Field(default=False, description="Whether verified confidence is available")
    confidence_provenance: ConfidenceProvenance = Field(
        default="unverified",
        description="Verification tier: adapter_verified, user_declared, or unverified"
    )
    pae_indexing_convention: Optional[PAEIndexingConvention] = Field(
        default=None,
        description="Explicit indexing convention: 'candidate_sequence' or 'structure_residue_order'"
    )
    pae_mapped_residues: Optional[List[PAEResidueMappingEntry]] = Field(
        default=None,
        description="Per-residue biological mapping for each PAE matrix index"
    )
    pae_is_complete_mapping: Optional[bool] = Field(
        default=None,
        description="True if every PAE index maps 1:1 to a resolved structure residue and candidate position"
    )
    pae_unmapped_indices: List[int] = Field(
        default_factory=list,
        description="PAE matrix indices lacking complete candidate or structure correspondence"
    )
    confidence_warnings: List[str] = Field(default_factory=list, description="Confidence-related diagnostics")

    @field_validator("plddt_values")
    @classmethod
    def validate_plddt(cls, v: Optional[List[float]]) -> Optional[List[float]]:
        if v is not None:
            for val in v:
                if not (0.0 <= val <= 100.0):
                    raise ValueError(f"pLDDT value {val} out of valid [0.0, 100.0] range")
        return v

    @field_validator("mean_plddt")
    @classmethod
    def validate_mean_plddt(cls, v: Optional[float]) -> Optional[float]:
        if v is not None:
            if not (0.0 <= v <= 100.0):
                raise ValueError(f"mean_plddt {v} out of valid [0.0, 100.0] range")
        return v


class StructurePredictionResult(BaseModel):
    """
    Immutable result of structure prediction execution.
    
    Preserves complete provenance, status, timestamps, and error diagnostics.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    prediction_id: str = Field(..., min_length=1, description="Unique prediction job identifier")
    candidate_id: str = Field(..., min_length=1, description="Associated candidate identifier")
    input_sequence: str = Field(..., min_length=1, description="Input amino acid sequence")
    sequence_sha256: str = Field(..., description="SHA-256 hash of input sequence")
    predictor_name: str = Field(..., min_length=1, description="Predictor name")
    predictor_version: str = Field(..., min_length=1, description="Predictor version string")
    checkpoint_version: Optional[str] = Field(default=None, description="Predictor checkpoint/weights version")
    prediction_timestamp: datetime = Field(..., description="UTC timestamp of prediction execution")
    prediction_status: PredictionStatus = Field(..., description="Status of prediction job")
    output_structure_path: Optional[Path] = Field(default=None, description="Path to generated structure file")
    output_structure_format: Optional[StructureFormat] = Field(default=None, description="Format of structure file")
    confidence_metadata: ConfidenceMetadata = Field(default_factory=ConfidenceMetadata, description="Confidence metadata")
    warnings: List[str] = Field(default_factory=list, description="Diagnostic warnings")
    errors: List[str] = Field(default_factory=list, description="Error messages if prediction failed")
    is_mock: bool = Field(default=False, description="Flag explicitly identifying synthetic mock output")
    observed_sequence: Optional[str] = Field(default=None, description="Observed amino acid sequence extracted from structure")
    structure_file_sha256: Optional[str] = Field(default=None, description="Cryptographic SHA-256 hash of structure file")
    selected_chain: Optional[str] = Field(default=None, description="Chain ID selected for structure")
    concordance_classification: Optional[Dict[str, Any]] = Field(default=None, description="Detailed alignment concordance classification")
    partial_coverage_info: Optional[Dict[str, Any]] = Field(default=None, description="Terminal unmodeled coverage details")
    residue_mapping_provenance: Optional[Dict[str, Any]] = Field(default=None, description="Residue index mapping between candidate and structure")

    @model_validator(mode="after")
    def validate_status_and_outputs(self) -> StructurePredictionResult:
        if self.prediction_status == "completed":
            if self.output_structure_path is None:
                raise ValueError("Completed prediction must provide output_structure_path")
            if self.output_structure_format is None:
                raise ValueError("Completed prediction must specify output_structure_format ('pdb' or 'mmcif')")
        elif self.prediction_status == "failed":
            if not self.errors and not self.warnings:
                raise ValueError("Failed prediction must provide at least one error or warning message")
        return self


class StructurePredictorCapabilities(BaseModel):
    """
    Declared capabilities and hardware requirements of a structure prediction backend.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    predictor_name: str = Field(..., min_length=1, description="Unique predictor identifier")
    predictor_version: str = Field(..., min_length=1, description="Predictor software/model version")
    supports_plddt: bool = Field(..., description="Whether predictor produces per-residue pLDDT")
    supports_pae: bool = Field(..., description="Whether predictor produces Predicted Aligned Error")
    is_local: bool = Field(..., description="True if executes locally on host, False if remote API")
    requires_gpu: bool = Field(..., description="True if GPU is mandatory")
    max_sequence_length: Optional[int] = Field(default=None, description="Maximum supported sequence length")
    accepted_input_formats: List[str] = Field(default_factory=lambda: ["raw_sequence"])
    accepted_output_formats: List[StructureFormat] = Field(default_factory=lambda: ["pdb"])
    hardware_requirements: Dict[str, Any] = Field(default_factory=dict, description="Hardware constraints")
    is_mock: bool = Field(default=False, description="Explicit flag if capability represents a mock")
