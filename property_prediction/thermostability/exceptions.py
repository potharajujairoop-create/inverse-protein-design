"""Custom exceptions for TmProt remote batch export, import, and validation."""

from typing import Optional, Dict, Any


class TmProtBatchError(Exception):
    """Base exception for all TmProt batch processing errors."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class TmProtBatchExportError(TmProtBatchError):
    """Raised when batch export packaging or validation fails."""
    pass


class TmProtBatchImportError(TmProtBatchError):
    """Raised when batch import or validation fails critically."""
    pass


class TmProtSequenceValidationError(TmProtBatchExportError):
    """Raised when candidate amino acid sequence contains non-canonical residues or is empty."""
    pass


class TmProtCandidateMappingError(TmProtBatchImportError):
    """Raised when candidate IDs are duplicated, missing, or unexpected in remote results."""
    pass


class TmProtSequenceMismatchError(TmProtBatchImportError):
    """Raised when imported result sequence SHA-256 does not match export manifest."""
    pass


class TmProtScoreValidationError(TmProtBatchImportError):
    """Raised when prediction score is non-finite, invalid, or inconsistent with status."""
    pass


class TmProtManifestVersionError(TmProtBatchImportError):
    """Raised when manifest schema version is unsupported or missing."""
    pass


class TmProtProvenanceError(TmProtBatchImportError):
    """Raised when model provenance or execution metadata is missing or corrupted."""
    pass
