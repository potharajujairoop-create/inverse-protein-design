# Stage 2B – Step 7E-2B: NetSolP Upstream Contract Reconciliation and Adapter Hardening

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Milestone:** Stage 2B – Step 7E-2B (Reconciled in Step 7E-2B-1)  
**Final Status:** `DISCREPANCIES CORRECTED AND VERIFIED`  

---

## 1. Executive Summary

This milestone reconciles the IPDP-2 NetSolP adapter scaffold with the verified official NetSolP standalone implementation (`PredictionServer/predict.py`) and resolves three targeted discrepancies identified during review:
1. **Common Alphabet Requirement:** Upstream `PredictionServer/predict.py` loads `ESM12_alphabet.pkl` in both `get_preds()` (for ESM12, ESM1b, Both) and `get_preds_distilled()` (for Distilled). `ESM12_alphabet.pkl` is now enforced as a required common asset across all supported variants (`ESM12`, `ESM1b`, `Distilled`).
2. **Genuine CSV Parsing vs. Mock Isolation:** Genuine output parsing strictly enforces the upstream CSV columns (`sid`, `fasta`, `predicted_solubility`). Generic score aliases (`solubility`, `raw_score`) are rejected on genuine outputs and quarantined strictly to mock test doubles.
3. **Provenance Concurrency Safety:** Eliminated mutable per-prediction adapter state (`last_provenance`, `last_result`). Callers receive an immutable, thread-safe `NetSolPResult` binding the exact sequence SHA-256 and execution provenance directly to each individual result.
4. **Sequence Length Ceiling:** Enforces an explicit 1022-amino-acid upper ceiling (`MAX_SEQUENCE_LENGTH = 1022`). Sequences longer than 1022 residues are rejected upfront to prevent silent upstream truncation.
5. **Zero Genuine Inference Claimed:** Real inference has **NOT** been performed. The real runner remains strictly unavailable (`is_available = False`), and testing is conducted exclusively offline using mock test doubles.

---

## 2. Verified Upstream Input and Output Contract

Derived from `PredictionServer/predict.py`:

### Input Contract:
- **Format:** FASTA file.
- **Representation:** Canonical uppercase amino-acid sequence.
- **Sequence Length Bounds:** 1 to 1022 residues (sequences exceeding 1022 residues are rejected upfront to prevent silent truncation).
- **Tracking:** Preserves sequence length and input SHA-256 hash.

### Output Contract:
- **Format:** CSV file.
- **Relevant Columns:**
  - `sid`: Sequence identifier.
  - `fasta`: Amino-acid sequence string.
  - `predicted_solubility`: Continuous float output produced by applying a sigmoid activation function to the model ensemble.
  - `predicted_usability`: Optional auxiliary float output representing NESG usability classification.
- **Supported Prediction Modes:**
  - `S`: Solubility only.
  - `U`: Usability only.
  - `SU` (or `both`): Evaluates both solubility and usability.

---

## 3. Supported Model Variants and Required Assets

`checkpoint_resolver.py` maps the verified upstream file conventions:

| Variant | Common Assets | ONNX Ensemble / Model Assets |
|---|---|---|
| **`ESM12`** | `ESM12_alphabet.pkl` | `Solubility_ESM12_0_quantized.onnx`<br>`Solubility_ESM12_1_quantized.onnx`<br>`Solubility_ESM12_2_quantized.onnx`<br>`Solubility_ESM12_3_quantized.onnx`<br>`Solubility_ESM12_4_quantized.onnx` |
| **`ESM1b`** | `ESM12_alphabet.pkl` | `Solubility_ESM1b_0_quantized.onnx`<br>`Solubility_ESM1b_1_quantized.onnx`<br>`Solubility_ESM1b_2_quantized.onnx`<br>`Solubility_ESM1b_3_quantized.onnx`<br>`Solubility_ESM1b_4_quantized.onnx` |
| **`Distilled`** | `ESM12_alphabet.pkl` | `Solubility_ESM1b_distilled_quantized.onnx` |

### Hardening Features:
- Rejects missing directories and missing or empty (0-byte) files.
- Rejects missing `ESM12_alphabet.pkl` across all variants.
- Computes SHA-256 digests for all resolved assets.
- Detects and rejects directory traversal (`..`) via `Path.resolve()` and `Path.relative_to()`.
- Rejects symlinks that resolve outside the configured directory (`NetSolPDirectoryEscapeError`).
- Rejects paths located inside `.git`.
- Never downloads weights automatically or bundles binary files into Git.

---

## 4. Score Interpretation and Range Contract

- **Range:** Continuous values within `[0.0, 1.0]` (both 0.0 and 1.0 are valid boundary values).
- **Polarity:** `higher_is_better = True` (higher score reflects higher predicted propensity for soluble expression in *E. coli*).
- **Units:** `dimensionless`.
- **Interpretation:** Computational propensity score; **not** an experimental solubility measurement, concentration (mg/mL), or percentage.
- **Thresholds:** Universal binary cutoffs (e.g., 0.5 or 0.7) are strictly **not** hardcoded into the adapter.

---

## 5. Sequence-Length Policy and Safeguards

- **Upstream Behavior:** The upstream ESM backbone silently truncates sequences exceeding 1022 amino acids.
- **IPDP-2 Policy:** Silent truncation is strictly prohibited. Sequences of length 1–1022 are accepted. Sequences exceeding 1022 residues raise `NetSolPSequenceLengthError` before runner invocation, resulting in a structured failed prediction.
- **Short Sequences:** Sequences of length $L=20$ (e.g. Trp-cage `1L2Y`) proceed cleanly through sequence validation without artificial barriers.
- **Sequence Matching:** The adapter validates returned sequence text and hash against input sequence text and SHA-256 to prevent result transposition.

---

## 6. Genuine CSV Parsing vs. Mock Isolation

The function `parse_upstream_prediction_output(raw_result, submitted_sequence, allow_mock_aliases)` isolates genuine parsing from mock test doubles:
- **Genuine Execution (`allow_mock_aliases = False`):**
  - Requires `fasta` (or `sequence`) matching `submitted_sequence`.
  - Requires exact field `predicted_solubility`.
  - Rejects generic aliases (`solubility`, `raw_score`) with `NetSolPResultValidationError`.
  - Rejects missing sequence mapping with `NetSolPSequenceMismatchError`.
- **Mock Execution (`allow_mock_aliases = True`):**
  - Permits legacy mock aliases while explicitly flagging `is_mock = True` and `runner_type = "mock"`.
  - Mock scores are never represented as genuine NetSolP outputs.

---

## 7. Provenance Concurrency Safety

- **Stateless Adapter:** Removed mutable instance properties (`last_provenance`, `last_result`) from `NetSolPAdapter`.
- **Immutable Result Object:** `adapter.predict_with_provenance(sequence)` returns `NetSolPResult`:
  ```python
  @dataclass(frozen=True)
  class NetSolPResult:
      score_result: PropertyScoreResult
      provenance: NetSolPProvenance
      auxiliary_usability: Optional[float] = None
  ```
- **Concurrency Isolation:** Every prediction produces a distinct, immutable `NetSolPResult` holding its own `NetSolPProvenance` bound directly to the input sequence hash. Concurrent or interleaved predictions cannot corrupt or overwrite provenance.

---

## 8. CPU Support and Platform Compatibility

- **CPU Feasibility:** ONNX Runtime CPU and PyTorch CPU natively support x86_64 inference.
- **Unverified Platforms:** Native Windows 11 CPU inference has not yet been experimentally verified with real weights.
- **Python Guard:** NetSolP was developed for Python 3.8–3.11. Engine invocation under Python 3.13 is blocked by default (`NetSolPEnvironmentError`), while importing `property_prediction.solubility` remains safe on Python 3.13.

---

## 9. Licensing Evidence

Official terms verified from DTU Health Tech portal (`services.healthtech.dtu.dk`):
- **Source Code:** Released under the **BSD 3-Clause License**.
- **Trained Model Weights:** Distributed under the **BSD 3-Clause License** alongside source code.
- **Backbone Weights:** Meta AI's ESM-1b / ESM-12 backbones are licensed under the **MIT License**.
- **Commercial Compatibility:** Both licenses permit commercial and non-commercial utilization provided copyright notices and license texts are retained.

---

## 10. Test Execution and Results

Executed test suites using `$env:PYTHONPATH="."`:

1. **NetSolP Test Suite (`tests/property_prediction/test_netsolp_adapter.py`):**
   - 39 test cases covering contract bounds, sequence length ceiling, genuine vs mock parsing, common alphabet resolution, traversal/escaping, provenance concurrency isolation, and runner guards.
   - **Result:** `38 passed, 1 skipped in 1.20s (Exit code 0)`.
   - *Skipped test:* `test_resolver_symlink_escape_rejection` appropriately skipped due to Windows non-admin symlink restrictions.
2. **Full Property Prediction Regression Suite (`tests/property_prediction/`):**
   - 101 test cases covering base predictor, mock predictor, schemas, TmProt batch workflows, and NetSolP adapter.
   - **Result:** `100 passed, 1 skipped in 1.28s (Exit code 0)`. Zero regressions.

---

## 11. Statement on Inference Execution

> **EXPLICIT CONFIRMATION:** No genuine NetSolP inference was performed in this milestone. No model weights or datasets were downloaded. All tests utilized synthetic inputs, temporary local files, and explicit mock runners (`MockNetSolPRunner`). Real inference remains gated behind `NetSolPRunnerUnavailableError`.

---

## 12. Remaining Work Before Genuine CPU Inference

1. Download official ONNX models and `ESM12_alphabet.pkl` to an external directory outside the Git repository.
2. Validate file SHA-256 digests against official DTU release hashes.
3. Configure an isolated Python 3.10/3.11 virtual environment with `torch` (CPU) and `onnxruntime` (CPU).
4. Implement the concrete CLI/Python runner connecting `predict.py` to the adapter boundary.
5. Benchmark CPU inference latency and memory on candidate protein sequences.
