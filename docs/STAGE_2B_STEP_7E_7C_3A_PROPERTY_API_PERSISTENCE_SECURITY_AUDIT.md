# Stage 2B – Step 7E-7C-3A: Property API Persistence and Security Verification Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-15  
**Audit Type:** Strictly Read-Only Architectural, Persistence, and Security Verification  
**Audited Targets:**
- `backend/api/property.py`
- `backend/services/property_service.py`
- `backend/services/generation_service.py`
- `backend/schemas/property.py`
- `property_prediction/thermostability/batch_exporter.py`
- `property_prediction/thermostability/batch_importer.py`
- `tests/backend/test_property_api.py`
- `tests/property_prediction/test_property_service.py`

---

## Executive Summary

This independent technical audit evaluates the persistence architecture, security invariants, error boundaries, and multi-worker readiness of the newly implemented Property Prediction API (`backend/api/property.py`) and orchestrating service (`backend/services/property_service.py`).

The API provides five REST endpoints:
1. `POST /api/property/{generation_id}/solubility` (NetSolP Distilled aqueous solubility prediction)
2. `POST /api/property/{generation_id}/thermostability/export` (TmProt Colab batch manifest & FASTA package generation)
3. `GET /api/property/{generation_id}/thermostability/export/download` (Download exported ZIP package)
4. `POST /api/property/{generation_id}/thermostability/import` (TmProt prediction return manifest ingestion & reconciliation)
5. `GET /api/property/{generation_id}/status` (Consolidated candidate property status retrieval)

### Key Audit Conclusions

1. **Scientific & Security Invariants Fully Verified:**
   - **Mock Quarantine:** The public API strictly hardcodes `allow_mock=False` across both NetSolP prediction and TmProt import routes. No URL parameter, query string, or body field can bypass this enforcement.
   - **Identity & Concordance Verification:** The TmProt batch importer strictly validates candidate IDs, schema versions, and sequence SHA-256 hashes against the authoritative export manifest. Tampered sequences, missing candidates, duplicate IDs, and unexpected candidate injections are completely blocked with HTTP 400.
   - **Non-Finite Score Rejection:** Predictions containing `NaN`, `+Inf`, or `-Inf` are blocked by Pydantic validators (`validate_finite_raw_score`).
   - **ZIP Security:** Ingestion of ZIP archives defends against directory traversal (`..`, `/`, `\`) and bounds decompressed manifest reads to 50 MB, preventing Zip Slip and Zip Bomb vulnerabilities.

2. **Critical Architectural Limitations Identified:**
   - **Process Memory Volatility:** `GenerationService._generation_results` is an in-memory dictionary. Generation records do not survive a backend process restart.
   - **Manifest Continuity Blocked on Restart:** Although `PropertyService` supports ingesting an external `export_manifest`, line 444 of `PropertyService.import_generation_thermostability()` executes `gen_resp = self._generation_service.get_generation(clean_gen_id)` before applying scores. If the backend process restarts between export and import, this lookup raises HTTP 404, preventing the client from applying predictions even with a valid export manifest.
   - **Single-Worker Constraint:** Multi-worker deployments (e.g., Uvicorn `--workers 4`) cannot share in-memory state. A request routed to a different worker process than the one that handled generation will return HTTP 404.
   - **Unbounded Upload Buffering:** `backend/api/property.py` reads uploaded files into memory via `await file.read()` without enforcing an HTTP payload size ceiling or streaming in bounded chunks.

### Verdict

**`READY WITH SPECIFIED LIMITATIONS`**

The implementation is verified and safe for frontend integration under a single-worker backend process environment. Production scaling and multi-worker deployments require persistent candidate storage and upload streaming safeguards.

---

## 1. Generation Persistence Verification

### 1.1 In-Memory State Analysis
Candidate records and baseline generation results reside in `GenerationService._generation_results`:

```python
# backend/services/generation_service.py (lines 69-70)
class GenerationService:
    def __init__(...):
        ...
        self._generation_results: Dict[str, BaselineGenerationResponse] = {}
```

- **Persistence Mode:** Ephemeral process memory (Python heap dictionary).
- **Disk Backing:** None. Generation records are not serialized to SQLite, PostgreSQL, Redis, or local JSON/parquet files.

### 1.2 Process Restart Survival
- **Finding:** Generation records **do not survive** a process restart.
- **Impact:** When the backend process terminates or restarts, all generation state is permanently lost. Any subsequent request to:
  - `POST /api/property/{generation_id}/solubility`
  - `POST /api/property/{generation_id}/thermostability/export`
  - `POST /api/property/{generation_id}/thermostability/import`
  - `GET /api/property/{generation_id}/status`
  will immediately fail with `404 Not Found` (`"Generation run '{generation_id}' not found."`).

### 1.3 Multi-Worker Deployment Behavior
- **Finding:** Multi-worker ASGI processes (e.g., `uvicorn backend.main:app --workers 4` or Gunicorn workers) do not share heap memory.
- **Impact:** If Worker 1 processes `POST /api/generation/baseline`, only Worker 1 possesses the generation record. If a subsequent request to `POST /api/property/{generation_id}/solubility` or `POST /api/property/{generation_id}/thermostability/import` is load-balanced to Worker 2, Worker 3, or Worker 4, it will return HTTP 404.
- **Operational Requirement:** The application must run in a single-worker process model (`--workers 1`) until database-backed generation persistence is implemented.

### 1.4 Candidate IDs and Original Sequences Availability
- **Finding:** If the server remains running, candidate IDs, target sequences, model execution summaries, and metrics are preserved intact.
- **If the server restarts:** All candidate IDs and sequences are lost from backend memory.

### 1.5 Client-Provided Manifest Continuity vs. Authoritative Records
- **Finding:** The API and service accept a client-provided `export_manifest` (as a form field, file, or JSON property) to support stateless/distributed continuity.
- **Code Trace:**
  ```python
  # backend/services/property_service.py (lines 443-445)
  clean_gen_id = self._validate_generation_id(generation_id)
  gen_resp = self._generation_service.get_generation(clean_gen_id) # Raises 404 if memory wiped!
  ```
- **Limitation Discovered:** Because `get_generation()` is invoked at line 444 before manifest reconciliation, the client-provided manifest **cannot rescue an import if the backend restarted**. The authoritative generation record must already exist in `generation_service._generation_results` for the scores to be applied to `gen_resp.candidates`.
- **Architectural Rationale:** This design prevents the injection of arbitrary candidate structures that the backend did not generate. However, without persistent storage, it creates a hard dependency on continuous server uptime between export and import.

---

## 2. TmProt Export Artifact Persistence

### 2.1 Storage Path and Structure
When `POST /api/property/{generation_id}/thermostability/export` is invoked:
- **Default Directory:** `Path("exports") / clean_gen_id /`
- **Generated Artifacts:**
  - `exports/{generation_id}/manifest.json`
  - `exports/{generation_id}/candidates.fasta`
  - `exports/{generation_id}/{generation_id}_tmprot_export.zip`
- **ZIP Packaging:** Deterministic `ZipInfo` with fixed timestamp `(2026, 1, 1, 0, 0, 0)` and ordered files (`manifest.json` followed by `candidates.fasta`) ensuring byte-for-byte reproducibility.

### 2.2 Configurability Assessment
- **Finding:** The export root path is hardcoded as relative `Path("exports")` in `PropertyService`:
  ```python
  target_output_dir = Path(output_dir) if output_dir else (Path("exports") / clean_gen_id)
  ```
- **Comparison with ColabService:** Unlike `backend/services/colab_service.py` (which accepts `exports_dir: Optional[Path] = None` and resolves `Path(exports_dir or "exports").resolve()`), `PropertyService` does not allow configuring the root export directory via environment variables (such as `IPDP_EXPORTS_DIR`).
- **Risk:** In Docker or cloud environments where the working directory is read-only, exports will fail unless `./exports` is explicitly writable.

### 2.3 Restart Survival of Export ZIPs
- **Finding:** Export ZIP files **do survive** backend process restarts because they are written to the physical filesystem.
- **Download Retrieval Logic:**
  ```python
  # backend/services/property_service.py (lines 408-414)
  candidate_dir = Path("exports") / clean_gen_id
  if candidate_dir.is_dir():
      for zip_file in candidate_dir.glob("*.zip"):
          if "tmprot" in zip_file.name.lower():
              self._export_bundles[clean_gen_id] = zip_file
              return zip_file
  ```
- Even if `_export_bundles` is empty in memory after a restart, `GET /api/property/{generation_id}/thermostability/export/download` successfully finds the ZIP on disk and serves it via FastAPI's `FileResponse`.

### 2.4 Multi-Worker Retrieval
- **Single Host / Shared Filesystem:** Multiple workers on the same host can locate and serve the exported ZIP file because it resides on disk.
- **Distributed / Containerized Pods:** In a multi-pod Kubernetes cluster without shared persistent volumes (NFS/EFS), Worker 2 will not find the ZIP file written by Worker 1.

### 2.5 Artifact Retention vs. Cleanup Lifecycle
- **Finding:** Exported ZIP files, manifests, and FASTA files are **never automatically cleaned up**.
- **Assessment:**
  - *Positive:* Files remain available indefinitely while the user conducts hours or days of GPU inference in Google Colab.
  - *Risk:* No retention policy, TTL, or disk quota exists. Over extended operation with thousands of design candidates, `./exports` will consume cumulative disk space.

### 2.6 Collision and Overwrite Risks
- **Cross-Generation Isolation:** Strict path sanitization (`_validate_generation_id`) prevents path traversal. Each generation is segregated into `exports/{clean_gen_id}/`.
- **Intra-Generation Re-Export:** If a client calls export multiple times for the same `generation_id`, the existing ZIP and manifest files are overwritten in-place deterministically.
- **Glob Non-Determinism:** If an operator manually places multiple `.zip` files in `exports/{clean_gen_id}/`, `glob("*.zip")` returns an arbitrary file depending on OS filesystem ordering.

---

## 3. TmProt Import Security

### 3.1 Untrusted Return Manifest Handling
The import endpoint accepts results via `multipart/form-data` (`.zip` or `.json` file) or `application/json` payload. It delegates all validation to `TmProtBatchImporter`:

1. **Schema Version Enforcement:**
   - Must match `SUPPORTED_MANIFEST_VERSIONS` (currently `{"1.0.0"}`).
   - Missing or mismatched versions raise `TmProtManifestVersionError` -> HTTP 400.
2. **Job ID Validation:**
   - Must be a non-empty string.
   - If an export manifest is provided or cached, the return manifest's `job_id` must match `export_manifest.job_id` exactly -> HTTP 400.
3. **Payload Structure:**
   - Must contain a non-empty `results` array containing valid dictionaries -> HTTP 400.

### 3.2 Candidate ID Verification
- Every result item must contain a non-empty `candidate_id`.
- Duplicate `candidate_id` entries within the results list raise `TmProtCandidateMappingError` -> HTTP 400.
- With `strict_candidate_set=True`:
  - Any candidate in the return manifest not present in the export manifest raises `TmProtCandidateMappingError` (`"Unexpected candidate_id '...' found in return manifest"`) -> HTTP 400.
  - Any candidate present in the export manifest but missing from the return manifest raises `TmProtCandidateMappingError` (`"Return manifest is missing results for N expected candidates"`) -> HTTP 400.

### 3.3 Sequence SHA-256 Hash Recalculation and Matching
- Every result record must include `sequence_sha256`.
- The importer reconciles `item_sha256` against `export_cand_map[cand_id]`.
- If a sequence was modified, truncated, or corrupted in Colab, the hash mismatch is detected:
  ```python
  if item_sha256 != expected_sha256:
      raise TmProtSequenceMismatchError(
          f"Sequence SHA-256 mismatch for candidate '{cand_id}': "
          f"expected {expected_sha256}, got {item_sha256}. Sequence corruption detected."
      )
  ```
  This immediately aborts import and returns HTTP 400.

### 3.4 Non-Finite Score Validation (NaN, Inf Rejection)
In `property_prediction/thermostability/schemas.py`:
- `TmProtPredictionRecord.validate_finite_raw_score` explicitly verifies:
  ```python
  if math.isnan(v) or math.isinf(v):
      raise TmProtScoreValidationError(f"raw_score must be finite; NaN and Inf are rejected (got {v})")
  ```
- Submitting `{"raw_score": "NaN"}` or numeric infinity raises `TmProtScoreValidationError` -> HTTP 400.
- Enforces strict units (`units="°C"`), scientific warning notices, and `is_experimental=False`.

### 3.5 ZIP Extraction Security (Zip Slip & Zip Bomb Prevention)
In `TmProtBatchImporter._read_manifest_from_zip()`:
- **Zip Slip Prevention:** Rejects any filename starting with `/`, `\`, or containing `..`:
  ```python
  if name.startswith("/") or name.startswith("\\") or ".." in name:
      raise TmProtBatchImportError(f"Unsafe file path '{name}' detected in ZIP archive.")
  ```
- **Selective Extraction:** Only reads files named `manifest.json` or `results.json`. It **does not extract arbitrary files to disk**.
- **Zip Bomb Prevention:** Checks uncompressed size before reading:
  ```python
  if info.file_size > 50 * 1024 * 1024:
      raise TmProtBatchImportError(f"Manifest file in ZIP is excessively large ({info.file_size} bytes).")
  ```
  Decompression is capped at 50 MB, neutralizing decompression amplification attacks.

### 3.6 Cross-Generation Isolation
- Prediction scores are applied strictly to `gen_resp.candidates` belonging to the specific `clean_gen_id` extracted from the URL route.
- A client cannot overwrite Candidate Records in Generation A by submitting an import to Generation B.

---

## 4. API Security and Error Handling

### 4.1 Mock Quarantine Bypass Assessment
- **Finding:** Fully Secure.
- **Analysis:**
  - `POST /{generation_id}/solubility` invokes `property_service.predict_generation_solubility(..., allow_mock=False)`.
  - `POST /{generation_id}/thermostability/import` invokes `property_service.import_generation_thermostability(..., allow_mock=False)`.
  - No query parameter, header, or body field exists in the public API routes to override `allow_mock`.
  - In `PropertyService`:
    ```python
    if self.netsolp_adapter.is_mock and not allow_mock:
        raise HTTPException(400, "Mock solubility predictor is not permitted without explicit allow_mock=True.")
    if not allow_mock and is_mock_import:
        raise HTTPException(400, "Mock thermostability prediction is not permitted without explicit allow_mock=True.")
    ```
  - Direct unit test `test_5_mock_predictor_rejected_by_public_api` verifies that mock attempts return HTTP 400.

### 4.2 Internal Path Leakage and Stack Traces
- **Generation ID Sanitization:** `_validate_generation_id()` validates inputs, blocking path traversal before any filesystem interaction occurs.
- **Service Exceptions:** Known domain exceptions (`TmProtBatchImportError`, `TmProtCandidateMappingError`, etc.) are caught and converted to clean HTTP 400 detail messages.
- **Minor Finding:** If an uploaded ZIP file is corrupt and triggers `zipfile.BadZipFile`, the temporary file path (e.g., `C:\Users\...\Temp\tmp...zip`) may be included in the error message string. This reveals an internal temporary directory name but does not expose application code or secret environment variables.

### 4.3 File Upload Memory Handling
- **Vulnerability Identified:** In `backend/api/property.py`:
  ```python
  # Lines 145 and 151
  contents = await file.read()
  temp_zip.write(contents)
  ```
- **Risk:**
  - `await file.read()` reads the entire uploaded file into memory at once as a `bytes` object.
  - The API endpoint does not enforce a maximum `Content-Length` or maximum upload byte limit.
  - An attacker or misconfigured client uploading a multi-gigabyte file could exhaust available server RAM, leading to memory swapping or an Out-Of-Memory (OOM) denial-of-service crash.
- **Comparison:** In `backend/services/colab_service.py`, uploads are streamed in 64 KB chunks and bounded by `DEFAULT_MAX_UPLOAD_SIZE_BYTES = 50 * 1024 * 1024` (50 MB). `backend/api/property.py` should adopt this identical streaming guard.

### 4.4 Content-Type and Extension Enforcement
- The endpoint inspects `request.headers.get("content-type")`:
  - Requires `multipart/form-data` or `application/json`. Rejects all others with HTTP 400.
  - In multipart requests, uploaded filenames must end in `.zip` or `.json`. All others return HTTP 400 (`"Uploaded results file must be a .zip archive or .json file; got '...'" `).

### 4.5 Unexpected Runtime Exceptions
- Unhandled internal exceptions fall through to FastAPI's standard 500 error handler.
- Temporary files created during import (`tempfile.NamedTemporaryFile`) are guaranteed cleanup via a `finally:` block that unlinks the temporary file regardless of whether the import succeeds or fails.

---

## 5. Test Coverage Gap Analysis

| # | Evaluation Area | Current Status | Finding & Risk Assessment | Recommended Action |
|---|----------------|----------------|---------------------------|-------------------|
| 1 | Process restart between generation and property prediction | **Untested** | Generation state is in-memory only. Restart causes HTTP 404. | Add test verifying HTTP 404 when `generation_service._generation_results` is cleared before property call. |
| 2 | Process restart between TmProt export and import | **Partially Tested** | `test_9` verifies cache wipe of `_export_manifests`, but leaves generation in memory. Complete restart (both cleared) fails with 404. | Document single-worker uptime requirement; test recovery once database persistence is introduced. |
| 3 | TmProt import with valid return manifest but no in-memory generation | **Untested** | Line 444 calls `get_generation()` first, throwing 404. Client manifest cannot bypass missing generation. | Add explicit test asserting HTTP 404 behavior. |
| 4 | Concurrent export requests for the same generation | **Untested** | Multiple clients calling export concurrently overwrite `manifest.json` and `candidates.fasta` in `./exports/{gen_id}`. | Add file locking or unique subdirectory per export job. |
| 5 | Concurrent import requests for the same generation | **Untested** | Multiple concurrent imports modify `gen_resp.candidates` in place without locking. | Add asyncio/threading lock around candidate metric updates. |
| 6 | Large or malformed ZIP uploads via REST API | **Partially Tested** | Zip security is tested in `test_tmprot_batch.py`, but not directly via the multipart API endpoint. | Add API-level integration test uploading corrupt ZIP, Zip Slip archive, and oversized file. |
| 7 | Corrupt JSON return manifests | **Tested** | `test_8` and `test_property_api.py` test invalid JSON formatting. | Coverage adequate. |
| 8 | Missing fields in candidate predictions | **Tested** | Pydantic schema validation tests enforce all required fields. | Coverage adequate. |
| 9 | Multi-worker or distributed deployments | **Untested** | Uvicorn multi-worker mode causes state fragmentation across processes. | Mark multi-worker mode as unsupported until database-backed session store is added. |

---

## 6. Prioritized Technical Recommendations

### Priority 1: Operational Limitations (Immediate)
1. **Single-Worker Uvicorn Execution:**
   - Deploy backend using a single worker: `uvicorn backend.main:app --workers 1 --port 8000`.
   - Document clearly in developer setup guides that multi-worker Uvicorn (`--workers > 1`) will cause HTTP 404 on candidate retrieval.
2. **Persistent Server Uptime:**
   - Because generation results are stored in process heap memory, users must not restart the backend service between initiating candidate generation and completing remote Colab property prediction.

### Priority 2: Security & Hardening (Next Stage)
1. **Bounded Upload Streaming:**
   - Refactor `import_thermostability` in `backend/api/property.py` to stream files in bounded 64 KB chunks up to a 50 MB ceiling (matching `colab_service.py`), rejecting oversized uploads before buffering into RAM.
2. **Configurable Export Directory:**
   - Introduce `IPDP_EXPORTS_DIR` environment variable to configure the root directory for export packages rather than hardcoding relative `Path("exports")`.
3. **Export Artifact Retention & TTL:**
   - Implement a scheduled retention cleanup or TTL mechanism to prune `./exports/{generation_id}` artifacts older than 7 days.

### Priority 3: Persistence Architecture (Future Phase)
1. **Database-Backed Candidate Repository:**
   - Transition `GenerationService._generation_results` to a persistent SQLite or PostgreSQL store.
   - Store candidate records, baseline responses, and property scores in relational tables. This will resolve process restart volatility and unlock multi-worker scaling.

---

## 7. Audit Conclusion and Formal Verdict

The Property Prediction API (`backend/api/property.py`) and service layer (`backend/services/property_service.py`) successfully satisfy all functional requirements, scientific provenance invariants, mock quarantine boundaries, and cryptographic sequence reconciliation guarantees.

The identified limitations regarding in-memory persistence and single-worker deployment are well-understood architectural boundaries inherent to the current prototype phase of `GenerationService`. They do not compromise scientific accuracy, data integrity, or API security.

### Formal Verdict

# **`READY WITH SPECIFIED LIMITATIONS`**

The Property Prediction API is verified and ready for frontend integration under the following documented operational conditions:
1. The backend service runs as a single ASGI worker process (`--workers 1`).
2. The backend service remains running continuously between candidate generation, batch export, and batch import.
3. Client file uploads remain within standard sizes until chunked upload streaming is implemented.
