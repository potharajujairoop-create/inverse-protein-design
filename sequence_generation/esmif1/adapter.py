"""Main ESM-IF1 adapter coordinating input conversion, model loading, inference, and candidate formatting."""

from typing import List, Optional, Tuple
import numpy as np

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.models import (
    ESMIF1InputTensors,
    ESMIF1InferenceResult,
    ESMIF1ModelBundle,
)
from sequence_generation.esmif1.input_converter import ESMIF1InputConverter
from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
from sequence_generation.esmif1.inference import ESMIF1InferenceEngine
from sequence_generation.esmif1.scoring import ESMIF1Scoring
from sequence_generation.esmif1.candidate_converter import ESMIF1CandidateConverter


class ESMIF1Adapter:
    """
    High-level adapter executing ESM-IF1 candidate sequence generation and scoring
    conditioned on target 3D backbone structures parsed and validated in Phase 2.
    """

    def __init__(self, config: Optional[ESMIF1Config] = None):
        self.config = config or ESMIF1Config()
        if not self.config.use_mock and self.config.checkpoint_path is None:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("esmif1", None)
        self.bundle: ESMIF1ModelBundle = ESMIF1ModelLoader.load_model(self.config)
        self.model = self.bundle.model
        self.alphabet = self.bundle.alphabet
        self.engine = ESMIF1InferenceEngine(self.bundle, self.config)

    @property
    def model_name(self) -> str:
        return "esmif1"

    def prepare_input(
        self,
        structure_result: ProcessedStructureResult,
    ) -> ESMIF1InputTensors:
        """
        Transforms Phase 2 ProcessedStructureResult into ESM-IF1 [L, 3, 3] coordinate representation.
        """
        return ESMIF1InputConverter.convert_structure(
            structure_result=structure_result,
            enable_span_masking=self.config.enable_span_masking,
        )

    def generate_candidates(
        self,
        structure_result: ProcessedStructureResult,
    ) -> List[CandidateRecord]:
        """
        Generates candidate sequences conditioned on a Phase 2 validated structure.

        Args:
            structure_result: Processed and validated structure from Phase 2.

        Returns:
            List of unified CandidateRecord instances containing full provenance.
        """
        input_tensors = self.prepare_input(structure_result)
        inference_result = self.engine.sample_candidates(input_tensors)
        return ESMIF1CandidateConverter.convert_results(
            inference_result=inference_result,
            input_tensors=input_tensors,
        )

    def score_sequence(
        self,
        structure_result: ProcessedStructureResult,
        sequence: str,
    ) -> Tuple[float, float, float]:
        """
        Scores an external or native sequence against the structure backbone.

        Args:
            structure_result: ProcessedStructureResult from Phase 2.
            sequence: Target amino acid sequence string (length L).

        Returns:
            Tuple of (ll_fullseq, ll_withcoord, perplexity).
        """
        input_tensors = self.prepare_input(structure_result)
        coords_arr = np.asarray(input_tensors.coords, dtype=np.float32)

        is_mock = getattr(self.bundle, "is_mock", False) if self.bundle else getattr(self.model, "is_mock", False)
        if self.alphabet is not None and not is_mock:
            return ESMIF1Scoring.score_sequence_official(
                self.model, self.alphabet, coords_arr, sequence
            )
        elif hasattr(self.model, "score_sequence") and callable(self.model.score_sequence):
            import torch
            with torch.no_grad():
                log_probs, _ = self.model.score_sequence(coords_arr, sequence)
                log_probs_list = log_probs.cpu().tolist() if hasattr(log_probs, "cpu") else list(log_probs)
            return ESMIF1Scoring.calculate_log_likelihoods(
                coords=coords_arr,
                sequence=sequence,
                per_residue_log_probs=log_probs_list,
            )
        else:
            log_probs_list = [-1.5] * len(sequence)
            return ESMIF1Scoring.calculate_log_likelihoods(
                coords=coords_arr,
                sequence=sequence,
                per_residue_log_probs=log_probs_list,
            )
