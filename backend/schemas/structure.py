"""Schemas for structural inputs, PDB parsing, and coordinate representations."""

from typing import List, Dict, Optional, Literal
from pydantic import BaseModel, Field

from input_processing.models import (
    ResidueMapping,
    ModelCompatibilityStatus,
    ProcessedStructureResult,
)


class BackboneCoordinates(BaseModel):
    """Backbone atomic coordinates for residues in Cartesian 3D space [Angstroms]."""
    N: List[List[float]] = Field(..., description="Nitrogen coordinates [L, 3]")
    CA: List[List[float]] = Field(..., description="Alpha Carbon coordinates [L, 3]")
    C: List[List[float]] = Field(..., description="Carbonyl Carbon coordinates [L, 3]")
    O: List[List[float]] = Field(..., description="Carbonyl Oxygen coordinates [L, 3]")


class ChainSummary(BaseModel):
    """Basic structural and sequence metrics for a protein chain in a PDB file."""
    chain_id: str
    sequence_length: int
    num_residues: int
    has_missing_backbone: bool
    first_residue_index: Optional[int] = None
    last_residue_index: Optional[int] = None


class ParsedStructurePayload(BaseModel):
    """Cleaned, validated structural payload prepared for downstream inverse folding models."""
    structure_id: str = Field(..., description="Unique structure identifier or filename stem")
    source_filename: str = Field(..., description="Original uploaded PDB filename")
    selected_chain: str = Field(..., description="Target chain ID (e.g. 'A')")
    original_sequence: str = Field(..., description="Native amino acid sequence of the selected chain")
    sequence_length: int = Field(..., description="Number of valid backbone positions")
    coordinates: BackboneCoordinates = Field(..., description="Validated continuous backbone coordinates")
    missing_residues: List[int] = Field(default_factory=list, description="Residue sequence indices missing from backbone")
    missing_atoms: Dict[int, List[str]] = Field(default_factory=dict, description="Residues with missing backbone atoms")
    validation_passed: bool = Field(..., description="True if structure meets continuity and backbone integrity criteria")
    validation_messages: List[str] = Field(default_factory=list, description="Informational warnings or validation errors")


class StructureUploadResponse(BaseModel):
    """Response payload returned upon successful structure upload."""
    structure_id: str = Field(..., description="Unique structure identifier")
    filename: str = Field(..., description="Original uploaded PDB filename")
    available_chains: List[str] = Field(..., description="List of protein chain IDs discovered")
    model_count: int = Field(..., description="Number of models in the structure")
    total_residues: int = Field(..., description="Total protein residues across all chains in model 0")
    message: str = Field(default="Structure uploaded and parsed successfully", description="Status message")


class ChainDiscoveryResponse(BaseModel):
    """Response payload for discovering available chains in an uploaded structure."""
    structure_id: str = Field(..., description="Structure identifier")
    available_chains: List[str] = Field(..., description="List of protein chain IDs discovered")
    chains: List[ChainSummary] = Field(default_factory=list, description="Detailed metrics for each chain")


class StructureProcessRequest(BaseModel):
    """Request payload for preprocessing a selected chain of an uploaded structure."""
    selected_chain_id: Optional[str] = Field(
        None,
        description="Target chain ID (e.g. 'A'). If None and only one chain exists, it will be automatically selected."
    )
    model_index: int = Field(0, description="0-indexed model number to process (defaults to 0)")


class ProcessedStructureResponse(BaseModel):
    """Public, sanitized API response payload representing preprocessed structure results."""
    input_filename: str = Field(
        ...,
        description="Public structure filename or identifier, sanitized to remove server filesystem paths"
    )
    structure_id: str = Field(..., description="Unique structure identifier")
    model_id: int = Field(0, description="PDB model index (0-indexed)")
    available_chains: List[str] = Field(..., description="All protein chains identified in the structure")
    selected_chain: str = Field(..., description="Chain ID chosen for sequence generation")
    extracted_sequence: str = Field(..., description="Extracted canonical amino acid sequence")
    sequence_length: int = Field(..., description="Total length of the extracted protein sequence")
    backbone_coordinates: Dict[str, List[Optional[List[float]]]] = Field(
        ...,
        description="Coordinates for 'N', 'CA', 'C', 'O' where missing atoms are None"
    )
    residue_mappings: List[ResidueMapping] = Field(..., description="Complete index mapping for each residue")
    missing_atoms: Dict[int, List[str]] = Field(
        default_factory=dict,
        description="Map of sequence_index -> list of missing backbone atom names"
    )
    missing_residues: List[int] = Field(
        default_factory=list,
        description="Identified sequence gap indices"
    )
    chain_breaks: List[int] = Field(
        default_factory=list,
        description="Sequence indices where physical distance between consecutive residues exceeds threshold"
    )
    validation_errors: List[str] = Field(default_factory=list, description="Critical errors blocking execution")
    validation_warnings: List[str] = Field(default_factory=list, description="Warnings that may degrade quality")
    informational_messages: List[str] = Field(default_factory=list, description="Informational processing notes")
    validation_status: Literal["PASSED", "WARNINGS", "FAILED"] = Field(..., description="Overall validation status")
    proteinsolver_compatible: bool = Field(..., description="True if compatible with ProteinSolver")
    proteinsolver_status: ModelCompatibilityStatus = Field(..., description="ProteinSolver evaluation details")
    proteinmpnn_compatible: bool = Field(..., description="True if compatible with ProteinMPNN")
    proteinmpnn_status: ModelCompatibilityStatus = Field(..., description="ProteinMPNN evaluation details")
    esmif1_compatible: bool = Field(..., description="True if compatible with ESM-IF1")
    esmif1_status: ModelCompatibilityStatus = Field(..., description="ESM-IF1 evaluation details")

    @classmethod
    def from_processed_result(
        cls,
        result: ProcessedStructureResult,
        safe_filename: str
    ) -> "ProcessedStructureResponse":
        """Construct a sanitized API response replacing server filesystem paths with safe public filename."""
        raw_data = result.model_dump() if hasattr(result, "model_dump") else result.dict()
        data = dict(raw_data)
        data["input_filename"] = safe_filename
        return cls(**data)
