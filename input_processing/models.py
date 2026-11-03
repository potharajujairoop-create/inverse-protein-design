"""Data structures and schemas for input processing."""

from typing import List, Dict, Optional, Any, Literal
from pydantic import BaseModel, Field


class ResidueIdentifier(BaseModel):
    """PDB-specific residue identifier combining chain, sequence number, and insertion code."""
    chain_id: str = Field(..., description="PDB chain identifier, e.g. 'A'")
    resseq: int = Field(..., description="PDB residue sequence number (can be negative or non-zero)")
    icode: str = Field(" ", description="PDB insertion code (' ' if none)")
    resname: str = Field(..., description="Three-letter amino acid code, e.g. 'ALA'")
    hetero_flag: str = Field(" ", description="PDB record type (' ' for ATOM, 'H_' or 'W' for HETATM)")

    @property
    def formatted_id(self) -> str:
        """Human-readable identifier string, e.g. 'A:ALA:42' or 'A:GLY:42A'."""
        icode_str = f"^{self.icode.strip()}" if self.icode.strip() else ""
        return f"{self.chain_id}:{self.resname}:{self.resseq}{icode_str}"


class ResidueMapping(BaseModel):
    """Mapping between 0-indexed sequence position, PDB residue identifier, and backbone status."""
    sequence_index: int = Field(..., description="0-indexed position in extracted sequence")
    pdb_resseq: int = Field(..., description="Original PDB residue number")
    pdb_icode: str = Field(" ", description="Original PDB insertion code")
    amino_acid_1: str = Field(..., description="One-letter amino acid code")
    amino_acid_3: str = Field(..., description="Three-letter amino acid code")
    is_standard: bool = Field(True, description="True if canonical 20 amino acid")
    has_complete_backbone: bool = Field(True, description="True if all N, CA, C, O atoms are present")
    missing_atoms: List[str] = Field(default_factory=list, description="Missing backbone atom names")


class ValidationMessage(BaseModel):
    """Structured validation finding categorizing severity, code, and affected residue."""
    level: Literal["CRITICAL", "WARNING", "INFO"] = Field(..., description="Severity level")
    code: str = Field(..., description="Short machine-readable issue code, e.g. 'MISSING_CA'")
    message: str = Field(..., description="Detailed description of the issue")
    sequence_index: Optional[int] = Field(None, description="0-indexed sequence position if residue-specific")
    pdb_resseq: Optional[int] = Field(None, description="PDB residue sequence number if applicable")
    details: Dict[str, Any] = Field(default_factory=dict, description="Supplementary context data")


class ModelCompatibilityStatus(BaseModel):
    """Compatibility evaluation for a specific inverse-folding model."""
    compatible: bool = Field(..., description="True if structure satisfies model's input requirements")
    issues: List[str] = Field(default_factory=list, description="List of issues preventing or qualifying compatibility")


class ProcessedStructureResult(BaseModel):
    """Standardized output payload produced by the input processing pipeline."""
    input_filename: str = Field(..., description="Source PDB file path or filename")
    structure_id: str = Field(..., description="Identifier extracted from PDB header or filename stem")
    model_id: int = Field(0, description="PDB model index (0-indexed)")
    available_chains: List[str] = Field(..., description="All protein chains identified in the structure")
    selected_chain: str = Field(..., description="Chain ID chosen for sequence generation")
    extracted_sequence: str = Field(..., description="Extracted canonical amino acid sequence")
    sequence_length: int = Field(..., description="Total length of the extracted protein sequence")
    
    # Coordinates: mapping atom_name -> List of [x, y, z] or None
    # Shape of each atom list is [sequence_length, 3] with None for missing atoms
    backbone_coordinates: Dict[str, List[Optional[List[float]]]] = Field(
        ...,
        description="Coordinates for 'N', 'CA', 'C', 'O' where missing atoms are None"
    )
    
    # Residue mappings and missingness
    residue_mappings: List[ResidueMapping] = Field(..., description="Complete index mapping for each residue")
    missing_atoms: Dict[int, List[str]] = Field(
        default_factory=dict,
        description="Map of sequence_index -> list of missing backbone atom names"
    )
    missing_residues: List[int] = Field(
        default_factory=list,
        description="Identified sequence gap indices (based on PDB numbering gaps or SEQRES)"
    )
    chain_breaks: List[int] = Field(
        default_factory=list,
        description="Sequence indices where physical distance between consecutive residues exceeds threshold"
    )
    
    # Validation messages
    validation_errors: List[str] = Field(default_factory=list, description="Critical errors blocking execution")
    validation_warnings: List[str] = Field(default_factory=list, description="Warnings that may degrade quality")
    informational_messages: List[str] = Field(default_factory=list, description="Informational processing notes")
    validation_status: Literal["PASSED", "WARNINGS", "FAILED"] = Field(..., description="Overall validation status")
    
    # Model-specific compatibility evaluations
    proteinsolver_compatible: bool = Field(..., description="True if compatible with ProteinSolver")
    proteinsolver_status: ModelCompatibilityStatus = Field(..., description="ProteinSolver evaluation details")
    proteinmpnn_compatible: bool = Field(..., description="True if compatible with ProteinMPNN")
    proteinmpnn_status: ModelCompatibilityStatus = Field(..., description="ProteinMPNN evaluation details")
    esmif1_compatible: bool = Field(..., description="True if compatible with ESM-IF1")
    esmif1_status: ModelCompatibilityStatus = Field(..., description="ESM-IF1 evaluation details")
