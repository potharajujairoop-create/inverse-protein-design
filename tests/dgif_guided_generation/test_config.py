"""Unit tests for DGIF guidance configuration validation and contracts."""
import pytest
from pydantic import ValidationError

from dgif_guided_generation.config import (
    DGIFGuidanceConfig,
    DiscriminatorCheckpointMetadata,
)
from dgif_guided_generation.exceptions import InvalidGuidanceConfigError


def test_default_config_is_valid():
    """Default configuration represents valid dual guidance with mock disabled."""
    cfg = DGIFGuidanceConfig()
    assert cfg.objective == "both"
    assert cfg.thermostability_weight == 1.0
    assert cfg.solubility_weight == 1.0
    assert cfg.step_size == 0.1
    assert cfg.num_iterations == 2
    assert cfg.kl_scale == 0.5
    assert cfg.use_mock_discriminators is False


def test_thermostability_only_zeroes_solubility_weight():
    """Selecting thermostability sets solubility weight to zero."""
    cfg = DGIFGuidanceConfig(objective="thermostability", thermostability_weight=2.5)
    assert cfg.objective == "thermostability"
    assert cfg.thermostability_weight == 2.5
    assert cfg.solubility_weight == 0.0


def test_solubility_only_zeroes_thermostability_weight():
    """Selecting solubility sets thermostability weight to zero."""
    cfg = DGIFGuidanceConfig(objective="solubility", solubility_weight=1.5)
    assert cfg.objective == "solubility"
    assert cfg.solubility_weight == 1.5
    assert cfg.thermostability_weight == 0.0


def test_thermostability_with_zero_weight_raises():
    """Selecting thermostability with non-positive weight raises InvalidGuidanceConfigError."""
    with pytest.raises(InvalidGuidanceConfigError):
        DGIFGuidanceConfig(objective="thermostability", thermostability_weight=0.0)


def test_solubility_with_zero_weight_raises():
    """Selecting solubility with non-positive weight raises InvalidGuidanceConfigError."""
    with pytest.raises(InvalidGuidanceConfigError):
        DGIFGuidanceConfig(objective="solubility", solubility_weight=0.0)


def test_both_with_zero_weight_raises():
    """Selecting 'both' with any weight <= 0 raises InvalidGuidanceConfigError."""
    with pytest.raises(InvalidGuidanceConfigError):
        DGIFGuidanceConfig(objective="both", thermostability_weight=1.0, solubility_weight=0.0)

    with pytest.raises(InvalidGuidanceConfigError):
        DGIFGuidanceConfig(objective="both", thermostability_weight=0.0, solubility_weight=1.0)


@pytest.mark.parametrize("invalid_step", [0.0, -0.1, 1.5])
def test_step_size_bounds(invalid_step):
    """Step size must be strictly > 0 and <= 1.0."""
    with pytest.raises(ValidationError):
        DGIFGuidanceConfig(step_size=invalid_step)


@pytest.mark.parametrize("invalid_iter", [0, -1, 11])
def test_iterations_bounds(invalid_iter):
    """Iterations must be integer between 1 and 10."""
    with pytest.raises(ValidationError):
        DGIFGuidanceConfig(num_iterations=invalid_iter)


def test_checkpoint_metadata_fields():
    """DiscriminatorCheckpointMetadata correctly captures required contract fields."""
    meta = DiscriminatorCheckpointMetadata(
        property_name="thermostability",
        checkpoint_path="/path/to/thermo.pt",
        sha256_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        file_size_bytes=1024,
        input_dim=512,
        hidden_dim=256,
        training_dataset="Megascale",
        target_metric="ddG_classification",
        is_mock=False,
    )
    assert meta.property_name == "thermostability"
    assert meta.is_mock is False
    assert meta.input_dim == 512
    assert meta.hidden_dim == 256
