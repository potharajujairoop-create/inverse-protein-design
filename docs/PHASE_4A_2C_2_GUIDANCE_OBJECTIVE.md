# Phase 4A.2C.2 — DGIF Guidance Objective Integration Report

## 1. Executive Summary

Phase 4A.2C.2 implements the multi-property guidance objective evaluation layer for Discriminator-Guided Inverse Folding (DGIF). The engine integrates:
1. **Solubility guidance loss**: Dual-mode evaluation reproducing reference BCEWithLogits against `[1, 1]` in `strict_reference`, alongside mutually exclusive CrossEntropy against class 1 (soluble) in `corrected_experimental`.
2. **Thermostability guidance loss**: Dual-mode evaluation reproducing reference double-sigmoid BCE on representation differences in `strict_reference`, alongside direct regression (`-predicted_ddG`) in `corrected_experimental`.
3. **KL divergence regularization**: Evaluated strictly in the forward direction $D_{\text{KL}}(P_{\text{perturbed}} \parallel P_{\text{unperturbed}})$ using a numerically stable log-space implementation immune to probability underflow NaNs.
4. **Multi-property weighting**: Configurable loss combination supporting solubility-only, thermostability-only, and dual-property optimization.
5. **Iterative recomputation integration**: Callable integration interface with `KVCachePerturber` guaranteeing that representations, property losses, logits, and KL regularization are freshly re-evaluated at every perturbation iteration from the newly updated cache rather than reusing stale losses or gradients.
6. **Provenance & telemetry tracking**: Strictly typed, serializable scalar telemetry records containing zero live tensors or mutable cache objects.
7. **Strict safety guarantees**: Verification that ESM-IF1 model parameters and discriminator parameters remain frozen with zero accumulated parameter gradients (`param.grad is None`), and cross-attention KV caches remain strictly invariant.

---

## 2. Files Created and Modified

### Created Files
- [`dgif_guided_generation/guidance_objective.py`](file:///d:/IPDP-2/dgif_guided_generation/guidance_objective.py): Master objective evaluation module containing `DGIFGuidanceObjectiveEvaluator`, `GuidanceObjectiveResult`, `GuidanceObjectiveEvaluationTelemetry`, and audited checkpoint constants.
- [`tests/dgif_guided_generation/test_guidance_objective.py`](file:///d:/IPDP-2/tests/dgif_guided_generation/test_guidance_objective.py): 29 unit, integration, safety, and real 142M ESM-IF1 integration tests across groups A–F.
- [`docs/PHASE_4A_2C_2_GUIDANCE_OBJECTIVE.md`](file:///d:/IPDP-2/docs/PHASE_4A_2C_2_GUIDANCE_OBJECTIVE.md): Technical integration report.
- [`docs/PHASE_4A_2C_2_ACTIVITY_LOG.md`](file:///d:/IPDP-2/docs/PHASE_4A_2C_2_ACTIVITY_LOG.md): Granular activity log.

### Modified Files
- [`dgif_guided_generation/exceptions.py`](file:///d:/IPDP-2/dgif_guided_generation/exceptions.py): Added `GuidanceObjectiveError`, `InvalidDistributionError`, and `DisabledPropertyEvaluationError`.
- [`dgif_guided_generation/property_predictors/base.py`](file:///d:/IPDP-2/dgif_guided_generation/property_predictors/base.py): Updated checkpoint loader to support both 1-logit and 2-logit output architectures cleanly.
- [`dgif_guided_generation/property_predictors/solubility.py`](file:///d:/IPDP-2/dgif_guided_generation/property_predictors/solubility.py): Configured `output_dim: int = 2` for 2-logit solubility classification.
- [`dgif_guided_generation/property_predictors/mock.py`](file:///d:/IPDP-2/dgif_guided_generation/property_predictors/mock.py): Added configurable `output_dim` parameter to support 2-logit test doubles.
- [`dgif_guided_generation/__init__.py`](file:///d:/IPDP-2/dgif_guided_generation/__init__.py): Exported new evaluators, telemetry models, and audited constants.

---

## 3. Mathematical Objective Formulations

### 3.1 Total Guidance Objective
$$\mathcal{L}_{\text{total}} = \beta_{\text{sol}} \mathcal{L}_{\text{sol}} + \beta_{\text{thermo}} \mathcal{L}_{\text{thermo}} + \lambda_{\text{kl}} \mathcal{L}_{\text{kl}}$$

Where:
- $\beta_{\text{sol}}$: Solubility loss weight ($\beta_{\text{sol}}=3.0$ reference default).
- $\beta_{\text{thermo}}$: Thermostability loss weight ($\beta_{\text{thermo}}=1.0$ reference default).
- $\lambda_{\text{kl}}$: KL regularization coefficient ($\lambda_{\text{kl}}=0.5$ reference default).

### 3.2 Representation Pooling & Difference Operations
Given decoder features $\mathbf{H} \in \mathbb{R}^{B \times T \times 512}$ extracted from incremental decoding:
$$\mathbf{h} = \frac{1}{T} \sum_{t=1}^T \mathbf{H}_{:, t, :} \in \mathbb{R}^{B \times 512}$$
For thermostability guidance, the explicit representation difference vector is computed:
$$\Delta\mathbf{h} = \mathbf{h}_{\text{perturbed}} - \mathbf{h}_{\text{unperturbed}}$$

### 3.3 Solubility Guidance Objective
Let $\mathbf{z}_{\text{sol}} = f_{\text{sol}}(\mathbf{h}_{\text{pert}}) \in \mathbb{R}^{B \times 2}$ denote the raw logits:
- **`strict_reference` Mode:**
  $$\mathcal{L}_{\text{sol}} = \text{BCEWithLogits}(\mathbf{z}_{\text{sol}}, \mathbf{1}_{B \times 2}) = -\frac{1}{2B} \sum_{b=1}^B \sum_{c=0}^1 \log \sigma(z_{b, c})$$
  *Audited Behavior:* Forces both class 0 (insoluble) and class 1 (soluble) logits upward toward $+\infty$. Both gradients $\frac{\partial \mathcal{L}}{\partial z_0}$ and $\frac{\partial \mathcal{L}}{\partial z_1}$ are strictly negative.
- **`corrected_experimental` Mode:**
  $$\mathcal{L}_{\text{sol}} = \text{CrossEntropy}(\mathbf{z}_{\text{sol}}, y=1) = -z_{b, 1} + \log \left(\sum_{c=0}^1 e^{z_{b, c}}\right)$$
  *Behavior:* Drives class 0 down and class 1 up, optimizing true binary classification.

### 3.4 Thermostability Guidance Objective
Let $z_{\text{thermo}} = f_{\text{thermo}}(\Delta\mathbf{h}) \in \mathbb{R}^{B \times 1}$ denote the regression output:
- **`strict_reference` Mode:**
  $$\hat{p} = \sigma(z_{\text{thermo}})$$
  $$\mathcal{L}_{\text{thermo}} = \text{BCEWithLogits}(\hat{p}, 1.0) = -\log \sigma(\sigma(z_{\text{thermo}}))$$
  *Audited Behavior:* Double-sigmoid formulation creates an asymptotic loss floor at $\ln(1 + e^{-\sigma(z)}) \approx 0.31326$ and severe gradient saturation at high stability.
- **`corrected_experimental` Mode:**
  $$\mathcal{L}_{\text{thermo}} = -z_{\text{thermo}}$$
  *Behavior:* Direct linear regression minimizing negative predicted $\Delta\Delta G$ to maximize stability.

### 3.5 Kullback-Leibler Regularization
Let $\mathbf{z}_{\text{pert}}$ and $\mathbf{z}_{\text{unpert}}$ be next-token logits over vocabulary dimension $V=35$:
$$P = \text{Softmax}(\mathbf{z}_{\text{pert}}), \quad Q = \text{Softmax}(\mathbf{z}_{\text{unpert}})$$
$$\mathcal{L}_{\text{kl}} = D_{\text{KL}}(P \parallel Q) = \sum_{v=1}^V P(v) \log \frac{P(v)}{Q(v)}$$
- **`log_space_stable` (`corrected_experimental` default):**
  $$\log P = \text{LogSoftmax}(\mathbf{z}_{\text{pert}}), \quad \log Q = \text{LogSoftmax}(\mathbf{z}_{\text{unpert}})$$
  $$\mathcal{L}_{\text{kl}} = \text{kl\_div}(\text{input}=\log Q, \text{target}=\log P, \text{log\_target}=\text{True}) = \sum_{v=1}^V e^{\log P(v)} (\log P(v) - \log Q(v))$$
  *Advantage:* Completely immune to underflow NaNs ($0 \cdot \log 0 = \text{NaN}$).
- **`probability_ratio_reference` (`strict_reference` default):**
  $$\mathcal{L}_{\text{kl}} = \sum_{v=1}^V P(v) \log \left(\frac{P(v)}{Q(v) + \epsilon}\right)$$
  *Known Limitation:* Vulnerable to float underflow NaNs when logits differ greatly.

---

## 4. Per-Iteration Objective Recomputation

A central requirement of Phase 4A.2C.2 is that the guidance loss is never reused or held stale across perturbation iterations.

### Recomputation Sequence:
```mermaid
flowchart TD
    A["Active Self-Attention KV Cache (Iter k)"] --> B["Shallow copy cache (forward_cache)"]
    B --> C["ESM-IF1 Decoder forward: extract_features()"]
    C --> D["Extract perturbed hidden features h_pert"]
    C --> E["Extract next-token logits via output_layer()"]
    D --> F["Compute L_sol on h_pert"]
    D --> G["Compute L_thermo on delta_h = h_pert - h_unpert"]
    E --> H["Compute L_kl on D_KL(P_pert || P_unpert)"]
    F & G & H --> I["Total Guidance Loss L_total"]
    I --> J["Compute gradients w.r.t Active KV Cache"]
    J --> K["Normalize gradients (symmetric or asymmetric)"]
    K --> L["Out-of-place cache update: W_new = W_old - alpha * grad_norm"]
    L --> M["Active Self-Attention KV Cache (Iter k+1)"]
```

### Autograd Graph Preservation
Because `model.decoder.extract_features()` concatenates incremental keys/values into its input cache dictionary, passing `active_cache` directly would mutate token lengths in-place across iterations.
`create_iterative_loss_fn` resolves this by shallow-copying the layer dictionary:
```python
forward_cache = {k: dict(v) for k, v in active_cache.items()}
```
The tensors `v['prev_key']` and `v['prev_value']` remain references to `active_cache`'s tensors. The decoding forward pass reads from them via `torch.cat`, correctly attaching them to the autograd graph without modifying `active_cache`'s sequence length. The subsequent `perturber.perturb_step` then computes exact gradients and creates new updated tensor objects out-of-place.

---

## 5. Checkpoint Integrity & Audited Hashes

The evaluator enforces cryptographic SHA-256 verification of discriminator weights:

| Predictor | Audited SHA-256 Digest | Status |
| :--- | :--- | :--- |
| **Solubility** | `d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f` | Audited |
| **Thermostability** | `668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86` | Audited |

Any missing checkpoint or SHA-256 mismatch raises `DiscriminatorWeightsMissingError` or `DiscriminatorCorruptedWeightsError` immediately. Silent fallback to uninitialized weights is strictly prohibited.

---

## 6. Verification Results

### 6.1 Targeted Test Suite: `test_guidance_objective.py`
```text
tests/dgif_guided_generation/test_guidance_objective.py::test_solubility_strict_reference_bce_two_logits_target_ones PASSED
tests/dgif_guided_generation/test_guidance_objective.py::test_solubility_corrected_experimental_cross_entropy_class_1 PASSED
tests/dgif_guided_generation/test_guidance_objective.py::test_solubility_strict_vs_corrected_demonstrably_distinct PASSED
tests/dgif_guided_generation/test_guidance_objective.py::test_solubility_invalid_output_dimensions_raises PASSED
tests/dgif_guided_generation/test_guidance_objective.py::test_solubility_disabled_not_evaluated PASSED
tests/dgif_guided_generation/test_thermostability_strict_reference_double_sigmoid_bce PASSED
tests/dgif_guided_generation/test_thermostability_corrected_experimental_direct_regression PASSED
tests/dgif_guided_generation/test_thermostability_difference_representation_calculation PASSED
tests/dgif_guided_generation/test_thermostability_absolute_vs_difference_not_interchanged PASSED
tests/dgif_guided_generation/test_thermostability_disabled_not_evaluated PASSED
tests/dgif_guided_generation/test_kl_direction_perturbed_vs_unperturbed PASSED
tests/dgif_guided_generation/test_kl_reverse_direction_distinguishable_for_asymmetric PASSED
tests/dgif_guided_generation/test_kl_log_space_matches_stable_manual_reference PASSED
tests/dgif_guided_generation/test_kl_underflow_zero_probabilities_stability PASSED
tests/dgif_guided_generation/test_kl_invalid_shapes_or_non_finite_raises PASSED
tests/dgif_guided_generation/test_combined_solubility_only_objective PASSED
tests/dgif_guided_generation/test_combined_thermostability_only_objective PASSED
tests/dgif_guided_generation/test_combined_both_properties_objective PASSED
tests/dgif_guided_generation/test_combined_weighted_total_equals_component_sum PASSED
tests/dgif_guided_generation/test_combined_unselected_property_does_not_contribute PASSED
tests/dgif_guided_generation/test_iterative_recomputes_property_losses_each_iteration PASSED
tests/dgif_guided_generation/test_safety_esmif1_parameters_remain_unchanged PASSED
tests/dgif_guided_generation/test_safety_predictor_parameters_remain_unchanged PASSED
tests/dgif_guided_generation/test_safety_self_attention_gradients_nonzero PASSED
tests/dgif_guided_generation/test_safety_cross_attention_tensors_remain_unchanged PASSED
tests/dgif_guided_generation/test_safety_cache_updates_out_of_place PASSED
tests/dgif_guided_generation/test_safety_telemetry_contains_no_live_tensors PASSED
tests/dgif_guided_generation/test_safety_missing_or_corrupted_checkpoint_fails_clearly PASSED
tests/dgif_guided_generation/test_real_esm_if1_guidance_objective_integration PASSED

======================= 29 passed in 9.25s =======================
```

### 6.2 Full DGIF Package Test Suite
- `tests/dgif_guided_generation/`: **132 passed, 0 failed** in 19.60s.

### 6.3 Full Project Regression Test Suite
- Full test suite: **355 passed, 0 failed** in 34.81s.
- Zero regressions across `input_processing`, `sequence_generation`, `orchestration`, `dgif_guided_generation`.

---

## 7. Known Scientific Limitations & Boundaries

1. **Discriminator Training Distribution Shift**: While the corrected-experimental direct regression objective avoids the double-sigmoid distortion, the reference Megascale thermostability checkpoint was trained on absolute representations. Evaluating difference representations ($\Delta\mathbf{h}$) on this head remains an unvalidated distribution shift.
2. **Solubility Checkpoint Semantics**: The official Khurana-trained solubility discriminator checkpoint was trained using unnormalized NLL; training semantics for CrossEntropy remain scientifically unverified.
3. **Guidance Loss Is Not a Measured Property**: The total guidance loss $\mathcal{L}_{\text{total}}$ is strictly an optimization penalty, not a physical or biological measurement of solubility or thermostability.
4. **Scope Enforced**: Guided autoregressive token sampling, complete sequence generation loops, candidate ranking, and Pareto optimization remain strictly un-implemented and pending Phase 4A.2C.3.
