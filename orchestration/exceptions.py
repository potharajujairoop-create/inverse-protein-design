"""Exceptions for the unified inverse-folding orchestrator."""
from typing import Optional, Dict, Any


class OrchestrationError(Exception):
    """Base exception for all orchestration-level errors."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidModelSelectionError(OrchestrationError):
    """Raised when an invalid, empty, or unknown model identifier is requested."""
    pass


class AllModelsFailedError(OrchestrationError):
    """Raised when all selected models fail execution or are incompatible (if strict mode is enabled)."""
    pass


class AggregationError(OrchestrationError):
    """Base exception for errors during candidate aggregation and deduplication."""
    pass


class InvalidSequenceError(AggregationError):
    """Raised when a candidate sequence fails validation or normalization."""
    pass

