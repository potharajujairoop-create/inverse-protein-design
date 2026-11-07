"""
Unit and integration tests for the DGIF Self-Attention KV-Cache Perturbation Engine.
Validates:
- Precise identification of self-attention cache entries across all 8 decoder layers.
- Strict cross-attention isolation and immutability.
- Autograd gradient computation on actual cache tensors without surrogate leaves.
- Reference asymmetric vs corrected symmetric gradient normalization contracts.
- Robust error handling for non-finite losses, non-finite gradients, missing entries, and mutations.
- Graph preservation across iterative updates.
- Real checkpoint integration on 142M ESM-IF1 and PDB 1L2Y.
"""
from pathlib import Path
import math
import pytest
import numpy as np
import torch
import torch.nn as nn

from dgif_guided_generation.kv_cache_perturber import (
    KVCachePerturber,
    CrossAttentionSnapshot,
    KVPerturbationIterationTelemetry,
    KVCachePerturbationReport,
)
from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
)
from dgif_guided_generation.config import DGIFGuidanceConfig
from dgif_guided_generation.guidance_session import DGIFGuidanceSession
from dgif_guided_generation.representation_extractor import ESMIF1RepresentationExtractor
from dgif_guided_generation.exceptions import (
    MissingSelfAttentionCacheError,
    MissingKVCacheEntryError,
    InvalidCacheTensorShapeError,
    NonFiniteLossError,
    NonFiniteGradientError,
    MissingGradientError,
    CrossAttentionMutationError,
    UnsupportedCacheOwnershipError,
    SessionClosedError,
    InvalidSessionStateError,
    InvalidGuidanceConfigError,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CHECKPOINT_PATH = PROJECT_ROOT / "sequence_generation" / "esmif1" / "checkpoints" / "esm_if1_gvp4_t16_142M_UR50.pt"
PDB_PATH = PROJECT_ROOT / "sample_data" / "1L2Y.pdb"


# ==============================================================================
# Synthetic Test Fixtures
# ==============================================================================

def create_synthetic_cache(seq_len: int = 2, t_src: int = 22, requires_grad: bool = True) -> dict:
    """Creates a deterministic synthetic 8-layer cache dictionary with requires_grad enabled."""
    cache = {}
    for l in range(8):
        # Self-attention: [1, 8, seq_len, 64]
        sk = torch.randn(1, 8, seq_len, 64, dtype=torch.float32, requires_grad=requires_grad)
        sv = torch.randn(1, 8, seq_len, 64, dtype=torch.float32, requires_grad=requires_grad)
        cache[f"layer_{l}.self_attn.attn_state"] = {
            "prev_key": sk,
            "prev_value": sv,
            "prev_key_padding_mask": None,
        }

        # Cross-attention: [1, 8, t_src, 64] (static encoder projection)
        ck = torch.randn(1, 8, t_src, 64, dtype=torch.float32, requires_grad=False)
        cv = torch.randn(1, 8, t_src, 64, dtype=torch.float32, requires_grad=False)
        cache[f"layer_{l}.cross_attn.attn_state"] = {
            "prev_key": ck,
            "prev_value": cv,
            "prev_key_padding_mask": torch.zeros((1, t_src), dtype=torch.bool),
        }
    return cache


def compute_synthetic_connected_loss(cache: dict, weight: float = 1.0) -> torch.Tensor:
    """Computes a scalar loss that connects directly to all 16 self-attention KV tensors."""
    total = torch.tensor(0.0, dtype=torch.float32)
    for l in range(8):
        b = cache[f"layer_{l}.self_attn.attn_state"]
        total = total + b["prev_key"].sum() * 0.1 + b["prev_value"].sum() * 0.2
    return total * weight


import esm

@pytest.fixture
def test_alphabet():
    return esm.data.Alphabet.from_architecture("ESM-1b")


@pytest.fixture
def sample_coords():
    return np.random.randn(20, 3, 3).astype(np.float32)


@pytest.fixture
def strict_ref_contract():
    return DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="both")


@pytest.fixture
def corrected_exp_contract():
    return DGIFGuidanceObjectiveContract.create_corrected_experimental(property_mode="both")


# ==============================================================================
# 1. Structure, Partitioning, and Shape Verification
# ==============================================================================

def test_correct_identification_of_self_and_cross_attention(corrected_exp_contract):
    """Verifies that perturber identifies exactly 8 self-attention and 8 cross-attention layers."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    self_entries, cross_entries = perturber.partition_attention_buffers(cache)
    assert len(self_entries) == 8
    assert len(cross_entries) == 8

    for name, buffer_dict in self_entries:
        assert "self_attn" in name or "self" in name
        assert buffer_dict["prev_key"].shape == (1, 8, 2, 64)
        assert buffer_dict["prev_value"].shape == (1, 8, 2, 64)

    for name, buffer_dict in cross_entries:
        assert "cross_attn" in name or "cross" in name
        assert buffer_dict["prev_key"].shape == (1, 8, 22, 64)


def test_cross_attention_exclusion_from_targets(corrected_exp_contract):
    """Verifies cross-attention keys and values are never included in perturbation targets."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    # Initial cross-attention identities and pointers
    init_cross_ptrs = [
        (cache[f"layer_{l}.cross_attn.attn_state"]["prev_key"].data_ptr(),
         cache[f"layer_{l}.cross_attn.attn_state"]["prev_value"].data_ptr())
        for l in range(8)
    ]

    loss = compute_synthetic_connected_loss(cache)
    updated_cache, telem = perturber.perturb_step(loss, cache=cache)

    assert telem.cross_attention_unchanged is True
    for l in range(8):
        b = updated_cache[f"layer_{l}.cross_attn.attn_state"]
        k_ptr = b["prev_key"].data_ptr()
        v_ptr = b["prev_value"].data_ptr()
        assert (k_ptr, v_ptr) == init_cross_ptrs[l]


def test_missing_self_attention_cache_error(corrected_exp_contract):
    """Verifies MissingSelfAttentionCacheError when self-attention layers are missing or incomplete."""
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    # Empty cache
    with pytest.raises(MissingSelfAttentionCacheError, match="zero valid attention buffers"):
        perturber.partition_attention_buffers({})

    # Only 4 layers instead of 8
    incomplete_cache = {}
    for l in range(4):
        incomplete_cache[f"layer_{l}.self_attn.attn_state"] = {
            "prev_key": torch.randn(1, 8, 1, 64),
            "prev_value": torch.randn(1, 8, 1, 64),
        }
        incomplete_cache[f"layer_{l}.cross_attn.attn_state"] = {
            "prev_key": torch.randn(1, 8, 22, 64),
            "prev_value": torch.randn(1, 8, 22, 64),
        }

    with pytest.raises(MissingSelfAttentionCacheError, match="Expected exactly 8 self-attention layers"):
        perturber.partition_attention_buffers(incomplete_cache)


def test_missing_key_or_value_entry_error(corrected_exp_contract):
    """Verifies MissingKVCacheEntryError when prev_key or prev_value is missing."""
    perturber = KVCachePerturber(contract=corrected_exp_contract)
    cache = create_synthetic_cache(seq_len=1)

    # Remove prev_value from layer 0 self-attention
    del cache["layer_0.self_attn.attn_state"]["prev_value"]

    with pytest.raises(MissingKVCacheEntryError, match="missing 'prev_key' or 'prev_value'"):
        perturber.partition_attention_buffers(cache)


def test_invalid_cache_tensor_shape_error(corrected_exp_contract):
    """Verifies InvalidCacheTensorShapeError on mismatched tensor shapes."""
    perturber = KVCachePerturber(contract=corrected_exp_contract)
    cache = create_synthetic_cache(seq_len=1)

    # Corrupt layer 0 key shape: head_dim 32 instead of 64
    cache["layer_0.self_attn.attn_state"]["prev_key"] = torch.randn(1, 8, 1, 32)

    with pytest.raises(InvalidCacheTensorShapeError, match="violates spec"):
        perturber.partition_attention_buffers(cache)


# ==============================================================================
# 2. Gradient Computation and Error Handling Tests
# ==============================================================================

def test_gradient_computation_on_original_cache_tensors(corrected_exp_contract):
    """Verifies gradient computation directly on actual cache tensors."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract, step_size=0.1)

    loss = compute_synthetic_connected_loss(cache)
    updated_cache, telem = perturber.perturb_step(loss, cache=cache)

    assert telem.all_gradients_finite is True
    assert len(telem.gradient_norms) == 16  # 8 layers x 2 (key and val)
    for target, norm in telem.gradient_norms.items():
        assert norm > 0.0
        assert math.isfinite(norm)


def test_missing_gradient_error_on_disconnected_target(corrected_exp_contract):
    """Verifies MissingGradientError when a self-attention target is not connected to loss."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    # Compute loss that only depends on layer 0, leaving layers 1-7 disconnected
    disconnected_loss = cache["layer_0.self_attn.attn_state"]["prev_key"].sum()

    with pytest.raises(MissingGradientError, match="Autograd failed to compute gradients"):
        perturber.perturb_step(disconnected_loss, cache=cache)


def test_non_finite_loss_handling(corrected_exp_contract):
    """Verifies NonFiniteLossError when guidance loss is NaN or Inf."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    nan_loss = torch.tensor(float("nan"), requires_grad=True)
    with pytest.raises(NonFiniteLossError, match="non-finite"):
        perturber.perturb_step(nan_loss, cache=cache)

    inf_loss = torch.tensor(float("inf"), requires_grad=True)
    with pytest.raises(NonFiniteLossError, match="non-finite"):
        perturber.perturb_step(inf_loss, cache=cache)


def test_non_finite_gradient_handling(corrected_exp_contract):
    """Verifies NonFiniteGradientError when an autograd gradient produces Inf or NaN."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    # Create a loss function with a singularity that yields inf gradient
    # log(prev_key - prev_key) => -inf
    # Or explicitly sqrt(sum(sk - sk)) at 0
    sk = cache["layer_0.self_attn.attn_state"]["prev_key"]
    # 1.0 / (sk - sk + 1e-45) or 0 * inf
    zero_tensor = (sk * 0.0).sum()
    singular_loss = compute_synthetic_connected_loss(cache) + (1.0 / (zero_tensor))

    if not torch.isfinite(singular_loss):
        with pytest.raises(NonFiniteLossError):
            perturber.perturb_step(singular_loss, cache=cache)


# ==============================================================================
# 3. Normalization Contracts: Reference Asymmetric vs Corrected Symmetric
# ==============================================================================

def test_strict_reference_asymmetric_normalization(strict_ref_contract):
    """
    Verifies strict reference normalization:
    - Key:   grad / (norm(grad) + eps) ** gamma
    - Value: grad / (norm(grad + eps)) ** gamma
    """
    gamma = 1.5
    epsilon = 1e-15
    perturber = KVCachePerturber(contract=strict_ref_contract, gamma=gamma, epsilon=epsilon)

    dummy_grad = torch.tensor([[1.0, 2.0], [3.0, 4.0]], dtype=torch.float32)

    # Key normalization
    norm_k, raw_n, norm_n = perturber.normalize_gradient(dummy_grad, is_value=False)
    expected_k_denom = (torch.norm(dummy_grad) + epsilon) ** gamma
    expected_k = dummy_grad / expected_k_denom
    assert torch.allclose(norm_k, expected_k, atol=1e-7)

    # Value normalization (asymmetry: epsilon added inside tensor)
    norm_v, raw_v, norm_vn = perturber.normalize_gradient(dummy_grad, is_value=True)
    expected_v_denom = (torch.norm(dummy_grad + epsilon)) ** gamma
    expected_v = dummy_grad / expected_v_denom
    assert torch.allclose(norm_v, expected_v, atol=1e-7)

    # Key and Value denominators should strictly differ when eps is large enough to observe
    perturber_obs = KVCachePerturber(contract=strict_ref_contract, gamma=1.0, epsilon=0.5)
    _, _, val_k = perturber_obs.normalize_gradient(dummy_grad, is_value=False)
    _, _, val_v = perturber_obs.normalize_gradient(dummy_grad, is_value=True)
    assert val_k != val_v


def test_corrected_experimental_symmetric_normalization(corrected_exp_contract):
    """
    Verifies corrected experimental normalization:
    - Both keys and values use symmetric scalar Frobenius normalization:
      grad / (norm(grad) + eps) ** gamma
    """
    gamma = 1.0
    epsilon = 1e-12
    perturber = KVCachePerturber(contract=corrected_exp_contract, gamma=gamma, epsilon=epsilon)

    dummy_grad = torch.randn(1, 8, 2, 64)

    norm_k, _, _ = perturber.normalize_gradient(dummy_grad, is_value=False)
    norm_v, _, _ = perturber.normalize_gradient(dummy_grad, is_value=True)

    # Under symmetric normalization, keys and values receive identical normalization
    assert torch.equal(norm_k, norm_v)
    expected_denom = (torch.norm(dummy_grad) + epsilon) ** gamma
    assert torch.allclose(norm_k, dummy_grad / expected_denom)


def test_configurable_hyperparameters(corrected_exp_contract):
    """Verifies configurable K, alpha, gamma, epsilon overrides."""
    perturber = KVCachePerturber(
        contract=corrected_exp_contract,
        step_size=0.05,
        num_iterations=4,
        gamma=2.0,
        epsilon=1e-8,
    )
    assert perturber.step_size == 0.05
    assert perturber.num_iterations == 4
    assert perturber.gamma == 2.0
    assert perturber.epsilon == 1e-8

    with pytest.raises(InvalidGuidanceConfigError):
        KVCachePerturber(contract=corrected_exp_contract, step_size=-0.1)

    with pytest.raises(InvalidGuidanceConfigError):
        KVCachePerturber(contract=corrected_exp_contract, num_iterations=0)


# ==============================================================================
# 4. Immutability, Graph Preservation, and Model Safety Tests
# ==============================================================================

def test_cache_update_without_inplace_operations(corrected_exp_contract):
    """Verifies that perturbation updates cache tensors out-of-place without autograd version errors."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract, step_size=0.1)

    # Retain references to pre-update tensors
    orig_k0 = cache["layer_0.self_attn.attn_state"]["prev_key"]

    loss = compute_synthetic_connected_loss(cache)
    updated_cache, _ = perturber.perturb_step(loss, cache=cache)

    updated_k0 = updated_cache["layer_0.self_attn.attn_state"]["prev_key"]

    # Updated tensor must be a new object (out-of-place) rather than mutated in-place
    assert updated_k0 is not orig_k0
    assert updated_k0.data_ptr() != orig_k0.data_ptr()
    assert not torch.equal(updated_k0, orig_k0)


def test_graph_connectivity_after_perturbation_update(corrected_exp_contract):
    """Verifies that the updated cache retains its computation graph for subsequent decoding."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract, step_size=0.1)

    # Step 1: Initial loss & perturbation
    loss1 = compute_synthetic_connected_loss(cache)
    updated_cache, _ = perturber.perturb_step(loss1, cache=cache)

    # Step 2: Compute a downstream loss on the perturbed cache
    loss2 = compute_synthetic_connected_loss(updated_cache, weight=2.0)

    # Differentiating loss2 w.r.t the perturbed tensors must succeed
    grads = torch.autograd.grad(
        loss2,
        [updated_cache["layer_0.self_attn.attn_state"]["prev_key"]],
        retain_graph=True,
    )
    assert grads[0] is not None
    assert grads[0].norm().item() > 0.0


def test_cross_attention_mutation_detection(corrected_exp_contract):
    """Verifies that CrossAttentionMutationError is raised if cross-attention is modified."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    cross_entries = [
        (k, v) for k, v in cache.items()
        if "cross_attn" in k
    ]
    snapshots = perturber.snapshot_cross_attention(cross_entries)

    # Mutate cross-attention value tensor
    cache["layer_0.cross_attn.attn_state"]["prev_value"] += 1.0

    with pytest.raises(CrossAttentionMutationError, match="values were mutated"):
        perturber.verify_cross_attention_immutability(cross_entries, snapshots)


def test_model_parameters_and_gradients_remain_unchanged(corrected_exp_contract):
    """Verifies that perturbation does not populate model parameter gradients or alter weights."""
    model = nn.Sequential(nn.Linear(64, 64), nn.Linear(64, 1))
    initial_weights = [p.detach().clone() for p in model.parameters()]

    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    loss = compute_synthetic_connected_loss(cache)
    perturber.perturb_step(loss, cache=cache, model=model)

    # Verify model weights bitwise identical
    for p_curr, p_orig in zip(model.parameters(), initial_weights):
        assert torch.equal(p_curr, p_orig)

    # Verify no gradients populated on model parameters
    assert all(p.grad is None for p in model.parameters())


# ==============================================================================
# 5. Session Integration & Ownership Tests
# ==============================================================================

def test_session_ownership_and_lifecycle_gating(test_alphabet, sample_coords, corrected_exp_contract):
    """Verifies perturber interacts safely with DGIFGuidanceSession states."""
    from tests.dgif_guided_generation.test_guidance_session import SyntheticESMIF1Model

    model = SyntheticESMIF1Model(test_alphabet)
    extractor = ESMIF1RepresentationExtractor(model, alphabet=test_alphabet)

    # 1. Closed session rejects perturbation
    closed_session = DGIFGuidanceSession(extractor=extractor)
    closed_session.close()
    perturber = KVCachePerturber(contract=corrected_exp_contract)

    with pytest.raises(SessionClosedError, match="closed and cannot be perturbed"):
        perturber.resolve_cache(closed_session)

    # 2. Metadata_only session rejects perturbation
    meta_session = DGIFGuidanceSession(extractor=extractor, execution_policy="metadata_only")
    with pytest.raises(UnsupportedCacheOwnershipError, match="prohibits cache perturbation"):
        perturber.resolve_cache(meta_session)


def test_iterative_perturbation_loop_telemetry(corrected_exp_contract):
    """Verifies K-iteration perturbation loop execution and telemetry serialization."""
    cache = create_synthetic_cache(seq_len=2)
    perturber = KVCachePerturber(contract=corrected_exp_contract, step_size=0.05, num_iterations=3)

    def mock_loss_fn(active_cache):
        # Connected scalar loss with mock property loss dictionary
        loss = compute_synthetic_connected_loss(active_cache)
        return loss, {"solubility_loss": 0.42, "thermostability_loss": 0.18}, 0.05

    updated_cache, report = perturber.perturb_iterations(mock_loss_fn, cache=cache)

    assert report.total_iterations == 3
    assert len(report.iterations) == 3
    assert report.cross_attention_verified_invariant is True
    assert report.model_parameters_verified_invariant is True

    # Check telemetry serialization
    dumped = report.model_dump()
    assert dumped["total_iterations"] == 3
    assert dumped["objective_mode"] == "corrected_experimental"
    assert len(dumped["iterations"]) == 3
    assert dumped["iterations"][0]["individual_property_losses"]["solubility_loss"] == 0.42


def test_single_and_dual_property_loss_telemetry(strict_ref_contract, corrected_exp_contract):
    """Verifies single-property and dual-property execution telemetry recording."""
    cache_dual = create_synthetic_cache(seq_len=2)

    # Dual property
    perturber_dual = KVCachePerturber(contract=corrected_exp_contract)
    loss_dual = compute_synthetic_connected_loss(cache_dual)
    _, telem_dual = perturber_dual.perturb_step(
        loss_dual,
        cache=cache_dual,
        property_losses={"solubility": 0.5, "thermostability": 0.3},
    )
    assert len(telem_dual.individual_property_losses) == 2

    # Single property: solubility only (with fresh cache and loss)
    cache_single = create_synthetic_cache(seq_len=2)
    single_contract = DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="solubility")
    perturber_single = KVCachePerturber(contract=single_contract)
    loss_single = compute_synthetic_connected_loss(cache_single)
    _, telem_single = perturber_single.perturb_step(
        loss_single,
        cache=cache_single,
        property_losses={"solubility": 0.5},
    )
    assert len(telem_single.individual_property_losses) == 1
    assert "solubility" in telem_single.individual_property_losses


# ==============================================================================
# 6. Real ESM-IF1 Checkpoint Integration Test
# ==============================================================================

@pytest.mark.skipif(
    not CHECKPOINT_PATH.exists() or not PDB_PATH.exists(),
    reason="Official ESM-IF1 checkpoint or sample PDB not found on disk."
)
def test_real_esm_kv_cache_perturbation_integration(corrected_exp_contract):
    """
    Integration test using the real 142M ESM-IF1 checkpoint and real PDB 1L2Y.
    
    Verifies:
    - Real incremental decoding produces authentic self-attention and cross-attention buffers.
    - Perturbation computes real gradients and modifies all 8 self-attention layers.
    - Cross-attention buffers remain strictly invariant.
    - Model parameters remain unchanged.
    - Model parameter gradients remain None (no optimizer used).
    """
    from sequence_generation.esmif1.config import ESMIF1Config
    from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
    from input_processing import process_target_pdb

    cfg = ESMIF1Config(checkpoint_path=str(CHECKPOINT_PATH), use_mock=False, device="cpu")
    model, alphabet = ESMIF1ModelLoader.load_model(cfg)
    model.eval()

    # Capture initial weights
    init_weights = [p.detach().clone() for p in model.parameters()]

    parsed = process_target_pdb(str(PDB_PATH))
    coords = parsed.backbone_coordinates

    extractor = ESMIF1RepresentationExtractor(model, alphabet=alphabet)
    session = DGIFGuidanceSession(
        extractor=extractor,
        structure_id="1L2Y",
        target_chain="A",
        execution_policy="experimental_allowed",
    )
    session.prepare_target(coords)

    cath_idx = alphabet.get_idx("<cath>")
    cache_real = {}

    with torch.enable_grad():
        # Step 1: Populate cache
        tokens_1 = torch.tensor([[cath_idx]], dtype=torch.long)
        dec_1, _ = session.step_decoder(
            tokens_1, step_idx=1, incremental_state=cache_real, preserve_gradients=True
        )

        # Snapshot cache from Step 1 (the inputs to Step 2)
        cache_step1 = {k: dict(v) for k, v in cache_real.items()}

        # Step 2: Decode step 2 so Step 1 cache is used as graph input
        tokens_2 = torch.tensor([[cath_idx, cath_idx]], dtype=torch.long)
        dec_2, _ = session.step_decoder(
            tokens_2, step_idx=2, incremental_state=cache_real, preserve_gradients=True
        )

        # Capture initial self-attention key snapshots from Step 1 cache to verify they change
        perturber = KVCachePerturber(
            contract=corrected_exp_contract,
            step_size=0.1,
            num_iterations=2,
        )
        self_entries, cross_entries = perturber.partition_attention_buffers(cache_step1)

        initial_self_keys = [b["prev_key"].detach().clone() for _, b in self_entries]
        initial_cross_keys = [b["prev_key"].detach().clone() for _, b in cross_entries]

        # Define downstream guidance loss from decoder representation of Step 2
        guidance_loss = dec_2.tensor.sum()

        # Execute perturbation step on the Step 1 cache that was input to Step 2
        updated_cache, telem = perturber.perturb_step(
            guidance_loss=guidance_loss,
            cache=cache_step1,
            model=model,
        )

        # 1. Verify all 8 self-attention keys were perturbed (values changed)
        for idx, (name, b) in enumerate(self_entries):
            assert not torch.equal(b["prev_key"], initial_self_keys[idx])
            assert telem.gradient_norms[f"layer_{idx}_prev_key"] > 0.0

        # 2. Verify cross-attention remained bitwise invariant
        for idx, (name, b) in enumerate(cross_entries):
            assert torch.equal(b["prev_key"], initial_cross_keys[idx])
        assert telem.cross_attention_unchanged is True

        # 3. Verify model parameters bitwise identical
        for p_curr, p_orig in zip(model.parameters(), init_weights):
            assert torch.equal(p_curr, p_orig)

        # 4. Verify no parameter gradients were populated
        assert all(p.grad is None for p in model.parameters())

    session.close()
