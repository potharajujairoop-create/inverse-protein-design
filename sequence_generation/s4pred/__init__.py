"""S4PRED single-sequence secondary structure prediction package for IPDP-2."""
from sequence_generation.s4pred.config import S4PREDConfig
from sequence_generation.s4pred.adapter import S4PREDPredictor
from sequence_generation.s4pred.exceptions import (
    S4PREDError,
    S4PREDCheckpointError,
    S4PREDSequenceValidationError,
    S4PREDModelNotLoadedError,
    S4PREDInferenceError,
)
from sequence_generation.s4pred.models import (
    SecondaryStructureState,
    ResidueSecondaryStructurePrediction,
    CandidateSecondaryStructurePrediction,
    BatchSecondaryStructurePrediction,
    TargetSecondaryStructureComparison,
)
from sequence_generation.s4pred.psea_evaluator import (
    assign_target_psea,
    compare_prediction_to_target,
)
from sequence_generation.s4pred.checkpoint_resolver import (
    resolve_s4pred_checkpoint_dir,
    verify_s4pred_checkpoints,
)

__all__ = [
    "S4PREDConfig",
    "S4PREDPredictor",
    "S4PREDError",
    "S4PREDCheckpointError",
    "S4PREDSequenceValidationError",
    "S4PREDModelNotLoadedError",
    "S4PREDInferenceError",
    "SecondaryStructureState",
    "ResidueSecondaryStructurePrediction",
    "CandidateSecondaryStructurePrediction",
    "BatchSecondaryStructurePrediction",
    "TargetSecondaryStructureComparison",
    "assign_target_psea",
    "compare_prediction_to_target",
    "resolve_s4pred_checkpoint_dir",
    "verify_s4pred_checkpoints",
]
