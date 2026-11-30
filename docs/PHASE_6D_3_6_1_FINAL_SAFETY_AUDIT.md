# PHASE 6D.3.6.1 — FINAL SCIENTIFIC AND NETWORK SAFETY AUDIT

**Audit Date**: 2026-11-10  
**Auditor**: Senior Python Backend Engineer, Bioinformatics Architect & Scientific-Computing Safety Auditor  
**Audit Scope**: Strictly Read-Only Scientific and Network Safety Audit of Phase 6D.3.6  
**Branch**: `feature/esmif1-adapter`  
**HEAD Commit**: `552906c79677f0c5f7134175285358289919dc95`  
**Permanent Constraint**: RaSP and RaSP-like substitutes are strictly excluded.

---

## 1. OVERALL AUDIT DECISION

### **AUDIT DECISION: CONDITIONAL PASS**

The Phase 6D.3.6 implementation of [`RemoteStructurePredictionAdapter`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py) successfully delivers a robust, versioned HTTP client interface integrated with [`StructurePredictionManager`](file:///d:/IPDP-2/structure_prediction/manager.py). It demonstrates complete mock quarantine isolation, bounded network retry/backoff safety, request idempotency key transmission, and structural concordance validation.

**Conditions for Full Certification**:
Two scientific provenance and validation defects were identified during read-only code inspection that require corrective action before connecting to non-mock remote microservices:
1. **Defect 1 (Medium - Provenance Promotion Vulnerability)**: In [`RemoteStructurePredictionAdapter._build_confidence_metadata`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L721-L725), when `assert_trusted_provenance=False`, the adapter unconditionally accepts a remote response's self-declared `confidence_provenance="adapter_verified"`. An untrusted remote server can therefore promote its own confidence status without the caller/operator explicitly asserting trust.
2. **Defect 2 (Low - PAE Numeric Sanity Guard)**: In [`RemoteStructurePredictionAdapter._build_confidence_metadata`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L737-L750), the adapter verifies square matrix dimensions but lacks explicit guards for finite values (`np.isfinite`) and non-negative distance errors (`>= 0.0`), unlike [`ExternalStructureImportAdapter`](file:///d:/IPDP-2/structure_prediction/external_import.py#L140-L155).
3. **Defect 3 (Low - Chunked Response Size Protection)**: In [`RemoteStructurePredictionAdapter._handle_http_response`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L413-L421), payload size limit is checked against `Content-Length`. Under `Transfer-Encoding: chunked`, `Content-Length` is omitted, bypassing the pre-allocation guard.

---

## 2. ACTUAL HTTP HARNESS CLASSIFICATION

### **Classification: In-Memory Transport Simulation (Not Wire-Level Socket Integration)**

A rigorous technical distinction is made between the testing layers:
- **What is tested**:
  The test harness [`MockRemotePredictionTransport`](file:///d:/IPDP-2/tests/structure_prediction/mock_wire_harness.py) inherits from `httpx.BaseTransport`. When `adapter.predict(request)` executes:
  1. Full HTTP request serialization is performed by `httpx.Client`: JSON body serialization, header dictionary construction, and URL parsing.
  2. The transport receives an authentic `httpx.Request` instance and inspects `request.headers` (verifying `Content-Type`, `Accept`, `X-API-Version`, `X-Request-ID`, `X-Idempotency-Key`, `Authorization`).
  3. The transport generates authentic `httpx.Response` instances with status codes (400, 401, 403, 404, 429, 500, 503), headers (`Retry-After`), and encoded JSON/text bodies.
  4. The client deserializes the HTTP response, validates schemas, enforces timeouts (`httpx.ConnectTimeout`, `httpx.ReadTimeout`), and executes asynchronous polling lifecycles.
- **What is NOT tested**:
  The tests **do not open real TCP sockets, bind to local network ports (e.g. `127.0.0.1:8000`), or perform OS-level network I/O or TLS handshakes**.
- **Assessment**:
  The transport simulation is deterministic, fast (27 tests execute in ~1.0s), and thoroughly validates client serialization and response parsing. However, it is an **in-memory transport simulation**, not real TCP socket wire integration.

---

## 3. CONFIDENCE PROVENANCE AUDIT

| Provenance Rule | Implementation Check | Status | Line References & Findings |
| :--- | :--- | :--- | :--- |
| **Arbitrary Remote Self-Promotion** | Can an untrusted server promote to `adapter_verified`? | **DEFECT DETECTED** | [`remote_adapter.py:721-725`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L721-L725): When `assert_trusted_provenance=False`, `declared_prov` from the server is accepted if in `("adapter_verified", "user_declared", "unverified")`. An untrusted server can declare `adapter_verified` and bypass the local trust boundary. |
| **Accidental Trust Assertion** | Is `assert_trusted_provenance` safe by default? | **PASS** | [`remote_adapter.py:94`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L94): Defaults to `assert_trusted_provenance: bool = False`. Requires explicit opt-in. |
| **TLS Certificate Verification** | Is TLS verification forced on by default? | **PASS** | [`remote_adapter.py:89`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L89): Defaults to `verify_ssl: bool = True`. Configured on `httpx.Client(verify=self._verify_ssl)`. |
| **Mock Confidence Quarantine** | Is synthetic confidence prevented from being verified? | **PASS** | [`remote_adapter.py:713-717`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L713-L717): If `is_mock=True`, `confidence_provenance` is strictly forced to `"unverified"` and quarantine warnings are injected, even if `assert_trusted_provenance=True`. |
| **Arbitrary B-factor Rejection** | Are arbitrary B-factors kept from masquerading as pLDDT? | **PASS** | [`manager.py:588-590`](file:///d:/IPDP-2/structure_prediction/manager.py#L588-L590): Rejects predictions where `confidence_provenance == "unverified"` and `plddt_source == "b_factor"`. |
| **Model Metadata Preservation** | Are predictor name, version, and checkpoint preserved? | **PASS** | [`remote_adapter.py:646-648`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L646-L648): Predictor name, version, and checkpoint version are immutably recorded in `StructurePredictionResult`. |
| **Scientific Trust Boundary Documentation** | Is remote confidence documented as a trust assertion? | **PASS** | Documented extensively in docstrings and report: the adapter asserts trust in a private service, but does not autonomously prove weights validity. |

---

## 4. IDEMPOTENCY AND RETRY AUDIT

| Verification Check | Finding | Status |
| :--- | :--- | :--- |
| **Request ID & Idempotency Key Reuse** | A single submission generates `request_id = f"req-{uuid.uuid4().hex[:12]}"` and `X-Idempotency-Key: {candidate_id}_{sequence_sha256[:16]}_{request_id}` once in `predict()` ([line 240, 313](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L240)). Retries inside `_execute_post_with_retries` ([line 356](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L356)) reuse the exact same headers and payload across all attempts. | **PASS** |
| **Retryable Status Codes** | Only retryable errors (`httpx.ConnectError`, `httpx.ConnectTimeout`, `httpx.ReadTimeout`, HTTP 429, HTTP 502, 503, 504) are retried ([lines 358-404](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L358-L404)). | **PASS** |
| **Non-Retryable Client Errors** | HTTP 400 (`InvalidPredictionRequestError`), 401/403 (`RemoteAuthenticationError`), 404 (`RemoteServiceError`), and malformed JSON fail immediately on attempt 1 without retries. | **PASS** |
| **HTTP 429 Rate Limiting** | Catches 429, logs warning, and sleeps with bounded backoff before retrying ([line 381-391](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L381-L391)). | **PASS** |
| **Exponential Backoff Bounding** | Backoff is strictly capped: `sleep_time = min(self._max_backoff_seconds, self._backoff_factor * (2 ** attempt))` ([line 366](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L366)). | **PASS** |
| **Asynchronous Polling Idempotency** | Polling queries `GET {endpoint_url}/{prediction_id}` ([line 468](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L468)). Polling reads do not re-submit prediction payloads. | **PASS** |
| **Server-Side Duplicate Prevention Dependency** | Duplicate prevention across retries **depends on the remote service honoring the `X-Idempotency-Key` header**. The client correctly supplies the header, but if the remote server ignores it, duplicated computation can occur server-side. | **DOCUMENTED** |

---

## 5. MOCK CONTAMINATION AUDIT

### Provenance Path Traced:
`MockStructurePredictor → StructurePredictionResult → RemoteStructurePredictionAdapter → StructureParser → StructureRecord → StructuralComparator`

1. **Detection**:
   - In [`RemoteStructurePredictionAdapter._process_prediction_response`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L566-L593):
     `is_mock = bool(response_data.get("is_mock")) or ("REMARK 999 SYNTHETIC TEST FIXTURE" in structure_content) or parsed_record.metadata.is_mock`
   - Detects remote response flags, raw PDB/mmCIF text headers, and parsed Biotite records.
2. **Immutability of `is_mock`**:
   - Once detected, `is_mock` cannot be cleared.
   - Confidence provenance is forced to `"unverified"` ([line 714](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L714)).
3. **Manager Quarantine Enforcement**:
   - In [`StructurePredictionManager._validate_prediction_output`](file:///d:/IPDP-2/structure_prediction/manager.py#L525-L538):
     If `is_mock_detected and not allow_mock`, raises [`MockContaminationError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
4. **Structural Comparator Quarantine**:
   - In [`StructuralComparator.compare()`](file:///d:/IPDP-2/structure_evaluation/comparison.py#L64-L73):
     `if not allow_mock and (target_record.metadata.is_mock or candidate_record.metadata.is_mock): raise MockContaminationError(...)`
   - Default is `allow_mock=False`. No production pathway allows synthetic structures to enter candidate comparison.

---

## 6. PAE AND CONFIDENCE VALIDATION AUDIT

| Validation Criterion | Implementation Check | Status | Details |
| :--- | :--- | :--- | :--- |
| **Matrix Shape** | Square matrix $N \times N$ checked? | **PASS** | [`remote_adapter.py:741`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L741) & [`pae_mapping.py:63`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py#L63). |
| **Finite & Non-Negative Values** | Are NaN, Inf, and negative values rejected? | **DEFECT DETECTED** | [`remote_adapter.py:738-745`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L738-L745): Converts with `np.asarray(pae_raw, dtype=float)`, but lacks explicit `np.isfinite` and `>= 0.0` check. |
| **Candidate Sequence Indexing** | $N == L_{\text{candidate}}$ validated? | **PASS** | [`pae_mapping.py:72-79`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py#L72-L79): Rejects dimension mismatch with `PAEValidationError`. |
| **Structure Residue Order Indexing** | $N == L_{\text{structure}}$ validated? | **PASS** | [`pae_mapping.py:80-87`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py#L80-L87): Rejects dimension mismatch with `PAEValidationError`. |
| **Missing C$\alpha$ Coordinates** | Unresolved C$\alpha$ recorded properly? | **PASS** | [`pae_mapping.py:101-118`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py#L101-L118): Preserves position in `unmapped_indices` and sets `is_ca_resolved=False`. Zero truncation or row shifting. |
| **Insertion Codes & Resseq** | Original PDB numbering preserved? | **PASS** | [`pae_mapping.py:112-113`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py#L112-L113): Preserves original PDB resseq and icode (`' '`, `'A'`). |
| **Alignment Ambiguity** | Co-optimal alignments rejected? | **PASS** | [`pae_mapping.py:51-55`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py#L51-L55): Raises [`AlignmentAmbiguityError`](file:///d:/IPDP-2/structure_prediction/exceptions.py). |
| **pLDDT List Range** | Values in $[0.0, 100.0]$? | **PASS** | [`models.py:150-157`](file:///d:/IPDP-2/structure_prediction/models.py#L150-L157): Pydantic validator enforces range bounds. |
| **Mean pLDDT Consistency** | Discrepant declared mean checked? | **NOT ENFORCED** | If both `mean_plddt` and `plddt_values` are supplied by remote server, declared mean is kept without verifying tolerance against `np.mean(plddt_values)`. |

---

## 7. RESPONSE AND NETWORK SECURITY AUDIT

1. **Response Size Limits**:
   [`remote_adapter.py:413-421`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L413-L421) inspects `Content-Length` and rejects $> 50$ MB. Under chunked encoding, `Content-Length` is absent, allowing memory buffering before checking `len(response.content)`.
2. **Content-Type Validation**:
   [`remote_adapter.py:438-442`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L438-L442) rejects non-JSON payloads (`APIContractViolationError`).
3. **Payload & Log Privacy**:
   [`remote_adapter.py:247-253`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L247-L253) logs only `candidate_id`, `seq_len`, and SHA-256 prefix. Full amino acid sequences are never written to logs.
4. **Identity Invariant Enforcement**:
   [`remote_adapter.py:526-538`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L526-L538) validates `candidate_id`, `sequence_sha256`, and `predictor_name` against original request.

---

## 8. REGRESSION TEST RESULTS

### 8.1 Remote Adapter Test Suite
- **Command**: `.\.venv\Scripts\python.exe -m pytest tests/structure_prediction/test_remote_adapter.py -q`
- **Result**: **27 passed in 1.11s** (Exit code: 0)

### 8.2 Structure Prediction Subsystem
- **Command**: `.\.venv\Scripts\python.exe -m pytest tests/structure_prediction/ -q`
- **Result**: **138 passed, 2 warnings in 1.82s** (Exit code: 0)

### 8.3 Structure Evaluation Subsystem
- **Command**: `.\.venv\Scripts\python.exe -m pytest tests/structure_evaluation/ -q`
- **Result**: **60 passed, 3 warnings in 0.77s** (Exit code: 0)

### 8.4 Full Repository Test Suite
- **Command**: `.\.venv\Scripts\python.exe -m pytest -q`
- **Result**: **683 passed, 710 warnings in 84.00s (0 failed, 0 skipped, 0 errors)** (Exit code: 0)

---

## 9. GIT AND ENVIRONMENT SAFETY

- **Branch**: `feature/esmif1-adapter`
- **HEAD Commit**: `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes**: 0 staged files
- **Unstaged Changes**: Preserved intact. Zero source files modified during this read-only audit.
- **Commits / Pushes**: 0 commits created, 0 pushes executed.
- **Model Checkpoints**: 0 checkpoints downloaded.
- **RaSP Exclusion**: RaSP and RaSP-like substitutes remain permanently excluded.

---

## 10. REMAINING RISKS & RECOMMENDED CORRECTIONS

The following defects and hardening corrections are listed with exact filenames and line numbers for remediation in the subsequent corrective phase:

### Recommended Corrections:

1. **Defect 1: Clamp Unverified Provenance in Remote Adapter**:
   - **File**: [`structure_prediction/remote_adapter.py:721-725`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L721-L725)
   - **Issue**: An untrusted remote response can declare `"confidence_provenance": "adapter_verified"` and bypass `assert_trusted_provenance=False`.
   - **Correction**:
     ```python
     if not self._assert_trusted_provenance:
         # Untrusted remote endpoints can never claim adapter_verified status
         confidence_provenance = "unverified"
     else:
         declared_prov = conf_data.get("confidence_provenance", "adapter_verified")
         confidence_provenance = "adapter_verified" if declared_prov == "adapter_verified" else "unverified"
     ```

2. **Defect 2: Add Explicit Finite & Non-Negative Checks for PAE**:
   - **File**: [`structure_prediction/remote_adapter.py:739-745`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L739-L745)
   - **Issue**: Non-numeric values raise an error, but `NaN`, `Inf`, or negative numbers (`< 0.0`) are not caught before saving to JSON sidecar.
   - **Correction**:
     ```python
     if not np.all(np.isfinite(pae_arr)):
         raise PAEValidationError("Remote PAE matrix contains NaN or Infinite values.")
     if np.any(pae_arr < 0.0):
         raise PAEValidationError("Remote PAE matrix contains negative distance error values.")
     ```

3. **Defect 3: Add Chunked Buffer Size Protection**:
   - **File**: [`structure_prediction/remote_adapter.py:413-421`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L413-L421)
   - **Issue**: If `Content-Length` header is absent (e.g. chunked transfer), size limit is bypassed.
   - **Correction**: After receiving body, check `if len(response.content) > self._max_response_bytes: raise RemoteResponseValidationError(...)`.

4. **Defect 4: Validate Mean pLDDT Consistency**:
   - **File**: [`structure_prediction/remote_adapter.py:703-705`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py#L703-L705)
   - **Issue**: If both `mean_plddt` and `plddt_values` are returned, a divergent server mean (e.g. 10.0 vs array mean 90.0) is accepted without check.
   - **Correction**: Check `if mean_plddt is not None and plddt_vals: computed = float(np.mean(plddt_vals)); if abs(computed - mean_plddt) > 1.0: warnings.append(...)`.
