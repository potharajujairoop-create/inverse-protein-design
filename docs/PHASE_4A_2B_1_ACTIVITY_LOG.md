# Phase 4A.2B.1 — Activity Log: KV-Cache Shape and Autograd Compatibility Audit

**Execution Date:** 2026-11-06  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Target Structure:** `sample_data/1L2Y.pdb`  
**ESM-IF1 Checkpoint:** `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt`  

---

## 1. Initial State Recording and Repository Protection

### Activity 1.1: Git State Verification
Command executed:
```powershell
git status --short; git branch --show-current; git rev-parse HEAD
```

Output:
```text
 M dgif_guided_generation/__init__.py
 M dgif_guided_generation/property_predictors/__init__.py
 M sequence_generation/common/__init__.py
?? dgif_guided_generation/config.py
?? dgif_guided_generation/exceptions.py
?? dgif_guided_generation/guidance_session.py
?? dgif_guided_generation/models.py
?? dgif_guided_generation/objective_contracts.py
?? dgif_guided_generation/property_predictors/base.py
?? dgif_guided_generation/property_predictors/mock.py
?? dgif_guided_generation/property_predictors/solubility.py
?? dgif_guided_generation/property_predictors/thermostability.py
?? dgif_guided_generation/representation_extractor.py
?? docs/PHASE_3D_1_UNIFIED_ORCHESTRATOR_ARCHITECTURE_AUDIT.md
?? docs/PHASE_3D_2_COMMON_ADAPTER_INTERFACE.md
?? docs/PHASE_3D_3_UNIFIED_ORCHESTRATOR_IMPLEMENTATION.md
?? docs/PHASE_3D_4_CANDIDATE_AGGREGATION_AND_DEDUPLICATION.md
?? orchestration/
?? scripts/
?? sequence_generation/common/adapter_types.py
?? sequence_generation/common/base_adapter.py
?? sequence_generation/common/capabilities.py
?? sequence_generation/common/exceptions.py
?? sequence_generation/common/wrappers/
?? tests/dgif_guided_generation/
?? tests/orchestration/
?? tests/sequence_generation/common/
feature/esmif1-adapter
da428478be8eba1fa4070e43e169851736ee8b16
```
Confirmation: Initial branch is `feature/esmif1-adapter`, HEAD is `da428478be8eba1fa4070e43e169851736ee8b16`.

---

## 2. Source-Code Inspection of Attention Implementation

### Activity 2.1: Inspection of `fair-esm` Multihead Attention
Located package file: `D:\IPDP-2\.venv\Lib\site-packages\esm\multihead_attention.py`

Command executed:
```powershell
Select-String -Path "D:\IPDP-2\.venv\Lib\site-packages\esm\multihead_attention.py" -Pattern "prev_key" -Context 5,15
```

Identified lines 286–324:
- Line 287 confirms: `# saved states are stored with shape (bsz, num_heads, seq_len, head_dim)`.
- Line 291 reshapes for attention: `prev_key = _prev_key.view(bsz * self.num_heads, -1, self.head_dim)`.
- Line 318 saves back: `saved_state["prev_key"] = k.view(bsz, self.num_heads, -1, self.head_dim)`.
- Line 319 saves back: `saved_state["prev_value"] = v.view(bsz, self.num_heads, -1, self.head_dim)`.

### Activity 2.2: Inspection of `fair-esm` Transformer Decoder
Located package file: `D:\IPDP-2\.venv\Lib\site-packages\esm\inverse_folding\transformer_decoder.py`

Command executed:
```powershell
Select-String -Path "D:\IPDP-2\.venv\Lib\site-packages\esm\inverse_folding\transformer_decoder.py" -Pattern "incremental_state" -Context 3,5
```

Confirmed:
- Lines 162–165: When `incremental_state` is provided, `prev_output_tokens = prev_output_tokens[:, -1:]` and positions are sliced to single token.
- Lines 186–201: Decoder layer iteratively calls each of the 8 layers with `incremental_state`.

---

## 3. Real Checkpoint Diagnostic Runtime Execution

### Activity 3.1: Creation and Execution of Deep Audit Script
Created diagnostic harness:
`C:\Users\GOURI PRIYA\.gemini\antigravity\brain\ee7f420f-1745-4f47-8d57-e6b97a73cad4\scratch\deep_audit_kv_cache.py`

Executed via Python interpreter:
```powershell
.venv\Scripts\python.exe "C:\Users\GOURI PRIYA\.gemini\antigravity\brain\ee7f420f-1745-4f47-8d57-e6b97a73cad4\scratch\deep_audit_kv_cache.py"
```

Diagnostic Log Highlights:
- Checkpoint loaded: 487 model parameters, all `.grad is None`.
- Target: `1L2Y.pdb` ($L=20$ residues, padded length 22).
- Incremental decoding steps 1, 2, 3 executed.
- Verified all 8 decoder layers contain 16 attention sublayer dictionaries.
- Verified runtime shapes:
  - Step 1: Self-Attn `(1, 8, 1, 64)`, Cross-Attn `(1, 8, 22, 64)`
  - Step 2: Self-Attn `(1, 8, 2, 64)`, Cross-Attn `(1, 8, 22, 64)`
  - Step 3: Self-Attn `(1, 8, 3, 64)`, Cross-Attn `(1, 8, 22, 64)`
- Memory pointer analysis:
  - Self-Attn key `data_ptr` changes: `4962599790592 -> 4963941978112 -> 4963939356672` (dynamic reallocation via `torch.cat`).
  - Cross-Attn key `data_ptr` invariant: `4962930720768 -> 4962930720768 -> 4962930720768` (buffer reused in-place).
- Metadata Safety:
  - Live tensors in metadata object: `False`.
  - Cache pointers unchanged after inspection: `True`.
  - Cache tensor values bitwise identical after inspection: `True`.
  - Session-owned cache deallocated on close: `True`.
  - Caller-owned cache retained after close: `True` (16 buffers intact).
- Autograd Connectivity:
  - Downstream scalar loss: `-8.6046`.
  - Self-Attn `prev_key` grad computed: `True`, shape `(1, 8, 2, 64)`, norm `0.003185`.
  - Self-Attn `prev_val` grad computed: `True`, shape `(1, 8, 2, 64)`, norm `0.111128`.
  - Cross-Attn `prev_key` grad computed: `True`, shape `(1, 8, 22, 64)`, norm `0.100266`.
  - Cross-Attn `prev_val` grad computed: `True`, shape `(1, 8, 22, 64)`, norm `0.114778`.
- Model Safety:
  - All 487 model parameters bitwise identical to initial weights: `True`.
  - All parameter `.grad` remain `None`: `True`.
  - Model eval mode preserved: `True`.
  - Mixed module mode restoration verified: `True`.

---

## 4. Documentation and Report Generation

### Activity 4.1: Report Generation
Generated comprehensive audit report:
[`docs/PHASE_4A_2B_1_KV_CACHE_SHAPE_AND_AUTOGRAD_AUDIT.md`](file:///D:/IPDP-2/docs/PHASE_4A_2B_1_KV_CACHE_SHAPE_AND_AUTOGRAD_AUDIT.md)

### Activity 4.2: Activity Log Generation
Generated execution activity log:
[`docs/PHASE_4A_2B_1_ACTIVITY_LOG.md`](file:///D:/IPDP-2/docs/PHASE_4A_2B_1_ACTIVITY_LOG.md)

---

## 5. Final Repository Protection Verification

Command executed:
```powershell
git status --short; git branch --show-current; git rev-parse HEAD
```

Output:
```text
 M dgif_guided_generation/__init__.py
 M dgif_guided_generation/property_predictors/__init__.py
 M sequence_generation/common/__init__.py
?? dgif_guided_generation/config.py
?? dgif_guided_generation/exceptions.py
?? dgif_guided_generation/guidance_session.py
?? dgif_guided_generation/models.py
?? dgif_guided_generation/objective_contracts.py
?? dgif_guided_generation/property_predictors/base.py
?? dgif_guided_generation/property_predictors/mock.py
?? dgif_guided_generation/property_predictors/solubility.py
?? dgif_guided_generation/property_predictors/thermostability.py
?? dgif_guided_generation/representation_extractor.py
?? docs/PHASE_3D_1_UNIFIED_ORCHESTRATOR_ARCHITECTURE_AUDIT.md
?? docs/PHASE_3D_2_COMMON_ADAPTER_INTERFACE.md
?? docs/PHASE_3D_3_UNIFIED_ORCHESTRATOR_IMPLEMENTATION.md
?? docs/PHASE_3D_4_CANDIDATE_AGGREGATION_AND_DEDUPLICATION.md
?? docs/PHASE_4A_2B_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2B_1_KV_CACHE_SHAPE_AND_AUTOGRAD_AUDIT.md
?? orchestration/
?? scripts/
?? sequence_generation/common/adapter_types.py
?? sequence_generation/common/base_adapter.py
?? sequence_generation/common/capabilities.py
?? sequence_generation/common/exceptions.py
?? sequence_generation/common/wrappers/
?? tests/dgif_guided_generation/
?? tests/orchestration/
?? tests/sequence_generation/common/
feature/esmif1-adapter
da428478be8eba1fa4070e43e169851736ee8b16
```

Confirmation:
- Initial and final commit HEAD: `da428478be8eba1fa4070e43e169851736ee8b16` (identical).
- Branch: `feature/esmif1-adapter` (identical).
- Zero source code or test files were modified.
- Zero commits or pushes performed.
