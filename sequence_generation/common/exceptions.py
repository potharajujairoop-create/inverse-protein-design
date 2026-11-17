"""Common exceptions for unified inverse-folding model adapters."""
from typing import Optional, Dict, Any


class AdapterError(Exception):
    """Base exception for all inverse-folding adapter errors."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ModelCompatibilityError(AdapterError):
    """Raised when a protein structure does not meet a model's structural requirements."""
    pass


class UnsupportedParameterError(AdapterError):
    """Raised when a caller supplies a parameter or option not supported by the model."""
    pass


class UnsupportedCapabilityError(AdapterError):
    """Raised when an unsupported operational capability (e.g. scoring) is invoked on an adapter."""
    pass


class ModelLoadingError(AdapterError):
    """Raised when an adapter fails to load its neural network weights or checkpoint."""
    pass


class DeviceNotAvailableError(ModelLoadingError):
    """Raised when an explicitly requested compute device (e.g. CUDA) is not available."""
    pass


class CandidateGenerationError(AdapterError):
    """Raised when an error occurs during candidate sequence generation."""
    pass
