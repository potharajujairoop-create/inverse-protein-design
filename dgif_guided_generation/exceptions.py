"""Exceptions for Discriminator-Guided Inverse Folding (DGIF)."""
from typing import Optional, Dict, Any


class DGIFError(Exception):
    """Base exception for all DGIF-related errors."""

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidGuidanceConfigError(DGIFError):
    """Raised when DGIF guidance configuration parameters violate constraints."""
    pass


class DiscriminatorError(DGIFError):
    """Base exception for property discriminator errors."""
    pass


class DiscriminatorWeightsMissingError(DiscriminatorError):
    """
    Raised when a requested discriminator checkpoint does not exist.
    
    Strict scientific safety rule: missing checkpoints must NEVER silently fall back
    to uninitialized or random weights.
    """
    pass


class DiscriminatorCorruptedWeightsError(DiscriminatorError):
    """Raised when a checkpoint file cannot be deserialized or fails integrity/checksum checks."""
    pass


class DiscriminatorArchitectureMismatchError(DiscriminatorError):
    """Raised when loaded checkpoint state_dict does not match expected model architecture."""
    pass


class MockSafetyViolationError(DGIFError):
    """Raised when a mock discriminator is attempted to be passed as a verified biological predictor."""
    pass


class RepresentationExtractionError(DGIFError):
    """Raised when extraction of ESM-IF1 encoder or decoder representations fails."""
    pass


class ObjectiveContractError(DGIFError):
    """Base exception for DGIF guidance objective contract and validation errors."""
    pass


class InvalidObjectiveModeError(ObjectiveContractError):
    """Raised when an unrecognized objective mode is requested."""
    pass


class InvalidPropertyModeError(ObjectiveContractError):
    """Raised when an unrecognized property selection mode is requested."""
    pass


class IncompatibleObjectiveDimensionsError(ObjectiveContractError):
    """Raised when discriminator output dimensions do not match objective contract requirements."""
    pass


class UnverifiedSemanticsError(ObjectiveContractError):
    """
    Raised when an execution path requires verified training semantics or validated
    representation distributions, but the configured objective is unverified/unvalidated.
    """
    pass


class GuidanceSessionError(DGIFError):
    """Base exception for DGIF guidance session errors."""
    pass


class InvalidSessionStateError(GuidanceSessionError):
    """Raised when an operation is attempted in an invalid session lifecycle state."""
    pass


class SessionClosedError(GuidanceSessionError):
    """Raised when an operation is attempted on a closed session."""
    pass


class SessionValidationError(GuidanceSessionError):
    """Raised when session validation fails against required contracts or compatibility checks."""
    pass


class KVCacheCompatibilityError(GuidanceSessionError):
    """Raised when ESM-IF1 decoder incremental state violates KV cache compatibility contracts."""
    pass


class PredictorIncompatibleError(GuidanceSessionError):
    """Raised when a property discriminator is structurally or dimensionally incompatible with session."""
    pass


class ExecutionPolicyViolationError(GuidanceSessionError):
    """Raised when a session configuration violates the selected execution policy."""
    pass


# =============================================================================
# KV-Cache Perturbation Engine Exceptions (Phase 4A.2C.1)
# =============================================================================

class KVCachePerturbationError(DGIFError):
    """Base exception for all KV-cache perturbation engine errors."""
    pass


class MissingSelfAttentionCacheError(KVCachePerturbationError):
    """Raised when required self-attention cache buffers are missing from incremental state."""
    pass


class MissingKVCacheEntryError(KVCachePerturbationError):
    """Raised when prev_key or prev_value is missing from an attention buffer."""
    pass


class InvalidCacheTensorShapeError(KVCachePerturbationError):
    """Raised when a cached key or value tensor violates expected dimensions [1, 8, t, 64]."""
    pass


class NonFiniteLossError(KVCachePerturbationError):
    """Raised when a computed guidance loss is NaN or infinite."""
    pass


class NonFiniteGradientError(KVCachePerturbationError):
    """Raised when gradients computed with respect to KV-cache contain NaN or infinite values."""
    pass


class MissingGradientError(KVCachePerturbationError):
    """Raised when a self-attention KV target fails to receive gradients from guidance loss."""
    pass


class CrossAttentionMutationError(KVCachePerturbationError):
    """Raised when cross-attention cache tensors are modified or mutated during perturbation."""
    pass


class UnsupportedCacheOwnershipError(KVCachePerturbationError):
    """Raised when cache ownership mode does not permit perturbation (e.g. metadata_only)."""
    pass


# =============================================================================
# Guidance Objective Evaluation Exceptions (Phase 4A.2C.2)
# =============================================================================

class GuidanceObjectiveError(DGIFError):
    """Base exception for guidance objective evaluation errors."""
    pass


class InvalidDistributionError(GuidanceObjectiveError):
    """Raised when logits, probabilities, or distributions contain invalid shapes or non-finite values."""
    pass


class DisabledPropertyEvaluationError(GuidanceObjectiveError):
    """Raised when evaluation is attempted on a disabled property discriminator."""
    pass


# =============================================================================
# Guided Generator Exceptions (Phase 4A.2C.3.2.1)
# =============================================================================

class GuidedGenerationError(DGIFError):
    """Base exception for all DGIF guided sequence generation errors."""
    pass


class InvalidCoordinatesError(GuidedGenerationError):
    """Raised when backbone coordinates fail geometric or numerical validation."""
    pass


class TokenPolicyViolationError(GuidedGenerationError):
    """Raised when a forbidden token is sampled or canonical masking fails."""
    pass


class IncompleteSequenceError(GuidedGenerationError):
    """Raised when generated sequence length does not match target backbone length."""
    pass


class GenerationFailureError(GuidedGenerationError):
    """Raised when an autoregressive decoding step encounters unrecoverable failure."""
    pass



