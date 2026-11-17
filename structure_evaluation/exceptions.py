"""Domain-specific exceptions for 3D structure evaluation, parsing, and validation."""


class StructureEvaluationError(Exception):
    """Base exception for all structure evaluation and parsing errors."""
    pass


class StructureParsingError(StructureEvaluationError):
    """Raised when a structure file (PDB/mmCIF) cannot be read or parsed."""
    pass


class StructureValidationError(StructureEvaluationError):
    """Raised when a structure violates mandatory structural or biological requirements."""
    pass


class ChainNotFoundError(StructureEvaluationError):
    """Raised when a specified chain identifier is not found in the structure."""
    pass


class NonStandardResidueError(StructureEvaluationError):
    """Raised when an unrecognized non-standard residue cannot be mapped to a canonical equivalent."""
    pass


class IncompatibleFormatError(StructureEvaluationError):
    """Raised when an unsupported file format or extension is provided."""
    pass


class AlignmentError(StructureEvaluationError):
    """Raised when sequence-based residue alignment fails or cannot be resolved."""
    pass


class SuperpositionError(StructureEvaluationError):
    """Base exception for structural coordinate superposition failures."""
    pass


class InsufficientCoordinatesError(SuperpositionError):
    """Raised when fewer than 3 valid mapped coordinate pairs are available for 3D superposition."""
    pass


class DegenerateGeometryError(SuperpositionError):
    """Raised when coordinate pairs exhibit degenerate, planar, or collinear geometry."""
    pass


class MockContaminationError(StructureEvaluationError):
    """Raised when a mock or synthetic structure is detected in a context requiring genuine scientific evaluation."""
    pass

