"""Inference engine executing autoregressive sequence sampling and likelihood scoring for ESM-IF1."""

import math
import random
import torch
import numpy as np
from typing import Optional, Any, Tuple

from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.exceptions import InferenceError, ScoringError
from sequence_generation.esmif1.models import (
    ESMIF1InputTensors,
    ESMIF1InferenceResult,
    CANONICAL_AMINO_ACIDS,
    ESMIF1ModelBundle,
)
from sequence_generation.esmif1.scoring import ESMIF1Scoring


class ESMIF1InferenceEngine:
    """Orchestrates candidate generation and conditional scoring via ESM-IF1."""

    def __init__(self, model_or_bundle: Any, config: ESMIF1Config, alphabet: Optional[Any] = None):
        if isinstance(model_or_bundle, ESMIF1ModelBundle):
            self.model = model_or_bundle.model
            self.alphabet = model_or_bundle.alphabet
            self.bundle = model_or_bundle
        else:
            self.model = model_or_bundle
            self.alphabet = alphabet or getattr(model_or_bundle, "alphabet", None)
            self.bundle = None

        self.config = config
        if hasattr(self.model, "eval") and callable(self.model.eval):
            self.model.eval()

    def sample_candidates(self, input_tensors: ESMIF1InputTensors) -> ESMIF1InferenceResult:
        """
        Samples candidate sequences conditioned on input backbone coordinates.

        The official ESM-IF1 public API (esm.inverse_folding.gvp_transformer.GVPTransformerModel.sample)
        expects coordinates as a NumPy-compatible array or list of floats of shape [L, 3, 3] (N, CA, C).
        CoordBatchConverter handles padding and conversion to torch tensors internally.

        Args:
            input_tensors: Featurized [L, 3, 3] coordinates and validity masks.

        Returns:
            ESMIF1InferenceResult with generated sequences, likelihood scores, and telemetry.

        Raises:
            InferenceError: If model sampling fails or produces non-canonical tokens.
        """
        coords_arr = np.asarray(input_tensors.coords, dtype=np.float32)
        L = input_tensors.sequence_length

        if coords_arr.shape != (L, 3, 3):
            raise InferenceError(
                f"Expected coordinates array of shape ({L}, 3, 3), got {coords_arr.shape}"
            )

        sequences = []
        scores = []
        ll_fullseq_list = []
        ll_withcoord_list = []
        perplexities = []

        is_mock = getattr(self.model, "is_mock", False)
        if self.bundle is not None and getattr(self.bundle, "is_mock", False):
            is_mock = True

        for i in range(self.config.num_sequences):
            # Seed handling for reproducible stochastic sampling
            if self.config.random_seed is not None:
                current_seed = self.config.random_seed + i
                random.seed(current_seed)
                torch.manual_seed(current_seed)
                if torch.cuda.is_available():
                    torch.cuda.manual_seed_all(current_seed)

            try:
                with torch.no_grad():
                    # Call official public sampling API: model.sample(coords, temperature=...)
                    # Pass coordinates as NumPy ndarray [L, 3, 3] matching official public contract
                    sampled_seq = self.model.sample(
                        coords_arr,
                        temperature=self.config.temperature
                    )
            except Exception as e:
                raise InferenceError(
                    f"ESM-IF1 sampling call failed at candidate iteration {i+1}: {e}"
                ) from e

            if not isinstance(sampled_seq, str):
                raise InferenceError(
                    f"Expected string output from model.sample(), got {type(sampled_seq)}"
                )

            if len(sampled_seq) != L:
                raise InferenceError(
                    f"Generated sequence length ({len(sampled_seq)}) does not match target backbone length ({L})"
                )

            # Strict canonical biological validation
            for pos, aa in enumerate(sampled_seq):
                if aa not in CANONICAL_AMINO_ACIDS:
                    raise InferenceError(
                        f"Non-canonical amino acid '{aa}' at position {pos} in candidate sequence. "
                        f"ESM-IF1 biological output must consist only of the 20 canonical amino acids."
                    )

            # Conditional scoring
            try:
                with torch.no_grad():
                    if self.alphabet is not None and not is_mock:
                        # Official scoring function using real ESM-IF1 model and alphabet
                        ll_full, ll_coord, ppl = ESMIF1Scoring.score_sequence_official(
                            self.model,
                            self.alphabet,
                            coords_arr,
                            sampled_seq,
                        )
                    elif hasattr(self.model, "score_sequence") and callable(self.model.score_sequence):
                        # Test double or custom score_sequence method returning per-residue log_probs
                        log_probs, _ = self.model.score_sequence(coords_arr, sampled_seq)
                        log_probs_list = log_probs.cpu().tolist() if hasattr(log_probs, "cpu") else list(log_probs)
                        ll_full, ll_coord, ppl = ESMIF1Scoring.calculate_log_likelihoods(
                            coords=coords_arr,
                            sequence=sampled_seq,
                            per_residue_log_probs=log_probs_list,
                        )
                    else:
                        # Synthetic baseline score if model has no explicit score_sequence method
                        log_probs_list = [-1.5] * L
                        ll_full, ll_coord, ppl = ESMIF1Scoring.calculate_log_likelihoods(
                            coords=coords_arr,
                            sequence=sampled_seq,
                            per_residue_log_probs=log_probs_list,
                        )
            except Exception as e:
                raise InferenceError(f"Scoring failed for candidate sequence {i+1}: {e}") from e

            # Select primary score based on config.score_mode
            primary_score = ll_coord if self.config.score_mode == "withcoord" and not math.isinf(ll_coord) else ll_full

            sequences.append(sampled_seq)
            scores.append(primary_score)
            ll_fullseq_list.append(ll_full)
            ll_withcoord_list.append(ll_coord)
            perplexities.append(ppl)

        return ESMIF1InferenceResult(
            sequences=sequences,
            scores=scores,
            log_likelihoods_fullseq=ll_fullseq_list,
            log_likelihoods_withcoord=ll_withcoord_list,
            perplexities=perplexities,
            is_mock=is_mock,
            generation_parameters={
                "temperature": self.config.temperature,
                "num_sequences": self.config.num_sequences,
                "random_seed": self.config.random_seed,
                "device": self.config.device,
                "score_mode": self.config.score_mode,
                "enable_span_masking": self.config.enable_span_masking,
            },
        )
