"""Unit and integration tests for canonical checkpoint resolution in orchestration."""
import os
from pathlib import Path
import pytest

from sequence_generation.common.checkpoint_resolution import (
    get_project_root,
    get_canonical_relative_path,
    resolve_canonical_checkpoint_path,
    resolve_checkpoint_path,
    CANONICAL_CHECKPOINTS,
)
from sequence_generation.common.wrappers import (
    ProteinSolverWrapper,
    ProteinMPNNWrapper,
    ESMIF1Wrapper,
)
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator


def test_project_root_detection():
    """Verifies that project root contains markers of the IPDP-2 repository."""
    root = get_project_root()
    assert root.exists()
    assert (root / "sample_data").exists()
    assert (root / "sequence_generation").exists()
    assert (root / "orchestration").exists()


def test_canonical_relative_paths():
    """Verifies relative paths for all three baseline models."""
    assert get_canonical_relative_path("proteinsolver") == CANONICAL_CHECKPOINTS["proteinsolver"]
    assert get_canonical_relative_path("proteinmpnn") == CANONICAL_CHECKPOINTS["proteinmpnn"]
    assert get_canonical_relative_path("esmif1") == CANONICAL_CHECKPOINTS["esmif1"]

    with pytest.raises(ValueError, match="Unknown model identifier"):
        get_canonical_relative_path("unknown_model")


def test_canonical_checkpoints_exist_on_disk():
    """Confirms all three pretrained baseline checkpoints physically exist on disk."""
    for model_name in ("proteinsolver", "proteinmpnn", "esmif1"):
        ckpt = resolve_canonical_checkpoint_path(model_name)
        assert ckpt.exists(), f"Canonical checkpoint for '{model_name}' missing at: {ckpt}"
        assert ckpt.stat().st_size > 1_000_000, f"Checkpoint file suspiciously small: {ckpt}"


def test_resolve_checkpoint_path_default():
    """Confirms resolve_checkpoint_path with explicit_path=None resolves to canonical absolute path."""
    for model_name in ("proteinsolver", "proteinmpnn", "esmif1"):
        resolved = resolve_checkpoint_path(model_name, explicit_path=None, verify_exists=True)
        assert os.path.isabs(resolved)
        assert os.path.exists(resolved)


def test_resolve_checkpoint_path_explicit_valid(tmp_path):
    """Confirms explicit existing checkpoint path is preserved."""
    dummy_ckpt = tmp_path / "custom_weights.pt"
    dummy_ckpt.write_text("dummy")

    resolved = resolve_checkpoint_path("proteinmpnn", str(dummy_ckpt), verify_exists=True)
    assert Path(resolved).resolve() == dummy_ckpt.resolve()


def test_resolve_checkpoint_path_explicit_invalid_raises_when_verify_true():
    """Confirms verify_exists=True raises FileNotFoundError on missing file."""
    with pytest.raises(FileNotFoundError, match="not found at resolved path"):
        resolve_checkpoint_path("proteinmpnn", "nonexistent/custom_path.pt", verify_exists=True)


def test_resolve_checkpoint_path_from_different_cwd(tmp_path, monkeypatch):
    """Confirms resolution works seamlessly when CWD is changed to an arbitrary directory."""
    monkeypatch.chdir(tmp_path)
    assert Path.cwd() == tmp_path

    # Resolution without explicit path
    ps_path = resolve_checkpoint_path("proteinsolver", None)
    assert os.path.isabs(ps_path)
    assert os.path.exists(ps_path)

    # Resolution with project-root relative explicit path
    rel_explicit = CANONICAL_CHECKPOINTS["proteinmpnn"]
    pmpnn_path = resolve_checkpoint_path("proteinmpnn", rel_explicit)
    assert os.path.isabs(pmpnn_path)
    assert os.path.exists(pmpnn_path)


def test_wrappers_auto_resolve_default_checkpoints():
    """Confirms default instantiation of all three wrappers automatically resolves checkpoint paths."""
    ps_wrapper = ProteinSolverWrapper()
    assert ps_wrapper.config.checkpoint_path is not None
    assert os.path.exists(ps_wrapper.config.checkpoint_path)

    pmpnn_wrapper = ProteinMPNNWrapper()
    assert pmpnn_wrapper.config.checkpoint_path is not None
    assert os.path.exists(pmpnn_wrapper.config.checkpoint_path)

    esm_wrapper = ESMIF1Wrapper()
    assert esm_wrapper.config.checkpoint_path is not None
    assert os.path.exists(esm_wrapper.config.checkpoint_path)


def test_orchestrator_default_adapters_resolution():
    """Confirms UnifiedInverseFoldingOrchestrator resolves checkpoints for all canonical models."""
    orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")

    for model_name in ("proteinsolver", "proteinmpnn", "esmif1"):
        adapter = orchestrator.get_adapter(model_name)
        assert hasattr(adapter, "config")
        assert adapter.config.checkpoint_path is not None
        assert os.path.exists(adapter.config.checkpoint_path)
