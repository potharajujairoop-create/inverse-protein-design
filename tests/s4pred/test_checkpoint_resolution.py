"""Tests for S4PRED checkpoint resolution and integrity validation."""
import json
import pytest
from pathlib import Path

from sequence_generation.s4pred.checkpoint_resolver import (
    EXPECTED_WEIGHT_NAMES,
    CANONICAL_CHECKPOINT_DIR,
    resolve_s4pred_checkpoint_dir,
    verify_s4pred_checkpoints,
    get_checkpoint_metadata,
)
from sequence_generation.s4pred.exceptions import S4PREDCheckpointError


def test_canonical_checkpoint_dir_resolution():
    """Verifies default canonical resolution points to sequence_generation/s4pred/checkpoints."""
    resolved = resolve_s4pred_checkpoint_dir()
    assert resolved.name == "checkpoints"
    assert "sequence_generation" in str(resolved)
    assert "s4pred" in str(resolved)


def test_verify_s4pred_checkpoints_real():
    """Verifies that all 5 real acquired checkpoints are present, non-empty, and valid."""
    resolved_dir = resolve_s4pred_checkpoint_dir()
    if not resolved_dir.exists():
        pytest.skip("Real S4PRED checkpoints not downloaded yet")

    verified = verify_s4pred_checkpoints(resolved_dir, verify_checksums=True)
    assert len(verified) == 5
    for name in EXPECTED_WEIGHT_NAMES:
        assert name in verified
        p = verified[name]
        assert p.exists()
        assert p.stat().st_size > 80 * 1024 * 1024  # > 80 MB each


def test_verify_checkpoints_missing_directory_raises():
    """Verifies that nonexistent checkpoint directory raises S4PREDCheckpointError."""
    with pytest.raises(S4PREDCheckpointError, match="checkpoint directory not found"):
        verify_s4pred_checkpoints(Path("nonexistent/checkpoints/dir"))


def test_verify_checkpoints_missing_file_raises(tmp_path):
    """Verifies that a directory missing some weights raises S4PREDCheckpointError."""
    # Create only weights_1.pt
    (tmp_path / "weights_1.pt").write_bytes(b"dummy")
    with pytest.raises(S4PREDCheckpointError, match="Missing checkpoint files"):
        verify_s4pred_checkpoints(tmp_path)


def test_verify_checkpoints_empty_file_raises(tmp_path):
    """Verifies that zero-byte checkpoint file raises S4PREDCheckpointError."""
    for name in EXPECTED_WEIGHT_NAMES:
        (tmp_path / name).touch()  # 0 bytes
    with pytest.raises(S4PREDCheckpointError, match="Zero-byte empty checkpoint files"):
        verify_s4pred_checkpoints(tmp_path)


def test_get_checkpoint_metadata():
    """Verifies metadata extraction from checkpoint manifest or directory."""
    resolved_dir = resolve_s4pred_checkpoint_dir()
    if not resolved_dir.exists():
        pytest.skip("Real S4PRED checkpoints not present")

    metadata = get_checkpoint_metadata(resolved_dir)
    assert metadata is not None
    assert "checkpoints" in metadata or "files" in metadata
