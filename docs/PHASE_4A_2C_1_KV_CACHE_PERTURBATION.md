# Phase 4A.2C.1 — DGIF Self-Attention KV-Cache Perturbation Engine Implementation Report

**Date:** 2026-11-06  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Git HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Target Structure:** `sample_data/1L2Y.pdb` (Chain A, $L=20$ residues, padded length $L_{\text{pad}}=22$)  
**Official Checkpoint:** `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt`  

---

## 1. Executive Summary

Phase 4A.2C.1 implements the **`KVCachePerturber`** perturbation engine, the first functional operational component of Discriminator-Guided Inverse Folding (DGIF). 

The perturbation engine operates exclusively on the 8 self-attention layers of the ESM-IF1 decoder incremental cache, computing autograd gradients of guidance losses, applying mathematically verified gradient normalization contracts (both `strict_reference` and `corrected_experimental`), updating key and value tensors out-of-place to preserve autograd graph continuity, and enforcing strict immutability across all cross-attention buffers and model parameters.

### Implementation Highlights
1. **Target Scope Adherence**:
   - Only self-attention `prev_key` and `prev_value` tensors (`[1, 8, t, 64]`) are perturbed across the 8 decoder layers.
   - Cross-attention buffers (`[1, 8, 22, 64]`), encoder representations, model weights, and backbone coordinates are strictly excluded from perturbation.
2. **Contract-Conforming Gradient Normalization**:
   - `strict_reference`: Implements the reference implementation's asymmetric epsilon placement:
     $$\text{denom}_K = (\lVert g_K \rVert_2 + \epsilon)^\gamma, \quad \text{denom}_V = \lVert g_V + \epsilon \rVert_2^\gamma$$
   - `corrected_experimental`: Implements symmetric scalar Frobenius norm normalization:
     $$\text{denom}_K = (\lVert g_K \rVert_2 + \epsilon)^\gamma, \quad \text{denom}_V = (\lVert g_V \rVert_2 + \epsilon)^\gamma$$
3. **Graph-Preserving Cache Updates**:
   - Updates are executed via out-of-place tensor addition (`K_new = K_old - alpha * g_norm`) assigned into the cache dictionary, completely avoiding in-place autograd version tracking conflicts and preserving gradient flow for subsequent decoding steps.
4. **Immutability Verification**:
   - Cross-attention buffers are snapshotted prior to perturbation (tracking object identity, storage pointer, shape, and bitwise values). Post-perturbation checks confirm 100% invariance; any detected mutation raises `CrossAttentionMutationError`.
   - Model parameters are verified bitwise identical, and all parameter `.grad` attributes remain strictly `None`.
5. **Testing & Verification**:
   - 20/20 targeted tests passed in `tests/dgif_guided_generation/test_kv_cache_perturber.py`.
   - 326/326 tests passed across the full project test suite.
   - End-to-end integration verified using the real 142M ESM-IF1 checkpoint and real PDB `1L2Y`.

---

## 2. Files Created and Modified

| File Path | Status | Description |
|:---|:---:|:---|
| [`dgif_guided_generation/kv_cache_perturber.py`](file:///D:/IPDP-2/dgif_guided_generation/kv_cache_perturber.py) | **Created** | 480 lines. Full implementation of `KVCachePerturber`, `CrossAttentionSnapshot`, `KVPerturbationIterationTelemetry`, and `KVCachePerturbationReport`. |
| [`dgif_guided_generation/exceptions.py`](file:///D:/IPDP-2/dgif_guided_generation/exceptions.py) | Modified | Added 9 specialized DGIF perturbation exceptions: `KVCachePerturbationError`, `MissingSelfAttentionCacheError`, `MissingKVCacheEntryError`, `InvalidCacheTensorShapeError`, `NonFiniteLossError`, `NonFiniteGradientError`, `MissingGradientError`, `CrossAttentionMutationError`, `UnsupportedCacheOwnershipError`. |
| [`dgif_guided_generation/__init__.py`](file:///D:/IPDP-2/dgif_guided_generation/__init__.py) | Modified | Exported perturbation engine classes, telemetry models, and new exceptions. |
| [`tests/dgif_guided_generation/test_kv_cache_perturber.py`](file:///D:/IPDP-2/tests/dgif_guided_generation/test_kv_cache_perturber.py) | **Created** | 450 lines. 20 comprehensive unit, regression, autograd, and real checkpoint integration tests. |

---

## 3. Mathematical Perturbation Formulation

The perturbation engine applies updates to self-attention keys $K^{(l)}$ and values $V^{(l)}$ for layers $l \in \{0, \dots, 7\}$:

### 3.1 Strict Reference Normalization (`strict_reference`)
In accordance with the audited DGIF reference implementation (`ESM-IF1-DG`), keys and values are normalized with an epsilon asymmetry:

$$\Delta K^{(l)} = -\alpha \frac{\nabla_{K^{(l)}} \mathcal{L}}{(\lVert \nabla_{K^{(l)}} \mathcal{L} \rVert_2 + \epsilon)^\gamma}$$

$$\Delta V^{(l)} = -\alpha \frac{\nabla_{V^{(l)}} \mathcal{L}}{\lVert \nabla_{V^{(l)}} \mathcal{L} + \epsilon \rVert_2^\gamma}$$

- $\epsilon$ is added as a scalar to the Frobenius norm for keys: $\lVert \nabla_K \mathcal{L} \rVert_2 + \epsilon$.
- $\epsilon$ is added elementwise inside the Frobenius norm for values: $\lVert \nabla_V \mathcal{L} + \epsilon \rVert_2$.
- Default hyperparameters: $\alpha = 0.5$, $\gamma = 1.5$, $\epsilon = 10^{-15}$.

### 3.2 Corrected Experimental Normalization (`corrected_experimental`)
To eliminate dimensional inconsistency and numerical bias while preserving scale-invariant updates, symmetric scalar Frobenius norm normalization is applied:

$$g_{\text{norm}} = \frac{g}{(\lVert g \rVert_2 + \epsilon)^\gamma}$$

$$K_{\text{new}}^{(l)} = K_{\text{old}}^{(l)} - \alpha \frac{\nabla_{K^{(l)}} \mathcal{L}}{(\lVert \nabla_{K^{(l)}} \mathcal{L} \rVert_2 + \epsilon)^\gamma}$$

$$V_{\text{new}}^{(l)} = V_{\text{old}}^{(l)} - \alpha \frac{\nabla_{V^{(l)}} \mathcal{L}}{(\lVert \nabla_{V^{(l)}} \mathcal{L} \rVert_2 + \epsilon)^\gamma}$$

- Default hyperparameters: $\alpha = 0.1$, $\gamma = 1.0$, $\epsilon = 10^{-12}$.

---

## 4. Gradient Computation and Autograd Design

### 4.1 Differentiation Mechanism
Gradients are calculated via:
```python
grads = torch.autograd.grad(
    guidance_loss,
    target_tensors,
    retain_graph=True,
    create_graph=False,
    allow_unused=False,
)
```
- `target_tensors`: Exactly the 16 self-attention key and value tensors from the 8 decoder layers.
- `allow_unused=False`: Guarantees that if any self-attention layer is disconnected from the loss, a `MissingGradientError` is raised immediately rather than silently failing.
- No `.backward()` call is made, ensuring that model parameter gradients are never populated (`p.grad` remains `None`).

### 4.2 Graph Preservation via Out-of-Place Updates
In-place operations (`k.sub_(...)`) corrupt PyTorch autograd version counters and trigger runtime graph errors when the cache is differentiated in subsequent steps. The perturber performs out-of-place updates:
```python
k_new = k_old + delta_k
v_new = v_old + delta_v

buffer_dict["prev_key"] = k_new
buffer_dict["prev_value"] = v_new
```
This updates the dictionary reference with a new differentiable tensor that retains autograd linkages to future decoding steps, verified in `test_graph_connectivity_after_perturbation_update`.

---

## 5. Cross-Attention and Model Parameter Immutability Evidence

### 5.1 Cross-Attention Immutability Verification
Cross-attention buffers are snapshotted prior to perturbation and verified post-perturbation across four criteria:
1. **Object Identity:** `id(prev_key)` and `id(prev_value)` are strictly identical.
2. **Storage Pointer:** `prev_key.data_ptr()` and `prev_value.data_ptr()` are strictly identical (zero memory reallocation).
3. **Shape:** Exact shape match (`[1, 8, 22, 64]`).
4. **Bitwise Equality:** `torch.equal(curr, orig)` is `True` across all 8 layers.

### 5.2 Model Parameter Immutability Verification
- All 487 model parameters were compared before and after perturbation: `all(torch.equal(p_curr, p_orig)) == True`.
- All parameter `.grad` attributes remained `None`: `all(p.grad is None) == True`.
- Model evaluation mode (`model.training == False`) was strictly preserved.

---

## 6. Telemetry and Diagnostics

The engine captures per-iteration telemetry encapsulated in `KVPerturbationIterationTelemetry`:
- `iteration`: 1-based index $k \in [1, K]$.
- `total_guidance_loss`: Scalar loss value.
- `individual_property_losses`: Explicit dictionary of component losses (`solubility_loss`, `thermostability_loss`).
- `kl_loss`: KL divergence regularization loss.
- `gradient_norms`: Raw Frobenius norm for every layer's key and value tensor.
- `normalized_gradient_norms`: Frobenius norm after applying contract normalization.
- `applied_perturbation_norms`: Frobenius norm of the applied delta step $\lVert -\alpha g_{\text{norm}} \rVert_2$.
- `all_gradients_finite`: Confirmed finite across all targets.
- `cross_attention_unchanged`: Confirmed invariant.
- `model_parameters_unchanged`: Confirmed invariant.

---

## 7. Test Results Summary

### 7.1 Targeted Engine Tests (`test_kv_cache_perturber.py`)
- **Command:** `.venv\Scripts\python.exe -m pytest tests/dgif_guided_generation/test_kv_cache_perturber.py -v`
- **Result:** **20 passed, 0 failed** in 12.26s.

| Test Function | Category | Result | Description |
|:---|:---:|:---:|:---|
| `test_correct_identification_of_self_and_cross_attention` | Topology | **PASSED** | Identifies 8 self-attn and 8 cross-attn layers with `[1, 8, t, 64]`. |
| `test_cross_attention_exclusion_from_targets` | Scope | **PASSED** | Verifies cross-attention is never targeted for perturbation. |
| `test_missing_self_attention_cache_error` | Errors | **PASSED** | Raises `MissingSelfAttentionCacheError` if cache is empty or incomplete. |
| `test_missing_key_or_value_entry_error` | Errors | **PASSED** | Raises `MissingKVCacheEntryError` if `prev_key` or `prev_value` missing. |
| `test_invalid_cache_tensor_shape_error` | Errors | **PASSED** | Raises `InvalidCacheTensorShapeError` on corrupted shapes ($D_h \ne 64$). |
| `test_gradient_computation_on_original_cache_tensors` | Autograd | **PASSED** | Computes gradients directly on actual cache tensors. |
| `test_missing_gradient_error_on_disconnected_target` | Errors | **PASSED** | Raises `MissingGradientError` when targets are not in loss graph. |
| `test_non_finite_loss_handling` | Errors | **PASSED** | Raises `NonFiniteLossError` on NaN or Inf loss. |
| `test_non_finite_gradient_handling` | Errors | **PASSED** | Validates gradient finiteness guards. |
| `test_strict_reference_asymmetric_normalization` | Math | **PASSED** | Verifies reference asymmetric normalization formula bitwise. |
| `test_corrected_experimental_symmetric_normalization` | Math | **PASSED** | Verifies symmetric scalar Frobenius norm normalization. |
| `test_configurable_hyperparameters` | Config | **PASSED** | Verifies overrides and rejection of invalid $\alpha \le 0$, $K < 1$. |
| `test_cache_update_without_inplace_operations` | Autograd | **PASSED** | Out-of-place updates avoid autograd version counter errors. |
| `test_graph_connectivity_after_perturbation_update` | Autograd | **PASSED** | Verifies updated cache remains differentiable in downstream steps. |
| `test_cross_attention_mutation_detection` | Safety | **PASSED** | Raises `CrossAttentionMutationError` upon simulated mutation. |
| `test_model_parameters_and_gradients_remain_unchanged` | Safety | **PASSED** | Verifies zero parameter drift and zero `.grad` contamination. |
| `test_session_ownership_and_lifecycle_gating` | Session | **PASSED** | Blocks operations on closed or metadata-only sessions. |
| `test_iterative_perturbation_loop_telemetry` | Telemetry | **PASSED** | Validates K-iteration loop execution and Pydantic serialization. |
| `test_single_and_dual_property_loss_telemetry` | Telemetry | **PASSED** | Validates single-property vs dual-property telemetry breakdown. |
| `test_real_esm_kv_cache_perturbation_integration` | Integration | **PASSED** | Full end-to-end integration with official 142M weights and 1L2Y. |

### 7.2 Full Project Regression Test Suite
- **Command:** `.venv\Scripts\python.exe -m pytest -q`
- **Result:** **326 passed, 0 failed** in 38.40s.
- Zero regressions across ProteinSolver, ProteinMPNN, ESM-IF1, and Orchestration pipelines.

---

## 8. Known Limitations and Scope Boundaries

1. **Standalone Perturbation Engine Only**:
   - `KVCachePerturber` perturbs the self-attention cache for an existing step. It does not select amino-acid tokens, sample from logits, or drive the autoregressive decoding loop.
2. **Loss Callable Coupling**:
   - In the iterative loop, `loss_fn` is responsible for evaluating the forward loss from the current cache state. Full integration into the decoding loop is scheduled for Phase 4A.2C.2.
3. **Discriminator Scope**:
   - No mock discriminators were used as biological evidence; real model integration verified architectural autograd connectivity.

---

## 9. Initial and Final Git Status

- **Initial HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16` (`feature/esmif1-adapter`)
- **Final HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16` (`feature/esmif1-adapter`)
- **Status:** Pristine. Zero commits, zero pushes performed.
