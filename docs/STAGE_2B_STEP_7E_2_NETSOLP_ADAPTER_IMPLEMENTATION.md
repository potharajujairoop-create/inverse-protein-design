# Stage 2B – Step 7E-2: NetSolP Adapter Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Milestone:** Stage 2B – Step 7E-2  
**Status:** `SCAFFOLD IMPLEMENTED — REAL INFERENCE NOT AVAILABLE`  

---

## 1. Executive Summary & Objective

In accordance with the evidence audit established in Step 7E-1B, an isolated, testable adapter scaffold and execution boundary for **NetSolP-1.0** has been implemented for the IPDP-2 inverse protein design platform.

NetSolP provides a computational estimate of soluble expression propensity in *Escherichia coli*. It is **not** an experimental solubility measurement, thermostability predictor, or fine-grained mutation-ranking tool.

Because the genuine NetSolP source package, entry points, and model weights are **not** present locally, this milestone strictly avoids inventing upstream Python APIs, command-line arguments, output column names, or checkpoint filenames. Real inference is disabled by default via an explicit `NetSolPRunnerUnavailableError`. Full testability and interface adherence are validated using a strictly isolated mock test double.

---

## 2. Implemented Architecture & Module Layout

The implementation is quarantined in the new `property_prediction/solubility/` package, completely independent of existing thermostability modules and core schemas:

```text
property_prediction/
└── solubility/
    ├── __init__.py                  # Package exports and public symbols
    ├── netsolp_adapter.py           # NetSolPAdapter implementing BasePropertyPredictor
    ├── netsolp_config.py            # NetSolPConfig and Python compatibility policies
    ├── netsolp_runner.py            # BaseNetSolPRunner, NetSolPRealRunner, MockNetSolPRunner
    ├── checkpoint_resolver.py       # Checkpoint validation and SHA-256 calculation
    ├── provenance.py                # NetSolPProvenance tracking
    └── exceptions.py                # Custom exception hierarchy
```

### File Manifest:
- **Files Created:**
  1. `property_prediction/solubility/exceptions.py`
  2. `property_prediction/solubility/netsolp_config.py`
  3. `property_prediction/solubility/checkpoint_resolver.py`
  4. `property_prediction/solubility/provenance.py`
  5. `property_prediction/solubility/netsolp_runner.py`
  6. `property_prediction/solubility/netsolp_adapter.py`
  7. `tests/property_prediction/test_netsolp_adapter.py`
  8. `docs/STAGE_2B_STEP_7E_2_NETSOLP_ADAPTER_IMPLEMENTATION.md`
- **Files Modified:**
  1. `property_prediction/solubility/__init__.py` (Updated from 1-line placeholder to export package symbols)
- **Unmodified Core Files (Strictly Preserved):**
  - `property_prediction/base.py` (Unchanged)
  - `backend/schemas/property.py` (Unchanged)
  - `property_prediction/thermostability/*` (Unchanged)

---

## 3. Actual Interface Compatibility

`NetSolPAdapter` inherits directly from `BasePropertyPredictor` (`property_prediction/base.py`) without modifying the base contract:

| Interface Property / Method | Implementation Value | Scientific & System Justification |
|---|---|---|
| `predictor_name` | `"NetSolP"` | Canonical identifier for the solubility predictor. |
| `predictor_version` | `"1.0.0-scaffold"` | Semantic version indicating scaffold state prior to upstream integration. |
| `prediction_type` | `"solubility"` | Matches existing `PredictionType = Literal["thermostability", "solubility", "melting_temperature"]`. |
| `method_category` | `"computational_ml"` | Matches existing `MethodCategory = Literal["computational_ml", "computational_heuristic"]`. |
| `higher_is_better` | `True` | Higher score indicates greater predicted propensity for soluble expression in *E. coli*. |
| `units` | `"dimensionless"` | Continuous probability-like score scale. |
| `is_mock` | Dynamic (`False` for real scaffold; `True` for mock runner) | Accurately identifies synthetic test doubles. |
| `score_interpretation` | Descriptive human-readable string | Explicitly denotes continuous $[0.0, 1.0]$ computational estimate in *E. coli*. |
| `validate_sequence()` | Inherited from base | Rejects empty strings, whitespace, and non-canonical amino acids (`ACDEFGHIKLMNPQRSTVWY`). |
| `_predict_single()` | Subclass hook | Invokes runner, validates finite $[0.0, 1.0]$ bounds, preserves raw unrounded precision, constructs `PropertyScoreResult`. |

---

## 4. Runner Boundary & Availability Status

The runner boundary abstracts the external NetSolP execution mechanism:
- **`BaseNetSolPRunner`:** Abstract class defining `predict(sequence: str) -> Dict[str, Any]` and `is_available: bool`.
- **`NetSolPRealRunner`:**
  - `is_available` returns `False`.
  - Calling `predict()` immediately raises `NetSolPRunnerUnavailableError`.
  - Prevents fabricated or accidental production inference while the upstream interface is unverified.
- **`MockNetSolPRunner`:**
  - Test double supporting injected scores, auxiliary usability scores, simulated failures, non-finite values, and out-of-range scores for unit testing.

---

## 5. Checkpoint Configuration Requirements

Asset verification is isolated within `checkpoint_resolver.py`:
- Requires an explicit `checkpoint_dir` path (never defaults to silent network downloads).
- Validates directory existence and rejects paths within Git directories (`.git`).
- Supports configurable required assets (`expected_assets: Optional[List[str]]`) rather than hardcoding unverified filenames.
- Rejects missing assets or empty (0-byte) files via `NetSolPCheckpointError`.
- Computes SHA-256 digests on resolved files to guarantee asset integrity and provenance tracking.
- Prohibits placing binary checkpoints inside Git-tracked directories.

---

## 6. Python Environment Safeguards

In accordance with Step 7E-1B findings:
- **Provisional Policy:** NetSolP upstream dependencies (`fair-esm`, PyTorch CPU extensions) were developed for Python 3.8–3.11.
- **Python 3.13 Rejection:** Execution under Python 3.13 is blocked by default via `NetSolPEnvironmentError`.
- **Import Safety:** Importing `property_prediction.solubility` or instantiating classes on Python 3.13 succeeds without crash. The check is enforced at execution time.
- **Bypass Mechanism:** Configurable via `allow_unverified_python=True` in `NetSolPConfig` for future experimental testing.

---

## 7. Scientific Safeguards & Output Semantics

1. **Continuous Raw Score:** Predictions are preserved with native floating-point precision without rounding or truncation.
2. **Bounds Enforcement:** Non-finite values (`NaN`, `+Inf`, `-Inf`) and out-of-range values ($< 0.0$ or $> 1.0$) are strictly rejected with `NetSolPResultValidationError`.
3. **Usability Deferred:** The auxiliary "usability" score is **not** converted into solubility or mapped into `raw_score`. It is preserved only in auxiliary metadata, pending future core schema evolution.
4. **No Biological Cutoffs:** No universal $0.5$ or $0.7$ thresholds are hardcoded.
5. **No Mutation Superiority Claims:** Scores are not represented as fine-grained $\Delta\Delta G$ or single-point mutation predictors.
6. **No Arbitrary Sequence Bounds:** No artificial minimum length filter (such as $L \ge 50$) is imposed in software. Candidates of length $L=20$ (e.g. Trp-cage) are accepted by sequence validation, while noting that specific 20-aa validation remains unverified in literature.

---

## 8. Provenance Fields

`NetSolPProvenance` records a comprehensive audit trail:
- `predictor_name`: `"NetSolP"`
- `predictor_version`: `"1.0.0-scaffold"`
- `model_variant`: `"ESM1b"` (or `"ESM12"`)
- `checkpoint_filenames`: List of resolved asset names
- `checkpoint_sha256`: Dict mapping asset name to hex digest
- `esm_backbone_identity`: `"esm1b_t33_650M_UR50S"` or `"esm12_t12_85M_UR50S"`
- `execution_device`: `"cpu"`
- `python_version`: Current runtime Python version string
- `timestamp_utc`: ISO 8601 UTC timestamp
- `sequence_sha256`: SHA-256 of canonical input sequence
- `runner_version`: `"scaffold-unverified-upstream"`
- `runner_type`: `"mock"` or `"real"`
- `metadata`: Auxiliary tracking including deferred usability scores

---

## 9. Verification & Test Results

The unit test suite `tests/property_prediction/test_netsolp_adapter.py` exercises 17 comprehensive test cases:

```
tests/property_prediction/test_netsolp_adapter.py::test_1_adapter_initialization PASSED
tests/property_prediction/test_netsolp_adapter.py::test_2_valid_canonical_sequence PASSED
tests/property_prediction/test_netsolp_adapter.py::test_3_invalid_amino_acid_characters PASSED
tests/property_prediction/test_netsolp_adapter.py::test_4_empty_sequence PASSED
tests/property_prediction/test_netsolp_adapter.py::test_5_mocked_successful_prediction PASSED
tests/property_prediction/test_netsolp_adapter.py::test_6_raw_score_preservation_without_rounding PASSED
tests/property_prediction/test_netsolp_adapter.py::test_7_nan_and_infinity_rejection PASSED
tests/property_prediction/test_netsolp_adapter.py::test_8_out_of_range_score_rejection PASSED
tests/property_prediction/test_netsolp_adapter.py::test_9_missing_checkpoint_directory PASSED
tests/property_prediction/test_netsolp_adapter.py::test_10_missing_checkpoint_files PASSED
tests/property_prediction/test_netsolp_adapter.py::test_11_checkpoint_hash_calculation PASSED
tests/property_prediction/test_netsolp_adapter.py::test_12_missing_runner PASSED
tests/property_prediction/test_netsolp_adapter.py::test_13_python_313_execution_guard PASSED
tests/property_prediction/test_netsolp_adapter.py::test_14_unknown_model_variant PASSED
tests/property_prediction/test_netsolp_adapter.py::test_15_provenance_preservation PASSED
tests/property_prediction/test_netsolp_adapter.py::test_16_no_accidental_conversion_of_usability_into_solubility PASSED
tests/property_prediction/test_netsolp_adapter.py::test_17_no_inference_claim_when_real_runner_is_unavailable PASSED
```

### Full Property Prediction Suite:
- Total tests executed across `tests/property_prediction/`: **79 passed in 1.09s**.
- Zero regressions in existing base, mock, schema, or TmProt batch tests.

---

## 10. Known Limitations & Steps for Real Inference

### Known Limitations:
1. **Real Inference Unavailable:** The genuine upstream source distribution and weights have not been acquired or inspected in IPDP-2. Real inference is intentionally gated.
2. **CPU / Windows Execution Unverified:** Although technically plausible via ONNX Runtime and PyTorch CPU, NetSolP has not yet been executed on Windows 11 with real weights.
3. **Weight Licensing Status:** The DTU Health Tech portal licenses source code under BSD 3-Clause but does not explicitly document licensing terms for binary model weights.
4. **20-aa Scientific Validity:** Performance on mini-proteins ($L=20$) is an extrapolation of language-model representations, not an empirically validated benchmark in literature.

### Exact Steps Needed Before Enabling Real Inference:
1. Perform authorized inspection of the official upstream repository (`tvinet/NetSolP-1.0`).
2. Verify exact CLI arguments, Python imports, and checkpoint file naming conventions.
3. Provision official model weights into an external (non-Git) directory and record SHA-256 hashes.
4. Execute validation benchmarks in a pinned Python 3.10/3.11 environment on Windows 11.
5. Replace `NetSolPRealRunner` scaffold with verified upstream invocation logic.
