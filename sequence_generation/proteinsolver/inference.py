"""Inference engine for running sequence generation with ProteinSolver."""

import time
import random
from typing import List, Dict, Any, Optional
import numpy as np

from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    ProteinSolverInferenceResult,
    PROTEINSOLVER_AMINO_ACIDS,
    INDEX_TO_AA,
    MASK_TOKEN_INDEX,
)
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.exceptions import InferenceError


class ProteinSolverInferenceEngine:
    """Executes sequence generation and scoring using ProteinSolver."""

    def __init__(self, model: Any, config: ProteinSolverConfig):
        self.model = model
        self.config = config

    def sample_candidates(self, graph: ProteinSolverInputGraph) -> ProteinSolverInferenceResult:
        """
        Samples candidate sequences conditioned on the input contact graph.
        
        Args:
            graph: ProteinSolverInputGraph representing the target protein backbone.
            
        Returns:
            ProteinSolverInferenceResult with generated sequences and scores.
            
        Raises:
            InferenceError: If graph dimensions are invalid or inference fails.
        """
        start_time = time.perf_counter()

        if graph.num_nodes <= 0:
            raise InferenceError(
                "Input graph contains no residue nodes (num_nodes <= 0).",
                {"num_nodes": graph.num_nodes}
            )

        if self.config.use_mock or getattr(self.model, "is_mock", False):
            # Run deterministic mock inference for development and testing
            result = self._mock_sample(graph)
        else:
            # Real model execution
            result = self._real_sample(graph)

        duration = time.perf_counter() - start_time
        result.execution_time_seconds = round(duration, 4)
        return result

    def _mock_sample(self, graph: ProteinSolverInputGraph) -> ProteinSolverInferenceResult:
        """Generates deterministic mock candidate sequences without downloading weights."""
        L = graph.num_nodes
        num_candidates = self.config.num_candidates
        temp = self.config.temperature

        # Seed for reproducibility if specified
        rng = np.random.RandomState(self.config.random_seed)

        sampled_sequences: List[str] = []
        log_probs: List[float] = []
        raw_scores: List[float] = []

        # Background amino acid distribution weights (approximate natural protein frequencies)
        natural_freqs = np.array([
            0.082,  # A
            0.014,  # C
            0.054,  # D
            0.067,  # E
            0.039,  # F
            0.071,  # G
            0.023,  # H
            0.059,  # I
            0.058,  # K
            0.096,  # L
            0.024,  # M
            0.041,  # N
            0.047,  # P
            0.039,  # Q
            0.055,  # R
            0.066,  # S
            0.053,  # T
            0.069,  # V
            0.011,  # W
            0.033   # Y
        ])
        
        # Apply temperature scaling to probabilities
        scaled_logits = np.log(natural_freqs) / max(temp, 0.01)
        exp_logits = np.exp(scaled_logits - np.max(scaled_logits))
        probs = exp_logits / np.sum(exp_logits)

        for _ in range(num_candidates):
            # Sample amino acid sequence of length L
            sampled_indices = rng.choice(len(PROTEINSOLVER_AMINO_ACIDS), size=L, p=probs)
            seq = "".join(INDEX_TO_AA[idx] for idx in sampled_indices)
            sampled_sequences.append(seq)

            # Compute pseudo-log-probability and pseudo-perplexity score
            log_prob = float(np.sum(np.log(probs[sampled_indices])))
            normalized_score = float(-log_prob / L)  # Pseudo-perplexity (lower is better native score)

            log_probs.append(round(log_prob, 4))
            raw_scores.append(round(normalized_score, 4))

        return ProteinSolverInferenceResult(
            sequences=sampled_sequences,
            log_probabilities=log_probs,
            raw_scores=raw_scores,
            generation_method="mock_sampling",
            execution_time_seconds=0.0,
            is_mock=True,
            generation_parameters={
                "temperature": self.config.temperature,
                "cutoff_distance": self.config.cutoff_distance,
                "random_seed": self.config.random_seed,
                "sampling_strategy": self.config.sampling_strategy,
            }
        )

    def _real_sample(self, graph: ProteinSolverInputGraph) -> ProteinSolverInferenceResult:
        """
        Executes real ProteinSolver inference once checkpoint and dependencies are available.
        """
        raise InferenceError(
            "Real ProteinSolver model weights have not been approved/downloaded yet. "
            "Please run with use_mock=True until weights download is approved.",
            {"checkpoint_path": self.config.checkpoint_path}
        )
