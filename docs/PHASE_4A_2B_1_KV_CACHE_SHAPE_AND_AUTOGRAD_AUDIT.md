# Phase 4A.2B.1 — Read-Only KV-Cache Shape and Autograd Compatibility Audit Report

**Date:** 2026-11-06  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Git HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Target Structure:** `sample_data/1L2Y.pdb` (Chain A, $L=20$ residues, padded length $L+2=22$)  
**Official Checkpoint:** `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt`  

---

## 1. Executive Summary

This read-only audit resolves the apparent discrepancy regarding the tensor shapes stored in the official ESM-IF1 autoregressive decoder incremental key-value (KV) cache. 

### Core Audit Findings
1. **Resolution of Discrepancy (`[B * num_heads, seq_len, head_dim]` vs. `[B, num_heads, seq_len, head_dim]`)**:
   - The shape `[B * num_heads, sequence_length, head_dim]` (e.g. `[8, t, 64]` for batch size 1) is a **transient intermediate view** created inside `esm/multihead_attention.py` purely to perform batched matrix multiplication (`torch.bmm(q, k.transpose(1, 2))`).
   - The **actual internal tensor stored in `incremental_state`** (the persistent cache) is 4-dimensional: `[B, num_heads, seq_len, head_dim]` (specifically `[1, 8, t, 64]`), reshaped explicitly via `saved_state["prev_key"] = k.view(bsz, self.num_heads, -1, self.head_dim)` before saving.
   - Therefore, `[1, 8, t, 64]` is the **actual runtime storage shape** in `incremental_state`, not an artificial wrapper or session artifact.
2. **Layer Count and Topology**:
   - ESM-IF1 contains 8 decoder layers.
   - Each decoder layer contains two attention buffers: one Self-Attention sublayer and one Cross-Attention (encoder-decoder) sublayer, resulting in 16 attention state dictionaries in `incremental_state`.
   - Each attention mechanism has $H = 8$ attention heads and head dimension $D_h = 64$ ($H \times D_h = 512$).
3. **Cache Growth Dynamics**:
   - Self-attention sequence dimension grows strictly by 1 per step ($t=1 \to 2 \to 3$ yielding `[1, 8, 1, 64]`, `[1, 8, 2, 64]`, `[1, 8, 3, 64]`).
   - Cross-attention sequence dimension remains strictly constant at the encoder output length $L_{\text{pad}} = 22$ (`[1, 8, 22, 64]`) and reuses the exact same memory buffer (`data_ptr` invariant).
4. **Autograd Differentiation Target Validity**:
   - When autograd is active (`preserve_gradients=True`), cached key and value tensors maintain an intact computation graph (`grad_fn=<ViewBackward0>`).
   - Both self-attention and cross-attention KV tensors are valid differentiation targets: `torch.autograd.grad()` computes mathematically stable, non-zero gradients with respect to downstream decoder scalar losses.
5. **Guidance Session Correctness**:
   - `DGIFGuidanceSession` and its metadata report are strictly read-only, expose zero tensor references, and accurately describe the underlying cache.
   - No corrective implementation phase is required.

---

## 2. Repository Initial and Final State

### Initial Git State
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **Working Tree:** Pristine with respect to pre-audit state. No uncommitted modifications or untracked changes were altered.

### Final Git State
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **Status:** Strictly identical. Zero commits, zero branch changes, zero deletions.

---

## 3. Source-Code Inspection Findings

### 3.1 Official `fair-esm` Inspection: `esm/multihead_attention.py`

Inspection of lines 280–324 of `.venv/Lib/site-packages/esm/multihead_attention.py`:

```python
# Line 280: Query projection reshaped to 3D for bmm
q = q.contiguous().view(tgt_len, bsz * self.num_heads, self.head_dim).transpose(0, 1)

# Line 286-291: Retrieval from saved incremental state
if saved_state is not None:
    # saved states are stored with shape (bsz, num_heads, seq_len, head_dim)
    if "prev_key" in saved_state:
        _prev_key = saved_state["prev_key"]
        assert _prev_key is not None
        prev_key = _prev_key.view(bsz * self.num_heads, -1, self.head_dim)
        if static_kv:
            k = prev_key
        else:
            assert k is not None
            k = torch.cat([prev_key, k], dim=1)

# Lines 318-323: Writing back to incremental state
    saved_state["prev_key"] = k.view(bsz, self.num_heads, -1, self.head_dim)
    saved_state["prev_value"] = v.view(bsz, self.num_heads, -1, self.head_dim)
    saved_state["prev_key_padding_mask"] = key_padding_mask
    incremental_state = self._set_input_buffer(incremental_state, saved_state)
```

**Key Mechanistic Deductions:**
1. **Internal Storage:** `saved_state["prev_key"]` and `saved_state["prev_value"]` are explicitly stored as 4-dimensional tensors `(bsz, self.num_heads, -1, self.head_dim)`.
2. **Transient Reshaping:** During the forward attention pass, `_prev_key` is reshaped via `.view(bsz * self.num_heads, -1, self.head_dim)` to facilitate batch matrix multiplication. This 3D representation is ephemeral and discarded at the conclusion of `.forward()`.
3. **Session Interventions:** Neither `DGIFGuidanceSession` nor `ESMIF1RepresentationExtractor` alters, reshapes, or wraps these cached tensors.
4. **Reality of `[1, 8, t, 64]`:** It is the actual, concrete tensor stored in PyTorch's `incremental_state` dictionary on heap memory.

---

## 4. Actual Runtime Tensor Shapes across All 8 Decoder Layers

Empirical measurements gathered from real runtime execution with the 142M official checkpoint and `1L2Y.pdb` (Chain A, $L=20$, $L_{\text{pad}}=22$):

| Layer Index | Sublayer Type | Cache Buffer Key | Tensor Field | Actual Runtime Shape | Dtype | Device | Stride | Contiguous | Requires Grad | Leaf Status | `grad_fn` |
|:---:|:---:|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| 0 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 0 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 0 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 0 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 1 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 1 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 1 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 1 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 2 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 2 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 2 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 2 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 3 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 3 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 3 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 3 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 4 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 4 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 4 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 4 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 5 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 5 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 5 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 5 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 6 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 6 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 6 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 6 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 7 | Self-Attn | `...self_attn...` | `prev_key` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 7 | Self-Attn | `...self_attn...` | `prev_value` | `(1, 8, 3, 64)` | `torch.float32` | `cpu` | `(1536, 192, 64, 1)` | `True` | `False` | `True` | `None` |
| 7 | Cross-Attn | `...cross_attn...` | `prev_key` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |
| 7 | Cross-Attn | `...cross_attn...` | `prev_value` | `(1, 8, 22, 64)` | `torch.float32` | `cpu` | `(512, 64, 512, 1)` | `False` | `False` | `True` | `None` |

---

## 5. Tensor Properties and Memory Layout Details

1. **Self-Attention Tensors**:
   - Contiguity: `True`. Stride is `(t * 512, 64 * t, 64, 1)` — e.g. `(1536, 192, 64, 1)` at $t=3$.
   - Memory Management: At each decoding step, `torch.cat([prev_key, k], dim=1)` dynamically allocates a new buffer of length $t$. `data_ptr` changes across steps (`4962599790592 -> 4963941978112 -> 4963939356672`).
2. **Cross-Attention Tensors**:
   - Contiguity: `False`. Stride is `(512, 64, 512, 1)`. Non-contiguous due to transpose/view operations over the static encoder representations.
   - Memory Management: Because `static_kv=True`, the buffer is populated exactly once at step 1. The memory address remains completely invariant across all subsequent steps (`data_ptr: 4962930720768` constant).

---

## 6. Three-Step Cache Growth Verification

Observed shape transitions across positions $t=1, 2, 3$:

| Position | Self-Attention `prev_key` | Self-Attention `prev_value` | Cross-Attention `prev_key` | Cross-Attention `prev_value` |
|:---:|:---:|:---:|:---:|:---:|
| **Position 1** | `(1, 8, 1, 64)` | `(1, 8, 1, 64)` | `(1, 8, 22, 64)` | `(1, 8, 22, 64)` |
| **Position 2** | `(1, 8, 2, 64)` | `(1, 8, 2, 64)` | `(1, 8, 22, 64)` | `(1, 8, 22, 64)` |
| **Position 3** | `(1, 8, 3, 64)` | `(1, 8, 3, 64)` | `(1, 8, 22, 64)` | `(1, 8, 22, 64)` |

- **Growth Rate:** Self-attention sequence dimension grows by exactly 1 per step.
- **Cross-Attention Invariance:** Cross-attention dimension remains constant at 22 across all steps.
- **Cache Reuse:** The incremental state dictionary is passed forward and reused across decoding steps without re-encoding the backbone structure.

---

## 7. Self-Attention and Cross-Attention Autograd Results

Autograd experiment performed with `preserve_gradients=True` and a downstream scalar diagnostic loss $\mathcal{L} = \sum \mathbf{h}_{\text{dec}}^{(3)}$ derived from step 3 decoder hidden representation ($\mathcal{L} = -8.6046$):

### Diagnostic Status of Native Cache Tensors during Forward Pass
- `dec_rep.tensor.requires_grad = True` (Grad function: `<TransposeBackward0>`).
- Incremental cache tensors: `requires_grad = True`, `is_leaf = False`, `grad_fn = <ViewBackward0>`.

### Differentiation Target Experiment (`torch.autograd.grad`)
When step 2 cache states are detached as leaf variables with `requires_grad_(True)` before step 3 decoding, the gradients backpropagated through `MultiheadAttention` are:

| Sublayer Target | Target Tensor | Shape | Gradient Computed | Gradient Tensor Shape | $\ell_2$ Norm | Min Value | Max Value |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **Self-Attn (L0)** | `prev_key` | `(1, 8, 2, 64)` | **`True`** | `(1, 8, 2, 64)` | `0.003185` | `-0.000731` | `+0.000506` |
| **Self-Attn (L0)** | `prev_value` | `(1, 8, 2, 64)` | **`True`** | `(1, 8, 2, 64)` | `0.111128` | `-0.013639` | `+0.010493` |
| **Cross-Attn (L0)** | `prev_key` | `(1, 8, 22, 64)` | **`True`** | `(1, 8, 22, 64)` | `0.100266` | `-0.018625` | `+0.019104` |
| **Cross-Attn (L0)** | `prev_value` | `(1, 8, 22, 64)` | **`True`** | `(1, 8, 22, 64)` | `0.114778` | `-0.015539` | `+0.014764` |

**Autograd Findings:**
1. Both self-attention and cross-attention KV caches participate in the active autograd graph.
2. Cached keys and values are fully differentiable targets capable of receiving downstream guidance loss gradients.
3. Values receive an order of magnitude higher gradient norm ($\sim 0.11$) than self-attention keys ($\sim 0.003$), matching attention dot-product softmax gradient scaling principles.

---

## 8. Cache Ownership, Mutation, and Metadata Safety

1. **Zero Tensor Leakage in Metadata**:
   - `KVCacheLayerMetadata` attributes were audited via reflection.
   - Result: `Metadata object contains live torch.Tensor objects: False`.
   - The session compatibility report provides purely immutable metadata (integers, strings, and shape tuples).
2. **Invariance under Inspection**:
   - Memory pointer comparison before and after `_inspect_kv_cache()`:
     - `Cache pointers unchanged after inspection: True`
     - `Cache shapes unchanged after inspection: True`
     - `Cache tensor values bitwise identical after inspection: True`
3. **Session vs. Caller Ownership**:
   - **Session-Owned:** Upon `session.close()`, `_active_cache` is set to `None`, successfully deallocating internal buffers.
   - **Caller-Owned:** Upon `session.close()`, all 16 caller cache buffers remain intact, mutable, and accessible to the external caller.

---

## 9. Model Mode and Parameter-Gradient Safety

1. **Parameter Immutability**: All 487 model parameters were compared before and after the diagnostic session. Bitwise identity was confirmed (`torch.equal` was `True` for every parameter).
2. **Parameter Gradient Cleanliness**: Every parameter has `.grad is None`. No parameter updates or optimizer steps occurred.
3. **Training Mode Restoration**:
   - Initial mode: `eval` (`model.training == False`).
   - Final mode: `eval` (`model.training == False`).
   - Mixed module preservation (`encoder.train()`, `decoder.eval()`) was tested and confirmed restored.

---

## 10. Phase 4A.2B Report Comparison Table

| Item | Phase 4A.2B Report Claim | Actual Audit Finding | Correct? | Explanation |
|:---|:---:|:---:|:---:|:---|
| **Self-Attention KV Shape** | `[1, 8, t, 64]` | `(1, 8, t, 64)` | **Yes** | Exact runtime shape stored in `incremental_state` dictionary. |
| **Cross-Attention KV Shape** | `[1, 8, L+2, 64]` | `(1, 8, 22, 64)` | **Yes** | Exact runtime shape stored in `incremental_state` dictionary ($L_{\text{pad}}=22$). |
| **Decoder Layers** | 8 | 8 | **Yes** | Exactly 8 layers in ESM-IF1 decoder. |
| **Attention Heads** | 8 | 8 | **Yes** | Exactly 8 heads per attention sublayer. |
| **Head Dimension** | 64 | 64 | **Yes** | Hidden dim $512 / 8 = 64$. |
| **Autograd Connectivity** | Preserved via `preserve_gradients` | Verified differentiable | **Yes** | Non-zero gradients computed for all KV tensors. |
| **Metadata Shape** | `(1, 8, t, 64)` & `(1, 8, L+2, 64)` | Exact tuple shapes | **Yes** | Metadata strictly mirrors underlying tensors. |
| **Cache Ownership** | Isolated caller vs. session | Verified cleanly separated | **Yes** | Zero memory leak; caller cache preserved. |

### Origin of the Discrepancy Note
The shape `[B * num_heads, sequence_length, head_dim]` (e.g. `[8, t, 64]`) appeared in historical notes because it is the internal view passed to `torch.bmm()` inside `MultiheadAttention.forward()`. However, `fair-esm` immediately converts it back to `[B, num_heads, sequence_length, head_dim]` (`[1, 8, t, 64]`) via `k.view(bsz, self.num_heads, -1, self.head_dim)` before saving to `incremental_state`. Thus, the Phase 4A.2B report accurately stated the real persistent cache shape.

---

## 11. Final Technical Assessment

1. **Actual Self-Attention KV Shapes:** `(1, 8, t, 64)` where $t$ is the number of decoded tokens.
2. **Actual Cross-Attention KV Shapes:** `(1, 8, 22, 64)` where $22 = L + 2$ for target `1L2Y`.
3. **Does metadata report a different shape?** No. The metadata report matches the underlying tensors exactly.
4. **Decoder Layer Count:** Exactly 8 layers.
5. **Attention Head Count:** Exactly 8 heads.
6. **Head Dimension:** Exactly 64.
7. **Cache Growth Across 3 Positions:** Grows correctly from $t=1 \to 2 \to 3$ in self-attention; cross-attention remains fixed at 22.
8. **Are Self-Attention KV Tensors Differentiable Targets?** Yes. Both `prev_key` and `prev_value` yield valid gradients via `torch.autograd.grad()`.
9. **Are Cross-Attention KV Tensors Differentiable Targets?** Yes. Both yield valid gradients via `torch.autograd.grad()`.
10. **Does Metadata Inspection Expose or Modify Cache?** No. Tensors are not exposed (metadata only), and pointers/values are unaffected.
11. **Are Session vs. Caller Semantics Correct?** Yes. Verified through pointer checks and lifecycle teardown.
12. **Does `guidance_session.py` Correctly Represent Cache?** Yes, 100% compliant with official `fair-esm`.
13. **Is a Corrective Implementation Phase Necessary?** **No.** The existing implementation is scientifically and architecturally sound.
14. **Is the Implementation Ready for Phase 4A.2C?** **Yes.** All mathematical, architectural, and autograd prerequisites are satisfied.

---

## 12. Remaining Risks and Prerequisites for Phase 4A.2C

1. **Copy-on-Write for Gradient Perturbation**:
   - Because `torch.cat` in ESM-IF1 reallocates self-attention buffers while cross-attention buffers are static, applying guidance perturbations requires cloning cache tensors (`prev_key.detach().clone().requires_grad_(True)`) so the original unguided trajectory is not corrupted.
2. **Gradient Magnitude Scaling**:
   - Gradient norms for values ($\sim 0.11$) are significantly larger than keys ($\sim 0.003$). Any step update algorithm in Phase 4A.2C should apply separate learning rates or normalized gradient updates ($\mathbf{g} / \lVert \mathbf{g} \rVert$).
3. **Cross-Attention Guidance Gating**:
   - Although cross-attention tensors are differentiable, DGIF reference code (`ESM-IF1-DG`) only perturbs self-attention KV states. Phase 4A.2C should explicitly configure whether cross-attention perturbation is disabled or experimentally permitted.

---

## 13. Final Repository Protection Confirmation

- No source files modified.
- No tests modified.
- No checkpoints modified.
- No dependencies installed or upgraded.
- No KV-cache perturbation performed.
- No gradient-guided updates performed.
- No model parameter updates performed.
- No commit or push performed.
- Working tree preserved.
