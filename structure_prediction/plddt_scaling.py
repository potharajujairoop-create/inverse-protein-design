"""Shared validation and conversion utilities for ESMFold / PDB pLDDT scales.

Provides boundary-safe, non-ambiguous validation and conversion between:
1. Raw Hugging Face model output: fractional [0.0, 1.0] scale.
2. Canonical standard structure format: conventional [0.0, 100.0] scale.

Unified metadata contract:
- plddt_scale: 'canonical_0_100'
- source_scale: 'fractional_0_1'
- conversion_factor: 100.0
- conversion_applied: True
- conversion_method: 'multiply_by_100'
- model_name: e.g. 'facebook/esmfold_v1'
- model_revision: e.g. '75a3841ee059df2bf4d56688166c8fb459ddd97a'
- sequence_sha256: 64-char hex string
- pdb_sha256: 64-char hex string
- mean_plddt: float in [0.0, 100.0]
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple


# Canonical scale domain boundaries ([0.0, 100.0] points)
CANONICAL_MIN_PLDDT = 0.0
CANONICAL_MAX_PLDDT = 100.0

# Fractional model output domain boundaries ([0.0, 1.0] scale)
FRACTIONAL_MIN_PLDDT = 0.0
FRACTIONAL_MAX_PLDDT = 1.0

# Permitted declared scales in manifest and checkpoint metadata
CANONICAL_SCALES = {"canonical_0_100", "canonical"}
FRACTIONAL_SCALES = {"fractional_0_1", "fractional"}

EXPECTED_CONVERSION_FACTOR = 100.0
DEFAULT_CONVERSION_METHOD = "multiply_by_100"
SUPPORTED_CONVERSION_METHODS = {
    "multiply_by_100",
    "multiply_by_100.0",
}
SUPPORTED_CANONICAL_METHODS = {
    "identity",
    "direct_output",
    "none",
    "passthrough",
}

REQUIRED_PROVENANCE_FIELDS = (
    "plddt_scale",
    "source_scale",
    "conversion_factor",
    "conversion_applied",
    "conversion_method",
    "model_name",
    "model_revision",
    "sequence_sha256",
    "pdb_sha256",
    "mean_plddt",
)


def validate_scale_metadata(
    meta: Dict[str, Any],
    require_provenance: bool = False,
) -> Tuple[bool, Optional[str]]:
    """
    Validates a metadata dictionary against the unified pLDDT scale metadata contract.

    Validation modes:
    1. Full Provenance Mode (require_provenance=True):
       All ten contract fields are mandatory. Any missing or None field fails closed.
       - plddt_scale: must be 'canonical_0_100' (or 'canonical')
       - source_scale: 'fractional_0_1' if converted, or 'canonical_0_100' if direct
       - conversion_factor: float (100.0 for fractional source, 1.0 for canonical source)
       - conversion_applied: bool (True for fractional source, False for canonical source)
       - conversion_method: non-empty str ('multiply_by_100' for fractional, 'identity'/'direct_output' for canonical)
       - model_name: non-empty str identifying predictor (e.g. 'facebook/esmfold_v1')
       - model_revision: non-empty str identifying specific revision/checkpoint
       - sequence_sha256: 64-character hex string
       - pdb_sha256: 64-character hex string
       - mean_plddt: finite float in [0.0, 100.0]
    2. Lightweight Mode (require_provenance=False):
       Fields are optional, but every field that is present is strictly validated for
       finiteness, correct format, supported values, and mutual consistency.
    """
    if not isinstance(meta, dict):
        return False, "Metadata must be a dictionary."

    # In full provenance mode, all ten fields must be present and not None
    if require_provenance:
        for field in REQUIRED_PROVENANCE_FIELDS:
            if field not in meta or meta[field] is None:
                return False, f"Missing required '{field}' declaration in metadata."

    # 1. Target pLDDT scale check
    scale = meta.get("plddt_scale")
    if scale is not None:
        if scale in FRACTIONAL_SCALES:
            return False, f"Fractional pLDDT scale declared ('{scale}'); canonical [0.0, 100.0] scale is required."
        if scale not in CANONICAL_SCALES:
            return False, f"Unsupported pLDDT scale declaration '{scale}'. Expected 'canonical_0_100'."

    # 2. Source scale check
    src_scale = meta.get("source_scale")
    if src_scale is not None:
        if src_scale not in (CANONICAL_SCALES | FRACTIONAL_SCALES):
            return False, f"Unsupported source_scale '{src_scale}'."

    # 3. Conversion applied consistency
    conv_applied = meta.get("conversion_applied")
    if conv_applied is not None:
        if not isinstance(conv_applied, bool):
            return False, "conversion_applied must be a boolean."
        if conv_applied and src_scale in CANONICAL_SCALES:
            return False, "Conflict: conversion_applied=True but source_scale is canonical."
        if not conv_applied and src_scale in FRACTIONAL_SCALES:
            return False, "Conflict: source_scale is fractional but conversion_applied is False; fractional output must be scaled to canonical scale."

    # 4. Conversion factor check
    conv_factor = meta.get("conversion_factor")
    if conv_factor is not None:
        if not isinstance(conv_factor, (int, float)) or not math.isfinite(conv_factor) or conv_factor <= 0.0:
            return False, f"Invalid conversion_factor '{conv_factor}'; must be a positive finite number."
        if src_scale in FRACTIONAL_SCALES and round(conv_factor, 2) != EXPECTED_CONVERSION_FACTOR:
            return False, f"Inconsistent conversion_factor {conv_factor} for fractional source (expected {EXPECTED_CONVERSION_FACTOR})."
        if src_scale in CANONICAL_SCALES and round(conv_factor, 2) != 1.0:
            return False, f"Inconsistent conversion_factor {conv_factor} for canonical source (expected 1.0)."

    # 5. Conversion method check
    conv_method = meta.get("conversion_method")
    if conv_method is not None:
        if not isinstance(conv_method, str) or not conv_method.strip():
            return False, "conversion_method must be a non-empty string."
        clean_method = conv_method.strip()
        if src_scale in FRACTIONAL_SCALES and conv_applied:
            if clean_method not in SUPPORTED_CONVERSION_METHODS:
                return False, f"Unsupported conversion_method '{clean_method}' for fractional conversion (expected 'multiply_by_100')."
        elif src_scale in CANONICAL_SCALES:
            if clean_method not in SUPPORTED_CANONICAL_METHODS:
                return False, f"Unsupported conversion_method '{clean_method}' for canonical source (expected 'identity' or 'direct_output')."

    # 6. Model name check
    model_name = meta.get("model_name")
    if model_name is not None:
        if not isinstance(model_name, str) or not model_name.strip() or model_name.strip().lower() in ("unknown", "none"):
            return False, f"Invalid model_name '{model_name}'; must be a non-empty, known model identity string."

    # 7. Model revision check
    model_rev = meta.get("model_revision")
    if model_rev is not None:
        if not isinstance(model_rev, str) or not model_rev.strip() or model_rev.strip().lower() in ("unknown", "none", "checkpoint:unknown"):
            return False, f"Invalid model_revision '{model_rev}'; must be a non-empty, known revision string."

    # 8. Mean pLDDT check
    mean_val = meta.get("mean_plddt")
    if mean_val is not None:
        if not isinstance(mean_val, (int, float)) or not math.isfinite(mean_val) or mean_val < CANONICAL_MIN_PLDDT or mean_val > CANONICAL_MAX_PLDDT:
            return False, f"Invalid or out-of-range mean_plddt ({mean_val}); canonical [0.0, 100.0] required."

    # 9 & 10. Hash format checks
    for hash_key in ("pdb_sha256", "sequence_sha256"):
        h_val = meta.get(hash_key)
        if h_val is not None:
            if not isinstance(h_val, str) or len(h_val) != 64 or not all(c in "0123456789abcdefABCDEF" for c in h_val):
                return False, f"Malformed {hash_key} '{h_val}'; must be 64-character hex string."

    return True, None


def convert_model_output_fractional_to_canonical_values(
    values: Sequence[float],
) -> List[float]:
    """
    Converts raw model-output fractional pLDDT values [0.0, 1.0] to canonical [0.0, 100.0] scale.

    Validation rules:
    - Values must be numeric and finite (rejects NaN, +Inf, -Inf).
    - Values must be in [0.0, 1.0] (rejects negative values and values > 1.0).
    - Conversion multiplies each value by exactly 100.0.
    """
    converted: List[float] = []
    for idx, val in enumerate(values):
        if not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f"Residue {idx+1}: Non-finite or non-numeric raw model pLDDT value ({val}).")
        if val < FRACTIONAL_MIN_PLDDT or val > FRACTIONAL_MAX_PLDDT:
            raise ValueError(
                f"Residue {idx+1}: Raw model pLDDT value {val} is outside expected fractional domain [0.0, 1.0]."
            )
        scaled = float(val * 100.0)
        if scaled < CANONICAL_MIN_PLDDT or scaled > CANONICAL_MAX_PLDDT:
            raise ValueError(f"Residue {idx+1}: Scaled pLDDT {scaled} outside canonical [0.0, 100.0].")
        converted.append(scaled)
    return converted


def convert_model_output_fractional_to_canonical_pdb(
    pdb_lines: Sequence[str],
) -> List[str]:
    """
    Converts raw Hugging Face ESMFold PDB ATOM/HETATM lines with fractional [0.0, 1.0] B-factors
    to canonical [0.0, 100.0] scale at the model-output boundary.

    Validation rules:
    - Applied strictly at the model-output boundary where the source scale is known a priori to be fractional.
    - Does NOT infer the scale by examining whether values are above or below 1.0.
    - For each ATOM/HETATM line:
      - Validates line length >= 66.
      - Parses B-factor from columns 61-66 (0-indexed 60:66).
      - Rejects non-numeric or non-finite values (NaN, Inf).
      - Rejects values < 0.0 or > 1.0.
      - Scales B-factor by exactly 100.0x formatted as %6.2f.
      - Preserves all preceding (cols 1-60) and succeeding (cols 67+) characters exactly.
    """
    atom_records = []
    for idx, line in enumerate(pdb_lines):
        if line.startswith(("ATOM  ", "HETATM")):
            stripped = line.rstrip("\r\n")
            if len(stripped) < 66:
                raise ValueError(f"Line {idx+1}: Malformed ATOM record with length < 66 chars.")
            try:
                bf = float(stripped[60:66].strip())
            except ValueError:
                raise ValueError(f"Line {idx+1}: Non-numeric B-factor '{stripped[60:66]}'.")
            if not math.isfinite(bf):
                raise ValueError(f"Line {idx+1}: Non-finite raw model pLDDT ({bf}).")
            if bf < FRACTIONAL_MIN_PLDDT or bf > FRACTIONAL_MAX_PLDDT:
                raise ValueError(
                    f"Line {idx+1}: Raw model pLDDT {bf} outside expected fractional range [0.0, 1.0]."
                )
            atom_records.append((idx, line, bf))

    if not atom_records:
        return list(pdb_lines)

    new_lines = list(pdb_lines)
    for idx, orig_line, bf in atom_records:
        scaled_bf = bf * 100.0
        if scaled_bf < CANONICAL_MIN_PLDDT or scaled_bf > CANONICAL_MAX_PLDDT:
            raise ValueError(f"Line {idx+1}: Scaled B-factor {scaled_bf} outside [0.0, 100.0].")
        new_lines[idx] = f"{orig_line[:60]}{scaled_bf:6.2f}{orig_line[66:]}"

    return new_lines


def validate_canonical_plddt_b_factors(
    b_factors: Sequence[float],
    declared_scale: Optional[str] = None,
    provenance_metadata: Optional[Dict[str, Any]] = None,
    require_full_provenance: bool = False,
) -> Tuple[bool, Optional[str]]:
    """
    Validates that a collection of PDB B-factors conforms to the canonical [0.0, 100.0] scale.

    Scientific & Mathematical Principles:
    1. A canonical pLDDT value of 0.5 is scientifically valid. Do not classify individual values
       <= 1.0 as fractional merely because of their numerical magnitude.
    2. Numerical values alone cannot prove whether a value like 0.5 is a low canonical score
       or an unscaled fractional score. Therefore, scale MUST be established through explicit
       source provenance and controlled conversion.
    3. Rules:
       - Must not be empty.
       - All values must be numeric and finite (rejects NaN, +Inf, -Inf).
       - All values must be in [0.0, 100.0] (rejects negative values and values > 100.0).
       - Does NOT automatically multiply values by 100.
       - If declared_scale is explicitly fractional ('fractional_0_1', 'fractional'):
         Rejected (fail closed: canonical scale is required).
       - If declared_scale is unsupported:
         Rejected (fail closed: expected 'canonical_0_100').
       - Boundary & Mixed-Scale Ambiguity Resolution:
         - When declared_scale is omitted / None:
           - If ANY value is <= 1.0 (e.g. [0.0, 0.5, 1.0] or mixed [0.5, 50.0]):
             Scale is ambiguous because low values (<= 1.0) cannot be proven canonical without
             explicit provenance declaration. Fail closed.
             Rejected ("Ambiguous pLDDT scale: values <= 1.0 encountered without explicit canonical scale declaration").
           - If ALL values are > 1.0 (e.g. [1.01, 50.0, 100.0]):
             Accepted as valid canonical scale (values > 1.0 cannot exist on fractional [0.0, 1.0]).
         - When declared_scale is explicitly canonical ('canonical_0_100', 'canonical'):
           - If provenance_metadata is provided:
             Validates provenance metadata consistency.
           - All values within [0.0, 100.0] are accepted as canonical (including legitimate low values 0.0, 0.5, 1.0).
    """
    if not b_factors:
        return False, "Zero B-factor records provided for validation."

    # Validate finiteness and canonical domain [0.0, 100.0]
    for idx, bf in enumerate(b_factors):
        if not isinstance(bf, (int, float)) or not math.isfinite(bf):
            return False, f"Residue {idx+1}: Non-finite or non-numeric pLDDT B-factor encountered ({bf})."
        if bf < CANONICAL_MIN_PLDDT:
            return False, f"Residue {idx+1}: Invalid negative pLDDT score {bf} (canonical [0.0, 100.0] required)."
        if bf > CANONICAL_MAX_PLDDT:
            return False, f"Residue {idx+1}: Invalid pLDDT score {bf} outside canonical [0.0, 100.0] range."

    # Validate declared_scale string
    if declared_scale is not None:
        if declared_scale in FRACTIONAL_SCALES:
            return False, f"Fractional pLDDT scale declared ('{declared_scale}'); canonical [0.0, 100.0] scale is required."
        if declared_scale not in CANONICAL_SCALES:
            return False, f"Unsupported pLDDT scale declaration '{declared_scale}'. Expected 'canonical_0_100'."

    # Validate provenance_metadata if supplied
    if provenance_metadata is not None:
        meta_ok, meta_err = validate_scale_metadata(
            provenance_metadata,
            require_provenance=require_full_provenance,
        )
        if not meta_ok:
            return False, f"Invalid pLDDT scale provenance metadata: {meta_err}"

    # Boundary and mixed-scale ambiguity resolution
    has_low_values = any(b <= 1.0 for b in b_factors)
    if has_low_values:
        if declared_scale in CANONICAL_SCALES:
            # Scale explicitly established from declared source metadata
            return True, None
        else:
            # Scale cannot be established: values <= 1.0 are present and scale is not declared. Fail closed.
            return False, (
                "Ambiguous pLDDT scale: values <= 1.0 encountered without explicit canonical scale declaration "
                "('canonical_0_100') in source metadata. Scale provenance must be explicitly declared."
            )

    return True, None
