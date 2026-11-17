"""Common interfaces, types, and model wrappers for inverse-folding sequence generation."""

from sequence_generation.common.exceptions import (
    AdapterError,
    ModelCompatibilityError,
    UnsupportedParameterError,
    UnsupportedCapabilityError,
    ModelLoadingError,
    DeviceNotAvailableError,
    CandidateGenerationError,
)
from sequence_generation.common.capabilities import ModelCapabilities
from sequence_generation.common.adapter_types import (
    GenerationRequest,
    ScoringRequest,
    ScoringResult,
)
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.wrappers import (
    ProteinSolverWrapper,
    ProteinMPNNWrapper,
    ESMIF1Wrapper,
)
from sequence_generation.common.checkpoint_resolution import (
    get_project_root,
    get_canonical_relative_path,
    resolve_canonical_checkpoint_path,
    resolve_checkpoint_path,
    CANONICAL_CHECKPOINTS,
)

__all__ = [
    # Base Adapter
    "BaseInverseFoldingAdapter",
    # Capabilities & Types
    "ModelCapabilities",
    "GenerationRequest",
    "ScoringRequest",
    "ScoringResult",
    # Model Wrappers
    "ProteinSolverWrapper",
    "ProteinMPNNWrapper",
    "ESMIF1Wrapper",
    # Checkpoint Resolution
    "get_project_root",
    "get_canonical_relative_path",
    "resolve_canonical_checkpoint_path",
    "resolve_checkpoint_path",
    "CANONICAL_CHECKPOINTS",
    # Exceptions
    "AdapterError",
    "ModelCompatibilityError",
    "UnsupportedParameterError",
    "UnsupportedCapabilityError",
    "ModelLoadingError",
    "DeviceNotAvailableError",
    "CandidateGenerationError",
]
