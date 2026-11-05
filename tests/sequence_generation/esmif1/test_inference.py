"""Unit tests for ESMIF1InferenceEngine verifying sequence sampling and reproducibility."""

import pytest
import torch
import numpy as np

from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.inference import ESMIF1InferenceEngine
from sequence_generation.esmif1.model_loader import MockESMIF1Model
from sequence_generation.esmif1.models import (
    ESMIF1InputTensors,
    CANONICAL_AMINO_ACIDS,
    ESMIF1ModelBundle,
    MockESMAlphabet,
)
from sequence_generation.esmif1.exceptions import InferenceError


def _create_mock_input_tensors(length: int = 10) -> ESMIF1InputTensors:
    coords = [[[float(i), float(i+1), float(i+2)] for _ in range(3)] for i in range(length)]
    return ESMIF1InputTensors(
        structure_id="TEST",
        chain_id="A",
        sequence="A" * length,
        sequence_length=length,
        coords=coords,
        coord_mask=[True] * length,
        masked_positions=[],
        residue_mappings=[],
    )


def test_mock_inference_sampling_success():
    """Verify inference engine samples sequences of correct length and canonical alphabet."""
    cfg = ESMIF1Config(use_mock=True, num_sequences=3, temperature=0.5, random_seed=42)
    model = MockESMIF1Model(cfg)
    alphabet = MockESMAlphabet()
    bundle = ESMIF1ModelBundle(model, alphabet, is_mock=True)
    engine = ESMIF1InferenceEngine(bundle, cfg)

    inputs = _create_mock_input_tensors(length=15)
    res = engine.sample_candidates(inputs)

    assert len(res.sequences) == 3
    assert len(res.scores) == 3
    assert len(res.log_likelihoods_fullseq) == 3
    assert len(res.log_likelihoods_withcoord) == 3
    assert len(res.perplexities) == 3
    assert res.is_mock is True

    for seq in res.sequences:
        assert len(seq) == 15
        assert all(aa in CANONICAL_AMINO_ACIDS for aa in seq)


def test_mock_inference_reproducibility():
    """Verify that identical random seeds yield identical candidate sequences."""
    cfg1 = ESMIF1Config(use_mock=True, num_sequences=4, random_seed=999)
    cfg2 = ESMIF1Config(use_mock=True, num_sequences=4, random_seed=999)

    inputs = _create_mock_input_tensors(length=12)

    res1 = ESMIF1InferenceEngine(MockESMIF1Model(cfg1), cfg1).sample_candidates(inputs)
    res2 = ESMIF1InferenceEngine(MockESMIF1Model(cfg2), cfg2).sample_candidates(inputs)

    assert res1.sequences == res2.sequences
    assert res1.scores == res2.scores


def test_inference_passes_numpy_coords_matching_official_contract():
    """
    Verify that inference engine passes coordinates to model.sample() as a NumPy ndarray
    of shape (L, 3, 3) without prematurely wrapping in PyTorch tensors or forcing CUDA to().
    """
    received_types = []
    received_shapes = []

    class ContractVerifyingModel(MockESMIF1Model):
        def sample(self, coords, temperature=1.0, **kwargs):
            received_types.append(type(coords))
            received_shapes.append(getattr(coords, "shape", None))
            return "ACDEFGHIKL"

    cfg = ESMIF1Config(use_mock=True)
    model = ContractVerifyingModel(cfg)
    engine = ESMIF1InferenceEngine(model, cfg)

    inputs = _create_mock_input_tensors(length=10)
    res = engine.sample_candidates(inputs)

    assert len(received_types) == 1
    assert received_types[0] == np.ndarray
    assert received_shapes[0] == (10, 3, 3)
    assert len(res.sequences) == 1
    assert res.sequences[0] == "ACDEFGHIKL"


def test_inference_mismatched_length_raises():
    """Verify InferenceError if model produces output of wrong length."""
    class BrokenLengthModel(MockESMIF1Model):
        def sample(self, coords, temperature=1.0, **kwargs):
            return "AC"  # Length 2 instead of target

    cfg = ESMIF1Config(use_mock=True)
    engine = ESMIF1InferenceEngine(BrokenLengthModel(cfg), cfg)
    inputs = _create_mock_input_tensors(length=10)

    with pytest.raises(InferenceError, match="does not match target backbone length"):
        engine.sample_candidates(inputs)


def test_inference_non_canonical_token_raises():
    """Verify InferenceError if model produces non-canonical tokens."""
    class NonCanonicalModel(MockESMIF1Model):
        def sample(self, coords, temperature=1.0, **kwargs):
            return "ACDEFGHIKX"  # 'X' is non-canonical

    cfg = ESMIF1Config(use_mock=True)
    engine = ESMIF1InferenceEngine(NonCanonicalModel(cfg), cfg)
    inputs = _create_mock_input_tensors(length=10)

    with pytest.raises(InferenceError, match="Non-canonical amino acid"):
        engine.sample_candidates(inputs)


def test_inference_eval_mode_and_no_grad():
    """Verify that model is set to eval mode and grad is disabled during sampling."""
    grad_enabled_during_sample = []

    class GradCheckModel(MockESMIF1Model):
        def sample(self, coords, temperature=1.0, **kwargs):
            grad_enabled_during_sample.append(torch.is_grad_enabled())
            return "ACDEFGHIKL"

    cfg = ESMIF1Config(use_mock=True)
    model = GradCheckModel(cfg)
    model.train()  # Intentionally set to training mode
    assert model.training is True

    engine = ESMIF1InferenceEngine(model, cfg)
    assert model.training is False  # Must be set to eval mode by engine

    inputs = _create_mock_input_tensors(length=10)
    engine.sample_candidates(inputs)

    assert len(grad_enabled_during_sample) == 1
    assert grad_enabled_during_sample[0] is False  # Must run inside torch.no_grad()
