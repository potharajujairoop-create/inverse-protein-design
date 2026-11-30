"""Unit tests for ModelCapabilities declarations."""
import pytest
from sequence_generation.common.capabilities import ModelCapabilities
from sequence_generation.common.wrappers import (
    ProteinSolverWrapper,
    ProteinMPNNWrapper,
    ESMIF1Wrapper,
)


def test_proteinsolver_capabilities():
    """Validates ProteinSolver declared capabilities."""
    wrapper = ProteinSolverWrapper()
    caps = wrapper.capabilities
    assert caps.model_name == "proteinsolver"
    assert caps.supports_fixed_positions is True
    assert caps.supports_temperature is True
    assert caps.supports_random_seed is True
    assert caps.supports_greedy_generation is True
    assert caps.supports_scoring is False
    assert caps.supports_batch_generation is True
    assert caps.supports_cpu is True
    assert caps.supports_cuda is False
    assert caps.required_backbone_atoms == ["CA"]
    assert caps.coordinate_format == "[L, 3]"
    assert "pseudo_perplexity" in caps.native_score_names


def test_proteinmpnn_capabilities():
    """Validates ProteinMPNN declared capabilities."""
    wrapper = ProteinMPNNWrapper()
    caps = wrapper.capabilities
    assert caps.model_name == "proteinmpnn"
    assert caps.supports_fixed_positions is True
    assert caps.supports_temperature is True
    assert caps.supports_random_seed is True
    assert caps.supports_greedy_generation is True
    assert caps.supports_scoring is False
    assert caps.supports_batch_generation is True
    assert caps.supports_cpu is True
    assert caps.supports_cuda is False
    assert caps.required_backbone_atoms == ["N", "CA", "C", "O"]
    assert caps.coordinate_format == "[L, 4, 3]"
    assert "nll_score" in caps.native_score_names


def test_esmif1_capabilities():
    """Validates ESM-IF1 declared capabilities."""
    wrapper = ESMIF1Wrapper()
    caps = wrapper.capabilities
    assert caps.model_name == "esmif1"
    assert caps.supports_fixed_positions is False
    assert caps.supports_temperature is True
    assert caps.supports_random_seed is True
    assert caps.supports_greedy_generation is False
    assert caps.supports_scoring is True
    assert caps.supports_batch_generation is True
    assert caps.supports_cpu is True
    assert caps.supports_cuda is False
    assert caps.required_backbone_atoms == ["N", "CA", "C"]
    assert caps.coordinate_format == "[L, 3, 3]"
    assert "ll_withcoord" in caps.native_score_names
    assert "perplexity" in caps.native_score_names


def test_no_adapter_claims_cuda_without_verification():
    """Confirms that no adapter declares CUDA as verified for CPU-only baseline."""
    for wrapper_cls in (ProteinSolverWrapper, ProteinMPNNWrapper, ESMIF1Wrapper):
        wrapper = wrapper_cls()
        assert wrapper.capabilities.supports_cuda is False
