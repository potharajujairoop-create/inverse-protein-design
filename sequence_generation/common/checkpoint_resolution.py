"""Canonical default checkpoint resolution across inverse-folding models."""
import os
from pathlib import Path
from typing import Optional, Dict

CANONICAL_CHECKPOINTS: Dict[str, str] = {
    "proteinsolver": "checkpoints/proteinsolver/e53-s1952148-d93703104.state",
    "proteinmpnn": "sequence_generation/proteinmpnn/checkpoints/v_48_020.pt",
    "esmif1": "sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt",
}


def get_project_root() -> Path:
    """Returns the absolute Path to the IPDP-2 project root directory."""
    return Path(__file__).resolve().parent.parent.parent


def get_canonical_relative_path(model_name: str) -> str:
    """Returns the canonical project-root-relative path for the given model identifier."""
    normalized = model_name.lower().strip()
    if normalized not in CANONICAL_CHECKPOINTS:
        raise ValueError(
            f"Unknown model identifier '{model_name}'. "
            f"Supported canonical models: {list(CANONICAL_CHECKPOINTS.keys())}"
        )
    return CANONICAL_CHECKPOINTS[normalized]


def resolve_canonical_checkpoint_path(model_name: str) -> Path:
    """
    Returns the absolute Path to the canonical checkpoint file for the given model.
    Anchor is dynamically resolved relative to the repository root.
    """
    relpath = get_canonical_relative_path(model_name)
    return (get_project_root() / relpath).resolve()


def resolve_checkpoint_path(
    model_name: str,
    explicit_path: Optional[str] = None,
    verify_exists: bool = False,
) -> str:
    """
    Resolves checkpoint path for an inverse-folding model.

    Resolution order:
    1. If explicit_path is provided and non-empty:
       - If it exists as-is (absolute or relative to CWD), return resolved string.
       - If not found relative to CWD, check relative to project root. If found there, return resolved string.
       - Otherwise return normalized explicit_path (which will trigger standard CheckpointNotFoundError downstream).
    2. If explicit_path is None or empty:
       - Resolve to canonical project-root checkpoint path.
       - Return resolved string.

    Args:
        model_name: Canonical model name ('proteinsolver', 'proteinmpnn', 'esmif1').
        explicit_path: Optional custom path provided by caller.
        verify_exists: If True, raises FileNotFoundError if resolved checkpoint is missing on disk.

    Returns:
        String representing filesystem path to checkpoint.

    Raises:
        FileNotFoundError: If verify_exists=True and the resolved path does not exist on disk.
    """
    cleaned_path = explicit_path.strip() if explicit_path is not None and isinstance(explicit_path, str) else None
    if cleaned_path:
        p = Path(cleaned_path)
        if p.exists():
            resolved = str(p.resolve())
        else:
            root_relative = (get_project_root() / cleaned_path).resolve()
            if root_relative.exists():
                resolved = str(root_relative)
            else:
                resolved = str(p.resolve() if p.is_absolute() else p)
    else:
        resolved = str(resolve_canonical_checkpoint_path(model_name))

    if verify_exists and not os.path.exists(resolved):
        raise FileNotFoundError(
            f"Checkpoint file for '{model_name}' not found at resolved path: '{resolved}'. "
            "Dynamic runtime downloading of model checkpoints is prohibited."
        )

    return resolved
