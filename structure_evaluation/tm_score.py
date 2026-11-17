"""Fixed-alignment TM-like structural similarity score calculation."""
from __future__ import annotations

import math
from typing import List, Union
import numpy as np

from structure_evaluation.exceptions import StructureEvaluationError
from structure_evaluation.models import FixedAlignmentTMScoreResult


def compute_d0(length: int) -> float:
    """
    Computes length-dependent distance scale factor d0 in Ångströms according to Zhang-Skolnick convention.

    Formula:
        For L <= 15:
            d0 = 0.5 Å
        For L > 15:
            d0 = max(0.5, 1.24 * (L - 15)^(1/3) - 1.8)

    Guarantees d0 is always finite and at least 0.5 Å.
    """
    if length <= 0:
        raise ValueError(f"Sequence length must be positive, got {length}")

    if length <= 15:
        return 0.5

    raw_val = 1.24 * ((length - 15) ** (1.0 / 3.0)) - 1.8
    val = max(0.5, float(raw_val))
    if not math.isfinite(val):
        raise ValueError(f"Calculated d0 is non-finite for length {length}")
    return float(val)


def calculate_fixed_alignment_tm_score(
    distances: Union[List[float], np.ndarray],
    target_length: int,
    candidate_length: int,
    alignment_unique: bool = True,
) -> FixedAlignmentTMScoreResult:
    """
    Calculates fixed-alignment TM-like score across superposed C-alpha coordinate pairs.

    IMPORTANT SCIENTIFIC DISTINCTION:
    This score uses a fixed sequence-based residue correspondence followed by a single
    Kabsch rigid-body superposition. It does NOT perform the heuristic dynamic-programming
    structural alignment iterations of standard TM-align (Zhang & Skolnick 2005). It is
    reported strictly as 'fixed_alignment_tm_score'.

    Formula:
        S_target = (1 / L_target) * sum_{i=1}^N [ 1 / (1 + (d_i / d0(L_target))^2) ]
        
    Args:
        distances: List of Euclidean distances between superposed C-alpha pairs in Ångströms.
        target_length: Length of target sequence L_target.
        candidate_length: Length of candidate sequence L_candidate.
        alignment_unique: True if the underlying sequence alignment was uniquely optimal.

    Returns:
        FixedAlignmentTMScoreResult containing primary target-normalized score,
        supplementary candidate-normalized score, scale factor d0, and methodological warnings.
    """
    if target_length <= 0:
        raise StructureEvaluationError(f"Target length must be positive, got {target_length}")
    if candidate_length <= 0:
        raise StructureEvaluationError(f"Candidate length must be positive, got {candidate_length}")

    d_arr = np.array(distances, dtype=np.float64)
    N = len(d_arr)

    score_warnings: List[str] = [
        "fixed_alignment_tm_score evaluates the Zhang-Skolnick formula on fixed sequence-aligned "
        "residue pairs after Kabsch superposition. It is not equivalent to standard iterative TM-align."
    ]

    if not alignment_unique:
        score_warnings.append(
            "Underlying sequence alignment is ambiguous (co-optimal alignments exist); "
            "residue correspondence may vary under alternate alignments."
        )

    if N == 0:
        score_warnings.append("Zero valid coordinate pairs evaluated; score is 0.0.")
        d0_target = compute_d0(target_length)
        return FixedAlignmentTMScoreResult(
            fixed_alignment_tm_score=0.0,
            candidate_normalized_tm_score=0.0,
            target_length=target_length,
            candidate_length=candidate_length,
            valid_coordinate_pair_count=0,
            d0=d0_target,
            normalization_length=target_length,
            alignment_unique=alignment_unique,
            score_warnings=score_warnings,
        )

    if not np.all(np.isfinite(d_arr)):
        raise StructureEvaluationError("Distance array contains non-finite values (NaN or Inf).")

    # 1. Target-length normalized primary score
    d0_target = compute_d0(target_length)
    terms_target = 1.0 / (1.0 + (d_arr / d0_target) ** 2)
    sum_target = np.sum(terms_target)
    score_target = float(sum_target / float(target_length))
    # Clamp to [0.0, 1.0]
    score_target = max(0.0, min(1.0, round(score_target, 4)))

    # 2. Candidate-length normalized supplementary score
    d0_cand = compute_d0(candidate_length)
    terms_cand = 1.0 / (1.0 + (d_arr / d0_cand) ** 2)
    sum_cand = np.sum(terms_cand)
    score_cand = float(sum_cand / float(candidate_length))
    score_cand = max(0.0, min(1.0, round(score_cand, 4)))

    return FixedAlignmentTMScoreResult(
        fixed_alignment_tm_score=score_target,
        candidate_normalized_tm_score=score_cand,
        target_length=target_length,
        candidate_length=candidate_length,
        valid_coordinate_pair_count=N,
        d0=d0_target,
        normalization_length=target_length,
        alignment_unique=alignment_unique,
        score_warnings=score_warnings,
    )
