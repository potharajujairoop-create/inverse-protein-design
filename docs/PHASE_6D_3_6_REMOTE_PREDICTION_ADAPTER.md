# PHASE 6D.3.6 — REMOTE STRUCTURE PREDICTION ADAPTER & MOCK HTTP WIRE HARNESS

**Status**: Implemented & Verified  
**Author**: IPDP-2 Computational Biology & Architecture Team  
**Scope**: Client Infrastructure & Mock Wire Harness (No model checkpoints, no real GPU deployment)  
**Branch**: `feature/esmif1-adapter`  
**HEAD Commit**: `552906c79677f0c5f7134175285358289919dc95`  
**Exclusions**: RaSP and RaSP-like substitutes remain permanently excluded.

---

## 1. EXECUTIVE SUMMARY

Phase 6D.3.6 implements the client-side communication, response validation, network safety, and provenance infrastructure for connecting the IPDP-2 platform to an external or private GPU structure prediction backend (such as a dedicated self-hosted ESMFold microservice).

This phase establishes:
1. [`RemoteStructurePredictionAdapter`](file:///d:/IPDP-2/structure_prediction/remote_adapter.py): A production-grade adapter adhering to the [`BaseStructurePredictionAdapter`](file:///d:/IPDP-2/structure_prediction/base_adapter.py) contract and fully integrated with [`StructurePredictionManager`](file:///d:/IPDP-2/structure_prediction/manager.py).
2. **Versioned HTTP Service Contract (`v1`)**: Standardized JSON request and response schemas covering single-sequence submission, structural coordinates (PDB/mmCIF), per-residue pLDDT, and $L \times L$ Predicted Aligned Error (PAE) matrices.
3. **Network Safety & Resilience**: Configurable connection and read timeouts, bounded exponential backoff on retryable errors (HTTP 429, 502, 503, 504, connection timeouts), and strict prohibition of retrying client or authentication errors (400, 401, 403, 404, 422).
4. **Idempotent Submission**: Automatic generation of stable idempotency keys (`X-Idempotency-Key` and `X-Request-ID`) to prevent duplicate prediction executions on retried requests.
5. **Rigorous Output Validation**: End-to-end identity invariant checks, sequence concordance classification via free end-gap alignment, coordinate validation via [`StructureParser`](file:///d:/IPDP-2/structure_evaluation/structure_parser.py), and non-promotable confidence provenance tracking.
6. **Scientific Mock Quarantine**: Isolation of synthetic test fixtures from production ranking using embedded `REMARK 999 SYNTHETIC TEST FIXTURE` headers and explicit `is_mock=True` quarantine flags.
7. **Mock Wire Harness**: In-memory [`MockRemotePredictionTransport`](file:///d:/IPDP-2/tests/structure_prediction/mock_wire_harness.py) supporting 20+ deterministic simulation scenarios without requiring a live server or external network access.

---

## 2. ADAPTER ARCHITECTURE

```
+-------------------------------------------------------------------------------+
|                       REMOTE ADAPTER INTEGRATION ARCHITECTURE                 |
+-------------------------------------------------------------------------------+
|                                                                               |
|   User / Orchestrator                                                         |
|           |                                                                   |
|           v                                                                   |
|   StructurePredictionRequest (Immutable: candidate_id, sequence, sha256)      |
|           |                                                                   |
|           v                                                                   |
|   StructurePredictionManager (Pre-execution validation, lifecycle state)      |
|           |                                                                   |
|           v                                                                   |
|   RemoteStructurePredictionAdapter                                            |
|       |                                                                       |
|       +---> Request Serialization (JSON payload, X-Idempotency-Key, Auth)    |
|       |                                                                       |
|       +---> HTTP Client Transport (httpx.Client with bounded retry/backoff)   |
|       |           |                                                           |
|       |           v                                                           |
|       |     POST /v1/predictions  (or GET /v1/predictions/{id} polling)       |
|       |           |                                                           |
|       |           v                                                           |
|       +---> Response Deserialization & Safety Checks:                         |
|       |       - API version verification ('1.0' / 'v1')                       |
|       |       - Identity invariants (candidate_id, sequence_sha256)           |
|       |       - Size limit check (<= 50 MB)                                   |
|       |       - Mock marker detection (REMARK 999 or is_mock flag)            |
|       |                                                                       |
|       +---> File Materialization (Writes PDB/mmCIF & PAE sidecar JSON)        |
|       |                                                                       |
|       +---> Structural & Sequence Validation:                                 |
|       |       - StructureParser.parse() (CA coordinates >= 1)                 |
|       |       - align_and_classify_concordance() (100% identity, no indels)   |
|       |                                                                       |
|       +---> Confidence & PAE Mapping:                                         |
|       |       - map_pae_to_residues() (Candidate vs Structure indexing)       |
|       |       - Provenance tier assignment ('unverified' / 'adapter_verified')|
|       |                                                                       |
|       v                                                                       |
|   StructurePredictionResult (Immutable, quarantined, fully validated)         |
|           |                                                                   |
|           v                                                                   |
|   StructuralComparator (Kabsch RMSD, TM-like score, mock quarantine check)    |
+-------------------------------------------------------------------------------+
```

---

## 3. HTTP SERVICE CONTRACT (VERSION 1.0)

### 3.1 Prediction Submission Endpoint: `POST /v1/predictions`

#### Request Headers:
```http
POST /v1/predictions HTTP/1.1
Host: gpu-service.internal
Content-Type: application/json
Accept: application/json
X-API-Version: 1.0
X-Request-ID: req-7a2e8c9b01f3
X-Idempotency-Key: cand_001_3a8b2c1f9d4e5678_req-7a2e8c9b01f3
Authorization: Bearer <secret-api-token>
```

#### Request Body Schema (JSON):
```json
{
  "api_version": "1.0",
  "request_id": "req-7a2e8c9b01f3",
  "candidate_id": "cand_001",
  "input_sequence": "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG",
  "sequence_sha256": "4b5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d",
  "predictor_name": "remote_esmfold",
  "requested_output_formats": ["pdb"],
  "prediction_parameters": {},
  "include_pae": true,
  "include_plddt": true,
  "metadata": {}
}
```

#### Synchronous Response Body Schema (HTTP 200 OK):
```json
{
  "api_version": "1.0",
  "prediction_id": "pred-9f8e7d6c5b4a",
  "request_id": "req-7a2e8c9b01f3",
  "candidate_id": "cand_001",
  "sequence_sha256": "4b5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d",
  "predictor_name": "remote_esmfold",
  "predictor_version": "1.0.0",
  "checkpoint_version": "esmfold_3B_v1",
  "status": "completed",
  "structure_format": "pdb",
  "structure_content": "HEADER    PREDICTION...ATOM      1  N  ...",
  "confidence_metadata": {
    "plddt_values": [85.2, 88.1, 91.0, ...],
    "mean_plddt": 88.5,
    "plddt_source": "direct_output",
    "confidence_provenance": "adapter_verified",
    "pae_matrix": [[0.0, 1.2], [1.2, 0.0]],
    "pae_indexing_convention": "candidate_sequence",
    "confidence_method": "esmfold_trunk",
    "warnings": []
  },
  "is_mock": false,
  "errors": [],
  "warnings": []
}
```

### 3.2 Asynchronous Job Lifecycle (Optional Polling)
1. Submission returns HTTP 202 Accepted:
   ```json
   {
     "api_version": "1.0",
     "status": "pending",
     "prediction_id": "pred-async-9f8e7d",
     "candidate_id": "cand_001"
   }
   ```
2. Adapter polls `GET /v1/predictions/{prediction_id}` at configured interval (`poll_interval_seconds=0.5`).
3. While computing, service responds with `{"status": "running"}`.
4. Upon completion, service returns full response with `{"status": "completed", ...}`.

---

## 4. NETWORK SAFETY & FAULT TOLERANCE

### 4.1 Retry & Backoff Strategy
- **Retryable Errors**:
  - Transport timeouts (`httpx.ConnectTimeout`, `httpx.ReadTimeout`).
  - Network connection drops (`httpx.ConnectError`, `httpx.NetworkError`).
  - HTTP 502 Bad Gateway, 503 Service Unavailable, 504 Gateway Timeout.
  - HTTP 429 Too Many Requests (respects `Retry-After` header when provided).
- **Non-Retryable Errors** (Fail-fast):
  - HTTP 400 Bad Request $\to$ raises [`InvalidPredictionRequestError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
  - HTTP 401 Unauthorized / 403 Forbidden $\to$ raises [`RemoteAuthenticationError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
  - HTTP 404 Not Found $\to$ raises [`RemoteServiceError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
  - Malformed JSON $\to$ raises [`APIContractViolationError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
- **Backoff Formula**:
  $$\Delta t = \min\left(t_{\max}, \text{backoff\_factor} \times 2^{\text{attempt}}\right)$$

### 4.2 Idempotency Invariants
Retrying structural prediction jobs can waste expensive GPU cycles. The adapter computes an idempotency key:
$$\text{IdempotencyKey} = \text{candidate\_id} + \text{"\_"} + \text{SHA256}_{16} + \text{"\_"} + \text{request\_id}$$
A conforming server deduplicates submissions carrying identical idempotency keys and returns the existing in-flight or completed job.

### 4.3 Data Privacy & Sensitive Payload Protection
- Complete amino acid sequences are **never logged** at INFO, WARNING, or ERROR levels.
- Logging emits only candidate identifier, sequence length, and SHA-256 hash prefix:
  `Submitting remote prediction request: candidate_id='cand_001', seq_len=76, sha256_prefix='4b5d6e7f8a9b', req_id='req-7a2e8c9b01f3'`

---

## 5. CONFIDENCE PROVENANCE & PAE INDEXING

### 5.1 Remote Trust Boundary Specification
In accordance with IPDP-2 scientific integrity guidelines:
1. **Default Mode (`assert_trusted_provenance=False`)**:
   All confidence values returned by the remote service are tagged `confidence_provenance="unverified"`. Unverified B-factors are not promoted to pLDDT.
2. **Explicit Private Backend Mode (`assert_trusted_provenance=True`)**:
   When the administrator configures the adapter to communicate with an authentic, privately owned GPU service over TLS, the adapter records this configuration as an explicit trust assertion and preserves `confidence_provenance="adapter_verified"`.
3. **Synthetic Test Mode Quarantine (`is_mock=True`)**:
   If the structure contains `REMARK 999 SYNTHETIC TEST FIXTURE` or the service declares `is_mock=True`, the confidence tier is **forced to `unverified`**, regardless of `assert_trusted_provenance`. Synthetic mock data can never evade quarantine.

### 5.2 PAE Matrix Validation
- **Dimension Check**: The matrix must be square ($N \times N$).
- **Indexing Convention**:
  - `candidate_sequence`: $N$ must exactly equal candidate sequence length $L$.
  - `structure_residue_order`: $N$ must equal the resolved structure residue count.
- **Residue Mapping**: Row/column indices are mapped to biological residues using [`map_pae_to_residues()`](file:///d:/IPDP-2/structure_prediction/pae_mapping.py). Zero-filling, truncation, row shifting, or index fabrication is strictly prohibited.

---

## 6. MOCK HTTP WIRE HARNESS

A dedicated, in-memory mock wire harness was created in [`tests/structure_prediction/mock_wire_harness.py`](file:///d:/IPDP-2/tests/structure_prediction/mock_wire_harness.py).

It implements [`MockRemotePredictionTransport`](file:///d:/IPDP-2/tests/structure_prediction/mock_wire_harness.py), an `httpx.BaseTransport` subclass simulating:
1. Valid PDB structure generation with `REMARK 999 SYNTHETIC TEST FIXTURE`.
2. Valid mmCIF structure generation with `_struct.title 'SYNTHETIC TEST FIXTURE REMARK 999'`.
3. Valid direct pLDDT values and $L \times L$ PAE matrix sidecar generation.
4. HTTP 400 Bad Request, 401 Unauthorized, 403 Forbidden, 404 Not Found.
5. HTTP 429 Rate Limiting with `Retry-After` header.
6. HTTP 500 Internal Error, 502/503 Service Unavailable.
7. Connection timeouts (`httpx.ConnectTimeout`) and Read timeouts (`httpx.ReadTimeout`).
8. Contract violations: malformed JSON, invalid API version, sequence SHA-256 mismatch, candidate ID mismatch.
9. Corrupted PDB text and non-square PAE matrix dimensions.
10. Multi-step asynchronous polling lifecycles (202 Pending $\to$ Running $\to$ Completed).

---

## 7. TEST SUITE & VERIFICATION

A comprehensive test suite of **27 unit and integration tests** was implemented in [`tests/structure_prediction/test_remote_adapter.py`](file:///d:/IPDP-2/tests/structure_prediction/test_remote_adapter.py):

| Test Category | Tests Executed | Result |
| :--- | :--- | :--- |
| **Initialization & Capabilities** | `test_remote_adapter_initialization_and_capabilities`, `test_remote_adapter_invalid_endpoint_url`, `test_remote_adapter_availability_toggle` | **PASS** |
| **Serialization & Idempotency** | `test_request_serialization_and_idempotency` | **PASS** |
| **Successful Outputs** | `test_successful_pdb_prediction`, `test_successful_mmcif_prediction` | **PASS** |
| **Confidence & PAE Mapping** | `test_confidence_and_pae_matrix_preservation`, `test_confidence_provenance_tiers` | **PASS** |
| **Network Safety & Retries** | `test_transient_503_retry_success`, `test_connection_timeout_handling`, `test_read_timeout_handling` | **PASS** |
| **HTTP Error Handling** | `test_http_400_bad_request`, `test_http_401_authentication_failure`, `test_http_403_forbidden_failure`, `test_http_404_not_found`, `test_http_429_rate_limit_exceeded`, `test_http_500_internal_server_error` | **PASS** |
| **Contract Invariants & Corruption** | `test_malformed_json_response`, `test_invalid_api_version`, `test_candidate_id_mismatch`, `test_sequence_hash_mismatch`, `test_missing_structure_payload`, `test_corrupted_structure_content`, `test_invalid_pae_matrix_dimensions` | **PASS** |
| **Asynchronous Polling** | `test_asynchronous_job_polling_lifecycle` | **PASS** |
| **Manager Integration & Quarantine**| `test_manager_registration_and_discovery`, `test_manager_integration_mock_quarantine` | **PASS** |

- **Subsystem Test Suite**: `tests/structure_prediction/`: **138 passed, 2 warnings in 1.84s** (Exit code 0).
- **Subsystem Test Suite**: `tests/structure_evaluation/`: **60 passed, 3 warnings in 0.65s** (Exit code 0).

---

## 8. KNOWN LIMITATIONS & FUTURE DEPLOYMENT

1. **No Live Model Inference in Client Code**:
   The adapter is a client; it does not contain model weights or execution engines. Live inference requires deploying a dedicated container service (e.g., FastAPI wrapping ESMFold v1 on an NVIDIA A10/T4 instance).
2. **Local Machine Hardware Constraint**:
   As determined in Phase 6D.3.5, the local host lacks a CUDA GPU and has ~6.9 GB available RAM. Real model inference must be hosted on remote GPU infrastructure or a future dedicated workstation.
3. **Public API Warning**:
   Public folding services (such as `api.esmatlas.com`) lack service-level guarantees, omit PAE matrices, and violate candidate sequence privacy. Production deployments must target private microservices.
