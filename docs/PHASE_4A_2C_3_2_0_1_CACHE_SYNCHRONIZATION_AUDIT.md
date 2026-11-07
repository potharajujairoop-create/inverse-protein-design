# Phase 4A.2C.3.2.0.1 — Incremental Cache Synchronization and Lifecycle Audit

**Phase:** Phase 4A.2C.3.2.0.1 (Read-Only Cache Synchronization Design Audit)  
**Date:** 2026-11-07  
**Status:** Completed  
**Repository Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  

---

## 1. Executive Summary

This read-only audit resolves the exact lifecycle, synchronization mechanics, tensor dimensions, and autograd isolation of the incremental key/value attention caches in ESM-IF1 autoregressive decoding and DGIF guided generation.

### Key Verified Findings:
1. **Incremental Cache Mechanism in Fair-ESM**:
   - In `esm.inverse_folding.transformer_decoder.TransformerDecoder.extract_features`:
     When `incremental_state is not None`, the decoder automatically slices `prev_output_tokens` to only its final position:
     `prev_output_tokens = prev_output_tokens[:, -1:]`
     `positions = positions[:, -1:]`
     Only the newest token (length 1) is embedded and processed through the decoder layers.
   - In `esm.modules.MultiheadAttention.forward`:
     - **Self-attention (`static_kv == False`)**: Concatentates cached `prev_key` (length $t-1$) with the new token's key projection $k_{\text{new}}$ (length 1), yielding length $t$.
     - **Cross-attention (`static_kv == True`)**: Computed once on step 1 from encoder output (length $T_{\text{src}} = L+2$) and stored in `prev_key`/`prev_value`. On all subsequent steps ($i \ge 2$), keys and values are statically reused without recomputation or concatenation.
2. **Dual-Cache Synchronization Architecture**:
   - Reference cache (`init_incremental_state`) and perturbed cache (`incremental_state` / `pert_incremental_state`) are **independently populated**.
   - Reference cache is never perturbed; it tracks the pure unperturbed historical trajectory of tokens.
   - Perturbed cache carries forward the cumulative perturbations from prior positions. At step $i$, it perturbs cached positions $0 \dots i-2$, and then appends token $y_{i-1}$ during the guided decoder forward pass.
3. **Step 1 Boundary Condition**:
   - At step $i = 1$, both caches start empty (`{}`).
   - Because `len(incremental_state) == 0`, perturbation is skipped entirely (exactly matching reference DGIF `sample_PPLM` lines 354–370). Step 1 produces the pure unperturbed ESM-IF1 distribution.
4. **Graph Deletion & Memory Safety**:
   - Reference and guided decoder forward passes run under `torch.no_grad()`.
   - All newly appended cache tensors have `requires_grad = False` and `grad_fn = None`.
   - Perturbation gradients are computed on transient detached copies within `KVCachePerturber`; no autograd graph persists across autoregressive positions.

---

## 2. ESM-IF1 Incremental State Implementation

### 2.1 File & Function References
- **Decoder Feature Extraction**: `esm/inverse_folding/transformer_decoder.py`, `TransformerDecoder.extract_features` (lines 140–205)
- **Multihead Attention Buffer Updates**: `esm/modules.py`, `MultiheadAttention.forward` (lines 400–550)
- **Reference DGIF Decoding Loop**: `dgif_audit_repo/esm/inverse_folding/gvp_transformer.py`, `GVPTransformerModel.sample_PPLM` (lines 345–388)
- **Reference Perturbation Routine**: `dgif_audit_repo/esm/inverse_folding/gvp_transformer.py`, `perturb_past` (lines 475–580)

### 2.2 Incremental Slicing and Attention Update Mechanism

```python
# From TransformerDecoder.extract_features
if incremental_state is not None:
    prev_output_tokens = prev_output_tokens[:, -1:]
    positions = positions[:, -1:]

# From MultiheadAttention.forward (Self-Attention branch)
if saved_state is not None:
    if "prev_key" in saved_state:
        prev_key = saved_state["prev_key"].view(bsz * self.num_heads, -1, self.head_dim)
        if static_kv:
            k = prev_key
        else:
            k = torch.cat([prev_key, k], dim=1) # Length: (t-1) + 1 = t
```

- Each autoregressive call passes the full prefix `sampled_tokens[:, :i]`.
- The decoder internally extracts `sampled_tokens[:, i-1]` (shape `[1, 1]`).
- The self-attention key/value tensors expand incrementally from $1 \to 2 \to 3 \dots \to L$ positions.
- Cross-attention key/value tensors remain fixed at shape `[1, 8, L+2, 64]`.

---

## 3. Detailed State Table: Positions 1, 2, and 3

The following state table documents the exact tensor shapes, cache contents, perturbation activity, and token transitions across the first three decoding positions for a backbone of length $L=4$ ($T_{\text{src}} = 6$).

| Property / Operation | Position 1 ($i = 1$) | Position 2 ($i = 2$) | Position 3 ($i = 3$) |
|---|---|---|---|
| **Current Prefix Tokens** | `[<cath>]` (ID 33) | `[<cath>, y_1]` | `[<cath>, y_1, y_2]` |
| **Input Tensor Passed to Decoder** | `sampled_tokens[:, :1]` (`[1, 1]`) | `sampled_tokens[:, :2]` (`[1, 2]`) | `sampled_tokens[:, :3]` (`[1, 3]`) |
| **Token Actually Processed by Layers** | `sampled_tokens[:, 0]` (`<cath>`) | `sampled_tokens[:, 1]` ($y_1$) | `sampled_tokens[:, 2]` ($y_2$) |
| **Reference Cache BEFORE Call** | Empty (`{}`) | Holds 1 token (`[1, 8, 1, 64]`) | Holds 2 tokens (`[1, 8, 2, 64]`) |
| **Perturbed Cache BEFORE Call** | Empty (`{}`) | Holds 1 token (`[1, 8, 1, 64]`) | Holds 2 tokens (`[1, 8, 2, 64]`) |
| **Unperturbed Decoder Pass (`torch.no_grad`)** | Evaluates `<cath>` on `ref_cache` | Evaluates $y_1$ on `ref_cache` | Evaluates $y_2$ on `ref_cache` |
| **Reference Cache AFTER Call** | Self: `[1, 8, 1, 64]`<br>Cross: `[1, 8, 6, 64]` | Self: `[1, 8, 2, 64]`<br>Cross: `[1, 8, 6, 64]` | Self: `[1, 8, 3, 64]`<br>Cross: `[1, 8, 6, 64]` |
| **Perturbation Check** | `len(pert_cache) == 0` | `len(pert_cache) == 1` | `len(pert_cache) == 2` |
| **Perturbation Status** | **SKIPPED** | **ACTIVE** (K iterations) | **ACTIVE** (K iterations) |
| **Guidance Loss Evaluation Count** | 0 | $K$ evaluations | $K$ evaluations |
| **Tokens Perturbed in Cache** | None | Position 0 (`<cath>`) | Positions 0 & 1 (`<cath>`, $y_1$) |
| **Cross-Attention Buffer Invariance** | Cross initialized (`[1, 8, 6, 64]`) | Bitwise invariant (`[1, 8, 6, 64]`) | Bitwise invariant (`[1, 8, 6, 64]`) |
| **Guided Decoder Pass (`torch.no_grad`)** | Evaluates `<cath>` on `pert_cache` | Evaluates $y_1$ on `pert_cache` | Evaluates $y_2$ on `pert_cache` |
| **Perturbed Cache AFTER Call** | Self: `[1, 8, 1, 64]`<br>Cross: `[1, 8, 6, 64]` | Self: `[1, 8, 2, 64]`<br>Cross: `[1, 8, 6, 64]` | Self: `[1, 8, 3, 64]`<br>Cross: `[1, 8, 6, 64]` |
| **Sampling & Logits** | Guided logits shape `[1, 35]`<br>Canonical mask: IDs 4..23 | Guided logits shape `[1, 35]`<br>Canonical mask: IDs 4..23 | Guided logits shape `[1, 35]`<br>Canonical mask: IDs 4..23 |
| **Sampled Residue** | $y_1 \in [4, 23]$ (e.g. `A`) | $y_2 \in [4, 23]$ (e.g. `G`) | $y_3 \in [4, 23]$ (e.g. `V`) |
| **Cache Carried to Position $i+1$** | `ref`: length 1, `pert`: length 1 | `ref`: length 2, `pert`: length 2 | `ref`: length 3, `pert`: length 3 |

---

## 4. Key Architectural & Synchronization Questions

### 4.1 Independent Population vs. Cloning
- **Question**: Are reference and perturbed caches independently populated or cloned?
- **Verified Fact**: They are **independently populated**.
  - `ref_cache` receives the unperturbed sequence history via the unperturbed forward pass.
  - `pert_cache` receives the cumulative perturbed history via the perturbation engine and guided forward pass.
  - They are never shallow-copied or cloned into each other during decoding.

### 4.2 Exact Token Feeding
- **Question**: How is the newly sampled token fed into each cache at the next position?
- **Verified Fact**:
  - Sampled token $y_i$ is placed in `sampled_tokens[0, i]`.
  - At step $i+1$, `sampled_tokens[:, :i+1]` is passed into `model.decoder(..., incremental_state=cache)`.
  - `extract_features` slices `prev_output_tokens[:, -1:]`, which is exactly $y_i$.
  - The attention layers compute projections for $y_i$ and concatenate them to `prev_key` / `prev_value`.
  - Token $y_i$ is processed **exactly once** by each cache.

### 4.3 Accumulation vs. Resetting of Perturbations
- **Question**: Is the perturbed cache reset or reused between positions?
- **Verified Fact**:
  - In reference DGIF (`sample_PPLM`), the perturbed cache is **reused and accumulated** across steps (`incremental_state = pert_incremental_state`).
  - At position $i$, `incremental_state` already contains the perturbed representation of positions $0 \dots i-2$.
  - Perturbation at step $i$ applies additional updates across all currently cached positions.
  - This contrasts with a "stateless/reset" model where one would re-clone from `ref_cache` at each step. Reference DGIF is strictly cumulative.

### 4.4 Autograd Lifecycle & Memory Release
- **Question**: How are gradients and computation graphs released between decoding positions?
- **Verified Fact**:
  - The unperturbed forward pass and guided forward pass run strictly inside `with torch.no_grad():`.
  - Cached tensors are detached floats with `requires_grad = False`.
  - Within `KVCachePerturber`, autograd is enabled only on temporary leaf copies of the self-attention keys and values during the $K$ iterations.
  - After computing $\Delta K$ and $\Delta V$, the updated tensors are detached before being placed in `pert_incremental_state`.
  - Therefore, **zero autograd nodes or graph edges persist across decoding positions**. Memory footprint remains strictly bounded.

### 4.5 Cross-Attention Invariance
- **Question**: How is cross-attention invariance guaranteed?
- **Verified Fact**:
  - Cross-attention layers have `static_kv == True`.
  - They are computed on step 1 from `encoder_out` and never concatenated or modified thereafter.
  - `KVCachePerturber` partitions the incremental dictionary into self-attention (even layer indices) and cross-attention (odd layer indices).
  - Cross-attention buffers are snapshotted before perturbation and verified bitwise invariant after perturbation.

---

## 5. Unsupported Assumptions Identified in Prior Planning

During this audit, three unsupported assumptions from prior documentation and reference code were identified:

1. **Reference Bug: Full `sampled_tokens` passed to `perturb_past`**:
   - In reference DGIF `sample_PPLM` line 356:
     `pert_incremental_state = perturb_past(sampled_tokens, encoder_out, ...)`
   - The reference author passed the **full tensor** `sampled_tokens` of shape `[1, 1+L]` instead of the prefix `sampled_tokens[:, :i]`.
   - Because `incremental_state is not None`, `extract_features` sliced `prev_output_tokens[:, -1:]`, which was the very last token (`<mask`> at index $L$) rather than residue $i-1$!
   - In our generator design:
     - `strict_reference` contract must document this anomaly.
     - `corrected_experimental` contract must correctly pass the current prefix slice `sampled_tokens[:, :i]` so the feature extraction targets the correct active position.
2. **Unused Parameter `position` in Reference Code**:
   - In `perturb_past` (line 482), `position` is declared but **never used anywhere in the function body**.
   - The feature extraction inside `perturb_past` relied entirely on the token slice.
3. **Perturbation Timing Relative to New Token Insertion**:
   - In `sample_PPLM`, at step $i$, perturbation occurs on the cache holding tokens $0 \dots i-2$.
   - The newly sampled token $y_{i-1}$ from the previous step has NOT yet been added to `incremental_state` when perturbation runs!
   - Token $y_{i-1}$ is added during the subsequent guided decoder call `decoder(sampled_tokens[:, :i], incremental_state=pert_incremental_state)`.
   - The generator implementation must follow this exact execution order.
