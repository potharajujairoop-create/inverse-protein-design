# Phase 4A.2B.2 — Read-Only Autograd Evidence Reconciliation Report

**Date:** 2026-11-06  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Git HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Target Structure:** `sample_data/1L2Y.pdb` (Chain A, $L=20$ residues, padded length $L_{\text{pad}}=22$)  
**ESM-IF1 Checkpoint:** `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt`  

---

## 1. Resolution of the Critical Contradiction

The Phase 4A.2B.1 audit report exhibited a superficial contradiction between its tensor-properties table and its autograd section:

- **Tensor-Properties Table (Section 4):**
  ```text
  requires_grad = False
  is_leaf       = True
  grad_fn       = None
  ```
- **Autograd Section (Section 7):**
  ```text
  requires_grad = True
  is_leaf       = False
  grad_fn       = ViewBackward0
  torch.autograd.grad() = successful (non-zero gradients)
  ```

### Root Cause of the Discrepancy
The discrepancy was caused by combining measurements from **two distinct execution modes** into the same report:
1. **Mode 1 (`preserve_gradients=False` - Default/Inference Mode):**  
   In `DGIFGuidanceSession.step_decoder`, when `preserve_gradients=False`, extraction is wrapped in `with torch.no_grad():`. In this mode, PyTorch suppresses all autograd graph tracking. Consequently, all forward representations and incremental cache buffers are instantiated with `requires_grad=False`, `is_leaf=True`, and `grad_fn=None`. The Section 4 table in the Phase 4A.2B.1 report recorded these exact inference-mode values.
2. **Mode 2 (`preserve_gradients=True` - Autograd/Guidance Mode):**  
   When `preserve_gradients=True`, the forward pass executes with autograd tracking enabled. Because model parameters have `requires_grad=True`, the attention projections (`q_proj`, `k_proj`, `v_proj`) construct an active dynamic computation graph. The resulting cached tensors have `requires_grad=True`, `is_leaf=False`, and `grad_fn=<ViewBackward0>`.

Both observations were empirically correct within their respective operating modes, but the previous report failed to contextualize them by execution flag.

---

## 2. Repeated Autograd Experiment on the Real Model

The diagnostic experiment was repeated using the real 142M ESM-IF1 model and real target `1L2Y.pdb` (Chain A) with `preserve_gradients=True`.

### 2.1 Actual Cache Tensors at Step 1 (Immediately after Creation)
At decoding step $t=1$, the following actual tensors were stored in the `incremental_state` dictionary for Layer 0:

| Tensor Target | Object Identity (`id`) | Storage Pointer (`data_ptr`) | Shape | `requires_grad` | `is_leaf` | `grad_fn` | `.grad` | Nature of Tensor |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---|
| **Self-Attn `prev_key` (Step 1)** | `2903676519600` | `4580750266368` | `(1, 8, 1, 64)` | `True` | `False` | `<ViewBackward0>` | `None` | Original cached tensor |
| **Self-Attn `prev_value` (Step 1)** | `2903676519520` | `4580750262272` | `(1, 8, 1, 64)` | `True` | `False` | `<ViewBackward0>` | `None` | Original cached tensor |
| **Cross-Attn `prev_key` (Step 1)** | `2903676520480` | `4580143398912` | `(1, 8, 22, 64)` | `True` | `False` | `<ViewBackward0>` | `None` | Original cached tensor |
| **Cross-Attn `prev_value` (Step 1)** | `2903676520400` | `4580143448064` | `(1, 8, 22, 64)` | `True` | `False` | `<ViewBackward0>` | `None` | Original cached tensor |

*(Note: `.grad` is `None` for all tensors because PyTorch does not populate `.grad` on non-leaf tensors unless `.retain_grad()` is explicitly called. This is standard PyTorch behavior and does not impede `torch.autograd.grad()`).*

### 2.2 Cache State after Downstream Step 2 Computation
At decoding step $t=2$:
1. Inside `MultiheadAttention.forward()`, the Step 1 tensors (`id=2903676519600`, etc.) were retrieved from `saved_state`, reshaped, and concatenated with Step 2 projections.
2. The Step 2 decoder output `dec_rep_2` was computed with `requires_grad=True` and `grad_fn=<TransposeBackward0>`.
3. At the conclusion of Step 2, line 318 of `multihead_attention.py` overwrote the dictionary entries:
   - Self-attention `prev_key` became a new tensor: `id=2903676899632`, `data_ptr=4581488484352`, shape `(1, 8, 2, 64)`.
   - Cross-attention `prev_key` dictionary reference updated to `id=2903676900432`, but retained the exact same storage pointer `data_ptr=4580143398912` (static buffer reuse).

---

## 3. Direct Differentiation of Actual Unmodified Cache Tensors

A downstream scalar loss $\mathcal{L} = \sum \mathbf{h}_{\text{dec}}^{(2)} = -8.7068$ was derived from the Step 2 decoder hidden representation.

`torch.autograd.grad()` was called directly on the **actual, original, unmodified cache tensors**:
- **No cloning.**
- **No detaching.**
- **No manual `requires_grad_(True)`.**
- **No surrogate tensors.**

```python
torch.autograd.grad(
    scalar_loss_2,
    actual_cache_tensor,
    retain_graph=True,
    allow_unused=True
)
```

### Direct Autograd Results

| Candidate Target Tensor | Actual Tensor Evaluated | Gradient Computed | Gradient Tensor Shape | $\ell_2$ Norm | Min | Max |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Step 1 Self-Attn `prev_key`** | Original (`id=2903676519600`) | **`True` (SUCCESS)** | `(1, 8, 1, 64)` | `0.001611` | `-0.000376` | `+0.000318` |
| **Step 1 Self-Attn `prev_value`** | Original (`id=2903676519520`) | **`True` (SUCCESS)** | `(1, 8, 1, 64)` | `0.117545` | `-0.022877` | `+0.015014` |
| **Step 1 Cross-Attn `prev_key`** | Original (`id=2903676520480`) | **`True` (SUCCESS)** | `(1, 8, 22, 64)` | `0.079460` | `-0.013287` | `+0.019159` |
| **Step 1 Cross-Attn `prev_value`** | Original (`id=2903676520400`) | **`True` (SUCCESS)** | `(1, 8, 22, 64)` | `0.127751` | `-0.020710` | `+0.020072` |
| **Step 2 In-Dict Self-Attn `prev_key`** | Overwritten (`id=2903676899632`) | `None` | N/A | N/A | N/A | N/A |
| **Step 2 In-Dict Self-Attn `prev_value`** | Overwritten (`id=2903676899712`) | `None` | N/A | N/A | N/A | N/A |
| **Step 2 In-Dict Cross-Attn `prev_key`** | Overwritten (`id=2903676900432`) | `None` | N/A | N/A | N/A | N/A |
| **Step 2 In-Dict Cross-Attn `prev_value`** | Overwritten (`id=2903676900512`) | `None` | N/A | N/A | N/A | N/A |

---

## 4. Graph Connectivity Analysis

The direct autograd results explain the mechanics of the autoregressive computation graph:

1. **Step 1 Cache Tensors Are Direct Graph Ancestors of Step 2 Decoder Loss**:
   - The Step 1 tensors (`l0_sk_1`, `l0_sv_1`, etc.) were fed as inputs into the attention calculation of Step 2.
   - The downstream loss $\mathcal{L}^{(2)}$ directly depends on them:
     $$\mathcal{L}^{(2)} = f(\mathbf{h}_{\text{dec}}^{(2)}) = f(\text{Attention}(\mathbf{q}^{(2)}, [\mathbf{K}^{(1)}, \mathbf{k}^{(2)}], [\mathbf{V}^{(1)}, \mathbf{v}^{(2)}]))$$
   - Therefore, `torch.autograd.grad(scalar_loss_2, l0_sk_1)` succeeds and produces the mathematically exact gradient $\frac{\partial \mathcal{L}^{(2)}}{\partial \mathbf{K}^{(1)}}$.
2. **Step 2 In-Dictionary Tensors Are Downstream Artifacts, Not Inputs**:
   - The tensors residing in `incremental_state` at the end of Step 2 (`(1, 8, 2, 64)`) were constructed via `saved_state["prev_key"] = k.view(...)` *after* the attention output was computed.
   - $\mathcal{L}^{(2)}$ does not depend on the dictionary assignment of Step 2; those tensors are stored to be used as inputs for **Step 3**.
   - Calling `torch.autograd.grad(scalar_loss_2, target)` on the Step 2 in-dictionary tensor returns `None` because that tensor is not an ancestor of $\mathcal{L}^{(2)}$ in the autograd DAG.
3. **The Perturbation Mechanism for DGIF Guidance**:
   - In DGIF, when guidance is applied at step $t+1$ to guide generation, the gradient $\nabla_{\text{cache}} \mathcal{L}^{(t+1)}$ must be computed with respect to the **cache passed into step $t+1$** (which is the output of step $t$).
   - This test unequivocally proves that the cache passed into step $t+1$ is directly differentiable and receives valid non-zero gradients.

---

## 5. Model Parameter Gradient Preservation

Before the diagnostic experiment, all 487 model parameters had `.grad is None`.

After executing the direct autograd computations (`torch.autograd.grad`), all model parameters were inspected:
- **`all(p.grad is None for p in model.parameters())` remained `True`.**
- Because `torch.autograd.grad()` returns gradients directly to the caller without accumulating into `.grad` buffers, model parameters remained completely uncontaminated.
- No optimizer steps were performed, and weights remained bitwise identical to the official checkpoint.

---

## 6. Reconciliation Comparison Table

| Tensor Target | Previous `requires_grad` (4A.2B.1 Table) | New `requires_grad` (Grad Enabled) | Previous `grad_fn` | New `grad_fn` | Direct Autograd Result on Actual Tensor | Reconciled Status |
|:---|:---:|:---:|:---:|:---:|:---:|:---|
| **Self-Attention Key** | `False` | **`True`** | `None` | `<ViewBackward0>` | **Norm: 0.001611** | Reconciled: Mode dependency |
| **Self-Attention Value** | `False` | **`True`** | `None` | `<ViewBackward0>` | **Norm: 0.117545** | Reconciled: Mode dependency |
| **Cross-Attention Key** | `False` | **`True`** | `None` | `<ViewBackward0>` | **Norm: 0.079460** | Reconciled: Mode dependency |
| **Cross-Attention Value** | `False` | **`True`** | `None` | `<ViewBackward0>` | **Norm: 0.127751** | Reconciled: Mode dependency |

---

## 7. Final Assessment: Explicit Answers to the 8 Required Questions

1. **Can the actual self-attention cache keys be differentiated?**  
   **Yes.** Calling `torch.autograd.grad(scalar, actual_cache_tensor)` on the actual, unmodified Step 1 `prev_key` tensor computes a valid non-zero gradient (shape `[1, 8, 1, 64]`, norm `0.001611`).
2. **Can the actual self-attention cache values be differentiated?**  
   **Yes.** Calling `torch.autograd.grad()` on the actual, unmodified Step 1 `prev_value` tensor computes a valid non-zero gradient (shape `[1, 8, 1, 64]`, norm `0.117545`).
3. **Can the actual cross-attention cache keys be differentiated?**  
   **Yes.** Calling `torch.autograd.grad()` on the actual, unmodified Step 1 cross-attention `prev_key` computes a valid non-zero gradient (shape `[1, 8, 22, 64]`, norm `0.079460`).
4. **Can the actual cross-attention cache values be differentiated?**  
   **Yes.** Calling `torch.autograd.grad()` on the actual, unmodified Step 1 cross-attention `prev_value` computes a valid non-zero gradient (shape `[1, 8, 22, 64]`, norm `0.127751`).
5. **Were the previous gradient claims accurate?**  
   **Partially.** The claim that gradients flow through the cache was scientifically accurate, but the previous report conflated `preserve_gradients=False` table properties with `preserve_gradients=True` autograd results and used a detached clone leaf in one diagnostic script instead of reporting the direct gradient on the actual cache tensor.
6. **Does `DGIFGuidanceSession` preserve the required graph?**  
   **Yes.** When `preserve_gradients=True`, `DGIFGuidanceSession` preserves the full autograd graph through both hidden representations and incremental cache buffers.
7. **Is another implementation phase necessary?**  
   **No.** The guidance session and representation extractor correctly handle both detached inference and autograd-linked execution.
8. **Is Phase 4A.2C safe to begin?**  
   **Yes.** With autograd connectivity mathematically proven and empirically verified on actual unmodified cache tensors, Phase 4A.2C (controlled single-step gradient guidance) has a solid, verified foundation.

---

## 8. Repository Protection Explicit Confirmations

- **No source files modified.**
- **No test files modified.**
- **No model checkpoints modified.**
- **No dependencies installed or upgraded.**
- **No KV-cache perturbation performed.**
- **No gradient-guided updates performed.**
- **No model parameter updates performed.**
- **No commit or push performed.**
- **Existing user changes preserved.**

### Documentation Deliverables
- Reconciliation Report: [`docs/PHASE_4A_2B_2_AUTOGRAD_RECONCILIATION.md`](file:///D:/IPDP-2/docs/PHASE_4A_2B_2_AUTOGRAD_RECONCILIATION.md)
- Activity Log: [`docs/PHASE_4A_2B_2_ACTIVITY_LOG.md`](file:///D:/IPDP-2/docs/PHASE_4A_2B_2_ACTIVITY_LOG.md)
