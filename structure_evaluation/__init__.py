"""3D protein structure evaluation and validation module for IPDP-2."""

from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.exceptions import (
    AlignmentError,
    ChainNotFoundError,
    DegenerateGeometryError,
    IncompatibleFormatError,
    InsufficientCoordinatesError,
    NonStandardResidueError,
    StructureEvaluationError,
    StructureParsingError,
    StructureValidationError,
    SuperpositionError,
)
from structure_evaluation.models import (
    AlignedResiduePair,
    FixedAlignmentTMScoreResult,
    NonStandardResidueRecord,
    ResidueAlignmentResult,
    SequenceMismatchRecord,
    StructuralComparisonResult,
    StructureFileMetadata,
    StructureRecord,
    StructureResidue,
    StructureValidationResult,
    SuperpositionResult,
)
from structure_evaluation.residue_alignment import ResidueAligner
from structure_evaluation.rmsd import calculate_ca_rmsd
from structure_evaluation.structure_parser import (
    COMMON_NON_PROTEIN,
    NON_STANDARD_AA_MAP,
    STANDARD_AA_MAP,
    StructureParser,
)
from structure_evaluation.superposition import KabschSuperposition
from structure_evaluation.tm_score import calculate_fixed_alignment_tm_score, compute_d0

__all__ = [
    # Exceptions
    "StructureEvaluationError",
    "StructureParsingError",
    "StructureValidationError",
    "ChainNotFoundError",
    "NonStandardResidueError",
    "IncompatibleFormatError",
    "AlignmentError",
    "SuperpositionError",
    "InsufficientCoordinatesError",
    "DegenerateGeometryError",
    # Models
    "StructureFileMetadata",
    "StructureResidue",
    "NonStandardResidueRecord",
    "SequenceMismatchRecord",
    "StructureValidationResult",
    "StructureRecord",
    "AlignedResiduePair",
    "ResidueAlignmentResult",
    "SuperpositionResult",
    "FixedAlignmentTMScoreResult",
    "StructuralComparisonResult",
    # Parser & Engines
    "StructureParser",
    "ResidueAligner",
    "KabschSuperposition",
    "calculate_ca_rmsd",
    "compute_d0",
    "calculate_fixed_alignment_tm_score",
    "StructuralComparator",
    # Constants
    "STANDARD_AA_MAP",
    "NON_STANDARD_AA_MAP",
    "COMMON_NON_PROTEIN",
]
