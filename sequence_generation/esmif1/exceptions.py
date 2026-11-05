"""Custom typed exceptions for the ESM-IF1 sequence generation adapter."""


class ESMIF1Error(Exception):
    """Base exception for all ESM-IF1 adapter errors."""
    pass


class CheckpointNotFoundError(ESMIF1Error):
    """Raised when an official ESM-IF1 model checkpoint file cannot be found."""
    pass


class ModelLoadingError(ESMIF1Error):
    """Raised when the ESM-IF1 model fails to initialize or deserialize weights."""
    pass


class InputConversionError(ESMIF1Error):
    """Raised when Phase 2 structure coordinates cannot be converted to ESM-IF1 input tensors."""
    pass


class InferenceError(ESMIF1Error):
    """Raised when sequence generation or autoregressive sampling fails."""
    pass


class ScoringError(ESMIF1Error):
    """Raised when sequence conditional log-likelihood scoring fails."""
    pass
