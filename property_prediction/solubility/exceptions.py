"""Custom exceptions for NetSolP solubility prediction scaffold and adapter."""

from property_prediction.base import (
    PropertyPredictionError,
    PredictorConfigurationError,
    PredictorExecutionError,
)


class NetSolPError(PropertyPredictionError):
    """Base exception for all NetSolP-specific errors."""
    pass


class NetSolPConfigurationError(NetSolPError, PredictorConfigurationError):
    """Raised when NetSolP configuration is invalid or assets cannot be resolved."""
    pass


class NetSolPCheckpointError(NetSolPConfigurationError):
    """Raised when required NetSolP checkpoint directory or files are missing/invalid."""
    pass


class NetSolPDirectoryEscapeError(NetSolPCheckpointError):
    """Raised when checkpoint assets attempt directory traversal or escape configured root."""
    pass


class NetSolPRunnerError(NetSolPError, PredictorExecutionError):
    """Raised when NetSolP runner encounters an execution error."""
    pass


class NetSolPRunnerUnavailableError(NetSolPRunnerError):
    """Raised when the real NetSolP runner is invoked but external dependencies or verified upstream interfaces are not installed."""
    pass


class NetSolPEnvironmentError(NetSolPError, PredictorExecutionError):
    """Raised when Python environment fails compatibility policy (e.g., Python 3.13 execution attempt)."""
    pass


class NetSolPResultValidationError(NetSolPError, PredictorExecutionError):
    """Raised when NetSolP prediction output violates scientific or numerical constraints."""
    pass


class NetSolPSequenceLengthError(NetSolPResultValidationError):
    """Raised when sequence exceeds NetSolP maximum supported length (1022 residues)."""
    pass


class NetSolPSequenceMismatchError(NetSolPResultValidationError):
    """Raised when returned prediction output does not match the submitted sequence or hash."""
    pass
