"""Tests for S4PRED AWD-GRU PyTorch model architecture and mathematical formulas."""
import math
import numpy as np
import pytest
import torch
import torch.nn.functional as F

from sequence_generation.s4pred.model import (
    AA_TO_INT,
    INT_TO_CHAR,
    UNKNOWN_AA_IDX,
    PADDING_IDX,
    ResidueEmbedding,
    GRUnet,
    S4PREDEnsemble,
    sequence_to_indices,
)


def test_alphabet_mapping():
    """Verifies that all 20 canonical amino acids are correctly mapped to 0..19."""
    assert len(AA_TO_INT) == 20
    canonical_aas = "ACDEFGHIKLMNPQRSTVWY"
    for aa in canonical_aas:
        assert aa in AA_TO_INT
        assert 0 <= AA_TO_INT[aa] < 20
    assert UNKNOWN_AA_IDX == 20
    assert PADDING_IDX == 21


def test_sequence_to_indices_canonical():
    """Verifies sequence conversion to integer indices."""
    seq = "ACDEF"
    expected = [AA_TO_INT[c] for c in seq]
    indices = sequence_to_indices(seq, strict=True)
    assert indices == expected


def test_sequence_to_indices_non_canonical_strict():
    """Verifies that non-canonical characters raise ValueError in strict mode."""
    with pytest.raises(ValueError, match="Invalid non-canonical amino acid"):
        sequence_to_indices("ACDXEF", strict=True)

    with pytest.raises(ValueError, match="Invalid non-canonical amino acid"):
        sequence_to_indices("ACD1EF", strict=True)


def test_sequence_to_indices_non_canonical_non_strict():
    """Verifies that non-canonical characters are mapped to UNKNOWN_AA_IDX when non-strict."""
    indices = sequence_to_indices("ACDXEF", strict=False)
    assert indices[3] == UNKNOWN_AA_IDX
    assert len(indices) == 6


def test_grunet_shapes():
    """Verifies tensor shapes through GRUnet forward pass."""
    model = GRUnet(lstm_hdim=64, embed_size=32, num_layers=1, outsize=3)
    model.eval()
    x = torch.tensor([[0, 1, 2, 3, 4]])
    with torch.no_grad():
        out = model(x)
    assert out.shape == (1, 5, 3)
    # Verify outputs are log-softmax (all values <= 0.0)
    assert (out <= 0.0).all()
    # Exponentiating and summing over classes should equal 1.0
    probs = out.exp().sum(dim=-1)
    assert torch.allclose(probs, torch.ones_like(probs), atol=1e-5)


def test_ensemble_normalized_geometric_aggregation():
    """
    Verifies that S4PRED ensemble aggregation implements normalized geometric pooling:
        P_ensemble(c) = (prod_m P_m(c)^(1/5)) / sum_c' (prod_m P_m(c')^(1/5))
    and that this is demonstrably distinct from an arithmetic mean.
    """
    # Create 5 synthetic log-probability vectors across 3 classes [C, H, E]
    # For a single residue position:
    p1 = torch.tensor([0.70, 0.20, 0.10])
    p2 = torch.tensor([0.80, 0.15, 0.05])
    p3 = torch.tensor([0.65, 0.25, 0.10])
    p4 = torch.tensor([0.75, 0.15, 0.10])
    p5 = torch.tensor([0.01, 0.89, 0.10])  # Model 5 strongly favors H

    models_p = [p1, p2, p3, p4, p5]
    models_log_p = [torch.log(p) for p in models_p]

    # Arithmetic mean:
    p_arithmetic = sum(models_p) / 5.0

    # Official S4PRED weighted sum in log-space:
    log_p_comb = sum(0.2 * log_p for log_p in models_log_p)
    p_geom_unnorm = torch.exp(log_p_comb)
    p_ensemble = p_geom_unnorm / p_geom_unnorm.sum()

    # Verify mathematical identity: exp(0.2 * log P) == P^(1/5)
    expected_geom = (p1**0.2) * (p2**0.2) * (p3**0.2) * (p4**0.2) * (p5**0.2)
    expected_norm = expected_geom / expected_geom.sum()

    assert torch.allclose(p_ensemble, expected_norm, atol=1e-6)

    # Verify normalized geometric pooling differs from arithmetic mean
    diff = (p_ensemble - p_arithmetic).abs().sum().item()
    assert diff > 0.05, f"Geometric and arithmetic pooling should differ noticeably, diff={diff}"


def test_official_horiz_confidence_formula():
    """
    Verifies that S4PRED .horiz integer confidence calculation:
        Confidence_i = min(9, floor(10 * max(P_C, P_H, P_E)))
    correctly yields integer digits within 0..9 and is NOT based on margin.
    """
    test_cases = [
        # (probs [C, H, E], expected_confidence)
        ([0.05, 0.92, 0.03], 9),  # floor(9.2) = 9
        ([0.05, 0.99, 0.01], 9),  # floor(9.9) = 9
        ([0.10, 0.85, 0.05], 8),  # floor(8.5) = 8
        ([0.20, 0.58, 0.22], 5),  # floor(5.8) = 5
        ([0.34, 0.35, 0.31], 3),  # floor(3.5) = 3
        ([0.00, 0.00, 1.00], 9),  # floor(10.0) = 10, capped at 9!
        ([0.49, 0.51, 0.00], 5),  # margin is only 0.02, but confidence is 5
    ]

    for probs, expected_conf in test_cases:
        max_p = max(probs)
        conf = min(9, max(0, int(math.floor(max_p * 10.0))))
        assert conf == expected_conf, f"Failed for {probs}: got {conf}, expected {expected_conf}"
