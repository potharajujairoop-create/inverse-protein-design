"""Scoring module computing sequence conditional log-likelihood and perplexity for ESM-IF1."""

import math
from typing import Tuple, List, Union, Any, Optional, Callable
import numpy as np

from sequence_generation.esmif1.exceptions import ScoringError
from sequence_generation.esmif1.models import CANONICAL_AMINO_ACIDS


class ESMIF1Scoring:
    """
    Evaluates conditional log-likelihoods of amino acid sequences given backbone 3D coordinates.

    Note on Score Interpretation:
    Conditional log-likelihood (ll_fullseq, ll_withcoord) and perplexity (exp(-LL))
    are statistical sequence-structure compatibility measures under the generative model.
    They do NOT represent physical thermodynamic stability (ddG), melting temperature (Tm),
    expression yield, or aqueous solubility.
    """

    @staticmethod
    def compute_perplexity(log_likelihood: float) -> float:
        """
        Derives perplexity from average conditional log-likelihood:
        PPL = exp(-LL).

        Args:
            log_likelihood: Average log-likelihood (typically negative or near zero).

        Returns:
            Perplexity metric (lower is better, theoretical minimum = 1.0).
        """
        if math.isnan(log_likelihood):
            return float("inf")
        if math.isinf(log_likelihood) and log_likelihood < 0:
            return float("inf")
        try:
            return float(math.exp(-log_likelihood))
        except OverflowError:
            return float("inf")

    @classmethod
    def score_sequence_official(
        cls,
        model: Any,
        alphabet: Any,
        coords: Union[np.ndarray, List[List[List[float]]]],
        sequence: str,
        scoring_fn: Optional[Callable[[Any, Any, Any, str], Tuple[float, float]]] = None,
    ) -> Tuple[float, float, float]:
        """
        Scores a sequence against coordinates using the official scoring function
        esm.inverse_folding.util.score_sequence(model, alphabet, coords, seq).

        Args:
            model: Instantiated ESM-IF1 model.
            alphabet: Official ESM alphabet instance.
            coords: Coordinate array of shape [L, 3, 3] (N, CA, C).
            sequence: Target amino acid sequence string (length L).
            scoring_fn: Optional injected scoring function for unit testing without fair-esm.

        Returns:
            Tuple of (ll_fullseq, ll_withcoord, perplexity).
        """
        L = len(sequence)
        for pos, aa in enumerate(sequence):
            if aa not in CANONICAL_AMINO_ACIDS:
                raise ScoringError(
                    f"Non-canonical amino acid '{aa}' at position {pos}. "
                    f"ESM-IF1 sequence scoring requires canonical 20 amino acids."
                )

        coords_arr = np.asarray(coords, dtype=np.float32)
        if coords_arr.ndim != 3 or coords_arr.shape[-2:] != (3, 3):
            raise ScoringError(
                f"Expected coordinates array of shape [L, 3, 3], got shape {coords_arr.shape}"
            )
        if coords_arr.shape[0] != L:
            raise ScoringError(
                f"Coordinate length ({coords_arr.shape[0]}) does not match sequence length ({L})"
            )

        if scoring_fn is None:
            try:
                import esm.inverse_folding.util
                scoring_fn = esm.inverse_folding.util.score_sequence
            except ImportError as e:
                raise ScoringError(
                    "The official Facebook Research ESM package ('fair-esm' / 'esm') is not installed. "
                    "Cannot execute official score_sequence without 'fair-esm'."
                ) from e

        try:
            ll_full, ll_coord = scoring_fn(model, alphabet, coords_arr, sequence)
            ll_full = float(ll_full)
            ll_coord = float(ll_coord)

            # Defensive adapter boundary policy:
            # If all coordinates are masked (sum(coord_mask) == 0), the official implementation
            # executes division by zero, yielding NaN or throwing a RuntimeWarning.
            # The adapter defends against this by assigning ll_coord = -inf.
            if math.isnan(ll_coord):
                ll_coord = float("-inf")

            primary_ll = ll_coord if not math.isinf(ll_coord) else ll_full
            ppl = cls.compute_perplexity(primary_ll)
            return ll_full, ll_coord, ppl
        except Exception as e:
            if isinstance(e, ScoringError):
                raise
            raise ScoringError(f"Official ESM-IF1 scoring failed: {e}") from e

    @classmethod
    def calculate_log_likelihoods(
        cls,
        coords: Union[np.ndarray, List[List[List[float]]]],
        sequence: str,
        per_residue_log_probs: Union[np.ndarray, List[float]],
    ) -> Tuple[float, float, float]:
        """
        Computes ll_fullseq, ll_withcoord, and perplexity given per-residue log probabilities.

        Mathematical Definitions:
        - ll_fullseq: Average conditional log-likelihood across all sequence positions (L denominator).
        - ll_withcoord: Average conditional log-likelihood across positions with finite coordinates.
        - Perplexity: exp(-LL)

        Boundary Policy:
        When num_with_coord == 0 (all residues masked with infinity), the official ESM-IF1
        implementation performs division by np.sum(coord_mask) == 0 without a guard.
        The adapter implements an explicit defensive boundary policy returning ll_withcoord = -inf.

        Args:
            coords: Coordinate array of shape [L, 3, 3].
            sequence: Target amino acid sequence (length L).
            per_residue_log_probs: Log probabilities for the target amino acid at each position [L].

        Returns:
            Tuple of (ll_fullseq, ll_withcoord, perplexity).

        Raises:
            ScoringError: If lengths mismatch or sequence contains non-canonical residues.
        """
        coords_arr = np.asarray(coords, dtype=np.float32)
        L = len(sequence)

        if coords_arr.ndim != 3 or coords_arr.shape[-2:] != (3, 3):
            raise ScoringError(
                f"Expected coordinates array of shape [L, 3, 3], got shape {coords_arr.shape}"
            )

        if coords_arr.shape[0] != L:
            raise ScoringError(
                f"Coordinate length ({coords_arr.shape[0]}) does not match sequence length ({L})"
            )

        log_probs_arr = np.asarray(per_residue_log_probs, dtype=np.float64)
        if len(log_probs_arr) != L:
            raise ScoringError(
                f"Log probabilities length ({len(log_probs_arr)}) does not match sequence length ({L})"
            )

        # Alphabet check
        for pos, aa in enumerate(sequence):
            if aa not in CANONICAL_AMINO_ACIDS:
                raise ScoringError(
                    f"Non-canonical amino acid '{aa}' at position {pos}. "
                    f"ESM-IF1 scoring is restricted to the 20 canonical amino acids."
                )

        # coord_mask: True for residues where all 3 atoms (N, CA, C) across all 3 spatial dims are finite
        coord_mask = np.all(np.isfinite(coords_arr), axis=(-1, -2))

        # 1. Full sequence average conditional log-likelihood (denominator = L)
        ll_fullseq = float(np.mean(log_probs_arr))

        # 2. Structured positions average conditional log-likelihood
        num_with_coord = int(np.sum(coord_mask))
        if num_with_coord > 0:
            ll_withcoord = float(np.sum(log_probs_arr * coord_mask) / num_with_coord)
        else:
            # Defensive boundary policy when all residues are masked
            ll_withcoord = float("-inf")

        primary_ll = ll_withcoord if num_with_coord > 0 else ll_fullseq
        perplexity = cls.compute_perplexity(primary_ll)

        return ll_fullseq, ll_withcoord, perplexity
