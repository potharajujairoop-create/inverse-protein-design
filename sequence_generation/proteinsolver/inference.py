"""Inference engine for running sequence generation with official ProteinSolver."""

import time
from typing import List, Dict, Any
import numpy as np

from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    ProteinSolverInferenceResult,
    PROTEINSOLVER_AMINO_ACIDS,
    INDEX_TO_AA,
)
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.exceptions import InferenceError


class ProteinSolverInferenceEngine:
    """Executes sequence generation and scoring conforming to official ProteinSolver procedures."""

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
        """Generates deterministic mock candidate sequences adhering to official ProteinSolver vocabulary."""
        L = graph.num_nodes
        num_candidates = self.config.num_candidates
        temp = self.config.temperature

        # Seed for reproducibility if specified
        rng = np.random.RandomState(self.config.random_seed)

        sampled_sequences: List[str] = []
        log_probs: List[float] = []
        raw_scores: List[float] = []

        # Background amino acid distribution ordered to match PROTEINSOLVER_AMINO_ACIDS:
        # ["G", "V", "A", "L", "I", "C", "M", "F", "W", "P", "D", "E", "S", "T", "Y", "Q", "N", "K", "R", "H"]
        natural_freqs_dict = {
            "G": 0.071, "V": 0.069, "A": 0.082, "L": 0.096, "I": 0.059,
            "C": 0.014, "M": 0.024, "F": 0.039, "W": 0.011, "P": 0.047,
            "D": 0.054, "E": 0.067, "S": 0.066, "T": 0.053, "Y": 0.033,
            "Q": 0.039, "N": 0.041, "K": 0.058, "R": 0.055, "H": 0.023
        }
        natural_freqs = np.array([natural_freqs_dict[aa] for aa in PROTEINSOLVER_AMINO_ACIDS])
        
        # Apply temperature scaling
        scaled_logits = np.log(natural_freqs) / max(temp, 0.01)
        exp_logits = np.exp(scaled_logits - np.max(scaled_logits))
        probs = exp_logits / np.sum(exp_logits)

        for _ in range(num_candidates):
            # Sample amino acid sequence of length L using official vocabulary indices
            sampled_indices = rng.choice(len(PROTEINSOLVER_AMINO_ACIDS), size=L, p=probs)
            seq = "".join(INDEX_TO_AA[idx] for idx in sampled_indices)
            sampled_sequences.append(seq)

            # In official ProteinSolver (ps_process.py):
            # sum_logproba = x_proba.log().mean().item()
            # pseudo_perplexity = exp(-sum_logproba)
            mean_log_prob = float(np.mean(np.log(probs[sampled_indices])))
            pseudo_ppl = float(np.exp(-mean_log_prob))

            log_probs.append(round(mean_log_prob, 4))
            raw_scores.append(round(pseudo_ppl, 4))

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
                "value_selection_strategy": self.config.value_selection_strategy,
            }
        )

    def _real_sample(self, graph: ProteinSolverInputGraph) -> ProteinSolverInferenceResult:
        """
        Executes real ProteinSolver inference using official iterative unmasking procedure.
        Directly matches official proteinsolver/utils/protein_design.py design_sequence().
        """
        import torch
        from torch_geometric.utils import remove_self_loops
        from sequence_generation.proteinsolver.models import MASK_TOKEN_INDEX

        if self.config.random_seed is not None:
            torch.manual_seed(self.config.random_seed)

        device = next(self.model.parameters()).device
        num_candidates = self.config.num_candidates
        temp = max(self.config.temperature, 0.01)
        strategy = self.config.value_selection_strategy
        random_pos = self.config.random_position

        # Convert graph representations to device tensors
        edge_index = torch.tensor(graph.edge_index, dtype=torch.long, device=device)
        edge_attr = torch.tensor(graph.edge_attr, dtype=torch.float32, device=device) if graph.edge_attr else None
        if edge_index.numel() > 0:
            edge_index, edge_attr = remove_self_loops(edge_index, edge_attr)

        sampled_sequences: List[str] = []
        log_probs: List[float] = []
        raw_scores: List[float] = []

        self.model.eval()

        for _ in range(num_candidates):
            x = torch.tensor(graph.node_features, dtype=torch.long, device=device).clone()
            x_proba = torch.zeros(graph.num_nodes, dtype=torch.float32, device=device)
            mask = (x == MASK_TOKEN_INDEX)
            index_array = torch.arange(graph.num_nodes, device=device)

            with torch.no_grad():
                while mask.any():
                    logits = self.model(x, edge_index, edge_attr)
                    scaled_logits = logits / temp
                    output_proba = torch.softmax(scaled_logits, dim=-1)

                    masked_indices = index_array[mask]
                    max_probas_per_pos, _ = output_proba.max(dim=-1)
                    masked_max_probas = max_probas_per_pos[mask]

                    if random_pos:
                        subindex = torch.randint(0, masked_max_probas.size(0), (1,), device=device).item()
                    else:
                        subindex = masked_max_probas.argmax().item()

                    target_pos = masked_indices[subindex].item()
                    pos_probas = output_proba[target_pos]

                    if strategy == "map":
                        chosen_proba, chosen_aa_tensor = pos_probas.max(dim=0)
                        chosen_aa = chosen_aa_tensor.item()
                        chosen_proba_val = chosen_proba.item()
                    elif strategy == "multinomial":
                        chosen_aa = torch.multinomial(pos_probas, 1).item()
                        chosen_proba_val = pos_probas[chosen_aa].item()
                    else:
                        raise InferenceError(
                            f"Unsupported value_selection_strategy: {strategy}",
                            {"strategy": strategy}
                        )

                    x[target_pos] = chosen_aa
                    x_proba[target_pos] = chosen_proba_val
                    mask = (x == MASK_TOKEN_INDEX)

            seq = "".join(INDEX_TO_AA[idx] for idx in x.tolist())
            sampled_sequences.append(seq)

            # Official scoring: mean log probability and pseudo-perplexity
            mean_log_prob = float(torch.log(torch.clamp(x_proba, min=1e-12)).mean().item())
            pseudo_ppl = float(np.exp(-mean_log_prob))

            log_probs.append(round(mean_log_prob, 4))
            raw_scores.append(round(pseudo_ppl, 4))

        return ProteinSolverInferenceResult(
            sequences=sampled_sequences,
            log_probabilities=log_probs,
            raw_scores=raw_scores,
            generation_method="iterative_sampling",
            execution_time_seconds=0.0,
            is_mock=False,
            generation_parameters={
                "temperature": self.config.temperature,
                "cutoff_distance": self.config.cutoff_distance,
                "random_seed": self.config.random_seed,
                "value_selection_strategy": self.config.value_selection_strategy,
                "random_position": self.config.random_position,
                "checkpoint_path": self.config.checkpoint_path,
            }
        )
