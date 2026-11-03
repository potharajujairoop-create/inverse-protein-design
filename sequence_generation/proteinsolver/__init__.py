"""ProteinSolver sequence generation adapter package."""

from sequence_generation.proteinsolver.exceptions import (
    ProteinSolverError,
    CheckpointNotFoundError,
    ModelLoadingError,
    InputConversionError,
    InferenceError,
)
from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    ProteinSolverInferenceResult,
    PROTEINSOLVER_AMINO_ACIDS,
    AMINO_ACID_TO_IDX,
    AA_TO_INDEX,
    INDEX_TO_AA,
    MASK_TOKEN_INDEX,
)
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.input_converter import ProteinSolverInputConverter
from sequence_generation.proteinsolver.model_loader import (
    ProteinSolverModelLoader,
    MockProteinSolverModel,
)
from sequence_generation.proteinsolver.inference import ProteinSolverInferenceEngine
from sequence_generation.proteinsolver.candidate_converter import ProteinSolverCandidateConverter
from sequence_generation.proteinsolver.adapter import ProteinSolverAdapter

__all__ = [
    # Main Adapter
    "ProteinSolverAdapter",
    # Config
    "ProteinSolverConfig",
    # Components
    "ProteinSolverInputConverter",
    "ProteinSolverModelLoader",
    "MockProteinSolverModel",
    "ProteinSolverInferenceEngine",
    "ProteinSolverCandidateConverter",
    # Models & Constants
    "ProteinSolverInputGraph",
    "ProteinSolverInferenceResult",
    "PROTEINSOLVER_AMINO_ACIDS",
    "AMINO_ACID_TO_IDX",
    "AA_TO_INDEX",
    "INDEX_TO_AA",
    "MASK_TOKEN_INDEX",
    # Exceptions
    "ProteinSolverError",
    "CheckpointNotFoundError",
    "ModelLoadingError",
    "InputConversionError",
    "InferenceError",
]
