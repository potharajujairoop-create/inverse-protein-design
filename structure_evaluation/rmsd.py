"""Root Mean Square Deviation (RMSD) calculation across superposed C-alpha coordinate pairs."""
from __future__ import annotations

import math
from typing import List, Union
import numpy as np

from structure_evaluation.exceptions import StructureEvaluationError


def calculate_ca_rmsd(distances: Union[List[float], np.ndarray]) -> float:
    """
    Calculates Root Mean Square Deviation (RMSD) in Ångströms from per-residue coordinate distances.

    Formula:
        RMSD = sqrt( (1 / N) * sum_{i=1}^N d_i^2 )
        
    Args:
        distances: List or 1D array of Euclidean distances between corresponding C-alpha pairs
                   after optimal Kabsch superposition.
                   
    Returns:
        RMSD value in Ångströms rounded to 4 decimal places.
        
    Raises:
        StructureEvaluationError: If distances array is empty or contains non-finite values.
    """
    if len(distances) == 0:
        raise StructureEvaluationError("Cannot calculate RMSD from an empty list of residue distances.")

    d_arr = np.array(distances, dtype=np.float64)
    if not np.all(np.isfinite(d_arr)):
        raise StructureEvaluationError("Distance array contains non-finite values (NaN or Inf).")

    mean_sq = np.mean(d_arr ** 2)
    rmsd_val = float(np.sqrt(mean_sq))

    if math.isnan(rmsd_val) or math.isinf(rmsd_val):
        raise StructureEvaluationError("RMSD calculation resulted in non-finite value.")

    return round(rmsd_val, 4)
