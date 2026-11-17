"""Exceptions for structure prediction framework."""
from __future__ import annotations


from structure_evaluation.exceptions import (
    MockContaminationError as BaseMockContaminationError,
    StructureEvaluationError,
)


class StructurePredictionError(Exception):
    """Base exception for all structure prediction errors in IPDP-2."""
    pass


class UnsupportedSequenceError(StructurePredictionError):
    """Raised when an input sequence contains unsupported, non-canonical, or invalid characters."""
    pass


class InvalidPredictionRequestError(StructurePredictionError):
    """Raised when a prediction request is malformed, missing parameters, or has hash mismatch."""
    pass


class PredictorUnavailableError(StructurePredictionError):
    """Raised when attempting to execute prediction on an unavailable or unconfigured backend."""
    pass


class ModelLoadingError(StructurePredictionError):
    """Raised when predictor weights, checkpoints, or underlying runtime fail to load."""
    pass


class PredictionTimeoutError(StructurePredictionError):
    """Raised when prediction inference exceeds configured time limit."""
    pass


class PredictionOutOfMemoryError(StructurePredictionError):
    """Raised when prediction inference fails due to system or device Out-Of-Memory (OOM)."""
    pass


class PredictionFailedError(StructurePredictionError):
    """Raised when prediction inference fails due to computational or runtime errors."""
    pass


class PredictionOutputValidationError(StructurePredictionError):
    """Raised when output structure file is missing, empty, or fails structural parser validation."""
    pass


class SequenceStructureMismatchError(StructurePredictionError):
    """Raised when output structure sequence does not match the requested candidate sequence."""
    pass


class AmbiguousChainError(StructurePredictionError):
    """Raised when multiple protein chains exist in an imported structure and no chain_id is specified."""
    pass


class StructureFileNotFoundError(StructurePredictionError):
    """Raised when the specified external structure file does not exist."""
    pass


class MockContaminationError(StructurePredictionError, BaseMockContaminationError):
    """
    Raised when a mock or synthetic structure is detected in a context requiring genuine
    scientific evaluation, ranking, or candidate comparison.
    """
    pass


class PAEValidationError(StructurePredictionError):
    """Raised when a sidecar Predicted Aligned Error (PAE) matrix file is corrupt, non-numeric, or malformed."""
    pass


class AlignmentAmbiguityError(StructurePredictionError):
    """Raised when multiple co-optimal sequence alignments produce conflicting residue mappings."""
    pass


class UnknownPredictorError(StructurePredictionError):
    """Raised when requesting prediction from an unregistered predictor backend."""
    pass


class DuplicatePredictorError(StructurePredictionError):
    """Raised when registering an adapter under a name that is already registered without replacement."""
    pass


class InvalidLifecycleTransitionError(StructurePredictionError):
    """Raised when attempting an illegal prediction lifecycle status transition."""
    pass


class RemoteServiceError(StructurePredictionError):
    """Base exception for all remote structure prediction service failures."""
    pass


class RemoteConnectionError(RemoteServiceError):
    """Raised when connection to remote prediction service fails or is refused."""
    pass


class RemoteTimeoutError(PredictionTimeoutError, RemoteServiceError):
    """Raised when a remote prediction request, read, or polling exceeds configured timeout."""
    pass


class RemoteAuthenticationError(RemoteServiceError):
    """Raised when remote prediction service returns 401 Unauthorized or 403 Forbidden."""
    pass


class RemoteRateLimitError(RemoteServiceError):
    """Raised when remote prediction service returns 429 Too Many Requests."""
    pass


class RemoteResponseValidationError(StructurePredictionError):
    """Raised when remote response violates API contract, schema, or identity invariants."""
    pass


class APIContractViolationError(RemoteResponseValidationError):
    """Raised when remote response violates declared API version or contract specifications."""
    pass


