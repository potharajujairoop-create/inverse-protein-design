"""Custom exception hierarchy for S4PRED secondary structure prediction."""


class S4PREDError(Exception):
    """Base exception for all S4PRED errors."""
    pass


class S4PREDCheckpointError(S4PREDError):
    """Raised when S4PRED checkpoint weights are missing, malformed, or corrupted."""
    pass


class S4PREDSequenceValidationError(S4PREDError):
    """Raised when an input sequence fails validation (e.g. empty or non-canonical)."""
    pass


class S4PREDModelNotLoadedError(S4PREDError):
    """Raised when inference is attempted before loading the S4PRED model."""
    pass


class S4PREDInferenceError(S4PREDError):
    """Raised when runtime inference execution fails."""
    pass
