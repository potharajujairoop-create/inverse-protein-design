"""Unit tests for ESMIF1Config validation and parameters."""

import pytest
from pydantic import ValidationError

from sequence_generation.esmif1.config import ESMIF1Config


def test_default_config():
    """Verify default configuration values match audited official ESM-IF1 specifications."""
    cfg = ESMIF1Config()
    assert cfg.model_name == "esm_if1_gvp4_t16_142M_UR50"
    assert cfg.checkpoint_path is None
    assert cfg.device == "cpu"
    assert cfg.temperature == 1.0
    assert cfg.num_sequences == 1
    assert cfg.random_seed == 42
    assert cfg.enable_span_masking is False
    assert cfg.score_mode == "withcoord"
    assert cfg.use_mock is False
    
    # Architectural reference constants
    assert cfg.gvp_layers == 4
    assert cfg.gvp_node_dims == (1024, 256)
    assert cfg.gvp_edge_dims == (64, 32)
    assert cfg.k_neighbors == 30
    assert cfg.encoder_layers == 8
    assert cfg.decoder_layers == 8
    assert cfg.embed_dim == 512
    assert cfg.attention_heads == 8
    assert cfg.encoder_ffn_dim == 2048
    assert cfg.decoder_ffn_dim == 2048


def test_custom_valid_config():
    """Verify valid custom settings."""
    cfg = ESMIF1Config(
        device="cpu",
        temperature=0.2,
        num_sequences=5,
        random_seed=1234,
        enable_span_masking=True,
        score_mode="fullseq",
        use_mock=True,
    )
    assert cfg.temperature == 0.2
    assert cfg.num_sequences == 5
    assert cfg.random_seed == 1234
    assert cfg.enable_span_masking is True
    assert cfg.score_mode == "fullseq"
    assert cfg.use_mock is True


def test_invalid_temperature_raises():
    """Verify non-positive temperature raises ValidationError."""
    with pytest.raises(ValidationError):
        ESMIF1Config(temperature=0.0)

    with pytest.raises(ValidationError):
        ESMIF1Config(temperature=-0.5)


def test_invalid_num_sequences_raises():
    """Verify num_sequences < 1 raises ValidationError."""
    with pytest.raises(ValidationError):
        ESMIF1Config(num_sequences=0)

    with pytest.raises(ValidationError):
        ESMIF1Config(num_sequences=-2)


def test_invalid_device_raises():
    """Verify unsupported device raises ValidationError."""
    with pytest.raises(ValidationError):
        ESMIF1Config(device="tpu")
