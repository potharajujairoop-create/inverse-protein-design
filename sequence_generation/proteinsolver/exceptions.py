"""Exceptions specific to the ProteinSolver generation adapter."""

from typing import Optional, Dict, Any


class ProteinSolverError(Exception):
    """Base exception for all ProteinSolver adapter operations."""
    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            return f"{self.message} | Details: {self.details}"
        return self.message


class CheckpointNotFoundError(ProteinSolverError):
    """Raised when pretrained weights or checkpoint file cannot be located."""
    pass


class ModelLoadingError(ProteinSolverError):
    """Raised when loading or initializing the ProteinSolver neural network fails."""
    pass


class InputConversionError(ProteinSolverError):
    """Raised when transforming Phase 2 structural results into contact graph fails."""
    pass


class InferenceError(ProteinSolverError):
    """Raised during model forward pass or candidate sampling."""
    pass
