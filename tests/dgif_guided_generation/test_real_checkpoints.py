"""Verification tests for real DGIF property discriminator checkpoints and reference architecture."""
import os
import pytest
import torch
import torch.nn as nn

from dgif_guided_generation.config import DiscriminatorCheckpointMetadata
from dgif_guided_generation.exceptions import (
    DiscriminatorWeightsMissingError,
    DiscriminatorCorruptedWeightsError,
    DiscriminatorArchitectureMismatchError,
)
from dgif_guided_generation.property_predictors import (
    SolubilityDiscriminator,
    ThermostabilityDiscriminator,
)

SOLUBILITY_CKPT_PATH = "dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt"
STABILITY_CKPT_PATH = "dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt"
EXPECTED_SOLUBILITY_SHA256 = "d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f"
EXPECTED_STABILITY_SHA256 = "668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86"
EXPECTED_SOLUBILITY_SIZE = 1056223
EXPECTED_STABILITY_SIZE = 1054175


@pytest.fixture(scope="module")
def solubility_model():
    """Loads the real audited solubility discriminator checkpoint."""
    if not os.path.exists(SOLUBILITY_CKPT_PATH):
        pytest.skip(f"Checkpoint not found at {SOLUBILITY_CKPT_PATH}")
    meta = DiscriminatorCheckpointMetadata(
        property_name="solubility",
        checkpoint_path=SOLUBILITY_CKPT_PATH,
        sha256_hash=EXPECTED_SOLUBILITY_SHA256,
        file_size_bytes=EXPECTED_SOLUBILITY_SIZE,
        input_dim=512,
        hidden_dim=512,
        training_dataset="Khurana",
        target_metric="solubility_binary_classification",
        is_mock=False,
    )
    return SolubilityDiscriminator.load_from_checkpoint(SOLUBILITY_CKPT_PATH, expected_metadata=meta)


@pytest.fixture(scope="module")
def stability_model():
    """Loads the real audited thermostability discriminator checkpoint."""
    if not os.path.exists(STABILITY_CKPT_PATH):
        pytest.skip(f"Checkpoint not found at {STABILITY_CKPT_PATH}")
    meta = DiscriminatorCheckpointMetadata(
        property_name="thermostability",
        checkpoint_path=STABILITY_CKPT_PATH,
        sha256_hash=EXPECTED_STABILITY_SHA256,
        file_size_bytes=EXPECTED_STABILITY_SIZE,
        input_dim=512,
        hidden_dim=512,
        training_dataset="Megascale",
        target_metric="ddG_regression",
        is_mock=False,
    )
    return ThermostabilityDiscriminator.load_from_checkpoint(STABILITY_CKPT_PATH, expected_metadata=meta)


def test_solubility_checkpoint_strict_loading(solubility_model):
    """Verifies that the real solubility checkpoint loads strictly with exact reference architecture."""
    assert isinstance(solubility_model, SolubilityDiscriminator)
    assert solubility_model.property_name == "solubility"
    assert solubility_model.is_mock is False
    assert solubility_model.input_dim == 512
    assert solubility_model.hidden_dim == 512
    assert solubility_model.output_dim == 2

    # Structural inspection
    assert isinstance(solubility_model.hidden, nn.Linear)
    assert solubility_model.hidden.in_features == 512
    assert solubility_model.hidden.out_features == 512

    assert isinstance(solubility_model.relu, nn.ReLU)

    assert isinstance(solubility_model.mlp, nn.Linear)
    assert solubility_model.mlp.in_features == 512
    assert solubility_model.mlp.out_features == 2

    # Checkpoint provenance metadata
    assert solubility_model.metadata.sha256_hash == EXPECTED_SOLUBILITY_SHA256
    assert solubility_model.metadata.file_size_bytes == EXPECTED_SOLUBILITY_SIZE
    assert solubility_model.metadata.training_dataset == "Khurana"


def test_stability_checkpoint_strict_loading(stability_model):
    """Verifies that the real thermostability checkpoint loads strictly with exact reference architecture."""
    assert isinstance(stability_model, ThermostabilityDiscriminator)
    assert stability_model.property_name == "thermostability"
    assert stability_model.is_mock is False
    assert stability_model.input_dim == 512
    assert stability_model.hidden_dim == 512
    assert stability_model.output_dim == 1

    # Structural inspection
    assert isinstance(stability_model.hidden, nn.Linear)
    assert stability_model.hidden.in_features == 512
    assert stability_model.hidden.out_features == 512

    assert isinstance(stability_model.relu, nn.ReLU)

    assert isinstance(stability_model.mlp, nn.Linear)
    assert stability_model.mlp.in_features == 512
    assert stability_model.mlp.out_features == 1

    # Checkpoint provenance metadata
    assert stability_model.metadata.sha256_hash == EXPECTED_STABILITY_SHA256
    assert stability_model.metadata.file_size_bytes == EXPECTED_STABILITY_SIZE
    assert stability_model.metadata.training_dataset == "Megascale"


def test_parameter_freezing(solubility_model, stability_model):
    """Verifies that all parameters in both loaded discriminators are frozen and in eval mode."""
    for model in (solubility_model, stability_model):
        assert not model.training, "Discriminator model must be in eval() mode"
        param_count = 0
        for name, param in model.named_parameters():
            param_count += 1
            assert not param.requires_grad, f"Parameter '{name}' should have requires_grad=False"
            assert param.grad is None, f"Parameter '{name}' should have grad=None"
        assert param_count == 4, f"Expected 4 parameter tensors (hidden.weight/bias, mlp.weight/bias), found {param_count}"


def test_alias_compatibility(solubility_model, stability_model):
    """Verifies that legacy property aliases fc1 and fc2 correctly map to hidden and mlp."""
    for model in (solubility_model, stability_model):
        assert model.fc1 is model.hidden
        assert model.fc2 is model.mlp


def test_solubility_forward_shapes(solubility_model):
    """Verifies single, batched, and multi-dimensional forward pass shapes for solubility."""
    # Single sample [1, 512]
    x1 = torch.randn(1, 512)
    out1 = solubility_model(x1)
    assert out1.shape == (1, 2)
    assert torch.all(torch.isfinite(out1))

    # Batched [4, 512]
    x4 = torch.randn(4, 512)
    out4 = solubility_model(x4)
    assert out4.shape == (4, 2)
    assert torch.all(torch.isfinite(out4))

    # Multi-dimensional [2, 5, 512]
    x_multi = torch.randn(2, 5, 512)
    out_multi = solubility_model(x_multi)
    assert out_multi.shape == (2, 5, 2)
    assert torch.all(torch.isfinite(out_multi))


def test_stability_forward_shapes(stability_model):
    """Verifies single, batched, and multi-dimensional forward pass shapes for thermostability."""
    # Single sample [1, 512]
    x1 = torch.randn(1, 512)
    out1 = stability_model(x1)
    assert out1.shape == (1, 1)
    assert torch.all(torch.isfinite(out1))

    # Batched [4, 512]
    x4 = torch.randn(4, 512)
    out4 = stability_model(x4)
    assert out4.shape == (4, 1)
    assert torch.all(torch.isfinite(out4))

    # Multi-dimensional [2, 5, 512]
    x_multi = torch.randn(2, 5, 512)
    out_multi = stability_model(x_multi)
    assert out_multi.shape == (2, 5, 1)
    assert torch.all(torch.isfinite(out_multi))


def test_autograd_input_gradient_propagation(solubility_model, stability_model):
    """
    Verifies that autograd propagates gradients back to the input representation
    while keeping the discriminator's parameters completely unperturbed.
    """
    for model in (solubility_model, stability_model):
        x = torch.randn(1, 512, requires_grad=True)
        out = model(x)
        scalar_loss = out.sum()
        scalar_loss.backward()

        assert x.grad is not None, "Input representation x must receive gradients"
        assert x.grad.shape == (1, 512)
        assert torch.all(torch.isfinite(x.grad)), "Input gradients must be finite"
        assert torch.any(x.grad != 0.0), "Input gradients must be non-zero"

        # Discriminator parameters must not have accumulated gradients
        for name, param in model.named_parameters():
            assert param.grad is None, f"Parameter '{name}' should not receive gradients"


def test_batched_autograd_input_gradient_propagation(solubility_model, stability_model):
    """Verifies that batched autograd propagates correct gradients for batch size > 1."""
    for model in (solubility_model, stability_model):
        x = torch.randn(4, 512, requires_grad=True)
        out = model(x)
        scalar_loss = out.mean()
        scalar_loss.backward()

        assert x.grad is not None
        assert x.grad.shape == (4, 512)
        assert torch.all(torch.isfinite(x.grad))
        assert torch.any(x.grad != 0.0)


def test_forward_determinism(solubility_model, stability_model):
    """Verifies that repeated evaluation with identical input yields bit-for-bit identical predictions."""
    torch.manual_seed(12345)
    x = torch.randn(5, 512)

    for model in (solubility_model, stability_model):
        out1 = model(x)
        out2 = model(x)
        assert torch.equal(out1, out2), "Forward pass must be strictly deterministic"


def test_dimension_mismatch_rejection(solubility_model, stability_model):
    """Verifies that tensors with incompatible last dimension are rejected with ValueError."""
    bad_x = torch.randn(2, 256)
    for model in (solubility_model, stability_model):
        with pytest.raises(ValueError) as exc_info:
            model(bad_x)
        assert "does not match expected" in str(exc_info.value).lower()


def test_non_finite_input_rejection(solubility_model, stability_model):
    """Verifies that NaN or Inf in input tensors are strictly rejected with ValueError."""
    nan_x = torch.randn(2, 512)
    nan_x[0, 10] = float("nan")

    inf_x = torch.randn(2, 512)
    inf_x[1, 20] = float("inf")

    for model in (solubility_model, stability_model):
        with pytest.raises(ValueError) as exc_info_nan:
            model(nan_x)
        assert "non-finite" in str(exc_info_nan.value).lower()

        with pytest.raises(ValueError) as exc_info_inf:
            model(inf_x)
        assert "non-finite" in str(exc_info_inf.value).lower()
