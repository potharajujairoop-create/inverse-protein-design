"""Safe checkpoint directory resolution and integrity validation for NetSolP."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from property_prediction.solubility.exceptions import (
    NetSolPCheckpointError,
    NetSolPDirectoryEscapeError,
)

# Verified upstream checkpoint naming conventions from PredictionServer/predict.py
# ESM12_alphabet.pkl is required by all variants (loaded in get_preds and get_preds_distilled).
NETSOLP_REQUIRED_ASSETS: Dict[str, List[str]] = {
    "ESM12": [
        "ESM12_alphabet.pkl",
        "Solubility_ESM12_0_quantized.onnx",
        "Solubility_ESM12_1_quantized.onnx",
        "Solubility_ESM12_2_quantized.onnx",
        "Solubility_ESM12_3_quantized.onnx",
        "Solubility_ESM12_4_quantized.onnx",
    ],
    "ESM1b": [
        "ESM12_alphabet.pkl",
        "Solubility_ESM1b_0_quantized.onnx",
        "Solubility_ESM1b_1_quantized.onnx",
        "Solubility_ESM1b_2_quantized.onnx",
        "Solubility_ESM1b_3_quantized.onnx",
        "Solubility_ESM1b_4_quantized.onnx",
    ],
    "Distilled": [
        "ESM12_alphabet.pkl",
        "Solubility_ESM1b_distilled_quantized.onnx",
    ],
}


def get_default_expected_assets(model_variant: str) -> List[str]:
    """Returns the verified upstream required asset filenames for a model variant.

    Args:
        model_variant: One of 'ESM12', 'ESM1b', 'Distilled'.

    Returns:
        List of required asset filenames.
    """
    if model_variant not in NETSOLP_REQUIRED_ASSETS:
        raise NetSolPCheckpointError(
            f"No verified asset specification for variant '{model_variant}'. "
            f"Must be one of: {sorted(list(NETSOLP_REQUIRED_ASSETS.keys()))}."
        )
    return list(NETSOLP_REQUIRED_ASSETS[model_variant])


def compute_file_sha256(file_path: Path, chunk_size: int = 65536) -> str:
    """Calculates hex SHA-256 digest of a file safely."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def resolve_netsolp_checkpoints(
    checkpoint_dir: Optional[Union[str, Path]],
    expected_assets: Optional[List[str]] = None,
    model_variant: Optional[str] = None,
    compute_hashes: bool = True,
) -> Dict[str, Any]:
    """Resolves and validates user-provisioned local NetSolP checkpoint assets.

    Rules:
    - checkpoint_dir must be explicitly provided.
    - Missing directory raises NetSolPCheckpointError.
    - Missing or zero-byte assets raise NetSolPCheckpointError.
    - Directory traversal and symlinks escaping the configured directory raise NetSolPDirectoryEscapeError.
    - Assets located inside repository's .git directory are strictly rejected.
    - Never downloads weights or contacts external network.
    - Never places assets in Git-tracked directories.

    Args:
        checkpoint_dir: Path to directory containing model weights.
        expected_assets: Optional explicit list of required asset filenames.
        model_variant: Optional model variant to determine default expected assets if expected_assets is None.
        compute_hashes: If True, computes SHA-256 for all resolved assets.

    Returns:
        Dict containing 'checkpoint_dir', 'resolved_files', and 'file_hashes'.

    Raises:
        NetSolPCheckpointError: If directory is missing, empty, or missing required assets.
        NetSolPDirectoryEscapeError: If asset path escapes configured directory.
    """
    if checkpoint_dir is None:
        raise NetSolPCheckpointError(
            "NetSolP checkpoint directory is not configured. "
            "Model weights are not bundled in repository and must be explicitly provisioned."
        )

    ckpt_path = Path(checkpoint_dir).resolve()

    if not ckpt_path.exists():
        raise NetSolPCheckpointError(
            f"NetSolP checkpoint directory does not exist: '{ckpt_path}'."
        )

    if not ckpt_path.is_dir():
        raise NetSolPCheckpointError(
            f"NetSolP checkpoint path is not a directory: '{ckpt_path}'."
        )

    # Check for git repository boundary safety
    if ".git" in ckpt_path.parts:
        raise NetSolPCheckpointError(
            f"Checkpoint directory must not be inside .git directory: '{ckpt_path}'."
        )

    # Determine required assets
    required_assets = expected_assets
    if required_assets is None and model_variant is not None:
        required_assets = get_default_expected_assets(model_variant)

    resolved_files: Dict[str, Path] = {}
    missing_assets: List[str] = []
    empty_assets: List[str] = []

    if required_assets is not None:
        for asset_name in required_assets:
            # Prevent direct path manipulation in asset_name
            asset_candidate = ckpt_path / asset_name
            try:
                resolved_asset = asset_candidate.resolve()
            except Exception as e:
                raise NetSolPDirectoryEscapeError(
                    f"Invalid asset path '{asset_name}': {e}"
                ) from e

            # Verify that resolved asset does not escape ckpt_path
            try:
                resolved_asset.relative_to(ckpt_path)
            except ValueError:
                raise NetSolPDirectoryEscapeError(
                    f"Asset path '{asset_name}' resolves to '{resolved_asset}', "
                    f"which escapes configured model directory '{ckpt_path}'."
                )

            # Check if resolved asset is inside .git
            if ".git" in resolved_asset.parts:
                raise NetSolPCheckpointError(
                    f"Asset '{asset_name}' is inside .git directory: '{resolved_asset}'."
                )

            if not resolved_asset.exists():
                missing_assets.append(asset_name)
            elif resolved_asset.stat().st_size == 0:
                empty_assets.append(asset_name)
            else:
                resolved_files[asset_name] = resolved_asset

        if missing_assets or empty_assets:
            details = []
            if missing_assets:
                details.append(f"missing: {missing_assets}")
            if empty_assets:
                details.append(f"empty (0-byte): {empty_assets}")
            raise NetSolPCheckpointError(
                f"Incomplete NetSolP checkpoint directory '{ckpt_path}': " + "; ".join(details)
            )
    else:
        # If no explicit asset list is given, collect existing non-empty files within ckpt_path
        for item in ckpt_path.iterdir():
            resolved_item = item.resolve()
            try:
                resolved_item.relative_to(ckpt_path)
            except ValueError:
                continue
            if ".git" in resolved_item.parts:
                continue
            if resolved_item.is_file() and resolved_item.stat().st_size > 0:
                resolved_files[item.name] = resolved_item

    file_hashes: Dict[str, str] = {}
    if compute_hashes:
        for name, path in resolved_files.items():
            file_hashes[name] = compute_file_sha256(path)

    return {
        "checkpoint_dir": ckpt_path,
        "resolved_files": resolved_files,
        "file_hashes": file_hashes,
    }
