"""Custom structured exceptions for input processing."""

from typing import Optional, Dict, Any


class InputProcessingError(Exception):
    """Base exception for all input processing failures."""
    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            return f"{self.message} | Details: {self.details}"
        return self.message


class PDBParsingError(InputProcessingError):
    """Raised when parsing a PDB file fails or the file format is corrupt."""
    pass


class ChainSelectionError(InputProcessingError):
    """Raised when requested chain is missing, invalid, or ambiguous."""
    pass


class SequenceExtractionError(InputProcessingError):
    """Raised when sequence extraction fails or unsupported residues cannot be handled."""
    pass


class BackboneExtractionError(InputProcessingError):
    """Raised when backbone coordinates cannot be extracted or are invalid."""
    pass


class StructuralValidationError(InputProcessingError):
    """Raised when severe structural violations preclude downstream modeling."""
    pass
