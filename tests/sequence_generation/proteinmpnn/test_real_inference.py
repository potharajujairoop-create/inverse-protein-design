"""Integration tests verifying real CPU inference with official ProteinMPNN checkpoint."""

import os
import pytest
import torch

from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.model_loader import ProteinMPNNModelLoader
from sequence_generation.proteinmpnn.adapter import ProteinMPNNAdapter

CHECKPOINT_PATH = "sequence_generation/proteinmpnn/checkpoints/v_48_020.pt"
SAMPLE_PDB = "sample_data/1L2Y.pdb"
CANONICAL_ALPHABET = set("ACDEFGHIKLMNPQRSTVWY")

requires_checkpoint = pytest.mark.skipif(
    not os.path.exists(CHECKPOINT_PATH),
    reason=f"Official checkpoint not found at {CHECKPOINT_PATH}"
)


@requires_checkpoint
def test_real_checkpoint_strict_loading():
    """Verify official checkpoint loads strictly with zero missing/unexpected keys."""
    cfg = ProteinMPNNConfig(
        checkpoint_path=CHECKPOINT_PATH,
        use_mock=False,
        device="cpu",
    )
    model = ProteinMPNNModelLoader.load_model(cfg)
    assert not model.training, "Model must be in evaluation mode"

    params = list(model.parameters())
    assert len(params) == 118, f"Expected 118 parameter tensors, got {len(params)}"
    assert all(torch.isfinite(p).all().item() for p in params), "All parameters must be finite"


@requires_checkpoint
def test_real_inference_on_1l2y():
    """Verify real CPU inference on Trp-cage 1L2Y generates valid candidates with full provenance."""
    assert os.path.exists(SAMPLE_PDB), f"Sample PDB not found at {SAMPLE_PDB}"

    prep_res = process_target_pdb(SAMPLE_PDB)
    target_length = prep_res.sequence_length
    assert target_length == 20

    cfg = ProteinMPNNConfig(
        checkpoint_path=CHECKPOINT_PATH,
        use_mock=False,
        device="cpu",
        temperature=0.1,
        num_sequences=5,
        random_seed=42,
        sampling_strategy="stochastic",
    )
    adapter = ProteinMPNNAdapter(cfg)
    candidates = adapter.generate_candidates(prep_res)

    assert len(candidates) == 5, f"Expected 5 candidates, got {len(candidates)}"

    candidate_ids = set()
    for c in candidates:
        assert c.sequence_length == target_length, f"Expected length {target_length}, got {c.sequence_length}"
        assert len(c.sequence) == target_length
        assert all(aa in CANONICAL_ALPHABET for aa in c.sequence), f"Non-canonical amino acid in sequence: {c.sequence}"
        assert "X" not in c.sequence
        assert "-" not in c.sequence

        # Provenance checks
        assert len(c.generation_provenance) == 1
        prov = c.generation_provenance[0]
        assert prov.model_name == "proteinmpnn"
        assert prov.generation_type == "ordinary"
        assert prov.raw_score is not None and prov.raw_score > 0.0
        assert prov.generation_parameters.get("is_mock") is False
        assert prov.generation_parameters.get("checkpoint_path") == CHECKPOINT_PATH
        assert prov.generation_parameters.get("sampling_strategy") == "stochastic"
        assert prov.generation_parameters.get("temperature") == 0.1

        # Score checks
        assert "proteinmpnn" in c.model_scores
        assert c.model_scores["proteinmpnn"] == pytest.approx(prov.raw_score, abs=1e-4)

        # ID uniqueness
        assert c.candidate_id not in candidate_ids
        candidate_ids.add(c.candidate_id)


@requires_checkpoint
def test_real_inference_deterministic_reproducibility():
    """Verify that identical random seeds produce identical candidate sequences and scores."""
    prep_res = process_target_pdb(SAMPLE_PDB)

    cfg1 = ProteinMPNNConfig(
        checkpoint_path=CHECKPOINT_PATH,
        use_mock=False,
        device="cpu",
        temperature=0.1,
        num_sequences=3,
        random_seed=123,
    )
    cfg2 = ProteinMPNNConfig(
        checkpoint_path=CHECKPOINT_PATH,
        use_mock=False,
        device="cpu",
        temperature=0.1,
        num_sequences=3,
        random_seed=123,
    )

    candidates1 = ProteinMPNNAdapter(cfg1).generate_candidates(prep_res)
    candidates2 = ProteinMPNNAdapter(cfg2).generate_candidates(prep_res)

    seqs1 = [c.sequence for c in candidates1]
    seqs2 = [c.sequence for c in candidates2]
    scores1 = [c.model_scores["proteinmpnn"] for c in candidates1]
    scores2 = [c.model_scores["proteinmpnn"] for c in candidates2]

    assert seqs1 == seqs2, "Deterministic sampling must yield identical sequences with identical seed"
    assert scores1 == pytest.approx(scores2, abs=1e-5), "Deterministic sampling must yield identical scores"
