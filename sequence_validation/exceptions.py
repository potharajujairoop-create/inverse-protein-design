"""Custom exceptions for protein sequence evaluation and validation."""


class SequenceEvaluationError(Exception):
    """Base exception for all sequence evaluation errors."""
    pass


class InvalidSequenceValidationError(SequenceEvaluationError):
    """Raised when sequence validation encounters an irrecoverable format or chemical issue."""
    pass


class AlignmentEvaluationError(SequenceEvaluationError):
    """Raised when sequence alignment against reference sequence fails."""
    pass


class PhysicochemicalCalculationError(SequenceEvaluationError):
    """Raised when biophysical property calculation fails unexpectedly."""
    pass


class ResidueMappingError(SequenceEvaluationError):
    """Raised when mapping between sequence index and PDB residue numbering fails."""
    pass
