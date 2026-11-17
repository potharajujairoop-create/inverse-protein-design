"""Configuration models and environment policy validation for NetSolP."""

from dataclasses import dataclass
import os
from pathlib import Path
import sys
from typing import List, Optional, Set, Tuple, Union

from property_prediction.solubility.exceptions import (
    NetSolPConfigurationError,
    NetSolPEnvironmentError,
)

# Supported upstream model variants verified from PredictionServer/predict.py
# Milestone 7E-7B strictly supports the "Distilled" solubility model.
SUPPORTED_MODEL_VARIANTS: Set[str] = {"Distilled"}
DEFAULT_MODEL_VARIANT: str = "Distilled"

# Supported prediction types for this milestone (solubility only)
SUPPORTED_PREDICTION_TYPES: Set[str] = {"S"}
DEFAULT_PREDICTION_TYPE: str = "S"

# Default subprocess timeout for lightweight runtime environment probing
DEFAULT_PROBE_TIMEOUT_SECONDS: float = 30.0

# Maximum sequence length supported by upstream ESM architecture without truncation.
# Upstream silently truncates at 1022 residues; in IPDP-2, silent truncation is rejected.
MAX_SEQUENCE_LENGTH: int = 1022

# Environment variables for configuration precedence
ENV_NETSOLP_PYTHON: str = "NETSOLP_PYTHON"
ENV_NETSOLP_SOURCE_DIR: str = "NETSOLP_SOURCE_DIR"
ENV_NETSOLP_CHECKPOINT_DIR: str = "NETSOLP_CHECKPOINT_DIR"

# Provisional Python support policy: NetSolP upstream dependencies require Python 3.8 - 3.11.
SUPPORTED_PYTHON_RANGE: Tuple[Tuple[int, int], Tuple[int, int]] = ((3, 8), (3, 11))


@dataclass
class NetSolPConfig:
    """Configuration options for NetSolP adapter and execution runner."""

    python_executable: Optional[Union[str, Path]] = None
    source_dir: Optional[Union[str, Path]] = None
    checkpoint_dir: Optional[Union[str, Path]] = None
    model_variant: str = DEFAULT_MODEL_VARIANT
    prediction_type: str = DEFAULT_PREDICTION_TYPE
    expected_assets: Optional[List[str]] = None
    device: str = "cpu"
    timeout_seconds: float = 120.0
    probe_timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS
    num_threads: Optional[int] = None
    max_batch_chunk_size: Optional[int] = None
    allow_unverified_python: bool = False
    max_sequence_length: int = MAX_SEQUENCE_LENGTH

    def __post_init__(self) -> None:
        # Precedence: Explicit constructor value -> Environment variable -> None
        if self.python_executable is None:
            env_val = os.environ.get(ENV_NETSOLP_PYTHON) or os.environ.get("NETSOLP_PYTHON_EXE")
            if env_val and env_val.strip():
                self.python_executable = Path(env_val.strip())
        elif isinstance(self.python_executable, str):
            self.python_executable = Path(self.python_executable.strip())

        if self.source_dir is None:
            env_val = os.environ.get(ENV_NETSOLP_SOURCE_DIR)
            if env_val and env_val.strip():
                self.source_dir = Path(env_val.strip())
        elif isinstance(self.source_dir, str):
            self.source_dir = Path(self.source_dir.strip())

        if self.checkpoint_dir is None:
            env_val = os.environ.get(ENV_NETSOLP_CHECKPOINT_DIR)
            if env_val and env_val.strip():
                self.checkpoint_dir = Path(env_val.strip())
        elif isinstance(self.checkpoint_dir, str):
            self.checkpoint_dir = Path(self.checkpoint_dir.strip())

        # Validation
        if self.model_variant not in SUPPORTED_MODEL_VARIANTS:
            raise NetSolPConfigurationError(
                f"Unsupported model variant '{self.model_variant}'. "
                f"In this milestone, only 'Distilled' is supported. "
                f"Must be one of: {sorted(list(SUPPORTED_MODEL_VARIANTS))}."
            )

        if self.prediction_type not in SUPPORTED_PREDICTION_TYPES:
            raise NetSolPConfigurationError(
                f"Unsupported prediction type '{self.prediction_type}'. "
                f"In this milestone, only solubility prediction ('S') is supported. "
                f"Must be one of: {sorted(list(SUPPORTED_PREDICTION_TYPES))}."
            )

        if self.device != "cpu":
            raise NetSolPConfigurationError(
                f"Device '{self.device}' is not supported for NetSolP runner. Only 'cpu' is supported."
            )

        if self.timeout_seconds <= 0:
            raise NetSolPConfigurationError(
                f"timeout_seconds must be positive, got {self.timeout_seconds}."
            )

        if self.probe_timeout_seconds <= 0:
            raise NetSolPConfigurationError(
                f"probe_timeout_seconds must be positive, got {self.probe_timeout_seconds}."
            )

        if self.num_threads is not None and self.num_threads <= 0:
            raise NetSolPConfigurationError(
                f"num_threads must be a positive integer if provided, got {self.num_threads}."
            )

        if self.max_batch_chunk_size is not None and self.max_batch_chunk_size <= 0:
            raise NetSolPConfigurationError(
                f"max_batch_chunk_size must be a positive integer if provided, got {self.max_batch_chunk_size}."
            )


def check_python_compatibility(
    version_info: Optional[Tuple[int, ...]] = None,
    allow_unverified: bool = False,
) -> Tuple[bool, str]:
    """Evaluates Python environment compatibility against verified policy.

    Args:
        version_info: Optional sys.version_info tuple. Defaults to sys.version_info.
        allow_unverified: If True, bypass strict Python version policy with a warning.

    Returns:
        Tuple of (is_compatible: bool, message: str).
    """
    if version_info is None:
        version_info = sys.version_info[:2]
    else:
        version_info = version_info[:2]

    major, minor = version_info[0], version_info[1]

    min_ver, max_ver = SUPPORTED_PYTHON_RANGE
    if (major, minor) < min_ver or (major, minor) > max_ver:
        msg = (
            f"Python {major}.{minor} is unsupported. Supported range: ({min_ver[0]}.{min_ver[1]} - "
            f"{max_ver[0]}.{max_ver[1]}). Real NetSolP execution may fail due to dependency mismatches."
        )
        if allow_unverified:
            return True, f"WARNING: {msg} (bypassed by allow_unverified_python=True)"
        return False, msg

    return True, f"Python {major}.{minor} is within supported range ({min_ver[0]}.{min_ver[1]} - {max_ver[0]}.{max_ver[1]})."


def enforce_python_compatibility(
    version_info: Optional[Tuple[int, ...]] = None,
    allow_unverified: bool = False,
) -> None:
    """Raises NetSolPEnvironmentError if Python environment violates policy."""
    compatible, reason = check_python_compatibility(version_info, allow_unverified)
    if not compatible:
        raise NetSolPEnvironmentError(reason)
