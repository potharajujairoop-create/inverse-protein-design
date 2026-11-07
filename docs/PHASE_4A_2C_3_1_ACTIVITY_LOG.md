# Phase 4A.2C.3.1 — Activity Log

## Timestamp: 2026-11-07T09:12:00+05:30 to 2026-11-07T09:17:00+05:30

### Environment
- **Workspace:** `D:\IPDP-2`
- **Branch:** `feature/esmif1-adapter`
- **Git HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **Python Version:** 3.13.14 (Virtual Environment `.venv`)
- **PyTorch Version:** 2.6.0+cpu

---

### Step 1: Pre-Execution State Recording
- Executed `git branch --show-current`, `git rev-parse HEAD`, `git status --short`.
- Recorded HEAD: `da428478be8eba1fa4070e43e169851736ee8b16` on `feature/esmif1-adapter`.
- Preserved existing modified and untracked files.

### Step 2: Reference Implementation & Fair-ESM Inspection
- Inspected official fair-esm `GVPTransformerModel.sample`:
  - Source path: `D:\IPDP-2\.venv\Lib\site-packages\esm\inverse_folding\gvp_transformer.py` (L270–L305).
  - Featurization: `CoordBatchConverter` featurizes `coords` $[L, 3, 3]$.
  - Initialization: `sampled_tokens` shape $[1, 1+L]$, position 0 set to `<cath>` (ID 3), remaining positions set to `<mask`> (ID 32).
  - Encoding: `encoder_out` executed once prior to autoregressive loop.
  - Slicing: `sampled_tokens[:, :i]` passed to decoder at step $i \in [1, L]$.
  - Cache advancement: `incremental_state` passed into `decoder()`.
- Inspected official DGIF reference implementation:
  - Source path: `C:\Users\GOURI PRIYA\AppData\Local\Temp\dgif_audit_repo\esm\inverse_folding\gvp_transformer.py` (L283–L391: `sample_PPLM`, L475–L580: `perturb_past`).
  - Audited step 1 initialization branch: `if incremental_state is not None and len(incremental_state) != 0: pert_incremental_state = perturb_past(...) else: pert_incremental_state = incremental_state`.
  - Confirmed step 1 bypasses perturbation because no past KV cache exists to perturb yet.
  - Confirmed step $i \ge 2$ calls `perturb_past` before guided token sampling.
  - Confirmed both reference and perturbed decoding states advance with the identical sampled token $y_i$.

### Step 3: Token Vocabulary & Canonical Constraints Analysis
- Executed Python script inspecting `esm.data.Alphabet.from_architecture('ESM-1b')`.
- Identified token IDs:
  - `<cls>`: 0
  - `<pad>`: 1
  - `<eos>`: 2
  - `<cath>` / `<unk>`: 3 (prepend token)
  - Canonical amino acids (20): contiguous range 4 to 23 (L, A, G, V, S, E, R, T, I, D, P, K, Q, N, F, Y, M, H, W, C).
  - Ambiguous & non-canonical: 24 to 30.
  - `<null_1>`: 31
  - `<mask`>: 32
- Designed logit masking strategy to set non-canonical tokens ($0..3, 24..32$) to $-\infty$ prior to sampling, ensuring strictly canonical output.

### Step 4: Dual Decoding Cache Verification
- Executed empirical multi-step incremental decoding test in Python with authentic 142M model.
- Verified:
  - Step 1: `ref_cache` and `pert_cache` initialize to shape `[1, 8, 1, 64]`.
  - Step 2: Both advance to shape `[1, 8, 2, 64]` with identical prefix and sampled tokens.
  - Clean separation: updating `pert_cache` via out-of-place perturbation does not alter `ref_cache` or cross-attention buffers.

### Step 5: Architecture Report Generation
- Created `docs/PHASE_4A_2C_3_1_GENERATION_ARCHITECTURE_AUDIT.md`.
- Created `docs/PHASE_4A_2C_3_1_ACTIVITY_LOG.md`.
- No source code or tests modified.
- No git commits or pushes made.
- Stopped in compliance with Section 17. Standing by for authorization of Phase 4A.2C.3.2.
