"""
Unit, regression, and integration tests for DGIF Guidance Session and KV-cache compatibility layer.
"""
from pathlib import Path
from typing import Optional, Dict, Any, List
import copy
import numpy as np
import pytest
import torch
import torch.nn as nn

from dgif_guided_generation.exceptions import (
    GuidanceSessionError,
    InvalidSessionStateError,
    SessionClosedError,
    SessionValidationError,
    KVCacheCompatibilityError,
    PredictorIncompatibleError,
    ExecutionPolicyViolationError,
)
from dgif_guided_generation.representation_extractor import (
    ESMIF1RepresentationExtractor,
    EncoderRepresentation,
    DecoderHiddenRepresentation,
)
from dgif_guided_generation.guidance_session import (
    DGIFGuidanceSession,
    SessionLifecycleState,
    ExecutionPolicy,
    KVCacheCompatibilityReport,
    PredictorCompatibilityReport,
    SessionMetadata,
)
from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
)
import esm

CHECKPOINT_PATH = Path("sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt")
PDB_PATH = Path("sample_data/1L2Y.pdb")


# ==============================================================================
# Test Doubles (Fast Synthetic Models for Lifecycle and Cache Logic)
# ==============================================================================

class SyntheticAttentionBuffer:
    """Helper to generate conforming ESM-IF1 incremental KV cache dictionaries."""
    @staticmethod
    def generate_cache(
        seq_len: int,
        t_src: int = 22,
        num_layers: int = 8,
        num_heads: int = 8,
        head_dim: int = 64,
        device: str = "cpu",
    ) -> Dict[str, Any]:
        cache = {}
        for l in range(num_layers):
            # Self-attention: even index
            self_k = f"layer_{l}.self_attn.attn_state"
            cache[self_k] = {
                "prev_key": torch.randn((1, num_heads, seq_len, head_dim), device=device),
                "prev_value": torch.randn((1, num_heads, seq_len, head_dim), device=device),
                "prev_key_padding_mask": None,
            }
            # Cross-attention: odd index
            cross_k = f"layer_{l}.cross_attn.attn_state"
            cache[cross_k] = {
                "prev_key": torch.randn((1, num_heads, t_src, head_dim), device=device),
                "prev_value": torch.randn((1, num_heads, t_src, head_dim), device=device),
                "prev_key_padding_mask": torch.zeros((1, t_src), dtype=torch.bool, device=device),
            }
        return cache


class SyntheticDecoder(nn.Module):
    """Synthetic Transformer decoder matching ESM-IF1 dictionary and incremental_state."""
    def __init__(self, alphabet: Any, embed_dim: int = 512):
        super().__init__()
        self.dictionary = alphabet
        self.embed_dim = embed_dim
        self.linear = nn.Linear(embed_dim, embed_dim)

    def extract_features(
        self,
        prev_output_tokens: torch.Tensor,
        encoder_out: Optional[Dict[str, List[torch.Tensor]]] = None,
        incremental_state: Optional[Dict[str, Any]] = None,
    ):
        bsz = prev_output_tokens.shape[0]
        # In incremental decoding with cache, tgt_len is 1
        t_src = encoder_out["encoder_out"][0].shape[0] if encoder_out else 22

        if incremental_state is not None:
            # Increment cached token count
            current_tokens = incremental_state.get("__step_count__", 0) + 1
            incremental_state["__step_count__"] = current_tokens
            # Populate alternating self and cross attention layers
            synth = SyntheticAttentionBuffer.generate_cache(seq_len=current_tokens, t_src=t_src)
            incremental_state.update(synth)
            features = self.linear(torch.randn(bsz, 1, self.embed_dim))
        else:
            slen = prev_output_tokens.shape[1]
            features = self.linear(torch.randn(bsz, slen, self.embed_dim))

        return features, {"inner_states": [features]}


class SyntheticEncoder(nn.Module):
    """Synthetic GVP-Transformer encoder matching ESM-IF1 interface."""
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
        dummy_out = torch.randn(t_src, bsz, self.embed_dim)
        return {
            "encoder_out": [dummy_out],
            "encoder_padding_mask": [encoder_padding_mask],
            "encoder_states": [dummy_out] if return_all_hiddens else [],
        }


class SyntheticESMIF1Model(nn.Module):
    """Top-level synthetic model bundle double."""
    def __init__(self, alphabet: Any):
        super().__init__()
        self.encoder = SyntheticEncoder()
        self.decoder = SyntheticDecoder(alphabet)
        self.eval()


@pytest.fixture
def test_alphabet():
    return esm.data.Alphabet.from_architecture("ESM-1b")


@pytest.fixture
def synthetic_session(test_alphabet):
    model = SyntheticESMIF1Model(test_alphabet)
    extractor = ESMIF1RepresentationExtractor(model, alphabet=test_alphabet, checkpoint_identifier="synthetic_test")
    return DGIFGuidanceSession(extractor=extractor, structure_id="test_struct", target_chain="A")


@pytest.fixture
def sample_coords():
    # 20 residue coordinates [20, 3, 3]
    return np.random.randn(20, 3, 3).astype(np.float32)


# ==============================================================================
# 1. Session Lifecycle Tests
# ==============================================================================

def test_session_initialization_state(synthetic_session):
    """Verifies that an initialized session starts in 'model_ready' state."""
    assert synthetic_session.lifecycle_state == "model_ready"
    assert synthetic_session.sequence_length is None
    assert synthetic_session.current_step is None


def test_valid_lifecycle_transitions(synthetic_session, sample_coords, test_alphabet):
    """Tests the complete canonical state transition sequence."""
    # 1. model_ready -> encoder_ready
    enc_rep = synthetic_session.prepare_target(sample_coords)
    assert synthetic_session.lifecycle_state == "encoder_ready"
    assert enc_rep.sequence_length == 20
    assert enc_rep.padded_length == 22

    # 2. encoder_ready -> decoder_ready
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    dec_rep, kv_rep = synthetic_session.step_decoder(tokens, step_idx=1)
    assert synthetic_session.lifecycle_state == "decoder_ready"
    assert dec_rep.step_idx == 1
    assert kv_rep.tokens_cached == 1

    # 3. decoder_ready -> validated
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="both")
    # Mock predictors for validation
    solu_pred = nn.Linear(512, 2)
    solu_pred.property_name = "solubility"
    thermo_pred = nn.Linear(512, 1)
    thermo_pred.property_name = "thermostability"

    synthetic_session.validate_objective(contract, solu_pred, thermo_pred)
    assert synthetic_session.lifecycle_state == "validated"

    # 4. validated -> closed
    synthetic_session.close()
    assert synthetic_session.lifecycle_state == "closed"


def test_invalid_lifecycle_transitions(synthetic_session, test_alphabet):
    """Ensures out-of-order transitions are rejected with explicit exceptions."""
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)

    # Attempting to step decoder before prepare_target
    with pytest.raises(InvalidSessionStateError, match="Target must be prepared first"):
        synthetic_session.step_decoder(tokens, step_idx=1)

    # Attempting operations on a closed session
    synthetic_session.close()
    with pytest.raises(SessionClosedError, match="closed and cannot be used"):
        synthetic_session.prepare_target(np.random.randn(10, 3, 3))


def test_session_context_manager_cleanup(test_alphabet, sample_coords):
    """Verifies that 'with DGIFGuidanceSession' context manager closes properly on exit."""
    model = SyntheticESMIF1Model(test_alphabet)
    extractor = ESMIF1RepresentationExtractor(model, alphabet=test_alphabet)

    with DGIFGuidanceSession(extractor=extractor) as session:
        session.prepare_target(sample_coords)
        assert session.lifecycle_state == "encoder_ready"

    assert session.lifecycle_state == "closed"


def test_failed_session_state_on_error(synthetic_session):
    """Verifies that unhandled errors transition session into 'failed' state."""
    with pytest.raises(GuidanceSessionError):
        # Invalid coordinate dimensions [20, 2, 2] instead of [20, 3, 3]
        synthetic_session.prepare_target(np.random.randn(20, 2, 2))

    assert synthetic_session.lifecycle_state == "failed"

    # Further operations on failed session must be blocked
    with pytest.raises(InvalidSessionStateError, match="failed"):
        synthetic_session.prepare_target(np.random.randn(20, 3, 3))


# ==============================================================================
# 2. KV-Cache Compatibility Layer Tests
# ==============================================================================

def test_kv_cache_metadata_structure(synthetic_session, sample_coords, test_alphabet):
    """Validates that KV cache is parsed into 8 self-attention and 8 cross-attention layers."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)

    _, kv_rep = synthetic_session.step_decoder(tokens, step_idx=1)
    assert kv_rep.is_compatible is True
    assert len(kv_rep.self_attention_layers) == 8
    assert len(kv_rep.cross_attention_layers) == 8
    assert kv_rep.tokens_cached == 1

    # Verify self-attention layer dimensions
    l0_self = kv_rep.self_attention_layers[0]
    assert l0_self.sublayer_type == "self_attention"
    assert l0_self.num_heads == 8
    assert l0_self.head_dim == 64
    assert l0_self.cached_tokens == 1

    # Verify cross-attention layer dimensions (static sequence length 22)
    l0_cross = kv_rep.cross_attention_layers[0]
    assert l0_cross.sublayer_type == "cross_attention"
    assert l0_cross.num_heads == 8
    assert l0_cross.head_dim == 64
    assert l0_cross.cached_tokens == 22


def test_kv_cache_growth_across_multiple_steps(synthetic_session, sample_coords, test_alphabet):
    """Verifies sequential token accumulation across decoding steps 1, 2, and 3."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")

    for step in range(1, 4):
        # Prefix tokens of length step
        tokens = torch.full((1, step), cath_idx, dtype=torch.long)
        dec_rep, kv_rep = synthetic_session.step_decoder(tokens, step_idx=step)
        assert dec_rep.step_idx == step
        assert kv_rep.tokens_cached == step
        assert kv_rep.self_attention_layers[0].cached_tokens == step


def test_cache_ownership_and_cleanup(synthetic_session, sample_coords, test_alphabet):
    """Verifies that session-owned cache is cleared upon close without affecting caller state."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)

    # 1. Session-owned cache
    synthetic_session.step_decoder(tokens, step_idx=1, incremental_state=None)
    assert synthetic_session._cache_ownership == "session_owned"
    assert synthetic_session._active_cache is not None
    assert len(synthetic_session._active_cache) > 0

    synthetic_session.close()
    assert synthetic_session._active_cache is None


def test_caller_owned_cache_preservation(synthetic_session, sample_coords, test_alphabet):
    """Verifies that caller-owned cache is not destroyed when session closes."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)

    caller_cache: Dict[str, Any] = dict()
    synthetic_session.step_decoder(tokens, step_idx=1, incremental_state=caller_cache)
    assert synthetic_session._cache_ownership == "caller_owned"
    assert len(caller_cache) > 0

    synthetic_session.close()
    # Caller cache must remain intact
    assert len(caller_cache) > 0


def test_malformed_kv_cache_detection(synthetic_session, sample_coords, test_alphabet):
    """Verifies that corrupted cache entries raise KVCacheCompatibilityError."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)

    corrupted_cache = {
        "layer_0.self_attn": {
            "prev_key": torch.randn((1, 8, 1, 32)),  # Invalid head_dim 32 instead of 64
            "prev_value": torch.randn((1, 8, 1, 32)),
        }
    }

    with pytest.raises(KVCacheCompatibilityError, match="mismatch ESM-IF1 spec"):
        synthetic_session.step_decoder(tokens, step_idx=1, incremental_state=corrupted_cache)


# ==============================================================================
# 3. Model State Preservation & Isolation Tests
# ==============================================================================

def test_model_parameter_preservation(synthetic_session, sample_coords, test_alphabet):
    """Verifies that model parameters are byte-for-byte identical before and after session."""
    init_params = [p.clone().detach() for p in synthetic_session._extractor.model.parameters()]

    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    synthetic_session.step_decoder(tokens, step_idx=1)
    synthetic_session.close()

    final_params = list(synthetic_session._extractor.model.parameters())
    for p_init, p_final in zip(init_params, final_params):
        assert torch.equal(p_init, p_final)


def test_mixed_module_training_mode_preservation(test_alphabet, sample_coords):
    """Verifies that mixed submodule training/eval modes are restored upon session operations."""
    model = SyntheticESMIF1Model(test_alphabet)
    model.encoder.train()  # Encoder in train mode
    model.decoder.eval()   # Decoder in eval mode

    extractor = ESMIF1RepresentationExtractor(model, alphabet=test_alphabet)
    session = DGIFGuidanceSession(extractor=extractor)

    session.prepare_target(sample_coords)
    assert model.encoder.training is True
    assert model.decoder.training is False

    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    session.step_decoder(tokens, step_idx=1)
    assert model.encoder.training is True
    assert model.decoder.training is False

    session.close()


def test_session_isolation(test_alphabet, sample_coords):
    """Ensures two concurrent sessions do not share or corrupt cache state."""
    model = SyntheticESMIF1Model(test_alphabet)
    extractor = ESMIF1RepresentationExtractor(model, alphabet=test_alphabet)

    session_1 = DGIFGuidanceSession(extractor=extractor, session_id="session_1")
    session_2 = DGIFGuidanceSession(extractor=extractor, session_id="session_2")

    session_1.prepare_target(sample_coords)
    session_2.prepare_target(sample_coords)

    cath_idx = test_alphabet.get_idx("<cath>")

    # Session 1 decodes 1 step
    tokens_1 = torch.tensor([[cath_idx]], dtype=torch.long)
    _, kv_1 = session_1.step_decoder(tokens_1, step_idx=1)

    # Session 2 decodes 3 sequential steps
    kv_2 = None
    for step in range(1, 4):
        tokens_2 = torch.full((1, step), cath_idx, dtype=torch.long)
        _, kv_2 = session_2.step_decoder(tokens_2, step_idx=step)

    assert kv_1.tokens_cached == 1
    assert kv_2.tokens_cached == 3

    # Close session 1; session 2 must remain open and intact
    session_1.close()
    assert session_1.lifecycle_state == "closed"
    assert session_2.lifecycle_state == "decoder_ready"
    assert session_2._active_cache is not None
    session_2.close()
    assert session_2.lifecycle_state == "closed"


# ==============================================================================
# 4. Predictor Compatibility & Scientific Gating Tests
# ==============================================================================

def test_predictor_compatibility_validation(synthetic_session):
    """Validates predictor dimension checking for solubility and thermostability."""
    # Compatible solubility: 512 in, 2 out
    valid_solu = nn.Linear(512, 2)
    valid_solu.property_name = "solubility"
    rep_s = synthetic_session.check_predictor_compatibility(valid_solu, "solubility", expected_output_dim=2)
    assert rep_s.is_compatible is True

    # Incompatible solubility: 512 in, 1 out
    invalid_solu = nn.Linear(512, 1)
    invalid_solu.property_name = "solubility"
    rep_s_bad = synthetic_session.check_predictor_compatibility(invalid_solu, "solubility", expected_output_dim=2)
    assert rep_s_bad.is_compatible is False
    assert any("output_dim (1) != expected (2)" in iss for iss in rep_s_bad.issues)

    # Compatible thermostability: 512 in, 1 out
    valid_thermo = nn.Linear(512, 1)
    valid_thermo.property_name = "thermostability"
    rep_t = synthetic_session.check_predictor_compatibility(valid_thermo, "thermostability", expected_output_dim=1)
    assert rep_t.is_compatible is True


def test_scientific_gating_verified_only_policy(synthetic_session):
    """Verifies that 'verified_only' policy blocks sessions with unverified scientific contracts."""
    session = DGIFGuidanceSession(
        extractor=synthetic_session._extractor,
        execution_policy="verified_only",
    )
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(property_mode="both")

    solu_pred = nn.Linear(512, 2)
    solu_pred.property_name = "solubility"
    thermo_pred = nn.Linear(512, 1)
    thermo_pred.property_name = "thermostability"

    with pytest.raises(ExecutionPolicyViolationError, match="policy 'verified_only' rejected session"):
        session.validate_objective(contract, solu_pred, thermo_pred)


def test_gradient_enabled_and_disabled_behavior(synthetic_session, sample_coords, test_alphabet):
    """Verifies preserve_gradients behavior on extracted decoder representations."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)

    # 1. Gradients enabled
    dec_grad, _ = synthetic_session.step_decoder(tokens, step_idx=1, preserve_gradients=True)
    assert dec_grad.requires_grad is True

    # 2. Gradients disabled (default)
    dec_nograd, _ = synthetic_session.step_decoder(tokens, step_idx=1, preserve_gradients=False)
    assert dec_nograd.requires_grad is False


def test_metadata_only_execution_policy(test_alphabet, sample_coords):
    """Verifies that 'metadata_only' policy allows inspection without predictors."""
    model = SyntheticESMIF1Model(test_alphabet)
    extractor = ESMIF1RepresentationExtractor(model, alphabet=test_alphabet)
    session = DGIFGuidanceSession(extractor=extractor, execution_policy="metadata_only")

    session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    _, kv_rep = session.step_decoder(tokens, step_idx=1)

    assert kv_rep.is_compatible is True

    # In metadata_only mode, validate_objective succeeds without providing predictors
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="both")
    session.validate_objective(contract, solubility_predictor=None, thermostability_predictor=None)
    assert session.lifecycle_state == "validated"


def test_deterministic_session_metadata_serialization(synthetic_session, sample_coords, test_alphabet):
    """Verifies that get_session_metadata() produces deterministic typed snapshots."""
    synthetic_session.prepare_target(sample_coords)
    cath_idx = test_alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    synthetic_session.step_decoder(tokens, step_idx=1)

    meta1 = synthetic_session.get_session_metadata()
    meta2 = synthetic_session.get_session_metadata()

    assert meta1.session_id == meta2.session_id
    assert meta1.lifecycle_state == "decoder_ready"
    assert meta1.sequence_length == 20
    assert meta1.tokens_cached == 1
    assert meta1.model_dump() == meta2.model_dump()


def test_dual_property_independent_predictor_validation(synthetic_session):
    """Verifies that dual property mode validates both predictors independently."""
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="both")

    # Solubility valid, Thermostability missing -> raises SessionValidationError
    valid_solu = nn.Linear(512, 2)
    valid_solu.property_name = "solubility"

    with pytest.raises(SessionValidationError, match="requires thermostability_predictor"):
        synthetic_session.validate_objective(contract, solubility_predictor=valid_solu, thermostability_predictor=None)


# ==============================================================================
# 5. Real ESM-IF1 Checkpoint Integration Test
# ==============================================================================

@pytest.mark.skipif(
    not CHECKPOINT_PATH.exists() or not PDB_PATH.exists(),
    reason="Official ESM-IF1 checkpoint or sample PDB not found on disk."
)
def test_real_esm_guidance_session_integration():
    """
    Integration test using the real 142M ESM-IF1 checkpoint and real PDB 1L2Y.
    
    Verifies:
    - Real model loading & device allocation.
    - Real encoder forward pass with geometric coordinates.
    - Real autoregressive step with incremental KV cache.
    - Real cache metadata parsing (8 self-attn, 8 cross-attn layers).
    """
    import time
    from sequence_generation.esmif1.config import ESMIF1Config
    from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
    from input_processing import process_target_pdb

    t0 = time.time()
    cfg = ESMIF1Config(checkpoint_path=str(CHECKPOINT_PATH), use_mock=False, device="cpu")
    bundle = ESMIF1ModelLoader.load_model(cfg)
    model, alphabet = bundle
    load_time = time.time() - t0

    parsed = process_target_pdb(str(PDB_PATH))
    coords = parsed.backbone_coordinates
    L = parsed.sequence_length  # 20 residues for 1L2Y

    extractor = ESMIF1RepresentationExtractor(model, alphabet=alphabet)
    session = DGIFGuidanceSession(
        extractor=extractor,
        structure_id="1L2Y",
        target_chain="A",
        execution_policy="experimental_allowed",
    )

    # 1. Real Target Preparation
    enc_rep = session.prepare_target(coords)
    assert enc_rep.sequence_length == L
    assert enc_rep.padded_length == L + 2
    assert enc_rep.tensor.shape == (L + 2, 1, 512)

    # 2. Real Decoder Step 1
    cath_idx = alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    dec_rep, kv_rep = session.step_decoder(tokens, step_idx=1)

    assert dec_rep.step_idx == 1
    assert dec_rep.tensor.shape == (1, 1, 512)
    assert kv_rep.is_compatible is True
    assert len(kv_rep.self_attention_layers) == 8
    assert len(kv_rep.cross_attention_layers) == 8
    assert kv_rep.tokens_cached == 1

    # Check Layer 0 shapes
    assert kv_rep.self_attention_layers[0].key_shape == (1, 8, 1, 64)
    assert kv_rep.cross_attention_layers[0].key_shape == (1, 8, L + 2, 64)

    # 3. Objective Validation with conforming mock predictors
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="both")
    solu_pred = nn.Linear(512, 2)
    solu_pred.property_name = "solubility"
    thermo_pred = nn.Linear(512, 1)
    thermo_pred.property_name = "thermostability"

    session.validate_objective(contract, solu_pred, thermo_pred)
    assert session.lifecycle_state == "validated"

    # 4. Session Metadata Diagnostic
    meta = session.get_session_metadata()
    assert meta.lifecycle_state == "validated"
    assert meta.sequence_length == L
    assert meta.tokens_cached == 1
    assert meta.solubility_compatible is True
    assert meta.thermostability_compatible is True

    # 5. Clean session closure
    session.close()
    assert session.lifecycle_state == "closed"
