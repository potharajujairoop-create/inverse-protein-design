"""Input processing package for PDB parsing, chain extraction, and structural validation."""

from input_processing.exceptions import (
    InputProcessingError,
    PDBParsingError,
    ChainSelectionError,
    SequenceExtractionError,
    BackboneExtractionError,
    StructuralValidationError,
)
from input_processing.models import (
    ResidueIdentifier,
    ResidueMapping,
    ValidationMessage,
    ModelCompatibilityStatus,
    ProcessedStructureResult,
)
from input_processing.pdb_parser import ProteinPDBParser, is_protein_residue
from input_processing.chain_selector import ChainSelector
from input_processing.sequence_extractor import SequenceExtractor, ExtractedSequenceData
from input_processing.backbone_extractor import BackboneExtractor, ExtractedBackboneData
from input_processing.backbone_validator import BackboneValidator, ValidationReport
from input_processing.residue_mapper import ResidueMapper
from input_processing.preprocessing import process_target_pdb

__all__ = [
    # Coordinator
    "process_target_pdb",
    # Components
    "ProteinPDBParser",
    "is_protein_residue",
    "ChainSelector",
    "SequenceExtractor",
    "ExtractedSequenceData",
    "BackboneExtractor",
    "ExtractedBackboneData",
    "BackboneValidator",
    "ValidationReport",
    "ResidueMapper",
    # Models
    "ResidueIdentifier",
    "ResidueMapping",
    "ValidationMessage",
    "ModelCompatibilityStatus",
    "ProcessedStructureResult",
    # Exceptions
    "InputProcessingError",
    "PDBParsingError",
    "ChainSelectionError",
    "SequenceExtractionError",
    "BackboneExtractionError",
    "StructuralValidationError",
]
