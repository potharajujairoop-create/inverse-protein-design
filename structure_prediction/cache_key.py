"""Deterministic cache key computation for protein structure predictions."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional


def normalize_prediction_parameters(parameters: Optional[Dict[str, Any]]) -> str:
    """
    Serializes prediction parameters into a canonical, deterministic JSON string.

    Guarantees:
    - Sorted dictionary keys.
    - Stripped whitespace and consistent separators.
    - Deterministic representation across platforms and runs.
    """
    if not parameters:
        return "{}"

    # Filter out None values or internal volatile keys if any
    filtered = {
        str(k): v for k, v in parameters.items()
        if not str(k).startswith("_")
    }

    try:
        return json.dumps(filtered, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    except (TypeError, ValueError):
        # Fallback for non-serializable objects: convert to repr
        sanitized = {str(k): repr(v) for k, v in filtered.items()}
        return json.dumps(sanitized, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_prediction_cache_key(
    sequence_sha256: str,
    predictor_name: str,
    predictor_version: str,
    checkpoint_version: Optional[str] = None,
    prediction_parameters: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Constructs a unique, deterministic SHA-256 cache key for structure predictions.

    Key Identity Components:
    1. Canonical amino acid sequence SHA-256 (64 hex characters).
    2. Predictor name (normalized lowercase, stripped).
    3. Predictor version (normalized, stripped).
    4. Checkpoint identity:
       - If provided and non-empty: 'checkpoint:<checkpoint_version.strip()>'
       - If None, empty, or 'unknown': 'checkpoint:unknown'
       An unknown checkpoint NEVER collides with or aliases a known checkpoint.
    5. Canonical prediction parameters JSON.

    Note:
    Candidate ID and Target ID are deliberately EXCLUDED from this key to permit
    cross-candidate and cross-target sequence reuse while maintaining distinct
    target-candidate-prediction associations in the database.
    """
    clean_seq_hash = sequence_sha256.strip().lower()
    clean_name = predictor_name.strip().lower()
    clean_version = predictor_version.strip()

    if checkpoint_version is None or not checkpoint_version.strip() or checkpoint_version.strip().lower() in ("unknown", "none"):
        checkpoint_token = "checkpoint:unknown"
    else:
        checkpoint_token = f"checkpoint:{checkpoint_version.strip()}"

    canon_params = normalize_prediction_parameters(prediction_parameters)

    raw_identity = (
        f"seq:{clean_seq_hash}|"
        f"pred:{clean_name}|"
        f"ver:{clean_version}|"
        f"ckpt:{checkpoint_token}|"
        f"params:{canon_params}"
    )

    return hashlib.sha256(raw_identity.encode("utf-8")).hexdigest()
