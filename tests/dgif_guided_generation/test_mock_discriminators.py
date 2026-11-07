"""Unit tests for mock property discriminator infrastructure."""
import pytest
import torch

from dgif_guided_generation.property_predictors.mock import MockPropertyDiscriminator


def test_mock_discriminator_strictly_marked_as_mock():
    """MockPropertyDiscriminator is always auditable with is_mock=True."""
    mock_thermo = MockPropertyDiscriminator(property_name="thermostability")
    assert mock_thermo.is_mock is True
    assert mock_thermo.metadata.is_mock is True
    assert mock_thermo.property_name == "thermostability"

    mock_sol = MockPropertyDiscriminator(property_name="solubility")
    assert mock_sol.is_mock is True
    assert mock_sol.metadata.is_mock is True
    assert mock_sol.property_name == "solubility"


def test_mock_discriminator_differentiability():
    """Forward pass allows autograd backward pass and produces non-null input gradients."""
    mock = MockPropertyDiscriminator(input_dim=512)
    x = torch.randn((1, 512), requires_grad=True)

    out = mock(x)
    assert out.shape == (1, 1)

    loss = out.sum()
    loss.backward()

    assert x.grad is not None
    assert x.grad.shape == (1, 512)
    assert torch.any(x.grad != 0.0)


def test_mock_discriminator_deterministic_reproducibility():
    """Two mock instances with the same seed produce identical outputs."""
    mock1 = MockPropertyDiscriminator(seed=123)
    mock2 = MockPropertyDiscriminator(seed=123)

    x = torch.randn((5, 512))
    out1 = mock1(x)
    out2 = mock2(x)

    assert torch.allclose(out1, out2)


def test_mock_discriminator_batch_dimension():
    """Supports diverse batch shapes [B, 512]."""
    mock = MockPropertyDiscriminator(input_dim=512)
    x_single = torch.randn((1, 512))
    x_batch = torch.randn((10, 512))

    assert mock(x_single).shape == (1, 1)
    assert mock(x_batch).shape == (10, 1)
