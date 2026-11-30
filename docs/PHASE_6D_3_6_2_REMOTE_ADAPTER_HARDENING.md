# Phase 6D.3.6.2 — Remote Adapter Scientific Safety and Network Hardening Report

## Executive Summary

Phase 6D.3.6.2 implements targeted scientific-safety and network-hardening corrections identified during the Phase 6D.3.6.1 audit of the Remote Structure Prediction Adapter (`RemoteStructurePredictionAdapter`).

These hardening measures protect the IPDP-2 inverse protein design platform against:
1. **Provenance Self-Promotion:** Untrusted external prediction services illegitimately claiming `adapter_verified` or `user_declared` confidence provenance tiers.
2. **Numerical & Dimensional Corruption:** Non-finite (`NaN`, `+Inf`, `-Inf`), negative distance errors, or dimension-mismatched Predicted Aligned Error (PAE) matrices corrupting downstream residue mapping.
3. **Unbounded Chunked Transfer:** Denial-of-service / out-of-memory exploits via chunked HTTP transfer encoding (`Transfer-Encoding: chunked`) bypassing pre-flight `Content-Length` checks.

All changes strictly adhere to zero external network egress, zero GPU deployment, zero weight downloading, and permanent exclusion of RaSP.

---

## 1. Fix 1 — Confidence Provenance Self-Promotion Hardening

### Vulnerability Analysis
In Phase 6D.3.6, the remote adapter parsed the server's `confidence_metadata.confidence_provenance` directly into `ConfidenceMetadata`. An untrusted third-party server could declare itself `adapter_verified`, falsely promoting unverified predictions to the highest confidence tier without operator verification.

### Implemented Controls
In [`structure_prediction/remote_adapter.py`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py):

1. **Configuration Precondition for Trusted Provenance:**
   When `assert_trusted_provenance=True`, the adapter constructor enforces that the operator has explicitly configured trust credentials:
   ```python
   if self._assert_trusted_provenance and not (self._trusted_service_id or self._api_key):
       raise ValueError(
           "assert_trusted_provenance=True requires an explicit 'trusted_service_id' or 'api_key' "
           "identifying the trusted remote service."
       )
   ```

2. **Downgrade of Untrusted Remote Claims:**
   When `assert_trusted_provenance=False`, any remote claim of `adapter_verified` or `user_declared` is strictly ignored and forced to `unverified`:
   ```python
   if not self._assert_trusted_provenance:
       confidence_provenance: ConfidenceProvenance = "unverified"
       raw_prov = conf_data.get("confidence_provenance")
       if raw_prov in ("adapter_verified", "user_declared"):
           untrusted_warn = (
               f"Untrusted remote endpoint: remote service claim of '{raw_prov}' "
               "was downgraded to 'unverified'."
           )
           warnings.append(untrusted_warn)
           conf_warnings.append(untrusted_warn)
   ```

3. **Preservation of Mock Quarantine:**
   Even if `assert_trusted_provenance=True`, any response marked `is_mock=True` or containing synthetic test headers is permanently quarantined as `confidence_provenance="unverified"` with explicit synthetic warnings.

---

## 2. Fix 2 — PAE Numerical and Dimension Validation

### Vulnerability Analysis
The remote adapter previously checked PAE shape and basic type, but did not strictly validate numerical finiteness or non-negativity. Non-finite values (`NaN`, `Inf`) or negative distance errors could propagate through biological residue mapping and corrupt structural confidence metrics.

### Implemented Controls
In `RemoteStructurePredictionAdapter._build_confidence_metadata`:

1. **2D Numeric Square Array Enforcement:**
   - Must be convertible to `float32` numpy array with exactly 2 dimensions.
   - Row count must equal column count ($N \times N$).

2. **Strict Finiteness & Non-Negativity Checks:**
   ```python
   if not np.all(np.isfinite(pae_arr)):
       raise PAEValidationError("Remote PAE matrix contains non-finite values (NaN or Inf).")

   if np.any(pae_arr < 0.0):
       raise PAEValidationError("Remote PAE matrix contains negative distance error values.")
   ```

3. **Convention Dimension Matching:**
   - `candidate_sequence`: Dimensions must exactly equal sequence length $L_{\text{candidate}}$.
   - `structure_residue_order`: Dimensions must exactly equal resolved structure residues $L_{\text{structure}}$.
   - Silent reshaping, truncation, or zero-padding is strictly rejected.

---

## 3. Fix 3 — Chunked Streaming Response Size Protection

### Vulnerability Analysis
Previous implementations evaluated `Content-Length` headers or buffered response text in memory before verifying size constraints. When a server uses chunked transfer encoding (`Transfer-Encoding: chunked`), `Content-Length` is omitted, allowing unbounded payloads to exhaust memory before truncation checks could execute.

### Implemented Controls
In `RemoteStructurePredictionAdapter`:

1. **Incremental Streaming via `client.stream()`:**
   Both synchronous predictions (`_execute_post_with_retries`) and asynchronous job polling (`_poll_async_job`) stream responses using `client.stream("POST", ...)` and `client.stream("GET", ...)`.

2. **Chunk-by-Chunk Byte Accumulation & Early Abort:**
   In `_read_response_payload(response)`:
   - Early check: If `Content-Length` header is present and exceeds `max_response_bytes`, immediately close response and raise `RemoteResponseValidationError`.
   - Streaming read: Iterate `response.iter_bytes(chunk_size=65536)`:
     ```python
     for chunk in response.iter_bytes(chunk_size=chunk_size):
         if not chunk:
             continue
         total_bytes += len(chunk)
         if total_bytes > self._max_response_bytes:
             response.close()
             raise RemoteResponseValidationError(
                 f"Remote response exceeded maximum allowed size ({self._max_response_bytes} bytes) during streaming."
             )
         chunks.append(chunk)
     ```
   - On error, connection stream is immediately closed and resources released.

---

## 4. Verification & Test Suite Summary

### Test Suite Additions
[`tests/structure_prediction/test_remote_adapter.py`](file:///d:/IPDP-2/tests/structure_prediction/test_remote_adapter.py) and [`tests/structure_prediction/mock_wire_harness.py`](file:///d:/IPDP-2/tests/structure_prediction/mock_wire_harness.py) were enhanced with dedicated test scenarios:

| Category | Tests Implemented | Result |
| :--- | :--- | :--- |
| **Fix 1: Provenance Self-Promotion** | `test_untrusted_response_declaring_adapter_verified_forced_to_unverified`<br>`test_untrusted_response_declaring_user_declared_forced_to_unverified`<br>`test_trusted_provenance_preserves_adapter_verified`<br>`test_trusted_provenance_requires_trusted_service_id_or_api_key`<br>`test_mock_response_always_unverified_even_when_assert_trusted` | **PASS** |
| **Fix 2: PAE Numerical Validation** | `test_pae_matrix_nan_rejected`<br>`test_pae_matrix_positive_inf_rejected`<br>`test_pae_matrix_negative_inf_rejected`<br>`test_pae_matrix_non_numeric_elements_rejected`<br>`test_pae_matrix_dimension_mismatch_candidate_sequence`<br>`test_pae_matrix_dimension_mismatch_structure_residue_order`<br>`test_pae_matrix_non_square_rejected` | **PASS** |
| **Fix 3: Chunked Size Protection** | `test_chunked_response_exceeding_limit_aborts_without_buffering`<br>`test_chunked_response_within_limit_succeeds`<br>`test_content_length_oversized_aborts_early` | **PASS** |
| **Total `test_remote_adapter.py`** | 43 total tests | **43 PASSED** |

### Subsystem & Repository Regression Results
- `tests/structure_prediction/`: 154 passed (0 failures)
- `tests/structure_evaluation/`: 60 passed (0 failures)
- Full repository test execution verified with zero regressions.

---

## 5. Architectural Integrity and Git State

- **Branch:** `feature/esmif1-adapter`
- **HEAD:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged files:** 0
- **External Dependencies:** No new packages added.
- **Model Checkpoints:** No weights downloaded.
- **Service Deployment:** Strictly local harness and isolated tests.
- **Permanent Exclusions:** RaSP remains completely excluded.
