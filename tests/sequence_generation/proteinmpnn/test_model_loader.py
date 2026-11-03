"""Unit tests for ProteinMPNN model loader."""

import pytest
import torch
from pathlib import Path

from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.model import ProteinMPNN
from sequence_generation.proteinmpnn.model_loader import (
    ProteinMPNNModelLoader,
    MockProteinMPNNModel,
)
from sequence_generation.proteinmpnn.exceptions import (
    CheckpointNotFoundError,
    ModelLoadingError,
)


def test_mock_model_loading():
    """Verifies that use_mock=True returns MockProteinMPNNModel without requiring weights."""
    cfg = ProteinMPNNConfig(use_mock=True)
    model = ProteinMPNNModelLoader.load_model(cfg)
    assert isinstance(model, MockProteinMPNNModel)
    assert model.is_mock is True


def test_missing_checkpoint_path_raises():
    """Verifies that use_mock=False with None checkpoint raises CheckpointNotFoundError."""
    cfg = ProteinMPNNConfig(use_mock=False, checkpoint_path=None)
    with pytest.raises(CheckpointNotFoundError) as exc_info:
        ProteinMPNNModelLoader.load_model(cfg)
    assert "No ProteinMPNN checkpoint path provided" in str(exc_info.value)


def test_nonexistent_checkpoint_file_raises():
    """Verifies that specifying a non-existent path raises CheckpointNotFoundError."""
    cfg = ProteinMPNNConfig(use_mock=False, checkpoint_path="nonexistent_checkpoint.pt")
    with pytest.raises(CheckpointNotFoundError) as exc_info:
        ProteinMPNNModelLoader.load_model(cfg)
    assert "does not exist" in str(exc_info.value)


def test_corrupted_checkpoint_file_raises(tmp_path):
    """Verifies that a malformed checkpoint file raises ModelLoadingError."""
    bad_file = tmp_path / "corrupted.pt"
    bad_file.write_text("NOT A VALID TORCH CHECKPOINT")

    cfg = ProteinMPNNConfig(use_mock=False, checkpoint_path=str(bad_file))
    with pytest.raises(ModelLoadingError):
        ProteinMPNNModelLoader.load_model(cfg)


def test_synthetic_checkpoint_strict_loading(tmp_path):
    """Verifies strict state dict loading and eval() CPU mode using a synthetic checkpoint."""
    # 1. Create a minimal model and export its state dict matching the official schema
    model = ProteinMPNN(
        num_letters=21,
        node_features=128,
        edge_features=128,
        hidden_dim=128,
        num_encoder_layers=3,
        num_decoder_layers=3,
        k_neighbors=48,
    )
    checkpoint_data = {
        "model_state_dict": model.state_dict(),
        "num_edges": 48,
        "noise_level": "0.20",
    }
    ckpt_file = tmp_path / "synthetic_model.pt"
    torch.save(checkpoint_data, ckpt_file)

    # 2. Load through model loader
    cfg = ProteinMPNNConfig(
        use_mock=False,
        checkpoint_path=str(ckpt_file),
        hidden_dim=128,
        num_encoder_layers=3,
        num_decoder_layers=3,
        k_neighbors=48,
        device="cpu"
    )
    loaded_model = ProteinMPNNModelLoader.load_model(cfg)

    assert isinstance(loaded_model, ProteinMPNN)
    assert not loaded_model.training
    param = next(loaded_model.parameters())
    assert param.device.type == "cpu"
