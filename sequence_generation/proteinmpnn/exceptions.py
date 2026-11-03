"""Custom exceptions for the ProteinMPNN sequence generation module."""

from typing import Dict, Any, Optional


class ProteinMPNNError(Exception):
    """Base exception for all ProteinMPNN adapter errors."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class CheckpointNotFoundError(ProteinMPNNError):
    """Raised when the specified ProteinMPNN model weights checkpoint does not exist."""
    pass


class ModelLoadingError(ProteinMPNNError):
    """Raised when initializing ProteinMPNN or loading model weights fails."""
    pass


class InputConversionError(ProteinMPNNError):
    """Raised when converting ProcessedStructureResult to ProteinMPNN tensors fails."""
    pass


class InferenceError(ProteinMPNNError):
    """Raised when ProteinMPNN forward evaluation or autoregressive sampling fails."""
    pass
