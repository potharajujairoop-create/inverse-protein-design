"""
Unit, integration, regression, and safety tests for DGIF Guidance Objective Integration.

Verifies:
  Group A: Solubility Objectives (strict-reference vs. corrected-experimental)
  Group B: Thermostability Objectives (double-sigmoid vs. direct regression)
  Group C: KL Regularization (forward direction, log-space stability, underflow handling)
  Group D: Multi-Property Objective Combination and Weighting
  Group E: Iterative Loss Recomputation with Changing KV Cache
  Group F: Safety Guarantees (parameter immutability, zero parameter gradients, out-of-place updates)
  Real Integration: Authentic 142M ESM-IF1 model and 1L2Y backbone coordinates
"""
from __future__ import annotations

import math
from pathlib import Path
import pytest
import torch
import torch.nn as nn
import torch.nn.functional as F

from dgif_guided_generation.objective_contracts import (
    DGIFGuidanceObjectiveContract,
    SolubilityObjectiveContract,
    ThermostabilityObjectiveContract,
    KLRegularizationContract,
    GradientNormalizationContract,
)
from dgif_guided_generation.property_predictors.mock import MockPropertyDiscriminator
from dgif_guided_generation.property_predictors.base import BasePropertyDiscriminator
from dgif_guided_generation.guidance_objective import (
    DGIFGuidanceObjectiveEvaluator,
    GuidanceObjectiveResult,
    GuidanceObjectiveEvaluationTelemetry,
    AUDITED_SOLUBILITY_CHECKPOINT_SHA256,
    AUDITED_THERMOSTABILITY_CHECKPOINT_SHA256,
)
from dgif_guided_generation.kv_cache_perturber import KVCachePerturber
from dgif_guided_generation.exceptions import (
    IncompatibleObjectiveDimensionsError,
    DisabledPropertyEvaluationError,
    InvalidDistributionError,
    NonFiniteLossError,
    DiscriminatorWeightsMissingError,
    DiscriminatorCorruptedWeightsError,
)

CHECKPOINT_PATH = Path("sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt")
PDB_PATH = Path("sample_data/1L2Y.pdb")


# =============================================================================
# Test Fixtures & Helpers (Synthetic test doubles explicitly marked as synthetic)
# =============================================================================

@pytest.fixture
def mock_solubility_predictor():
    """Deterministic synthetic test double producing 2-logit solubility output."""
    return MockPropertyDiscriminator(property_name="solubility", output_dim=2, seed=101)


@pytest.fixture
def mock_thermostability_predictor():
    """Deterministic synthetic test double producing 1-scalar thermostability output."""
    return MockPropertyDiscriminator(property_name="thermostability", output_dim=1, seed=202)


@pytest.fixture
def strict_contract_both():
    """Strict reference master contract with both properties enabled."""
    return DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="both",
        kl_scale=0.5,
        step_size=0.5,
        gamma=1.5,
    )


@pytest.fixture
def corrected_contract_both():
    """Corrected experimental master contract with both properties enabled."""
    return DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="both",
        solubility_weight=3.0,
        thermostability_weight=1.0,
        weight_provenance="explicit",
        kl_scale=0.5,
        step_size=0.1,
        gamma=1.0,
        epsilon=1e-12,
    )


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
        }
        # Cross-attention: [1, 8, t_src, 64]
        ck = torch.randn(1, 8, t_src, 64, dtype=torch.float32)
        cv = torch.randn(1, 8, t_src, 64, dtype=torch.float32)
        cache[f"layer_{l}.encoder_attn.attn_state"] = {
            "prev_key": ck,
            "prev_value": cv,
        }
    return cache


def compute_connected_representation(cache: dict, base_hidden: torch.Tensor) -> torch.Tensor:
    """Forms a differentiable representation connected to all 16 self-attention KV tensors."""
    total = torch.tensor(0.0, dtype=torch.float32)
    for l in range(8):
        b = cache[f"layer_{l}.self_attn.attn_state"]
        total = total + b["prev_key"].sum() * 0.01 + b["prev_value"].sum() * 0.01
    return base_hidden + total


# =============================================================================
# Group A: Solubility Objectives
# =============================================================================

def test_solubility_strict_reference_bce_two_logits_target_ones(
    strict_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """1. Strict-reference loss reproduces BCEWithLogits with two logits and target [1, 1]."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=strict_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    hidden = torch.randn((1, 512), requires_grad=True)
    loss, loss_val = evaluator.evaluate_solubility_loss(hidden)

    # Reference manual calculation: BCEWithLogitsLoss(pred, [1, 1])
    with torch.no_grad():
        raw_logits = mock_solubility_predictor(hidden)
        expected_bce = F.binary_cross_entropy_with_logits(raw_logits, torch.ones_like(raw_logits)).item()

    assert math.isclose(loss_val, expected_bce, rel_tol=1e-5)
    assert loss.requires_grad is True


def test_solubility_corrected_experimental_cross_entropy_class_1(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """2. Corrected-experimental loss uses CrossEntropy with class 1."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    hidden = torch.randn((2, 512), requires_grad=True)
    loss, loss_val = evaluator.evaluate_solubility_loss(hidden)

    # Manual CrossEntropy targeting class 1
    with torch.no_grad():
        raw_logits = mock_solubility_predictor(hidden)
        target = torch.ones(2, dtype=torch.long)
        expected_ce = F.cross_entropy(raw_logits, target).item()

    assert math.isclose(loss_val, expected_ce, rel_tol=1e-5)


def test_solubility_strict_vs_corrected_demonstrably_distinct(
    strict_contract_both, corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """3. Strict and corrected solubility losses are demonstrably distinct in values and gradient directions."""
    eval_strict = DGIFGuidanceObjectiveEvaluator(
        contract=strict_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    eval_corr = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )

    gen = torch.Generator().manual_seed(42)
    hidden1 = torch.randn((1, 512), generator=gen, requires_grad=True)
    hidden2 = hidden1.detach().clone().requires_grad_(True)

    loss_strict, val_strict = eval_strict.evaluate_solubility_loss(hidden1)
    loss_corr, val_corr = eval_corr.evaluate_solubility_loss(hidden2)

    # Values must differ
    assert not math.isclose(val_strict, val_corr, abs_tol=1e-2)

    # Compute gradients w.r.t input representation
    grad_strict = torch.autograd.grad(loss_strict, hidden1)[0]
    grad_corr = torch.autograd.grad(loss_corr, hidden2)[0]

    # Gradients must not be collinear/identical
    cos_sim = F.cosine_similarity(grad_strict, grad_corr).item()
    assert cos_sim < 0.99


def test_solubility_invalid_output_dimensions_raises(strict_contract_both):
    """4. Invalid predictor output dimensions raise a clear IncompatibleObjectiveDimensionsError."""
    # Discriminator with output_dim=1 instead of required 2
    bad_predictor = MockPropertyDiscriminator(property_name="solubility", output_dim=1)
    with pytest.raises(IncompatibleObjectiveDimensionsError) as exc_info:
        DGIFGuidanceObjectiveEvaluator(
            contract=strict_contract_both,
            solubility_predictor=bad_predictor,
            thermostability_predictor=MockPropertyDiscriminator("thermostability", output_dim=1),
        )
    assert "output dimension mismatch" in str(exc_info.value).lower()


def test_solubility_disabled_not_evaluated(mock_thermostability_predictor):
    """5. Disabled solubility is not evaluated when property_mode='thermostability'."""
    thermo_only_contract = DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="thermostability"
    )
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=thermo_only_contract,
        solubility_predictor=None,
        thermostability_predictor=mock_thermostability_predictor,
    )
    hidden = torch.randn((1, 512))
    with pytest.raises(DisabledPropertyEvaluationError):
        evaluator.evaluate_solubility_loss(hidden)

    # evaluate_step produces no solubility loss
    res = evaluator.evaluate_step(
        perturbed_hidden=hidden,
        unperturbed_hidden=hidden.clone(),
    )
    assert res.solubility_loss is None
    assert "solubility" not in res.property_losses


# =============================================================================
# Group B: Thermostability Objectives
# =============================================================================

def test_thermostability_strict_reference_double_sigmoid_bce(
    strict_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """6. Strict-reference loss reproduces the audited double-sigmoid behavior."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=strict_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    h_pert = torch.randn((1, 512), requires_grad=True)
    h_unpert = torch.randn((1, 512))

    loss, loss_val = evaluator.evaluate_thermostability_loss(h_pert, h_unpert)

    # Manual double-sigmoid BCE
    with torch.no_grad():
        delta = h_pert - h_unpert
        pred = mock_thermostability_predictor(delta)
        prob = torch.sigmoid(pred)
        expected_loss = F.binary_cross_entropy_with_logits(prob, torch.ones_like(prob)).item()

    assert math.isclose(loss_val, expected_loss, rel_tol=1e-5)
    # Audited loss floor verification: double sigmoid can never produce a loss below ~0.31326
    assert loss_val >= 0.313


def test_thermostability_corrected_experimental_direct_regression(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """7. Corrected-experimental loss uses direct regression objective -predicted_ddG."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    h_pert = torch.randn((1, 512), requires_grad=True)
    h_unpert = torch.randn((1, 512))

    loss, loss_val = evaluator.evaluate_thermostability_loss(h_pert, h_unpert)

    with torch.no_grad():
        delta = h_pert - h_unpert
        pred = mock_thermostability_predictor(delta)
        expected = (-pred.mean()).item()

    assert math.isclose(loss_val, expected, rel_tol=1e-5)


def test_thermostability_difference_representation_calculation(strict_contract_both, mock_thermostability_predictor):
    """8. Difference representation is calculated correctly: delta_h = mean_h_pert - mean_h_unpert."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=DGIFGuidanceObjectiveContract.create_strict_reference(property_mode="thermostability"),
        thermostability_predictor=mock_thermostability_predictor,
    )
    h1 = torch.tensor([[1.0, 2.0, 3.0] + [0.0] * 509])
    h2 = torch.tensor([[0.5, 1.0, 1.5] + [0.0] * 509])
    delta = evaluator.compute_difference_representation(h1, h2)

    assert torch.allclose(delta[0, :3], torch.tensor([0.5, 1.0, 1.5]))


def test_thermostability_absolute_vs_difference_not_interchanged(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """9. Absolute and difference representations are not silently interchanged."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    gen = torch.Generator().manual_seed(999)
    h_pert = torch.randn((1, 512), generator=gen)
    h_unpert = torch.randn((1, 512), generator=gen)

    _, loss_diff = evaluator.evaluate_thermostability_loss(h_pert, h_unpert)

    # Evaluating on absolute h_pert vs delta produces distinct numerical evaluations
    pred_abs = mock_thermostability_predictor(h_pert)
    loss_abs = (-pred_abs.mean()).item()

    assert not math.isclose(loss_diff, loss_abs, abs_tol=1e-3)


def test_thermostability_disabled_not_evaluated(mock_solubility_predictor):
    """10. Disabled thermostability is not evaluated when property_mode='solubility'."""
    sol_only_contract = DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="solubility"
    )
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=sol_only_contract,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=None,
    )
    hidden = torch.randn((1, 512))
    with pytest.raises(DisabledPropertyEvaluationError):
        evaluator.evaluate_thermostability_loss(hidden, hidden)

    res = evaluator.evaluate_step(perturbed_hidden=hidden)
    assert res.thermostability_loss is None
    assert "thermostability" not in res.property_losses


# =============================================================================
# Group C: KL Regularization
# =============================================================================

def test_kl_direction_perturbed_vs_unperturbed(corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor):
    """11. KL direction is D_KL(P_perturbed || P_unperturbed)."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    logits_pert = torch.tensor([[3.0, 1.0, -1.0]])
    logits_unpert = torch.tensor([[1.0, 2.0, 0.5]])

    _, raw_kl, _ = evaluator.evaluate_kl_divergence(logits_pert, logits_unpert)

    # Standard mathematical D_KL(P || Q) = sum(P * (log P - log Q))
    p = torch.softmax(logits_pert, dim=-1)
    q = torch.softmax(logits_unpert, dim=-1)
    expected_forward_kl = torch.sum(p * (torch.log(p) - torch.log(q))).item()

    assert math.isclose(raw_kl, expected_forward_kl, rel_tol=1e-5)


def test_kl_reverse_direction_distinguishable_for_asymmetric(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """12. Reverse direction gives a distinguishable result for asymmetric distributions."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    logits_pert = torch.tensor([[4.0, -1.0, 0.0]])
    logits_unpert = torch.tensor([[0.0, 3.0, 1.0]])

    _, forward_kl, _ = evaluator.evaluate_kl_divergence(logits_pert, logits_unpert)
    _, reverse_kl, _ = evaluator.evaluate_kl_divergence(logits_unpert, logits_pert)

    assert not math.isclose(forward_kl, reverse_kl, rel_tol=1e-2)


def test_kl_log_space_matches_stable_manual_reference(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """13. Log-space calculation matches a stable manual reference."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    logits_p = torch.randn((3, 35))
    logits_q = torch.randn((3, 35))

    _, raw_kl, _ = evaluator.evaluate_kl_divergence(logits_p, logits_q)

    log_p = F.log_softmax(logits_p, dim=-1)
    log_q = F.log_softmax(logits_q, dim=-1)
    p = torch.exp(log_p)
    manual_kl = torch.sum(p * (log_p - log_q), dim=-1).mean().item()

    assert math.isclose(raw_kl, manual_kl, rel_tol=1e-5)


def test_kl_underflow_zero_probabilities_stability(
    strict_contract_both, corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """14. Zero or extremely small probabilities do not create NaNs in log-space mode."""
    eval_corr = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    eval_strict = DGIFGuidanceObjectiveEvaluator(
        contract=strict_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )

    # Massive logit disparities causing float underflow in softmax
    logits_p = torch.tensor([[-1000.0, 20.0, 50.0]])
    logits_q = torch.tensor([[50.0, -1000.0, 20.0]])

    # Log-space mode is strictly stable
    _, kl_corr, _ = eval_corr.evaluate_kl_divergence(logits_p, logits_q)
    assert math.isfinite(kl_corr)
    assert not math.isnan(kl_corr)

    # Strict probability ratio mode exhibits the audited NaN vulnerability
    with pytest.raises(NonFiniteLossError):
        eval_strict.evaluate_kl_divergence(logits_p, logits_q)


def test_kl_invalid_shapes_or_non_finite_raises(corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor):
    """15. Invalid probability shapes or non-finite values raise errors."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    # Shape mismatch
    l1 = torch.randn((1, 35))
    l2 = torch.randn((1, 20))
    with pytest.raises(InvalidDistributionError):
        evaluator.evaluate_kl_divergence(l1, l2)

    # NaN in logits
    l_nan = torch.tensor([[float("nan"), 1.0, 2.0]])
    with pytest.raises(InvalidDistributionError):
        evaluator.evaluate_kl_divergence(l_nan, l1[:, :3])


# =============================================================================
# Group D: Combined Objectives
# =============================================================================

def test_combined_solubility_only_objective(mock_solubility_predictor):
    """16. Solubility-only objective works and evaluates only solubility and KL."""
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="solubility",
        solubility_weight=2.5,
        kl_scale=0.5,
    )
    evaluator = DGIFGuidanceObjectiveEvaluator(contract=contract, solubility_predictor=mock_solubility_predictor)
    h_pert = torch.randn((1, 512), requires_grad=True)
    l_pert = torch.randn((1, 35))
    l_unpert = torch.randn((1, 35))

    res = evaluator.evaluate_step(
        perturbed_hidden=h_pert,
        perturbed_logits=l_pert,
        unperturbed_logits=l_unpert,
    )
    assert res.solubility_loss is not None
    assert res.thermostability_loss is None
    assert res.kl_loss is not None
    assert "solubility" in res.property_losses
    assert "thermostability" not in res.property_losses


def test_combined_thermostability_only_objective(mock_thermostability_predictor):
    """17. Thermostability-only objective works and evaluates only thermostability and KL."""
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="thermostability",
        thermostability_weight=1.5,
        kl_scale=0.5,
    )
    evaluator = DGIFGuidanceObjectiveEvaluator(contract=contract, thermostability_predictor=mock_thermostability_predictor)
    h_pert = torch.randn((1, 512), requires_grad=True)
    h_unpert = torch.randn((1, 512))
    l_pert = torch.randn((1, 35))
    l_unpert = torch.randn((1, 35))

    res = evaluator.evaluate_step(
        perturbed_hidden=h_pert,
        unperturbed_hidden=h_unpert,
        perturbed_logits=l_pert,
        unperturbed_logits=l_unpert,
    )
    assert res.solubility_loss is None
    assert res.thermostability_loss is not None
    assert res.kl_loss is not None
    assert "solubility" not in res.property_losses
    assert "thermostability" in res.property_losses


def test_combined_both_properties_objective(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """18. Both-property objective works and evaluates all components."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    h_pert = torch.randn((1, 512), requires_grad=True)
    h_unpert = torch.randn((1, 512))
    l_pert = torch.randn((1, 35))
    l_unpert = torch.randn((1, 35))

    res = evaluator.evaluate_step(
        perturbed_hidden=h_pert,
        unperturbed_hidden=h_unpert,
        perturbed_logits=l_pert,
        unperturbed_logits=l_unpert,
    )
    assert res.solubility_loss is not None
    assert res.thermostability_loss is not None
    assert res.kl_loss is not None
    assert len(res.property_losses) == 2


def test_combined_weighted_total_equals_component_sum(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """19. Weighted total equals the exact sum of its components."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    h_pert = torch.randn((1, 512), requires_grad=True)
    h_unpert = torch.randn((1, 512))
    l_pert = torch.randn((1, 35))
    l_unpert = torch.randn((1, 35))

    res = evaluator.evaluate_step(
        perturbed_hidden=h_pert,
        unperturbed_hidden=h_unpert,
        perturbed_logits=l_pert,
        unperturbed_logits=l_unpert,
    )
    expected_total = (
        corrected_contract_both.solubility_weight * res.solubility_loss
        + corrected_contract_both.thermostability_weight * res.thermostability_loss
        + corrected_contract_both.kl_contract.kl_scale * res.kl_loss
    )
    assert math.isclose(res.total_loss_value, expected_total, rel_tol=1e-5)


def test_combined_unselected_property_does_not_contribute(mock_solubility_predictor):
    """20. No unselected property contributes to the total loss."""
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="solubility",
        solubility_weight=3.0,
        kl_scale=0.0,  # Zero KL
    )
    evaluator = DGIFGuidanceObjectiveEvaluator(contract=contract, solubility_predictor=mock_solubility_predictor)
    h_pert = torch.randn((1, 512), requires_grad=True)

    res = evaluator.evaluate_step(perturbed_hidden=h_pert)
    expected = 3.0 * res.solubility_loss
    assert math.isclose(res.total_loss_value, expected, rel_tol=1e-5)


# =============================================================================
# Group E: Iterative Integration & Recomputation
# =============================================================================

def test_iterative_recomputes_property_losses_each_iteration(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """21-27. Iterative perturbation recomputes property losses, KL, and uses the newly perturbed cache."""
    perturber = KVCachePerturber(contract=corrected_contract_both, step_size=0.1, num_iterations=3)
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )

    active_cache = create_synthetic_cache(seq_len=2)
    unpert_h = torch.randn((1, 512))
    unpert_logits = torch.randn((1, 35))

    loss_history = []
    cache_history = []

    def mock_loss_fn(cache: dict):
        first_key = cache["layer_0.self_attn.attn_state"]["prev_key"]
        cache_history.append(first_key.detach().clone())

        # Form differentiable representation connected to all 16 self-attention tensors
        pert_features = compute_connected_representation(cache, unpert_h)
        pert_logits = unpert_logits + first_key.mean() * 0.1

        res = evaluator.evaluate_step(
            perturbed_hidden=pert_features,
            unperturbed_hidden=unpert_h,
            perturbed_logits=pert_logits,
            unperturbed_logits=unpert_logits,
            iteration_idx=len(loss_history) + 1,
        )
        loss_history.append(res.total_loss_value)
        return res.total_loss, res.property_losses, res.kl_loss

    updated_cache, report = perturber.perturb_iterations(
        loss_fn=mock_loss_fn,
        cache=active_cache,
        num_iterations=3,
    )

    # 21. Recomputes property losses each iteration
    assert len(loss_history) == 3

    # 23-24. Uses newly perturbed cache; each iteration receives different tensors
    assert not torch.equal(cache_history[0], cache_history[1])
    assert not torch.equal(cache_history[1], cache_history[2])

    # 25. Original loss is not reused
    assert loss_history[0] != loss_history[1]

    # 26. Configured iteration count respected
    assert report.total_iterations == 3
    assert len(report.iterations) == 3

    # 27. Telemetry contains one entry per evaluation
    for it in report.iterations:
        assert it.total_guidance_loss is not None
        assert "solubility" in it.individual_property_losses
        assert "thermostability" in it.individual_property_losses


# =============================================================================
# Group F: Safety & Verification
# =============================================================================

def test_safety_esmif1_parameters_remain_unchanged(corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor):
    """28. ESM-IF1 parameters remain unchanged during guidance loss evaluation."""
    class DummyESM(nn.Module):
        def __init__(self):
            super().__init__()
            self.linear = nn.Linear(512, 512)
    esm = DummyESM()
    esm.eval()
    initial_weights = [p.detach().clone() for p in esm.parameters()]

    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    x = torch.randn((1, 512), requires_grad=True)
    out = esm.linear(x)
    res = evaluator.evaluate_step(perturbed_hidden=out, unperturbed_hidden=torch.randn((1, 512)))
    res.total_loss.backward()

    for p_curr, p_orig in zip(esm.parameters(), initial_weights):
        assert torch.equal(p_curr, p_orig)


def test_safety_predictor_parameters_remain_unchanged(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """29-30. Predictor parameters remain unchanged and no parameter gradients accumulate."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    assert evaluator.verify_predictor_immutability() is True

    h = torch.randn((1, 512), requires_grad=True)
    res = evaluator.evaluate_step(perturbed_hidden=h, unperturbed_hidden=h.clone())
    res.total_loss.backward()

    # Verify no gradients accumulated on predictor weights
    for p in mock_solubility_predictor.parameters():
        assert p.grad is None
    for p in mock_thermostability_predictor.parameters():
        assert p.grad is None

    assert evaluator.verify_predictor_immutability() is True


def test_safety_self_attention_gradients_nonzero(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """31. Self-attention KV gradients are nonzero when the objective requires them."""
    perturber = KVCachePerturber(contract=corrected_contract_both, step_size=0.1)
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    cache = create_synthetic_cache(seq_len=2)

    h_pert = compute_connected_representation(cache, torch.randn((1, 512)))
    res = evaluator.evaluate_step(
        perturbed_hidden=h_pert,
        unperturbed_hidden=torch.randn((1, 512)),
    )
    new_cache, telem = perturber.perturb_step(guidance_loss=res.total_loss, cache=cache)
    assert telem.all_gradients_finite is True
    assert len(telem.gradient_norms) == 16
    assert all(norm > 0.0 for norm in telem.gradient_norms.values())


def test_safety_cross_attention_tensors_remain_unchanged(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """32. Cross-attention tensors remain unchanged throughout perturbation."""
    perturber = KVCachePerturber(contract=corrected_contract_both, step_size=0.1)
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    cache = create_synthetic_cache(seq_len=2)
    orig_cross_keys = [cache[f"layer_{l}.encoder_attn.attn_state"]["prev_key"].detach().clone() for l in range(8)]

    h_pert = compute_connected_representation(cache, torch.randn((1, 512)))
    res = evaluator.evaluate_step(perturbed_hidden=h_pert, unperturbed_hidden=torch.randn((1, 512)))
    new_cache, telem = perturber.perturb_step(guidance_loss=res.total_loss, cache=cache)

    assert telem.cross_attention_unchanged is True
    for l_idx, orig_k in enumerate(orig_cross_keys):
        assert torch.equal(new_cache[f"layer_{l_idx}.encoder_attn.attn_state"]["prev_key"], orig_k)


def test_safety_cache_updates_out_of_place(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """33. Cache updates remain out-of-place (new tensor references, original unmodified)."""
    perturber = KVCachePerturber(contract=corrected_contract_both, step_size=0.1)
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    cache = create_synthetic_cache(seq_len=2)
    orig_k_tensor = cache["layer_0.self_attn.attn_state"]["prev_key"]
    orig_k_data = orig_k_tensor.detach().clone()

    h_pert = compute_connected_representation(cache, torch.randn((1, 512)))
    res = evaluator.evaluate_step(perturbed_hidden=h_pert, unperturbed_hidden=torch.randn((1, 512)))
    new_cache, _ = perturber.perturb_step(guidance_loss=res.total_loss, cache=cache)

    new_k_tensor = new_cache["layer_0.self_attn.attn_state"]["prev_key"]
    # New object created
    assert new_k_tensor is not orig_k_tensor
    # Original tensor data unmodified
    assert torch.equal(orig_k_tensor, orig_k_data)


def test_safety_telemetry_contains_no_live_tensors(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """34. Telemetry contains no live tensors or mutable cache objects."""
    evaluator = DGIFGuidanceObjectiveEvaluator(
        contract=corrected_contract_both,
        solubility_predictor=mock_solubility_predictor,
        thermostability_predictor=mock_thermostability_predictor,
    )
    h_pert = torch.randn((1, 512), requires_grad=True)
    res = evaluator.evaluate_step(
        perturbed_hidden=h_pert,
        unperturbed_hidden=torch.randn((1, 512)),
        perturbed_logits=torch.randn((1, 35)),
        unperturbed_logits=torch.randn((1, 35)),
    )
    telem_dict = res.telemetry.model_dump()

    # Assert all values in telemetry are primitive types
    for k, v in telem_dict.items():
        assert not isinstance(v, (torch.Tensor, nn.Module))


def test_safety_missing_or_corrupted_checkpoint_fails_clearly(tmp_path):
    """35. Missing or invalid checkpoints fail clearly with audited SHA-256 checks."""
    missing = tmp_path / "nonexistent.pt"
    with pytest.raises(DiscriminatorWeightsMissingError):
        DGIFGuidanceObjectiveEvaluator.verify_checkpoint_integrity(str(missing))

    empty = tmp_path / "empty.pt"
    empty.write_bytes(b"")
    with pytest.raises(DiscriminatorCorruptedWeightsError):
        DGIFGuidanceObjectiveEvaluator.verify_checkpoint_integrity(str(empty))

    mismatch_file = tmp_path / "mismatch.pt"
    mismatch_file.write_bytes(b"some fake weights")
    with pytest.raises(DiscriminatorCorruptedWeightsError):
        DGIFGuidanceObjectiveEvaluator.verify_checkpoint_integrity(
            str(mismatch_file),
            expected_sha256=AUDITED_SOLUBILITY_CHECKPOINT_SHA256,
        )


# =============================================================================
# Real ESM-IF1 Integration Test
# =============================================================================

@pytest.mark.skipif(not CHECKPOINT_PATH.exists() or not PDB_PATH.exists(), reason="ESM-IF1 checkpoint or PDB not found")
def test_real_esm_if1_guidance_objective_integration(
    corrected_contract_both, mock_solubility_predictor, mock_thermostability_predictor
):
    """
    Real integration test using authentic 142M ESM-IF1 checkpoint and real 1L2Y backbone coordinates.
    
    Verifies:
    - Real decoder step extracts genuine 512-dim features and 35-dim vocabulary logits.
    - Guidance objective evaluates genuine multi-property loss and KL divergence.
    - Iterative recomputation with KVCachePerturber recomputes loss and updates cache across iterations.
    - ESM-IF1 model parameters remain strictly invariant with zero parameter gradients.
    - Cross-attention buffers remain invariant.
    """
    from sequence_generation.esmif1.config import ESMIF1Config
    from sequence_generation.esmif1.model_loader import ESMIF1ModelLoader
    from input_processing import process_target_pdb
    from dgif_guided_generation.guidance_session import DGIFGuidanceSession
    from dgif_guided_generation.representation_extractor import ESMIF1RepresentationExtractor

    cfg = ESMIF1Config(checkpoint_path=str(CHECKPOINT_PATH), use_mock=False, device="cpu")
    model, alphabet = ESMIF1ModelLoader.load_model(cfg)
    model.eval()

    # Freeze model parameters
    for p in model.parameters():
        p.requires_grad = False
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
        # Step 1: Initialize cache
        tokens_1 = torch.tensor([[cath_idx]], dtype=torch.long)
        session.step_decoder(tokens_1, step_idx=1, incremental_state=cache_real, preserve_gradients=True)

        # Baseline Step 2 unperturbed decoder run
        tokens_2 = torch.tensor([[cath_idx, cath_idx]], dtype=torch.long)

        # Unperturbed baseline
        dec_unpert, _ = session.step_decoder(
            tokens_2, step_idx=2, incremental_state=cache_real, preserve_gradients=False
        )
        unpert_hidden = dec_unpert.tensor.detach()
        unpert_logits = model.decoder.output_layer(unpert_hidden).detach()

        # Input cache for Step 2 perturbation (snapshot from Step 1)
        cache_step1 = {k: dict(v) for k, v in cache_real.items()}
        for k, v in cache_step1.items():
            if "prev_key" in v and v["prev_key"] is not None:
                v["prev_key"] = v["prev_key"].detach().requires_grad_(True)
            if "prev_value" in v and v["prev_value"] is not None:
                v["prev_value"] = v["prev_value"].detach().requires_grad_(True)

        # Instantiate evaluator and perturber
        evaluator = DGIFGuidanceObjectiveEvaluator(
            contract=corrected_contract_both,
            solubility_predictor=mock_solubility_predictor,
            thermostability_predictor=mock_thermostability_predictor,
        )
        perturber = KVCachePerturber(
            contract=corrected_contract_both,
            step_size=0.05,
            num_iterations=2,
        )

        # Create iterative loss function
        iterative_loss_fn = evaluator.create_iterative_loss_fn(
            model=model,
            prefix_tokens=tokens_2,
            encoder_out=session._encoder_out_dict,
            unperturbed_hidden=unpert_hidden,
            unperturbed_logits=unpert_logits,
        )

        # Perturb iterations with recomputing loss
        updated_cache, report = perturber.perturb_iterations(
            loss_fn=iterative_loss_fn,
            cache=cache_step1,
            num_iterations=2,
            model=model,
        )

        # Assertions
        assert report.total_iterations == 2
        assert report.cross_attention_verified_invariant is True
        assert report.model_parameters_verified_invariant is True

        # Model parameter invariance check
        for p_curr, p_orig in zip(model.parameters(), init_weights):
            assert torch.equal(p_curr, p_orig)
            assert p_curr.grad is None
