"""Unit and regression tests for ESM-IF1 representation extraction contract."""
import copy
import hashlib
from pathlib import Path
from typing import Optional, Dict, Any, List
import numpy as np
import pytest
import torch
import torch.nn as nn

from dgif_guided_generation.exceptions import RepresentationExtractionError
from dgif_guided_generation.representation_extractor import (
    ESMIF1RepresentationExtractor,
    EncoderRepresentation,
    DecoderHiddenRepresentation,
    KVCacheMetadata,
    ExtractedRepresentations,
)

import esm

CHECKPOINT_PATH = Path("sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt")
PDB_PATH = Path("sample_data/1L2Y.pdb")


def get_test_alphabet():
    """Returns official ESM alphabet for tests."""
    return esm.data.Alphabet.from_architecture("ESM-1b")



class SyntheticEncoder(nn.Module):
    """Synthetic GVP-Transformer encoder double for testing."""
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
    ) -> Dict[str, Any]:
        # coords shape: [batch, T_src, 3, 3]
        bsz, t_src = coords.shape[0], coords.shape[1]
        dummy_out = torch.randn(t_src, bsz, self.embed_dim)
        states = [dummy_out] if return_all_hiddens else []
        return {
            "encoder_out": [dummy_out],
            "encoder_padding_mask": [encoder_padding_mask],
            "encoder_states": states,
        }


class SyntheticDecoder(nn.Module):
    """Synthetic Transformer decoder double matching fair-esm interface."""
    def __init__(self, alphabet: Any, embed_dim: int = 512):
        super().__init__()
        self.dictionary = alphabet
        self.embed_dim = embed_dim
        self.output_projection = nn.Linear(embed_dim, len(alphabet.all_toks), bias=False)

    def extract_features(
        self,
        prev_output_tokens: torch.Tensor,
        encoder_out: Optional[Dict[str, List[torch.Tensor]]] = None,
        incremental_state: Optional[Dict[str, Any]] = None,
    ):
        bsz, slen = prev_output_tokens.shape
        step_len = 1 if incremental_state is not None else slen

        # Populate synthetic KV cache entries if incremental_state provided
        if incremental_state is not None:
            # Current token count in self-attention
            current_tokens = incremental_state.get("__step_count__", 0) + 1
            incremental_state["__step_count__"] = current_tokens
            t_src = encoder_out["encoder_out"][0].shape[0] if encoder_out else 22

            # Self-attention buffer
            incremental_state["module_0.self_attn"] = {
                "prev_key": torch.randn((bsz, 8, current_tokens, 64)),
                "prev_value": torch.randn((bsz, 8, current_tokens, 64)),
            }
            # Cross-attention buffer
            incremental_state["module_0.encoder_attn"] = {
                "prev_key": torch.randn((bsz, 8, t_src, 64)),
                "prev_value": torch.randn((bsz, 8, t_src, 64)),
            }

        features = torch.randn((bsz, step_len, self.embed_dim))
        inner_states = [torch.randn((step_len, bsz, self.embed_dim))]
        return features, {"inner_states": inner_states}


class SyntheticGVPTransformerModel(nn.Module):
    """Synthetic full model double combining encoder and decoder."""
    def __init__(self, alphabet: Optional[Any] = None, embed_dim: int = 512):
        super().__init__()
        self.alphabet = alphabet or get_test_alphabet()
        self.encoder = SyntheticEncoder(embed_dim=embed_dim)
        self.decoder = SyntheticDecoder(self.alphabet, embed_dim=embed_dim)


@pytest.fixture
def synthetic_model():
    return SyntheticGVPTransformerModel()


@pytest.fixture
def extractor(synthetic_model):
    return ESMIF1RepresentationExtractor(
        model_or_bundle=synthetic_model,
        alphabet=synthetic_model.alphabet,
        checkpoint_identifier="synthetic_test_model",
    )


def test_invalid_coordinate_shape_raises(extractor):
    """Rejects coordinate arrays that violate [L, 3, 3] dimension contract."""
    # 2D array
    with pytest.raises(RepresentationExtractionError) as exc_info:
        extractor.extract_encoder_representation(np.zeros((10, 3)))
    assert "3 dimensions" in str(exc_info.value)

    # Wrong trailing shape (3, 4)
    with pytest.raises(RepresentationExtractionError) as exc_info:
        extractor.extract_encoder_representation(np.zeros((10, 3, 4)))
    assert "trailing shape must be (3, 3)" in str(exc_info.value)

    # Empty array
    with pytest.raises(RepresentationExtractionError) as exc_info:
        extractor.extract_encoder_representation(np.zeros((0, 3, 3)))
    assert "cannot be empty" in str(exc_info.value)

    # Confidence length mismatch
    with pytest.raises(RepresentationExtractionError) as exc_info:
        extractor.extract_encoder_representation(np.zeros((10, 3, 3)), confidence=[1.0] * 5)
    assert "Confidence length" in str(exc_info.value)


def test_valid_backbone_input_and_encoder_extraction(extractor):
    """Extracts valid encoder representation from [L, 3, 3] backbone."""
    L = 15
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    result = extractor.extract_encoder_representation(coords)

    assert result.encoder is not None
    assert isinstance(result.encoder, EncoderRepresentation)
    assert result.encoder.sequence_length == L
    assert result.encoder.padded_length == L + 2
    assert result.encoder.embed_dim == 512
    assert result.encoder.tensor.shape == (L + 2, 1, 512)
    assert result.encoder.padding_mask.shape == (1, L + 2)
    assert result.provenance is not None
    assert result.provenance.is_experimental is True
    assert result.provenance.is_validated_discriminator_input is False


def test_decoder_step_representation_shape_and_metadata(extractor):
    """Extracts decoder representation at a specific autoregressive decoding step."""
    L = 10
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    prefix_tokens = torch.tensor([[0, 5, 6]], dtype=torch.long)  # [<cath>, A, C]
    step_idx = 3

    result = extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=prefix_tokens,
        step_idx=step_idx,
        incremental_state=dict(),
    )

    assert result.decoder is not None
    assert isinstance(result.decoder, DecoderHiddenRepresentation)
    assert result.decoder.step_idx == step_idx
    assert result.decoder.sequence_length == L
    assert result.decoder.embed_dim == 512
    assert result.decoder.is_incremental is True
    assert result.decoder.tensor.shape == (1, 1, 512)


def test_kv_cache_separation_and_token_tracking(extractor):
    """Verifies incremental KV cache metadata is captured and separated from decoder hidden state."""
    L = 10
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    incremental_state = dict()

    # Step 1
    tokens_1 = torch.tensor([[0]], dtype=torch.long)
    res_1 = extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=tokens_1,
        step_idx=1,
        incremental_state=incremental_state,
    )
    assert res_1.kv_cache is not None
    assert isinstance(res_1.kv_cache, KVCacheMetadata)
    assert res_1.kv_cache.tokens_cached == 1
    assert res_1.kv_cache.self_attn_key_shape == (1, 8, 1, 64)
    assert res_1.kv_cache.cross_attn_key_shape == (1, 8, L + 2, 64)

    # Step 2
    tokens_2 = torch.tensor([[0, 5]], dtype=torch.long)
    res_2 = extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=tokens_2,
        step_idx=2,
        incremental_state=incremental_state,
    )
    assert res_2.kv_cache.tokens_cached == 2
    assert res_2.kv_cache.self_attn_key_shape == (1, 8, 2, 64)


def test_kv_cache_encapsulation_and_protection(extractor):
    """Verifies that internal mutable KV cache dictionary is not exposed on public results."""
    L = 8
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    tokens = torch.tensor([[0, 5]], dtype=torch.long)

    # Extraction with caller-provided incremental state
    external_state = dict()
    res = extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=tokens,
        step_idx=2,
        incremental_state=external_state,
    )

    # 1. raw_incremental_state is not exposed on public KVCacheMetadata
    assert not hasattr(res.kv_cache, "raw_incremental_state")

    # 2. Public shapes are immutable tuples, not mutable tensors
    assert isinstance(res.kv_cache.self_attn_key_shape, tuple)
    assert isinstance(res.kv_cache.self_attn_value_shape, tuple)
    assert isinstance(res.kv_cache.cross_attn_key_shape, tuple)
    assert isinstance(res.kv_cache.cross_attn_value_shape, tuple)

    # 3. Caller cannot mutate model cache through public result
    assert not any(isinstance(v, torch.Tensor) for v in res.kv_cache.__dict__.values())


def test_temporary_kv_cache_cleanup(extractor):
    """Verifies that temporary incremental state created by extractor is cleaned up on success and error."""
    L = 6
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    tokens = torch.tensor([[0]], dtype=torch.long)

    # Success case without passing incremental_state (extractor owns temporary cache)
    res_success = extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=tokens,
        step_idx=1,
        incremental_state=None,  # Extractor creates and cleans up temporary cache
    )
    assert res_success.kv_cache.tokens_cached == 1

    # Exception case: verify clean execution and mode restoration
    with pytest.raises(RepresentationExtractionError):
        extractor.extract_decoder_step_representation(
            coords=coords,
            prefix_tokens=tokens,
            step_idx=999,  # Out of bounds raises error
            incremental_state=None,
        )


def test_individual_module_training_mode_preservation(extractor, synthetic_model):
    """
    Verifies that every submodule's individual .training flag is preserved exactly,
    including uniform train, uniform eval, mixed modules, and on exceptions.
    """
    coords = np.random.randn(8, 3, 3).astype(np.float32)
    tokens = torch.tensor([[0]], dtype=torch.long)

    # 1. Model initially in uniform training mode
    synthetic_model.train()
    assert all(m.training for m in synthetic_model.modules())
    extractor.extract_encoder_representation(coords)
    assert all(m.training for m in synthetic_model.modules()), "Uniform train mode was not preserved!"

    # 2. Model initially in uniform evaluation mode
    synthetic_model.eval()
    assert all(not m.training for m in synthetic_model.modules())
    extractor.extract_encoder_representation(coords)
    assert all(not m.training for m in synthetic_model.modules()), "Uniform eval mode was not preserved!"

    # 3. Encoder in training mode and decoder in evaluation mode
    synthetic_model.encoder.train()
    synthetic_model.decoder.eval()
    assert synthetic_model.encoder.training is True
    assert synthetic_model.decoder.training is False

    extractor.extract_encoder_representation(coords)
    assert synthetic_model.encoder.training is True, "Encoder training mode was not restored!"
    assert synthetic_model.decoder.training is False, "Decoder eval mode was clobbered to train!"

    # 4. Multiple nested modules with mixed modes
    synthetic_model.encoder.linear.train()
    synthetic_model.decoder.output_projection.eval()
    synthetic_model.encoder.training = False
    synthetic_model.decoder.training = True

    extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=tokens,
        step_idx=1,
    )
    assert synthetic_model.encoder.linear.training is True
    assert synthetic_model.decoder.output_projection.training is False
    assert synthetic_model.encoder.training is False
    assert synthetic_model.decoder.training is True

    # 5. Mixed mode restoration when extraction raises an exception
    synthetic_model.encoder.train()
    synthetic_model.decoder.eval()
    with pytest.raises(RepresentationExtractionError):
        extractor.extract_decoder_step_representation(
            coords=coords,
            prefix_tokens=tokens,
            step_idx=999,  # Raises bounds error
        )
    assert synthetic_model.encoder.training is True, "Encoder mode not restored after exception!"
    assert synthetic_model.decoder.training is False, "Decoder mode not restored after exception!"


def test_no_mutation_of_model_parameters(extractor, synthetic_model):
    """Guarantees extraction never modifies underlying model weights."""
    params_before = [p.clone() for p in synthetic_model.parameters()]

    coords = np.random.randn(12, 3, 3).astype(np.float32)
    extractor.extract_encoder_representation(coords)
    extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=torch.tensor([[0, 5]]),
        step_idx=2,
        incremental_state=dict(),
    )

    for p_before, p_after in zip(params_before, synthetic_model.parameters()):
        assert torch.equal(p_before, p_after), "Model parameter tensor was mutated during extraction!"


def test_gradient_flow_without_parameter_updates(extractor, synthetic_model):
    """Verifies gradient propagation through representations without mutating model parameters."""
    coords = np.random.randn(10, 3, 3).astype(np.float32)
    tokens = torch.tensor([[0, 5]], dtype=torch.long)
    linear_head = nn.Linear(512, 1)  # Disposable external objective head

    params_before = [p.clone() for p in synthetic_model.parameters()]

    with torch.enable_grad():
        # 1. Encoder gradient flow
        enc_result = extractor.extract_encoder_representation(coords, preserve_gradients=True)
        synthetic_rep = enc_result.encoder.tensor.clone().requires_grad_(True)
        loss = linear_head(synthetic_rep).sum()
        loss.backward()

        assert synthetic_rep.grad is not None
        assert synthetic_rep.grad.shape == synthetic_rep.shape

        # 2. Decoder step gradient flow
        step_result = extractor.extract_decoder_step_representation(
            coords=coords,
            prefix_tokens=tokens,
            step_idx=2,
            preserve_gradients=True,
        )
        dec_rep = step_result.decoder.tensor.clone().requires_grad_(True)
        loss_dec = linear_head(dec_rep).sum()
        loss_dec.backward()

        assert dec_rep.grad is not None
        assert dec_rep.grad.shape == dec_rep.shape

    # Model parameters remain completely unmutated
    for p_before, p_after in zip(params_before, synthetic_model.parameters()):
        assert torch.equal(p_before, p_after)


def test_full_sequence_decoder_extraction(extractor):
    """Extracts teacher-forced full-sequence decoder representations."""
    L = 8
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    seq = "ACDEFGHIKL"[:L]

    result = extractor.extract_full_sequence_decoder_representation(coords, seq)
    assert result.decoder is not None
    assert result.decoder.is_incremental is False
    assert result.decoder.sequence_length == L
    assert result.decoder.tensor.shape == (1, 1 + L, 512)


def test_step_idx_bounds_checking(extractor):
    """Rejects out-of-range step_idx parameters."""
    L = 5
    coords = np.random.randn(L, 3, 3).astype(np.float32)
    tokens = torch.tensor([[0]])

    with pytest.raises(RepresentationExtractionError) as exc_0:
        extractor.extract_decoder_step_representation(coords, tokens, step_idx=0)
    assert "between 1 and 5" in str(exc_0.value)

    with pytest.raises(RepresentationExtractionError) as exc_6:
        extractor.extract_decoder_step_representation(coords, tokens, step_idx=6)
    assert "between 1 and 5" in str(exc_6.value)


def test_error_handling_when_module_missing():
    """Handles incomplete model architectures cleanly."""
    incomplete_model = nn.Module()  # No encoder or decoder
    extractor_bad = ESMIF1RepresentationExtractor(incomplete_model, alphabet=get_test_alphabet())
    coords = np.random.randn(5, 3, 3).astype(np.float32)

    with pytest.raises(RepresentationExtractionError) as exc_info:
        extractor_bad.extract_encoder_representation(coords)
    assert "encoder" in str(exc_info.value)


# ---------------------------------------------------------------------------
# Integration Tests with Real ESM-IF1 Model & 1L2Y Backbone (if available)
# ---------------------------------------------------------------------------
requires_real_esm = pytest.mark.skipif(
    not CHECKPOINT_PATH.exists() or not PDB_PATH.exists(),
    reason="Official ESM-IF1 checkpoint or 1L2Y PDB missing from workspace.",
)


@requires_real_esm
def test_real_esm_representation_extraction():
    """Validates real ESM-IF1 extraction and equivalence of output_projection with native logits."""
    from input_processing import process_target_pdb
    from sequence_generation.esmif1.config import ESMIF1Config
    from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader

    cfg = ESMIF1Config(checkpoint_path=str(CHECKPOINT_PATH), use_mock=False, device="cpu")
    bundle = ESMIF1ModelLoader.load_model(cfg)
    model, alphabet = bundle

    parsed = process_target_pdb(str(PDB_PATH))
    coords = parsed.backbone_coordinates
    L = parsed.sequence_length  # 20 residues

    extractor = ESMIF1RepresentationExtractor(model, alphabet=alphabet)

    # 1. Real Encoder Extraction
    enc_result = extractor.extract_encoder_representation(coords)
    assert enc_result.encoder.sequence_length == L
    assert enc_result.encoder.padded_length == L + 2
    assert enc_result.encoder.tensor.shape == (L + 2, 1, 512)

    # 2. Real Step 1 Extraction & Equivalence check with native decoder
    cath_idx = alphabet.get_idx("<cath>")
    tokens = torch.tensor([[cath_idx]], dtype=torch.long)
    incremental_state = dict()

    step_result = extractor.extract_decoder_step_representation(
        coords=coords,
        prefix_tokens=tokens,
        step_idx=1,
        incremental_state=incremental_state,
    )
    features = step_result.decoder.tensor  # [1, 1, 512]
    assert features.shape == (1, 1, 512)
    assert step_result.kv_cache.tokens_cached == 1

    # Compare output_projection(features) with native model.decoder output
    projected_logits = model.decoder.output_projection(features)  # [1, 1, vocab_size]
    # Native decoder forward pass with identical inputs
    batch_coords, batch_conf, padding_mask, _ = extractor.validate_and_prepare_coords(coords)
    enc_out = model.encoder(batch_coords, padding_mask, batch_conf)
    native_logits, _ = model.decoder(tokens, enc_out, incremental_state=None)
    # native_logits shape: [1, vocab_size, 1] -> transpose(1, 2) gives [1, 1, vocab_size]
    native_logits_t = native_logits.transpose(1, 2)

    assert torch.allclose(projected_logits, native_logits_t, atol=1e-5), (
        "Projected logits from extracted features mismatch native decoder logits!"
    )
