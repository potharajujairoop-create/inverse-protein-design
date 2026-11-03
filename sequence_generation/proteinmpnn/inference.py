"""Inference engine executing candidate generation and scoring with ProteinMPNN."""

import time
from typing import List, Dict, Any
import numpy as np
import torch

from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.models import (
    ProteinMPNNInputTensors,
    ProteinMPNNInferenceResult,
    PROTEINMPNN_CANONICAL_AAS,
    PROTEINMPNN_ALPHABET,
    INDEX_TO_AA,
)
from sequence_generation.proteinmpnn.model import _scores, _S_to_seq
from sequence_generation.proteinmpnn.exceptions import InferenceError


class ProteinMPNNInferenceEngine:
    """Coordinates sequence sampling, temperature scaling, and NLL loss scoring."""

    def __init__(self, model: Any, config: ProteinMPNNConfig):
        self.model = model
        self.config = config

    def sample_candidates(self, input_tensors: ProteinMPNNInputTensors) -> ProteinMPNNInferenceResult:
        """
        Samples candidate amino acid sequences conditioned on structural backbone coordinates.

        Args:
            input_tensors: Prepared structural tensors (X, S, mask, chain_M, residue_idx).

        Returns:
            ProteinMPNNInferenceResult containing generated sequences, NLL scores, and metadata.

        Raises:
            InferenceError: If tensor dimensions are invalid or execution fails.
        """
        start_time = time.perf_counter()

        if input_tensors.sequence_length <= 0:
            raise InferenceError(
                "Input tensors contain zero residues (sequence_length <= 0).",
                {"sequence_length": input_tensors.sequence_length}
            )

        if self.config.use_mock or getattr(self.model, "is_mock", False):
            result = self._mock_sample(input_tensors)
        else:
            result = self._real_sample(input_tensors)

        duration = time.perf_counter() - start_time
        result.execution_time_seconds = round(duration, 4)
        return result

    def _mock_sample(self, input_tensors: ProteinMPNNInputTensors) -> ProteinMPNNInferenceResult:
        """Generates deterministic mock candidate sequences adhering to ProteinMPNN alphabet and fixed positions."""
        L = input_tensors.sequence_length
        num_sequences = self.config.num_sequences
        rng = np.random.RandomState(self.config.random_seed)

        # Standard natural amino acid frequencies for canonical 20 residues
        natural_freqs_dict = {
            "A": 0.082, "C": 0.014, "D": 0.054, "E": 0.067, "F": 0.039,
            "G": 0.071, "H": 0.023, "I": 0.059, "K": 0.058, "L": 0.096,
            "M": 0.024, "N": 0.041, "P": 0.047, "Q": 0.039, "R": 0.055,
            "S": 0.066, "T": 0.053, "V": 0.069, "W": 0.011, "Y": 0.033
        }
        probs = np.array([natural_freqs_dict[aa] for aa in PROTEINMPNN_CANONICAL_AAS])
        probs = probs / np.sum(probs)

        canonical_indices = [PROTEINMPNN_ALPHABET.index(aa) for aa in PROTEINMPNN_CANONICAL_AAS]

        sequences: List[str] = []
        scores: List[float] = []
        recovery_rates: List[float] = []

        native_indices = input_tensors.S
        chain_M = input_tensors.chain_M

        for _ in range(num_sequences):
            sampled_tokens: List[int] = []
            for i in range(L):
                if chain_M[i] == 0.0:
                    # Fixed position: preserve native token
                    sampled_tokens.append(native_indices[i])
                else:
                    chosen = rng.choice(canonical_indices, p=probs)
                    sampled_tokens.append(chosen)

            seq_str = "".join(INDEX_TO_AA[t] for t in sampled_tokens)
            sequences.append(seq_str)

            # Realistic mock NLL score (1.2 to 2.2)
            mock_score = round(float(rng.uniform(1.20, 2.10)), 4)
            scores.append(mock_score)

            # Sequence recovery
            designed_positions = [i for i in range(L) if chain_M[i] > 0.0]
            if designed_positions:
                rec = sum(1 for i in designed_positions if sampled_tokens[i] == native_indices[i]) / len(designed_positions)
            else:
                rec = 1.0
            recovery_rates.append(round(rec, 4))

        return ProteinMPNNInferenceResult(
            sequences=sequences,
            scores=scores,
            sequence_recovery_rates=recovery_rates,
            generation_method="mock_sampling",
            execution_time_seconds=0.0,
            is_mock=True,
            generation_parameters={
                "temperature": self.config.temperature,
                "sampling_strategy": self.config.sampling_strategy,
                "random_seed": self.config.random_seed,
                "model_name": self.config.model_name,
            }
        )

    def _real_sample(self, input_tensors: ProteinMPNNInputTensors) -> ProteinMPNNInferenceResult:
        """Executes real autoregressive sequence generation with the official ProteinMPNN model."""
        device = next(self.model.parameters()).device

        if self.config.random_seed is not None:
            torch.manual_seed(self.config.random_seed)

        # Convert inputs to device batch tensors [1, L, ...]
        X = torch.tensor([input_tensors.X], dtype=torch.float32, device=device)
        S = torch.tensor([input_tensors.S], dtype=torch.long, device=device)
        mask = torch.tensor([input_tensors.mask], dtype=torch.float32, device=device)
        chain_M = torch.tensor([input_tensors.chain_M], dtype=torch.float32, device=device)
        residue_idx = torch.tensor([input_tensors.residue_idx], dtype=torch.long, device=device)
        chain_encoding_all = torch.tensor([input_tensors.chain_encoding_all], dtype=torch.long, device=device)

        sequences: List[str] = []
        scores: List[float] = []
        recovery_rates: List[float] = []

        self.model.eval()

        with torch.no_grad():
            for _ in range(self.config.num_sequences):
                randn = torch.randn(chain_M.shape, device=device)
                sample_dict = self.model.sample(
                    X=X,
                    randn=randn,
                    S_true=S,
                    chain_mask=chain_M,
                    chain_encoding_all=chain_encoding_all,
                    residue_idx=residue_idx,
                    mask=mask,
                    temperature=self.config.temperature,
                    sampling_strategy=self.config.sampling_strategy,
                )
                S_sample = sample_dict["S"]

                # Forward pass using identical decoding order to compute conditional log-probabilities
                log_probs = self.model(
                    X=X,
                    S=S_sample,
                    mask=mask,
                    chain_M=chain_M,
                    residue_idx=residue_idx,
                    chain_encoding_all=chain_encoding_all,
                    randn=randn,
                    use_input_decoding_order=True,
                    decoding_order=sample_dict["decoding_order"]
                )

                mask_for_loss = mask * chain_M
                score_tensor = _scores(S_sample, log_probs, mask_for_loss)
                nll_score = float(score_tensor[0].item())

                # Sequence recovery rate
                total_designed = torch.clamp(mask_for_loss.sum(), min=1.0).item()
                correct_matches = ((S_sample == S) * mask_for_loss).sum().item()
                recovery = float(correct_matches / total_designed)

                seq_str = _S_to_seq(S_sample[0], torch.ones_like(mask[0]))

                sequences.append(seq_str)
                scores.append(round(nll_score, 4))
                recovery_rates.append(round(recovery, 4))

        method_str = "greedy_sampling" if self.config.sampling_strategy == "map" else "autoregressive_sampling"

        return ProteinMPNNInferenceResult(
            sequences=sequences,
            scores=scores,
            sequence_recovery_rates=recovery_rates,
            generation_method=method_str,
            execution_time_seconds=0.0,
            is_mock=False,
            generation_parameters={
                "temperature": self.config.temperature,
                "sampling_strategy": self.config.sampling_strategy,
                "random_seed": self.config.random_seed,
                "model_name": self.config.model_name,
                "checkpoint_path": self.config.checkpoint_path,
            }
        )
