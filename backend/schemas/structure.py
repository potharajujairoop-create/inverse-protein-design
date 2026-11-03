"""Schemas for structural inputs, PDB parsing, and coordinate representations."""

from typing import List, Dict, Optional
from pydantic import BaseModel, Field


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
