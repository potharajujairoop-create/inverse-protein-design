"""Unit tests verifying ProteinMPNN architecture, forward pass, and sampling functions."""

import pytest
import torch
import numpy as np

from sequence_generation.proteinmpnn.model import (
    ProteinMPNN,
    ProteinFeatures,
    CA_ProteinFeatures,
    _scores,
    _S_to_seq,
)


def test_protein_features_forward():
    """Verifies featurization of backbone coordinates into invariant edge features."""
    B, L = 1, 10
    features = ProteinFeatures(edge_features=128, node_features=128, top_k=5)

    X = torch.randn(B, L, 4, 3)
    mask = torch.ones(B, L)
    residue_idx = torch.arange(L).unsqueeze(0)
    chain_labels = torch.ones(B, L)

    E, E_idx = features(X, mask, residue_idx, chain_labels)

    assert E.shape == (B, L, 5, 128)
    assert E_idx.shape == (B, L, 5)


def test_proteinmpnn_instantiation():
    """Verifies model initialization and parameter structure."""
    model = ProteinMPNN(
        num_letters=21,
        node_features=64,
        edge_features=64,
        hidden_dim=64,
        num_encoder_layers=2,
        num_decoder_layers=2,
        k_neighbors=8,
    )
    assert len(model.encoder_layers) == 2
    assert len(model.decoder_layers) == 2
    assert model.W_out.out_features == 21


def test_proteinmpnn_forward_pass():
    """Verifies graph-conditioned forward evaluation computing log_probs."""
    B, L = 1, 8
    model = ProteinMPNN(
        num_letters=21,
        node_features=32,
        edge_features=32,
        hidden_dim=32,
        num_encoder_layers=1,
        num_decoder_layers=1,
        k_neighbors=4,
    )
    model.eval()

    X = torch.randn(B, L, 4, 3)
    S = torch.randint(0, 20, (B, L))
    mask = torch.ones(B, L)
    chain_M = torch.ones(B, L)
    residue_idx = torch.arange(L).unsqueeze(0)
    chain_encoding_all = torch.ones(B, L, dtype=torch.long)
    randn = torch.randn(B, L)

    with torch.no_grad():
        log_probs = model(X, S, mask, chain_M, residue_idx, chain_encoding_all, randn)

    assert log_probs.shape == (B, L, 21)
    # Log probabilities should be <= 0
    assert (log_probs <= 0.001).all()


def test_proteinmpnn_sample_method():
    """Verifies autoregressive sequence generation and output dict."""
    B, L = 1, 8
    model = ProteinMPNN(
        num_letters=21,
        node_features=32,
        edge_features=32,
        hidden_dim=32,
        num_encoder_layers=1,
        num_decoder_layers=1,
        k_neighbors=4,
    )
    model.eval()

    X = torch.randn(B, L, 4, 3)
    S_true = torch.randint(0, 20, (B, L))
    mask = torch.ones(B, L)
    chain_mask = torch.ones(B, L)
    residue_idx = torch.arange(L).unsqueeze(0)
    chain_encoding_all = torch.ones(B, L, dtype=torch.long)
    randn = torch.randn(B, L)

    with torch.no_grad():
        sample_dict = model.sample(
            X=X,
            randn=randn,
            S_true=S_true,
            chain_mask=chain_mask,
            chain_encoding_all=chain_encoding_all,
            residue_idx=residue_idx,
            mask=mask,
            temperature=1.0,
            sampling_strategy="stochastic"
        )

    assert "S" in sample_dict
    assert "probs" in sample_dict
    assert sample_dict["S"].shape == (B, L)
    assert sample_dict["probs"].shape == (B, L, 21)
    # Sampled tokens must be in canonical range [0, 19] since token 20 ('X') is omitted
    assert (sample_dict["S"] >= 0).all()
    assert (sample_dict["S"] < 20).all()


def test_scores_calculation():
    """Verifies per-residue NLL loss computation."""
    B, L = 1, 4
    S = torch.tensor([[0, 1, 2, 3]], dtype=torch.long)
    log_probs = torch.zeros(B, L, 21)
    # Assign known log probability -1.0 for each true token
    for i in range(L):
        log_probs[0, i, S[0, i]] = -1.0
    mask = torch.ones(B, L)

    scores = _scores(S, log_probs, mask)
    assert scores.shape == (B,)
    assert pytest.approx(scores[0].item(), 0.001) == 1.0


def test_s_to_seq_conversion():
    """Verifies sequence string reconstruction."""
    S = torch.tensor([0, 1, 2, 3], dtype=torch.long)
    mask = torch.tensor([1, 1, 1, 1])
    seq = _S_to_seq(S, mask)
    assert seq == "ACDE"


def test_proteinmpnn_official_parameter_names_and_shapes():
    """Verifies that ProteinMPNN parameter names and shapes strictly conform to official specifications."""
    model = ProteinMPNN(
        num_letters=21,
        node_features=128,
        edge_features=128,
        hidden_dim=128,
        num_encoder_layers=3,
        num_decoder_layers=3,
        vocab=21,
        k_neighbors=48,
        augment_eps=0.0,
        dropout=0.1,
        ca_only=False,
    )
    state = model.state_dict()

    # Total official parameter tensors is 118
    assert len(state) == 118

    # Verify key layer names and shapes
    assert state["features.embeddings.linear.weight"].shape == (16, 66)
    assert state["features.embeddings.linear.bias"].shape == (16,)
    assert state["features.edge_embedding.weight"].shape == (128, 416)
    assert state["features.norm_edges.weight"].shape == (128,)
    assert state["W_e.weight"].shape == (128, 128)
    assert state["W_s.weight"].shape == (21, 128)

    # Verify encoder block 0
    assert state["encoder_layers.0.W1.weight"].shape == (128, 384)
    assert state["encoder_layers.0.W2.weight"].shape == (128, 128)
    assert state["encoder_layers.0.W3.weight"].shape == (128, 128)
    assert state["encoder_layers.0.W11.weight"].shape == (128, 384)
    assert state["encoder_layers.0.dense.W_in.weight"].shape == (512, 128)
    assert state["encoder_layers.0.dense.W_out.weight"].shape == (128, 512)

    # Verify decoder block 0: num_hidden + num_in = 128 + 384 = 512
    assert state["decoder_layers.0.W1.weight"].shape == (128, 512)
    assert state["decoder_layers.0.W2.weight"].shape == (128, 128)
    assert state["decoder_layers.0.W3.weight"].shape == (128, 128)
    assert state["decoder_layers.0.dense.W_in.weight"].shape == (512, 128)
    assert state["decoder_layers.0.dense.W_out.weight"].shape == (128, 512)

    # Output projection
    assert state["W_out.weight"].shape == (21, 128)
    assert state["W_out.bias"].shape == (21,)
