"""Unit tests for ProteinMPNN configuration."""

import pytest
from pydantic import ValidationError
from sequence_generation.proteinmpnn.config import ProteinMPNNConfig


def test_default_config():
    """Verifies default parameters match official ProteinMPNN standards."""
    cfg = ProteinMPNNConfig()
    assert cfg.model_name == "v_48_020"
    assert cfg.device == "cpu"
    assert cfg.temperature == 1.0
    assert cfg.sampling_strategy == "stochastic"
    assert cfg.num_sequences == 10
    assert cfg.hidden_dim == 128
    assert cfg.num_encoder_layers == 3
    assert cfg.num_decoder_layers == 3
    assert cfg.k_neighbors == 48
    assert cfg.ca_only is False
    assert cfg.use_mock is False


def test_custom_valid_config():
    """Verifies custom parameter initialization."""
    cfg = ProteinMPNNConfig(
        temperature=0.2,
        sampling_strategy="map",
        num_sequences=5,
        use_mock=True,
        ca_only=True
    )
    assert cfg.temperature == 0.2
    assert cfg.sampling_strategy == "map"
    assert cfg.num_sequences == 5
    assert cfg.use_mock is True
    assert cfg.ca_only is True


def test_invalid_temperature_raises():
    """Verifies temperature boundaries."""
    with pytest.raises(ValidationError):
        ProteinMPNNConfig(temperature=0.0)

    with pytest.raises(ValidationError):
        ProteinMPNNConfig(temperature=10.0)


def test_invalid_num_sequences_raises():
    """Verifies sequence count bounds."""
    with pytest.raises(ValidationError):
        ProteinMPNNConfig(num_sequences=0)

    with pytest.raises(ValidationError):
        ProteinMPNNConfig(num_sequences=200)
