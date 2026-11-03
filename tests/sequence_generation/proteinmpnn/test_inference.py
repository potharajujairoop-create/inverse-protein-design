"""Unit tests for ProteinMPNN inference engine."""

import pytest
import torch
import numpy as np

from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.models import (
    ProteinMPNNInputTensors,
    PROTEINMPNN_CANONICAL_AAS,
)
from sequence_generation.proteinmpnn.model import ProteinMPNN
from sequence_generation.proteinmpnn.model_loader import MockProteinMPNNModel
from sequence_generation.proteinmpnn.inference import ProteinMPNNInferenceEngine
from sequence_generation.proteinmpnn.exceptions import InferenceError


@pytest.fixture
def sample_input_tensors():
    """Provides a synthetic 10-residue input tensor."""
    L = 10
    X = [[[float(i), float(j), 0.0] for j in range(4)] for i in range(L)]
    S = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
    mask = [1.0] * L
    chain_M = [1.0] * L
    residue_idx = list(range(1, L + 1))
    chain_encoding_all = [1] * L

    return ProteinMPNNInputTensors(
        structure_id="TEST_STRUCT",
        chain_id="A",
        sequence_length=L,
        X=X,
        S=S,
        mask=mask,
        chain_M=chain_M,
        residue_idx=residue_idx,
        chain_encoding_all=chain_encoding_all,
        is_mock=True,
    )


def test_mock_inference_sampling_success(sample_input_tensors):
    """Verifies that mock inference generates valid sequences matching target length and alphabet."""
    cfg = ProteinMPNNConfig(use_mock=True, num_sequences=3, temperature=0.5, random_seed=42)
    engine = ProteinMPNNInferenceEngine(MockProteinMPNNModel(), cfg)

    result = engine.sample_candidates(sample_input_tensors)

    assert result.is_mock is True
    assert result.generation_method == "mock_sampling"
    assert len(result.sequences) == 3
    assert len(result.scores) == 3
    assert len(result.sequence_recovery_rates) == 3

    for seq in result.sequences:
        assert len(seq) == 10
        # All residues must be in canonical 20 amino acids
        for aa in seq:
            assert aa in PROTEINMPNN_CANONICAL_AAS


def test_mock_inference_fixed_positions(sample_input_tensors):
    """Verifies that fixed residue positions (chain_M=0) are preserved in generated sequences."""
    # Fix positions 0 and 2
    sample_input_tensors.chain_M[0] = 0.0
    sample_input_tensors.chain_M[2] = 0.0

    cfg = ProteinMPNNConfig(use_mock=True, num_sequences=2, random_seed=99)
    engine = ProteinMPNNInferenceEngine(MockProteinMPNNModel(), cfg)

    result = engine.sample_candidates(sample_input_tensors)

    for seq in result.sequences:
        assert seq[0] == "A"  # Token 0 is 'A'
        assert seq[2] == "D"  # Token 2 is 'D'


def test_mock_inference_reproducibility(sample_input_tensors):
    """Verifies that identical random seeds produce identical candidate sequences."""
    cfg1 = ProteinMPNNConfig(use_mock=True, num_sequences=2, random_seed=12345)
    cfg2 = ProteinMPNNConfig(use_mock=True, num_sequences=2, random_seed=12345)

    res1 = ProteinMPNNInferenceEngine(MockProteinMPNNModel(), cfg1).sample_candidates(sample_input_tensors)
    res2 = ProteinMPNNInferenceEngine(MockProteinMPNNModel(), cfg2).sample_candidates(sample_input_tensors)

    assert res1.sequences == res2.sequences
    assert res1.scores == res2.scores


def test_invalid_empty_input_raises():
    """Verifies that input with sequence_length=0 raises InferenceError."""
    empty_tensors = ProteinMPNNInputTensors(
        structure_id="EMPTY",
        chain_id="A",
        sequence_length=0,
        X=[],
        S=[],
        mask=[],
        chain_M=[],
        residue_idx=[],
        chain_encoding_all=[],
        is_mock=True,
    )
    cfg = ProteinMPNNConfig(use_mock=True)
    engine = ProteinMPNNInferenceEngine(MockProteinMPNNModel(), cfg)

    with pytest.raises(InferenceError) as exc_info:
        engine.sample_candidates(empty_tensors)
    assert "sequence_length <= 0" in str(exc_info.value)
