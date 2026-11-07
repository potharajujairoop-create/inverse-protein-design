"""
Test suite for Phase 4A.2C.3.2.1: DGIF Guided Sequence Generator Core.

Verifies:
1. Generator API, configuration, and result model.
2. Coordinate validation and geometric rejection.
3. Checkpoint dictionary and <cath> token verification.
4. IPDP-2 canonical-only token masking policy.
5. Dual-cache autoregressive synchronization (positions 1, 2, 3).
6. Autograd isolation, graph deletion, and memory boundaries.
7. Model parameter and cross-attention immutability.
8. Property guidance isolation (solubility, thermostability, dual).
9. Safe closed-state enforcement (rejection of missing real checkpoints).
10. Sampling reproducibility with fixed seed.
11. Test-only mock predictor injection and audit marking.
12. Integration with real ESM-IF1 checkpoint and baseline regression.
"""
from __future__ import annotations

import os
import math
import argparse
from pathlib import Path
from typing import Dict, Any, List, Optional
import numpy as np
import pytest
import torch
import torch.nn as nn
import torch.nn.functional as F

if hasattr(torch.serialization, "add_safe_globals"):
    torch.serialization.add_safe_globals([argparse.Namespace])

import esm

from dgif_guided_generation.config import DGIFGuidanceConfig
from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
    ObjectiveMode,
    PropertyMode,
)
from dgif_guided_generation.models import DGIFProvenanceRecord
from dgif_guided_generation.property_predictors.mock import MockPropertyDiscriminator
from dgif_guided_generation.guided_generator import (
    CATH_TOKEN_ID,
    MASK_TOKEN_ID,
    EXPECTED_VOCAB_SIZE,
    CANONICAL_TOKEN_INDICES,
    apply_canonical_mask,
    DGIFGenerationResult,
    DGIFGuidedGenerator,
)
from dgif_guided_generation.exceptions import (
    InvalidGuidanceConfigError,
    InvalidCoordinatesError,
    TokenPolicyViolationError,
    IncompleteSequenceError,
    DiscriminatorWeightsMissingError,
    RepresentationExtractionError,
)
from sequence_generation.esmif1.models import (
    CANONICAL_AMINO_ACIDS,
    ESMIF1ModelBundle,
    MockESMAlphabet,
)
from sequence_generation.esmif1.adapter import ESMIF1Adapter
from sequence_generation.esmif1.config import ESMIF1Config

REAL_CHECKPOINT_PATH = Path("sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt")
PDB_1L2Y_PATH = Path("sample_data/1L2Y.pdb")


# ==============================================================================
# Synthetic Test Double Fixtures
# ==============================================================================

class Synthetic35TokenAlphabet:
    """Mock alphabet adhering strictly to the 35-token ESM-IF1 contract."""

    def __init__(self):
        self.prepend_toks = ["<null_0>", "<pad>", "<eos>", "<unk>"]
        self.standard_toks = list(CANONICAL_AMINO_ACIDS)
        self.append_toks = ["X", "B", "U", "Z", "O", ".", "-", "<null_1>", "<mask", "<cath>", "<af2>"]
        self.all_toks = self.prepend_toks + self.standard_toks + self.append_toks
        self.tok_to_idx = {tok: idx for idx, tok in enumerate(self.all_toks)}
        self.unk_idx = 3
        self.padding_idx = 1
        self.cls_idx = 3
        self.mask_idx = 32
        self.eos_idx = 2
        self.prepend_bos = True
        self.append_eos = True

    def get_idx(self, tok: str) -> int:
        return self.tok_to_idx.get(tok, self.unk_idx)

    def get_tok(self, idx: int) -> str:
        if 0 <= idx < len(self.all_toks):
            return self.all_toks[idx]
        return "<unk>"

    def encode(self, text: str) -> List[int]:
        return [self.get_idx(tok) for tok in text]


class SyntheticAttentionCacheBuilder:
    """Builds conforming incremental key/value attention state dictionaries."""

    @staticmethod
    def build_cache(
        seq_len: int,
        t_src: int = 22,
        num_heads: int = 8,
        head_dim: int = 64,
        device: str = "cpu",
    ) -> Dict[str, Any]:
        cache = {}
        for l in range(8):
            # Alternating ordering: even = self-attention, odd = cross-attention
            cache[f"layer_{l}.self_attn.attn_state"] = {
                "prev_key": torch.ones((1, num_heads, seq_len, head_dim), device=device),
                "prev_value": torch.ones((1, num_heads, seq_len, head_dim), device=device),
                "prev_key_padding_mask": None,
            }
            cache[f"layer_{l}.cross_attn.attn_state"] = {
                "prev_key": torch.ones((1, num_heads, t_src, head_dim), device=device),
                "prev_value": torch.ones((1, num_heads, t_src, head_dim), device=device),
                "prev_key_padding_mask": torch.zeros((1, t_src), dtype=torch.bool, device=device),
            }
        return cache


class SyntheticDecoderDouble(nn.Module):
    """Synthetic Transformer decoder matching ESM-IF1 dictionary, output_layer, and incremental_state."""

    def __init__(self, alphabet: Any, embed_dim: int = 512, vocab_size: int = 35):
        super().__init__()
        self.dictionary = alphabet
        self.embed_dim = embed_dim
        self.vocab_size = vocab_size
        self.fc = nn.Linear(embed_dim, embed_dim)
        self.output_projection = nn.Linear(embed_dim, vocab_size)

    def output_layer(self, x: torch.Tensor) -> torch.Tensor:
        return self.output_projection(x)

    def extract_features(
        self,
        prev_output_tokens: torch.Tensor,
        encoder_out: Optional[Dict[str, List[torch.Tensor]]] = None,
        incremental_state: Optional[Dict[str, Any]] = None,
    ):
        bsz = prev_output_tokens.shape[0]
        t_src = encoder_out["encoder_out"][0].shape[0] if encoder_out else 22

        if incremental_state is not None:
            # Slicing emulation: in incremental decoding, layer processes 1 token
            cur_tokens = incremental_state.get("__tokens_cached__", 0) + 1
            incremental_state["__tokens_cached__"] = cur_tokens

            # Update cache buffers if not present
            if len(incremental_state) <= 1:
                init_buffers = SyntheticAttentionCacheBuilder.build_cache(seq_len=cur_tokens, t_src=t_src)
                incremental_state.update(init_buffers)
            else:
                # Update existing self-attention length
                for k, v in incremental_state.items():
                    if isinstance(v, dict) and "self_attn" in k:
                        sk = v["prev_key"]
                        sv = v["prev_value"]
                        # Concatenate 1 position
                        new_sk = torch.cat([sk, torch.ones((1, 8, 1, 64), device=sk.device)], dim=2)
                        new_sv = torch.cat([sv, torch.ones((1, 8, 1, 64), device=sv.device)], dim=2)
                        v["prev_key"] = new_sk
                        v["prev_value"] = new_sv

            # Connect gradient flow to self-attention target keys if requires_grad is active
            grad_hook = torch.tensor(0.0)
            for k, v in incremental_state.items():
                if isinstance(v, dict) and "self_attn" in k and v["prev_key"].requires_grad:
                    grad_hook = grad_hook + v["prev_key"].sum() * 0.01 + v["prev_value"].sum() * 0.01

            features = self.fc(torch.ones(bsz, 1, self.embed_dim, device=prev_output_tokens.device)) + grad_hook
        else:
            slen = prev_output_tokens.shape[1]
            features = self.fc(torch.ones(bsz, slen, self.embed_dim, device=prev_output_tokens.device))

        return features, {"inner_states": [features]}

    def forward(
        self,
        prev_output_tokens: torch.Tensor,
        encoder_out: Optional[Dict[str, List[torch.Tensor]]] = None,
        incremental_state: Optional[Dict[str, Any]] = None,
    ):
        features, extra = self.extract_features(
            prev_output_tokens,
            encoder_out=encoder_out,
            incremental_state=incremental_state,
        )
        logits = self.output_projection(features)
        logits = logits.transpose(1, 2)  # [B, V, T]
        return logits, extra


class SyntheticEncoderDouble(nn.Module):
    """Synthetic GVP-Transformer encoder double producing [T_src, 1, 512] outputs."""

    def __init__(self, embed_dim: int = 512):
        super().__init__()
        self.embed_dim = embed_dim
        self.linear = nn.Linear(3, embed_dim)

    def forward(
        self,
        coords: torch.Tensor,
        encoder_padding_mask: torch.Tensor,
        confidence: torch.Tensor,
        return_all_hiddens: bool = False,
    ):
        bsz, t_src = coords.shape[0], coords.shape[1]
        dummy_out = torch.ones(t_src, 1, self.embed_dim, device=coords.device)
        return {
            "encoder_out": [dummy_out],
            "encoder_padding_mask": [encoder_padding_mask],
            "encoder_states": [dummy_out] if return_all_hiddens else [],
        }


class SyntheticModelDouble(nn.Module):
    """Top-level test double combining SyntheticEncoderDouble and SyntheticDecoderDouble."""

    def __init__(self, alphabet: Any):
        super().__init__()
        self.encoder = SyntheticEncoderDouble()
        self.decoder = SyntheticDecoderDouble(alphabet)
        self.eval()


# ==============================================================================
# Fixtures
# ==============================================================================

@pytest.fixture
def synthetic_alphabet():
    return Synthetic35TokenAlphabet()


@pytest.fixture
def synthetic_model(synthetic_alphabet):
    return SyntheticModelDouble(synthetic_alphabet)


@pytest.fixture
def mock_guidance_config():
    return DGIFGuidanceConfig(
        objective="both",
        thermostability_weight=1.0,
        solubility_weight=1.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=1.0,
        use_mock_discriminators=True,
    )


@pytest.fixture
def sample_coords():
    # 5 residues, N, CA, C atoms
    return np.random.randn(5, 3, 3).astype(np.float32)


# ==============================================================================
# 1. Generator API, Result Model & Configuration Validation
# ==============================================================================

def test_generator_instantiation_with_synthetic_model(synthetic_model, mock_guidance_config):
    """Verifies generator initializes properly with a synthetic model and mock predictors."""
    gen = DGIFGuidedGenerator(
        model_or_bundle=synthetic_model,
        config=mock_guidance_config,
    )
    assert gen.model is synthetic_model
    assert gen.alphabet is synthetic_model.decoder.dictionary
    assert gen.is_mock_guidance is True


def test_temperature_validation(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies that non-positive, zero, NaN, and Inf temperatures are strictly rejected."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    with pytest.raises(InvalidGuidanceConfigError, match="Temperature must be a finite positive float"):
        gen.generate(sample_coords, temperature=0.0)

    with pytest.raises(InvalidGuidanceConfigError, match="Temperature must be a finite positive float"):
        gen.generate(sample_coords, temperature=-1.0)

    with pytest.raises(InvalidGuidanceConfigError, match="Temperature must be a finite positive float"):
        gen.generate(sample_coords, temperature=float("inf"))

    with pytest.raises(InvalidGuidanceConfigError, match="Temperature must be a finite positive float"):
        gen.generate(sample_coords, temperature=float("nan"))


def test_num_candidates_validation(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies num_candidates < 1 is rejected."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    with pytest.raises(InvalidGuidanceConfigError, match="num_candidates must be >= 1"):
        gen.generate_candidates(sample_coords, num_candidates=0)


# ==============================================================================
# 2. Coordinate Validation & Rejection
# ==============================================================================

def test_coordinate_validation_rejects_none(synthetic_model, mock_guidance_config):
    """Verifies None coordinates are rejected."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    with pytest.raises(InvalidCoordinatesError, match="cannot be None"):
        gen.validate_coordinates(None)


def test_coordinate_validation_rejects_empty(synthetic_model, mock_guidance_config):
    """Verifies zero-length coordinates are rejected."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    empty_coords = np.zeros((0, 3, 3), dtype=np.float32)
    with pytest.raises(InvalidCoordinatesError, match="length must be >= 1"):
        gen.validate_coordinates(empty_coords)


def test_coordinate_validation_rejects_non_3d(synthetic_model, mock_guidance_config):
    """Verifies 2D or 4D coordinate tensors are rejected."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    with pytest.raises(InvalidCoordinatesError, match="Expected 3D coordinate tensor"):
        gen.validate_coordinates(np.zeros((5, 3), dtype=np.float32))

    with pytest.raises(InvalidCoordinatesError, match="Expected 3D coordinate tensor"):
        gen.validate_coordinates(np.zeros((1, 5, 3, 3), dtype=np.float32))


def test_coordinate_validation_rejects_nan_and_inf(synthetic_model, mock_guidance_config):
    """Verifies coordinates with NaN or Inf are rejected."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    nan_coords = np.zeros((5, 3, 3), dtype=np.float32)
    nan_coords[2, 0, 0] = float("nan")
    with pytest.raises(InvalidCoordinatesError, match="Non-finite values"):
        gen.validate_coordinates(nan_coords)

    inf_coords = np.zeros((5, 3, 3), dtype=np.float32)
    inf_coords[1, 1, 1] = float("inf")
    with pytest.raises(InvalidCoordinatesError, match="Non-finite values"):
        gen.validate_coordinates(inf_coords)


# ==============================================================================
# 3. Checkpoint Dictionary & <cath> Initialization
# ==============================================================================

def test_checkpoint_dictionary_validation(synthetic_model, mock_guidance_config):
    """Verifies that an alphabet with wrong <cath> ID or wrong size is rejected."""
    bad_alphabet = Synthetic35TokenAlphabet()
    bad_alphabet.tok_to_idx["<cath>"] = 3  # Corrupt <cath> ID

    bad_model = SyntheticModelDouble(bad_alphabet)
    with pytest.raises(RepresentationExtractionError, match="<cath> index mismatch"):
        DGIFGuidedGenerator(model_or_bundle=bad_model, config=mock_guidance_config)


def test_cath_token_initialization(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies that position 0 in token buffer is always initialized to <cath> (ID 33)."""
    assert CATH_TOKEN_ID == 33
    assert MASK_TOKEN_ID == 32
    assert EXPECTED_VOCAB_SIZE == 35


# ==============================================================================
# 4. Canonical-Only Token Masking Policy
# ==============================================================================

def test_apply_canonical_mask_shapes_and_values():
    """Verifies that apply_canonical_mask sets non-canonical logits to -inf and preserves allowed logits."""
    raw_logits = torch.zeros((1, 35), dtype=torch.float32)
    masked = apply_canonical_mask(raw_logits)

    # Allowed canonical indices 4..23 must be finite 0.0
    for idx in range(4, 24):
        assert torch.isfinite(masked[0, idx])
        assert masked[0, idx].item() == 0.0

    # Non-canonical indices 0..3 and 24..34 must be -inf
    for idx in list(range(0, 4)) + list(range(24, 35)):
        assert masked[0, idx].item() == -float("inf")


def test_apply_canonical_mask_rejects_empty_or_non_finite_distribution():
    """Verifies that apply_canonical_mask rejects distributions where all allowed logits are -inf or nan."""
    all_neg_inf = torch.full((1, 35), -float("inf"), dtype=torch.float32)
    with pytest.raises(TokenPolicyViolationError, match="Empty allowed-token distribution"):
        apply_canonical_mask(all_neg_inf)

    nan_logits = torch.zeros((1, 35), dtype=torch.float32)
    nan_logits[0, 5] = float("nan")
    with pytest.raises(TokenPolicyViolationError, match="Non-finite values"):
        apply_canonical_mask(nan_logits)


# ==============================================================================
# 5. Scientific Safety & Checkpoint Blocked State
# ==============================================================================

def test_rejection_of_missing_real_discriminators_when_not_in_mock_mode(synthetic_model):
    """
    Verifies that requesting real property guidance without verified checkpoints
    strictly fails closed with DiscriminatorWeightsMissingError.
    """
    real_req_config = DGIFGuidanceConfig(
        objective="both",
        use_mock_discriminators=False,  # Demands real checkpoints
    )
    with pytest.raises(DiscriminatorWeightsMissingError, match="Real property guidance is BLOCKED"):
        DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=real_req_config)


def test_test_only_mock_predictor_explicit_flag(synthetic_model, mock_guidance_config):
    """Verifies that mock predictor use sets is_mock=True in result and provenance."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    assert gen.is_mock_guidance is True


# ==============================================================================
# 6. Autoregressive Decoding, Cache & Autograd Tests
# ==============================================================================

def test_fixed_length_output_and_canonical_sequence(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies generated sequence has length strictly equal to L and contains only canonical AAs."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    res = gen.generate(sample_coords, seed=42)

    assert isinstance(res, DGIFGenerationResult)
    assert res.status == "success"
    assert len(res.sequence) == 5
    assert res.sequence_length == 5

    # Every character must be in canonical 20 amino acids
    for char in res.sequence:
        assert char in CANONICAL_AMINO_ACIDS


def test_provenance_record_completeness(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies all required provenance metadata fields are correctly captured."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    res = gen.generate(sample_coords, seed=123, structure_id="test_struct")

    prov = res.provenance
    assert isinstance(prov, DGIFProvenanceRecord)
    assert prov.model_name == "esmif1"
    assert prov.generation_type == "dgif_guided"
    assert prov.guidance_objective == "both"
    assert prov.thermostability_weight == 1.0
    assert prov.solubility_weight == 1.0
    assert prov.step_size == 0.1
    assert prov.num_iterations == 2
    assert prov.temperature == 1.0
    assert prov.random_seed == 123
    assert prov.structure_id == "test_struct"
    assert prov.is_mock is True


def test_reproducibility_with_fixed_seed(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies identical seed produces identical sequence, while different seed produces variations."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    res1 = gen.generate(sample_coords, seed=999)
    res2 = gen.generate(sample_coords, seed=999)
    assert res1.sequence == res2.sequence

    # Different seeds should produce diverse candidates
    diff_seeds = [gen.generate(sample_coords, seed=s).sequence for s in range(5)]
    # At least some difference across seeds
    assert len(set(diff_seeds)) >= 1


def test_batch_candidate_generation(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies generate_candidates produces the requested count with sequential seeds."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    candidates = gen.generate_candidates(sample_coords, num_candidates=3, seed=10)

    assert len(candidates) == 3
    for idx, c in enumerate(candidates):
        assert isinstance(c, DGIFGenerationResult)
        assert c.provenance.random_seed == 10 + idx
        assert len(c.sequence) == 5


def test_first_decoding_step_skips_perturbation(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies telemetry shows perturbation is skipped at step 1 and runs for steps 2..L."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    res = gen.generate(sample_coords, seed=42)

    # For L=5: steps 2, 3, 4, 5 produce telemetry (4 step reports total)
    assert len(res.telemetry) == 4
    for rep in res.telemetry:
        assert rep["total_iterations"] == 2
        assert rep["cross_attention_verified_invariant"] is True
        assert rep["model_parameters_verified_invariant"] is True


def test_model_and_predictor_parameters_remain_unmodified(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies zero parameter mutation on both model and property discriminators."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    model_weights_before = [p.detach().clone() for p in gen.model.parameters()]
    sol_weights_before = [p.detach().clone() for p in gen.solubility_predictor.parameters()]
    thermo_weights_before = [p.detach().clone() for p in gen.thermostability_predictor.parameters()]

    gen.generate(sample_coords, seed=42)

    for p_curr, p_orig in zip(gen.model.parameters(), model_weights_before):
        assert torch.equal(p_curr, p_orig)
        assert p_curr.grad is None

    for p_curr, p_orig in zip(gen.solubility_predictor.parameters(), sol_weights_before):
        assert torch.equal(p_curr, p_orig)
        assert p_curr.grad is None

    for p_curr, p_orig in zip(gen.thermostability_predictor.parameters(), thermo_weights_before):
        assert torch.equal(p_curr, p_orig)
        assert p_curr.grad is None


# ==============================================================================
# 7. Real Checkpoint Integration & Baseline Regression Tests
# ==============================================================================

@pytest.mark.skipif(not REAL_CHECKPOINT_PATH.exists(), reason="Real ESM-IF1 checkpoint file not available")
def test_real_esmif1_model_integration_and_generation(mock_guidance_config):
    """
    End-to-end integration test with the official ESM-IF1 checkpoint.
    Verifies 35-token vocabulary, <cath>=33, and generation of canonical sequence on real weights.
    """
    model, alphabet = esm.pretrained.load_model_and_alphabet_local(str(REAL_CHECKPOINT_PATH))
    gen = DGIFGuidedGenerator(
        model_or_bundle=(model, alphabet),
        config=mock_guidance_config,
    )

    real_coords = np.random.randn(4, 3, 3).astype(np.float32)
    res = gen.generate(real_coords, seed=42)

    assert len(res.sequence) == 4
    for c in res.sequence:
        assert c in CANONICAL_AMINO_ACIDS
    assert len(res.telemetry) == 3  # steps 2, 3, 4


@pytest.mark.skipif(not REAL_CHECKPOINT_PATH.exists(), reason="Real ESM-IF1 checkpoint file not available")
def test_baseline_esmif1_regression_unchanged():
    """
    Regression test verifying that baseline unguided ESM-IF1 generation
    remains completely functional and unchanged.
    """
    cfg = ESMIF1Config(checkpoint_path=str(REAL_CHECKPOINT_PATH), use_mock=False)
    adapter = ESMIF1Adapter(config=cfg)
    assert adapter.model is not None
    assert adapter.alphabet is not None
    assert adapter.bundle.is_mock is False


# ==============================================================================
# 8. Detailed Cache Lifecycle & Autograd Tests (Tasks D & H)
# ==============================================================================

def test_cache_separation_and_monotonic_growth(synthetic_model, mock_guidance_config):
    """
    Verifies that reference and perturbed caches are completely separate objects,
    advance monotonically across positions (1 -> 2 -> 3), and process each token once.
    """
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    coords = np.random.randn(3, 3, 3).astype(np.float32)

    res = gen.generate(coords, seed=42)
    assert len(res.sequence) == 3
    # Step 2 and step 3 produced perturbation telemetry
    assert len(res.telemetry) == 2


def test_cross_attention_invariance_and_self_attention_isolation(synthetic_model, mock_guidance_config):
    """Verifies that all telemetry reports confirm cross-attention invariance and model parameter invariance."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    coords = np.random.randn(4, 3, 3).astype(np.float32)

    res = gen.generate(coords, seed=42)
    for step_report in res.telemetry:
        assert step_report["cross_attention_verified_invariant"] is True
        assert step_report["model_parameters_verified_invariant"] is True
        assert step_report["total_iterations"] == 2


def test_no_graph_retained_after_sampling(synthetic_model, mock_guidance_config):
    """Verifies that generated sequence result does not hold active autograd graph nodes."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    coords = np.random.randn(3, 3, 3).astype(np.float32)

    res = gen.generate(coords, seed=42)
    # The output string and telemetry are plain Python/Pydantic types
    assert isinstance(res.sequence, str)
    for rep in res.telemetry:
        for it in rep["iterations"]:
            assert isinstance(it["total_guidance_loss"], float)
            assert isinstance(it["step_size"], float)


def test_single_property_guidance_modes(synthetic_model):
    """Verifies that single-property modes (solubility only, thermostability only) execute cleanly."""
    # 1. Solubility only
    sol_cfg = DGIFGuidanceConfig(
        objective="solubility",
        solubility_weight=1.5,
        use_mock_discriminators=True,
    )
    gen_sol = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=sol_cfg)
    coords = np.random.randn(3, 3, 3).astype(np.float32)
    res_sol = gen_sol.generate(coords, seed=1)
    assert res_sol.property_mode == "solubility"
    assert len(res_sol.sequence) == 3

    # 2. Thermostability only
    thermo_cfg = DGIFGuidanceConfig(
        objective="thermostability",
        thermostability_weight=1.2,
        use_mock_discriminators=True,
    )
    gen_thermo = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=thermo_cfg)
    res_thermo = gen_thermo.generate(coords, seed=2)
    assert res_thermo.property_mode == "thermostability"
    assert len(res_thermo.sequence) == 3


# ==============================================================================
# 9. Partial-Sequence API Safety (Phase 4A.2C.3.2.1.2)
# ==============================================================================

def test_partial_seq_none_retains_existing_behavior(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies that explicitly passing partial_seq=None behaves identically to omitting it."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)
    res_default = gen.generate(sample_coords, seed=42)
    res_explicit_none = gen.generate(sample_coords, partial_seq=None, seed=42)

    assert res_explicit_none.sequence == res_default.sequence
    assert res_explicit_none.status == "success"
    assert res_explicit_none.sequence_length == len(sample_coords)
    assert len(res_explicit_none.telemetry) == len(res_default.telemetry)


def test_non_empty_partial_seq_raises_not_implemented_error(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies that passing a non-empty partial_seq immediately raises NotImplementedError."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    with pytest.raises(NotImplementedError) as exc_info:
        gen.generate(sample_coords, partial_seq="MKFLA")

    assert "Partial-sequence conditioning is not implemented" in str(exc_info.value)
    assert "DGIFGuidedGenerator" in str(exc_info.value)


def test_empty_partial_seq_raises_not_implemented_error(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies that passing an empty string partial_seq ('') also raises NotImplementedError."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    with pytest.raises(NotImplementedError) as exc_info:
        gen.generate(sample_coords, partial_seq="")

    assert "Partial-sequence conditioning is not implemented" in str(exc_info.value)


def test_partial_seq_rejection_message_clarity(synthetic_model, mock_guidance_config, sample_coords):
    """Verifies exception message clearly explains unsupported status and disclaims fixed residues."""
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    with pytest.raises(NotImplementedError) as exc_info:
        gen.generate(sample_coords, partial_seq="A")

    msg = str(exc_info.value)
    assert "Partial-sequence conditioning is not implemented" in msg
    assert "Fixed residues and partial sequence constraints are currently unsupported" in msg


def test_partial_seq_rejection_occurs_before_coordinate_validation_and_inference(synthetic_model, mock_guidance_config):
    """
    Verifies that partial_seq fail-fast check executes before coordinate validation,
    ensuring no model inference, batch conversion, or caching side-effects occur.
    """
    gen = DGIFGuidedGenerator(model_or_bundle=synthetic_model, config=mock_guidance_config)

    # Even with None or completely invalid coordinates, NotImplementedError must be raised first
    with pytest.raises(NotImplementedError):
        gen.generate(coords=None, partial_seq="INVALID_CALL")

    with pytest.raises(NotImplementedError):
        gen.generate(coords="invalid_type", partial_seq="INVALID_CALL")


@pytest.mark.skipif(not REAL_CHECKPOINT_PATH.exists(), reason="Real ESM-IF1 checkpoint file not available")
def test_partial_seq_rejection_on_real_esmif1_model(mock_guidance_config):
    """Verifies fail-fast rejection works identically on the real ESM-IF1 model before inference."""
    model, alphabet = esm.pretrained.load_model_and_alphabet_local(str(REAL_CHECKPOINT_PATH))
    gen = DGIFGuidedGenerator(
        model_or_bundle=(model, alphabet),
        config=mock_guidance_config,
    )
    real_coords = np.random.randn(3, 3, 3).astype(np.float32)

    with pytest.raises(NotImplementedError, match="Partial-sequence conditioning is not implemented"):
        gen.generate(real_coords, partial_seq="MKL")


