"""Checkpoint path resolution and integrity validation for S4PRED."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sequence_generation.s4pred.exceptions import S4PREDCheckpointError

EXPECTED_WEIGHT_NAMES = [
    "weights_1.pt",
    "weights_2.pt",
    "weights_3.pt",
    "weights_4.pt",
    "weights_5.pt",
]

CANONICAL_CHECKPOINT_DIR = Path("sequence_generation/s4pred/checkpoints")


def get_project_root() -> Path:
    """Returns the absolute path to the IPDP-2 repository root."""
    return Path(__file__).resolve().parent.parent.parent


def resolve_s4pred_checkpoint_dir(explicit_dir: Optional[str] = None) -> Path:
    """
    Resolves the directory containing the five S4PRED checkpoint weight files.
    
    Resolution order:
    1. If explicit_dir is provided:
       - Check if it exists as-is.
       - If not found relative to CWD, check relative to project root.
    2. If explicit_dir is None:
       - Use canonical project-root relative directory `sequence_generation/s4pred/checkpoints`.
    """
    if explicit_dir and explicit_dir.strip():
        p = Path(explicit_dir.strip())
        if p.exists():
            return p.resolve()
        root_rel = (get_project_root() / explicit_dir.strip()).resolve()
        if root_rel.exists():
            return root_rel
        return p.resolve()
    return (get_project_root() / CANONICAL_CHECKPOINT_DIR).resolve()


def verify_s4pred_checkpoints(
    checkpoint_dir: Path,
    verify_checksums: bool = True
) -> Dict[str, Path]:
    """
    Verifies that all five required S4PRED checkpoint files exist and are non-empty.
    
    Returns:
        Dict mapping filename to absolute Path.
        
    Raises:
        S4PREDCheckpointError: If directory or any checkpoint file is missing, empty, or fails checksum.
    """
    if not checkpoint_dir.exists():
        raise S4PREDCheckpointError(
            f"S4PRED checkpoint directory not found at: '{checkpoint_dir}'. "
            f"Please run 'python scripts/download_s4pred_checkpoints.py' to acquire official weights."
        )

    resolved_files: Dict[str, Path] = {}
    missing_files: List[str] = []
    empty_files: List[str] = []

    for name in EXPECTED_WEIGHT_NAMES:
        f_path = checkpoint_dir / name
        if not f_path.exists():
            missing_files.append(name)
        elif f_path.stat().st_size == 0:
            empty_files.append(name)
        else:
            resolved_files[name] = f_path

    if missing_files or empty_files:
        err_msg = []
        if missing_files:
            err_msg.append(f"Missing checkpoint files: {missing_files}")
        if empty_files:
            err_msg.append(f"Zero-byte empty checkpoint files: {empty_files}")
        raise S4PREDCheckpointError(
            f"Incomplete S4PRED checkpoint directory '{checkpoint_dir}': " + "; ".join(err_msg)
        )

    # Check manifest if available and checksum verification requested
    manifest_path = checkpoint_dir / "checkpoint_manifest.json"
    if verify_checksums and manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as mf:
                manifest_data = json.load(mf)
            ck_dict = manifest_data.get("checkpoints", {})
            for name, path_obj in resolved_files.items():
                if name in ck_dict and "sha256" in ck_dict[name]:
                    expected_sha = ck_dict[name]["sha256"]
                    hasher = hashlib.sha256()
                    with open(path_obj, "rb") as bf:
                        while chunk := bf.read(1024 * 1024):
                            hasher.update(chunk)
                    computed_sha = hasher.hexdigest()
                    if computed_sha.lower() != expected_sha.lower():
                        raise S4PREDCheckpointError(
                            f"Checksum mismatch for '{name}'! Expected {expected_sha}, computed {computed_sha}"
                        )
        except Exception as e:
            if isinstance(e, S4PREDCheckpointError):
                raise
            # Non-fatal manifest read error
            pass

    return resolved_files


def get_checkpoint_metadata(checkpoint_dir: Path) -> Dict[str, any]:
    """Retrieves metadata summary for the loaded checkpoints."""
    manifest_path = checkpoint_dir / "checkpoint_manifest.json"
    if manifest_path.exists():
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    # Fallback to stat
    meta = {
        "checkpoint_dir": str(checkpoint_dir),
        "files": {},
    }
    for name in EXPECTED_WEIGHT_NAMES:
        p = checkpoint_dir / name
        if p.exists():
            meta["files"][name] = {
                "size_bytes": p.stat().st_size,
                "size_mb": round(p.stat().st_size / (1024**2), 2),
            }
    return meta
