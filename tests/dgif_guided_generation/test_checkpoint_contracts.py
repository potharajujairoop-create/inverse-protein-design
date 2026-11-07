"""Unit tests verifying strict checkpoint loading contracts and safety boundaries."""
import os
import hashlib
import pytest
import torch

from dgif_guided_generation.config import DiscriminatorCheckpointMetadata
from dgif_guided_generation.exceptions import (
    DiscriminatorWeightsMissingError,
    DiscriminatorCorruptedWeightsError,
    DiscriminatorArchitectureMismatchError,
)
from dgif_guided_generation.property_predictors import (
    ThermostabilityDiscriminator,
    SolubilityDiscriminator,
)


def _compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def test_missing_checkpoint_raises_explicit_error():
    """Attempting to load a non-existent checkpoint raises DiscriminatorWeightsMissingError."""
    missing_path = "non_existent_checkpoints/discriminator.pt"
    with pytest.raises(DiscriminatorWeightsMissingError) as exc_info:
        ThermostabilityDiscriminator.load_from_checkpoint(missing_path)
    assert "not found" in str(exc_info.value).lower()
    assert "silent fallback" in str(exc_info.value).lower()


def test_empty_checkpoint_file_raises(tmp_path):
    """An empty (0 byte) file raises DiscriminatorCorruptedWeightsError."""
    empty_file = tmp_path / "empty.pt"
    empty_file.write_bytes(b"")

    with pytest.raises(DiscriminatorCorruptedWeightsError) as exc_info:
        ThermostabilityDiscriminator.load_from_checkpoint(str(empty_file))
    assert "0 bytes" in str(exc_info.value).lower()


def test_corrupted_unpicklable_file_raises(tmp_path):
    """Corrupted binary data raises DiscriminatorCorruptedWeightsError."""
    corrupted_file = tmp_path / "corrupted.pt"
    corrupted_file.write_bytes(b"NOT_A_PYTORCH_FILE_RANDOM_GARBAGE")

    with pytest.raises(DiscriminatorCorruptedWeightsError) as exc_info:
        ThermostabilityDiscriminator.load_from_checkpoint(str(corrupted_file))
    assert "failed to deserialize" in str(exc_info.value).lower()


def test_sha256_mismatch_raises(tmp_path):
    """A checkpoint whose hash differs from expected metadata raises DiscriminatorCorruptedWeightsError."""
    ckpt_file = tmp_path / "valid_arch.pt"
    dummy_dict = {
        "hidden.weight": torch.randn((512, 512)),
        "hidden.bias": torch.randn((512,)),
        "mlp.weight": torch.randn((1, 512)),
        "mlp.bias": torch.randn((1,)),
    }
    torch.save(dummy_dict, str(ckpt_file))

    meta = DiscriminatorCheckpointMetadata(
        property_name="thermostability",
        checkpoint_path=str(ckpt_file),
        sha256_hash="0000000000000000000000000000000000000000000000000000000000000000",  # Incorrect
    )

    with pytest.raises(DiscriminatorCorruptedWeightsError) as exc_info:
        ThermostabilityDiscriminator.load_from_checkpoint(str(ckpt_file), expected_metadata=meta)
    assert "digest mismatch" in str(exc_info.value).lower()


def test_missing_keys_raises_architecture_mismatch(tmp_path):
    """A state dict missing required layer tensors raises DiscriminatorArchitectureMismatchError."""
    ckpt_file = tmp_path / "missing_keys.pt"
    bad_dict = {
        "hidden.weight": torch.randn((512, 512)),
        # Missing hidden.bias, mlp.weight, mlp.bias
    }
    torch.save(bad_dict, str(ckpt_file))

    with pytest.raises(DiscriminatorArchitectureMismatchError) as exc_info:
        ThermostabilityDiscriminator.load_from_checkpoint(str(ckpt_file))
    assert "missing expected discriminator layer weights" in str(exc_info.value).lower()


def test_shape_mismatch_raises_architecture_mismatch(tmp_path):
    """A state dict with incompatible tensor dimensions raises DiscriminatorArchitectureMismatchError."""
    ckpt_file = tmp_path / "wrong_shape.pt"
    wrong_shape_dict = {
        "hidden.weight": torch.randn((128, 256)),  # Expected (512, 512)
        "hidden.bias": torch.randn((128,)),
        "mlp.weight": torch.randn((1, 128)),
        "mlp.bias": torch.randn((1,)),
    }
    torch.save(wrong_shape_dict, str(ckpt_file))

    meta = DiscriminatorCheckpointMetadata(
        property_name="thermostability",
        checkpoint_path=str(ckpt_file),
        input_dim=512,
        hidden_dim=512,
    )

    with pytest.raises(DiscriminatorArchitectureMismatchError) as exc_info:
        ThermostabilityDiscriminator.load_from_checkpoint(str(ckpt_file), expected_metadata=meta)
    assert "architecture mismatch" in str(exc_info.value).lower()


def test_valid_checkpoint_loads_successfully(tmp_path):
    """A structurally valid checkpoint loads strictly and verifies architecture."""
    ckpt_file = tmp_path / "valid_discriminator.pt"
    valid_dict = {
        "hidden.weight": torch.randn((512, 512)),
        "hidden.bias": torch.randn((512,)),
        "mlp.weight": torch.randn((1, 512)),
        "mlp.bias": torch.randn((1,)),
    }
    torch.save(valid_dict, str(ckpt_file))
    sha = _compute_sha256(str(ckpt_file))

    meta = DiscriminatorCheckpointMetadata(
        property_name="thermostability",
        checkpoint_path=str(ckpt_file),
        sha256_hash=sha,
        input_dim=512,
        hidden_dim=512,
        training_dataset="Megascale",
        is_mock=False,
    )

    model = ThermostabilityDiscriminator.load_from_checkpoint(str(ckpt_file), expected_metadata=meta)

    assert isinstance(model, ThermostabilityDiscriminator)
    assert model.property_name == "thermostability"
    assert model.is_mock is False
    assert model.metadata.training_dataset == "Megascale"

    # Verify forward pass on input tensor
    x = torch.randn((2, 512))
    out = model(x)
    assert out.shape == (2, 1)


def test_solubility_discriminator_loading(tmp_path):
    """SolubilityDiscriminator correctly loads and verifies solubility property type."""
    ckpt_file = tmp_path / "sol_discriminator.pt"
    valid_dict = {
        "hidden.weight": torch.randn((512, 512)),
        "hidden.bias": torch.randn((512,)),
        "mlp.weight": torch.randn((2, 512)),
        "mlp.bias": torch.randn((2,)),
    }
    torch.save(valid_dict, str(ckpt_file))

    model = SolubilityDiscriminator.load_from_checkpoint(str(ckpt_file))
    assert model.property_name == "solubility"
    assert model.is_mock is False
    assert model.output_dim == 2

    x = torch.randn((3, 512))
    out = model(x)
    assert out.shape == (3, 2)
