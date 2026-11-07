# Phase 4A.2C.3.2.0.1 Activity Log: Incremental Cache Synchronization and Lifecycle Audit

**Phase:** Phase 4A.2C.3.2.0.1 (Read-Only Cache Synchronization Design Audit)  
**Date:** 2026-11-07  
**Status:** Completed  
**Repository Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  

---

## 1. Initial State and Repository Protection

Before starting the audit, recorded the Git environment:

```powershell
git status --short
git branch --show-current
git rev-parse HEAD
```

- **Branch:** `feature/esmif1-adapter`
- **HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **Working Tree State:** All existing untracked files and working tree modifications are preserved.
- **Restrictions Enforced:** Zero source code modifications, zero tests created/modified, zero commits or pushes.

---

## 2. Activity Breakdown

### 2.1 Inspection of ESM-IF1 Transformer Decoder & Multihead Attention
- Inspected `esm/inverse_folding/transformer_decoder.py`:
  - Analyzed `extract_features` lines 140–205.
  - Confirmed automatic token slicing: `prev_output_tokens = prev_output_tokens[:, -1:]` when `incremental_state is not None`.
- Inspected `esm/modules.py`:
  - Analyzed `MultiheadAttention.forward` lines 400–550.
  - Confirmed dynamic concatenation of keys/values for self-attention (`static_kv == False`).
  - Confirmed static reuse of keys/values for cross-attention (`static_kv == True`).

### 2.2 Inspection of Reference DGIF `sample_PPLM` & `perturb_past`
- Inspected `dgif_audit_repo/esm/inverse_folding/gvp_transformer.py` lines 345–580.
- Traced dual cache instantiation (`init_incremental_state = {}`, `incremental_state = {}`).
- Confirmed step 1 perturbation skip when `len(incremental_state) == 0`.
- Confirmed accumulation of perturbations across autoregressive steps.
- Identified reference implementation bug where full `sampled_tokens` rather than prefix slice was passed into `perturb_past`.

### 2.3 Empirical Verification Script
- Executed `scratch/trace_incremental_steps.py` and `scratch/trace_dual_cache.py` on official ESM-IF1 checkpoint.
- Verified empirical cache shapes:
  - Self-attention cache grows: `[1, 8, 1, 64]` $\to$ `[1, 8, 2, 64]` $\to$ `[1, 8, 3, 64]`.
  - Cross-attention cache remains constant: `[1, 8, 6, 64]` ($L+2 = 6$).
- Confirmed that each token is processed exactly once by each cache.

### 2.4 Construction of State Table & Documentation
- Constructed detailed state table for decoding positions 1, 2, and 3.
- Documented autograd lifecycle, memory release, and cross-attention invariance.
- Identified and documented unsupported assumptions from reference repository and prior generator plan.

---

## 3. Deliverables Summary

- `docs/PHASE_4A_2C_3_2_0_1_CACHE_SYNCHRONIZATION_AUDIT.md`: Complete audit document covering the 13 requirements and state table.
- `docs/PHASE_4A_2C_3_2_0_1_ACTIVITY_LOG.md`: Execution trail and activity log.

---

## 4. Final Git State Verification

- Checked git status: zero commits made, no modifications to existing tracked code files.
- All restrictions strictly respected. Awaiting review.
