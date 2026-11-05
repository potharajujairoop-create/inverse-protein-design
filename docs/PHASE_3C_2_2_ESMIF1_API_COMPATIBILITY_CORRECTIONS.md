# Phase 3C.2.2 – ESM-IF1 Official API Compatibility Corrections Report

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Base Branch:** `feature/proteinmpnn-adapter`  
**Date:** November 2026  
**Status:** Official API Compatibility Corrections Complete  

---

## 1. Summary of Corrections

Phase 3C.2.1 established the modular scaffold for the ESM-IF1 adapter. In this Phase 3C.2.2, a rigorous source-level verification against the official `v2.0.0` release of `facebookresearch/esm` identified and corrected several critical assumptions:

1. **Official Release Pinning:** Identified and recorded the immutable Git commit SHA corresponding to release tag `v2.0.0`: peeled commit `0b59d87ebef95948c735b1f7aad463dc6dfa991b` (tag object `87d45333963df5923f29fe23a9a15cbcb6c9c71a`).
2. **Public Sampling API Contract:** Corrected the adapter's invocation of `model.sample()`. Rather than prematurely wrapping coordinates in PyTorch tensors or forcing device movement before invocation, the adapter now supplies coordinates as a NumPy array / list-like structure of shape `[L, 3, 3]` ($N, C_\alpha, C$), matching the exact public signature and internal `CoordBatchConverter` expectations.
3. **Coordinate Masking Explanation:** Replaced the inaccurate claim that infinite coordinates naturally sort after finite neighbors with the verified multi-stage official mechanism: terminal BOS/EOS padding with $\infty$, batch padding with `NaN`, identification via `coord_mask = torch.isfinite()`, and explicit masking in structural graph message-passing edges.
4. **Dynamic Official Alphabet Integration:** Replaced the hard-coded 33-token tuple with dynamic alphabet retention via `ESMIF1ModelBundle` returned by the model loader, while maintaining `CANONICAL_AMINO_ACIDS = tuple("ACDEFGHIKLMNPQRSTVWY")` strictly as a biological candidate output validation whitelist.
5. **Lazy Official Model-Loader Integration:** Implemented lazy import of `esm.pretrained.load_model_and_alphabet_local(path)` with dependency injection hooks for unit testing, verified device mapping, and clear error reporting when `fair-esm` is absent.
6. **Scoring Semantics & Defensive Boundary Policy:** Formalized the distinction between full-sequence likelihood and coordinate-conditioned likelihood, explicitly documenting the adapter's defensive boundary policy: returning `ll_withcoord = -inf` when all residues are masked to prevent an unhandled division-by-zero (`NaN`) in official code.
7. **Regression Test Suite Expansion:** Expanded the test suite from 32 to 40 ESM-IF1 tests (129 project-wide tests, all passing).

---

## 2. Official Source Repository and Revision Pinning

- **Repository URL:** [https://github.com/facebookresearch/esm](https://github.com/facebookresearch/esm)
- **Official Release Tag:** `v2.0.0`
- **Tag Object SHA:** `87d45333963df5923f29fe23a9a15cbcb6c9c71a` (`refs/tags/v2.0.0`)
- **Peeled Immutable Commit SHA:** `0b59d87ebef95948c735b1f7aad463dc6dfa991b` (`refs/tags/v2.0.0^{}`)
- **Inspection Date:** November 2026
- **Source Inspection Authority:** Verified via `git ls-remote https://github.com/facebookresearch/esm.git refs/tags/v2.0.0*`.
- **Inspected Core Source Files:**
  - `esm/pretrained.py`
  - `esm/inverse_folding/gvp_transformer.py`
  - `esm/inverse_folding/util.py`
  - `esm/inverse_folding/gvp_modules.py`
  - `esm/inverse_folding/transformer_decoder.py`
  - `examples/inverse_folding/sample_sequences.py`
  - `examples/inverse_folding/score_log_likelihoods.py`

---

## 3. Public Sampling API Contract Correction

### 3.1 Official Method Signature
In `esm/inverse_folding/gvp_transformer.py`:
```python
def sample(self, coords, partial_seq=None, temperature=1.0, confidence=None) -> str:
```

### 3.2 Coordinate Representation and Ingestion
- **Expected Coordinate Shape:** `[L, 3, 3]`, atom order $N, C_\alpha, C$.
- **Coordinate Type:** List of floats or NumPy ndarray (`np.ndarray[float32]`).
- **Internal Conversion:** Inside `model.sample()`, the model creates a `CoordBatchConverter` instance, which executes:
  ```python
  coords = [F.pad(torch.tensor(cd), (0, 0, 0, 0, 1, 1), value=np.inf) for cd, _ in coords_and_confidence]
  ```
  `CoordBatchConverter` handles PyTorch tensor creation and padding internally.
- **Adapter Correction:** `sequence_generation/esmif1/inference.py` no longer wraps coordinates in a PyTorch tensor prior to calling `model.sample()`. It passes `coords_arr` (`np.ndarray` of shape `[L, 3, 3]`, dtype `float32`) directly to `model.sample(coords_arr, temperature=...)`.

### 3.3 Return Contract and Protections
- **Return Type:** String of amino acid single-letter codes matching target length $L$.
- **Protections:** All sampling calls in `ESMIF1InferenceEngine` are guarded by:
  - `model.eval()`
  - `with torch.no_grad():`
  - Canonical 20-amino-acid biological validation against `CANONICAL_AMINO_ACIDS`.

---

## 4. Coordinate Masking and Processing Flow

### 4.1 Detailed Official Multi-Stage Mechanism
The previous claim that "residues with infinite coordinates naturally sort after finite neighbors" was incomplete. The actual verified path through `esm/inverse_folding/` operates across 4 stages:

1. **Batch Preparation (`CoordBatchConverter` in `esm/inverse_folding/util.py`):**
   - Residues at sequence boundaries (BOS and EOS) are padded with $\infty$: `F.pad(torch.tensor(cd), (0, 0, 0, 0, 1, 1), value=np.inf)`.
   - Batch padding (padding shorter sequences to batch length) uses `NaN`: `collate_dense_tensors(coords, pad_v=np.nan)`.
   - `padding_mask = torch.isnan(coords[:, :, 0, 0])` flags padding positions.
   - `coord_mask = torch.isfinite(coords.sum(-2).sum(-1))` identifies residues where all backbone coordinates are finite. Residues with $\infty$ evaluate to `coord_mask == False`.
   - Structural confidence is zeroed/masked: `confidence = confidence * coord_mask + (-1.) * padding_mask`.
2. **Encoder Normalization (`gvp_transformer.py` / `util.py`):**
   - In `nan_to_num(ts, val=0.0)`, non-finite values (`~torch.isfinite(ts)`) in normalized feature tensors are replaced with `0.0` using `torch.where` to prevent gradient corruption and arithmetic failure.
3. **Spatial Graph Construction (`gvp_transformer.py`):**
   - $C_\alpha$ positions $X_\text{ca} = \text{coords}[:, :, 1]$ define the spatial coordinates.
   - Residues where `coord_mask` is False are explicitly excluded from message-passing edges in `get_edge_features()`.
   - The Transformer decoder autoregressively generates sequence tokens at masked positions conditioned purely on sequence context and unmasked structural regions.

### 4.2 Adapter Policy Hierarchy
The adapter enforces three distinct input categories:
1. **Intentionally Masked Residue:** Completely missing residues (all 3 atoms None) are set to `[inf, inf, inf]` across all 3 atoms when `enable_span_masking=True`. If span masking is disabled, `InputConversionError` is raised.
2. **Malformed Residue:** Residues containing `NaN` or incomplete atoms (e.g. $C_\alpha$ present, but $N$ or $C$ missing) are strictly rejected with `InputConversionError` and never zero-filled.
3. **All Residues Masked (Boundary Condition):** If 100% of residues are missing and span masking is enabled:
   - Input converter sets all coordinates to `inf` and `coord_mask` to all False.
   - Sampling generates unconstrained sequences conditioned on sequence priors.
   - Scoring returns `ll_withcoord = -inf` under the adapter's defensive boundary policy.

---

## 5. Official Alphabet Integration

- **Decoupling from Hardcoded Alphabet:** The adapter no longer maintains an independent, hard-coded 33-token alphabet as the sole authority.
- **Dynamic Model Bundle:** The loader returns `ESMIF1ModelBundle`, which stores the official `alphabet` returned by `load_model_and_alphabet_local()`.
- **Mock Alphabet:** A lightweight `MockESMAlphabet` (33 tokens matching Fairseq ESM vocabulary: `<pad>`, `<unk>`, canonical AAs, `<eos>`, etc.) is provided strictly for offline unit testing without dependencies.
- **Biological Whitelist:** `CANONICAL_AMINO_ACIDS = tuple("ACDEFGHIKLMNPQRSTVWY")` is maintained purely as an output candidate sequence validation rule.

---

## 6. Official Model-Loader Integration

In `sequence_generation/esmif1/model_loader.py`:
- **Lazy Import:** Imports `esm.pretrained` only when `load_model` is invoked with `use_mock=False`.
- **Loading Function:** Calls `esm.pretrained.load_model_and_alphabet_local(cfg.checkpoint_path)`.
- **Dependency Injection Hook:** Supports an optional `loader_fn` argument allowing unit tests to verify loader wiring without installing `fair-esm` or downloading weights.
- **Eval Mode Enforcement:** Automatically calls `model.eval()`.
- **Strict Device Validation:** Validates `cpu` or `cuda`. If CUDA is requested on a non-CUDA host, raises `ModelLoadingError` ("Silent fallback to CPU is strictly prohibited").
- **Missing Dependency Handling:** If `fair-esm` is absent when attempting to load a real checkpoint, raises `ModelLoadingError` with an informative message.

---

## 7. Device Handling Findings: CPU vs. CUDA

1. **CPU Execution:**
   - Model loaded on CPU: `model.to(torch.device("cpu"))`.
   - `model.sample(coords_arr)` accepts NumPy coordinates on CPU; `CoordBatchConverter` processes them on CPU without device mismatch.
2. **CUDA Execution & Known Public Sampling Limitation:**
   - Model loaded on CUDA: `model.cuda()`.
   - In the official `v2.0.0` source of `gvp_transformer.py`, if `CoordBatchConverter` is instantiated inside `model.sample` without explicitly passing `device=device`, tensor creation default remains CPU.
   - Attempting to pass CPU tensors into CUDA model layers triggers: `RuntimeError: Expected all tensors to be on the same device, but found at least two devices, cuda:0 and cpu!`.
   - **Source-Supported Solution:** In Phase 3C.4 (when GPU execution is enabled), explicit device placement via `batch_converter(batch, device=device)` or wrapping `coords` with explicit device placement must be used. For CPU execution in Phase 3C.2.2 and Phase 3C.3, CPU execution is completely unaffected.

---

## 8. Scoring Semantics & Defensive Boundary Policy

### 8.1 Official Scoring Function
In `esm/inverse_folding/util.py`:
```python
def score_sequence(model, alphabet, coords, seq):
    loss, target_padding_mask = get_sequence_loss(model, alphabet, coords, seq)
    ll_fullseq = -np.sum(loss * ~target_padding_mask) / np.sum(~target_padding_mask)
    coord_mask = np.all(np.isfinite(coords), axis=(-1, -2))
    ll_withcoord = -np.sum(loss * coord_mask) / np.sum(coord_mask)
    return ll_fullseq, ll_withcoord
```

### 8.2 Metric Definitions
- **`ll_fullseq`:** Average conditional log-likelihood across all $L$ non-padding sequence tokens.
- **`ll_withcoord`:** Average conditional log-likelihood strictly across positions with finite backbone coordinates ($N_{\text{valid}}$).
- **Perplexity:** $\text{PPL} = \exp(-\mathcal{L})$.

### 8.3 Defensive Boundary Policy
When an entire structure lacks coordinates ($N_{\text{valid}} = 0$):
- **Official Behavior:** `np.sum(coord_mask) == 0`. The expression `-np.sum(loss * coord_mask) / 0` executes scalar divide-by-zero, emitting a `RuntimeWarning` and producing `NaN`.
- **Adapter Boundary Policy:** `ESMIF1Scoring.calculate_log_likelihoods` and `ESMIF1Scoring.score_sequence_official` detect $N_{\text{valid}} = 0$ and return `ll_withcoord = float("-inf")`, allowing the primary candidate score to fall back cleanly to `ll_fullseq` without emitting `NaN`.

---

## 9. Files Modified

| File | Status | Description of Changes |
|---|---|---|
| `sequence_generation/esmif1/models.py` | Modified | Added `CANONICAL_AMINO_ACIDS`, `MockESMAlphabet`, `ESMIF1ModelBundle` |
| `sequence_generation/esmif1/model_loader.py` | Modified | Implemented lazy official loader with `loader_fn` injection and `ESMIF1ModelBundle` |
| `sequence_generation/esmif1/inference.py` | Modified | Updated sampling call to pass `np.ndarray` coordinates; bundle support |
| `sequence_generation/esmif1/scoring.py` | Modified | Added `score_sequence_official()`, documented defensive boundary policy |
| `sequence_generation/esmif1/adapter.py` | Modified | Updated to use `ESMIF1ModelBundle` and array-based coordinates |
| `sequence_generation/esmif1/README.md` | Modified | Pinned `v2.0.0` commit SHA, updated API contracts and compatibility table |
| `tests/sequence_generation/esmif1/test_model_loader.py` | Modified | Added tests for lazy loader, injection, bundle unpacking, missing ESM error |
| `tests/sequence_generation/esmif1/test_inference.py` | Modified | Added test verifying `np.ndarray [L, 3, 3]` passed to `sample()` |
| `tests/sequence_generation/esmif1/test_scoring.py` | Modified | Added tests for `score_sequence_official()` and defensive boundary policy |
| `tests/sequence_generation/esmif1/test_input_converter.py` | Modified | Added tests for multiple masked residues and 100% all-masked residues |
| `docs/PHASE_3C_2_2_ESMIF1_API_COMPATIBILITY_CORRECTIONS.md` | Created | Comprehensive Phase 3C.2.2 verification report (this document) |

---

## 10. Automated Test Results and Verification

All tests were executed using pytest:

| Test Suite | Command | Passed | Failed | Skipped | Test Type |
|---|---|:---:|:---:|:---:|---|
| **ESM-IF1 Adapter** | `python -m pytest tests/sequence_generation/esmif1 -v` | **40** | 0 | 0 | Unit & Contract Tests (Mocked) |
| **Phase 2 Input Processing** | `python -m pytest tests/input_processing -v` | **32** | 0 | 0 | Unit & Integration Tests |
| **ProteinSolver Adapter** | `python -m pytest tests/sequence_generation/proteinsolver -v` | **19** | 0 | 0 | Real Model CPU Inference |
| **ProteinMPNN Adapter** | `python -m pytest tests/sequence_generation/proteinmpnn -v` | **38** | 0 | 0 | Real Model CPU Inference |
| **Full Regression Suite** | `python -m pytest` | **129** | 0 | 0 | Full Project Regression |

*Note: 2 third-party warnings were emitted during PyTorch JIT compilation in torch_geometric for ProteinSolver, consistent with previous phases.*

---

## 11. Mocked vs. Real Verification Distinction

- **Verified from Official Source:**
  - Pinned commit SHA `0b59d87ebef95948c735b1f7aad463dc6dfa991b` for `v2.0.0`.
  - Public method signature `sample(coords, partial_seq=None, temperature=1.0, confidence=None)`.
  - `CoordBatchConverter` coordinate padding with $\infty$ and batch padding with `NaN`.
  - Multi-stage coordinate masking via `torch.isfinite()`.
  - Division by zero in official `score_sequence` when all coordinates are masked.
- **Verified by Local Tests (Mocked / Contracts):**
  - Passing `np.ndarray` of shape `[L, 3, 3]` to `sample()`.
  - `model.eval()` and `torch.no_grad()` enforcement during sampling.
  - Multi-residue and all-residue coordinate masking.
  - Model bundle unpacking and alphabet retention.
  - Defensive boundary policy in scoring returning `-inf`.
  - Lazy loader dependency error and device validation.
- **Tested with Real Checkpoint Weights:**
  - ProteinSolver (19 tests) — Real CPU inference verified.
  - ProteinMPNN (38 tests) — Real CPU inference verified.
- **Deferred to Phase 3C.3 (Pending Checkpoint Download):**
  - Real ESM-IF1 checkpoint retrieval (~1.7 GB).
  - Real neural network inference and scoring with real weights.

---

## 12. Remaining Risks and Limitations

1. **Dependency Installation:** The official ESM package (`fair-esm`) is not installed in the current environment. Pretrained checkpoint loading will require installing `fair-esm` or vendoring the official inverse-folding source in Phase 3C.3.
2. **Checkpoint Download:** The 1.7 GB file `esm_if1_gvp4_t16_142M_UR50.pt` remains undownloaded.
3. **GPU Device Handling:** The known CUDA device placement nuance in `CoordBatchConverter` within `model.sample()` must be verified on hardware during GPU enablement.

---

## 13. Scope Confirmations

1. **No Checkpoint Downloaded:** Confirmed. No checkpoint files (`.pt`) were downloaded.
2. **No Dependencies Installed:** Confirmed. Current Python 3.13 environment was not altered.
3. **No GPU Scripts Created:** Confirmed. No GPU workload or remote mentor scripts were executed.
4. **No Unrelated Modules Modified:** Confirmed. Phase 2, ProteinSolver, and ProteinMPNN remain unmodified.
5. **Git Branch Safety:** Confirmed. Branch remains `feature/esmif1-adapter`. No commits, merges, or pushes were performed.

---

## 14. Recommendation for Next Phase

The ESM-IF1 adapter API contracts and masking explanations have been fully corrected and aligned with `v2.0.0` of the official Facebook Research ESM repository. The project is ready to proceed to **Phase 3C.3: Official Checkpoint Retrieval and Real CPU Inference Execution** upon explicit user authorization.
