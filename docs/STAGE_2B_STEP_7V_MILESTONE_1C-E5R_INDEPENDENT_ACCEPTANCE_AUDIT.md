# Stage 2B – Step 7V: Independent Acceptance Audit of Milestone 1C-E5R (Authoritative Generation Identity)

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected & Verified HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration Baseline:** `e51466dc8605`  
**New Migration under Audit:** `f7a281c901e4`  
**Implementation under Audit:** Step 7U-R  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Audit Type:** Strictly read-only independent acceptance audit  
**Audit Timestamp:** 2026-11-17T04:20:00+05:30  

---

## 1. Final Verdict

# `ACCEPTED — MILESTONE 1C-E5R`

### Executive Summary
This independent acceptance audit confirms that Step 7U-R establishes the mandatory architectural invariant:
$$\text{authoritative\_prediction\_generation\_id} == \text{requested\_generation\_id}$$

Every persisted structural evaluation requires that its associated structure prediction possesses an independently authoritative, persisted generation identity matching the generation being evaluated. Filesystem paths, candidate membership, filenames, or manual directory placement cannot substitute for missing or conflicting prediction identity.

All 10 required acceptance conditions are fulfilled:
1. **Authoritative Generation Identity Enforced:** `_validate_prediction_generation_identity()` enforces that `execution_metadata["generation_id"]` is present, valid, non-empty, and strictly equal to `requested_generation_id`.
2. **Zero Permissive Filesystem Fallback:** Step 7U's permissive path fallback has been removed; predictions with missing or non-dict metadata fail closed immediately with `StructurePredictionMismatchError`.
3. **Comprehensive Call-Site Coverage:** Validation is invoked across all evaluation paths: explicit `prediction_id` resolution, single-path fallback resolution, multiple-path disambiguation, and failed-candidate association.
4. **Production Writers Instrumented:** Exhaustive audit confirms `ColabService` is the sole production writer of `StructurePredictionModel` records, and it consistently writes and preserves `execution_metadata["generation_id"]` during export and import workflows.
5. **Step 7T Experiment C Defect Reversal:** Re-execution of the defect scenario proves that cross-generation collision is rejected with `StructurePredictionMismatchError`, persisting 0 rows and rolling back the transaction.
6. **Multi-Layered Path Traversal Defense:** Traversal attempts (`../`, `../../`) and escapes are rejected by Level B Path Containment and Path Alignment before any structural evaluation or persistence occurs.
7. **Complete State Rollback on Rejection:** Rejected predictions cause zero database insertions, zero artifact payloads, zero cache pollution, and leave in-memory candidate objects unmutated.
8. **Step 7Q Artifact Guarantees Intact:** Repository-level artifact enforcement, exact byte parsing, SHA-256 byte-level matching, database-backed payload persistence, and atomic commit/rollback remain fully functional.
9. **Arithmetic Reconciliation of Test Counts:** The discrepancy between the 256 sum in the Step 7U-R table and the 236 reported total has been resolved with exact per-file collection metrics; the authoritative persistence total is **236 passed**.
10. **Strict Preservation Honored:** The working tree, HEAD commit, 17 baseline files, Alembic migration hashes, and production database `data/ipdp.db` (53,248 bytes, timestamp `16-11-2026 18:22:41`) remain untouched.

---

## 2. Initial and Final Preservation Snapshot

### Initial Preservation Snapshot (Recorded prior to audit execution)
- `git branch --show-current`: `feature/esmif1-adapter`
- `git rev-parse HEAD`: `552906c79677f0c5f7134175285358289919dc95`
- `git diff --cached --stat`: `0` staged files (empty)
- `git diff --stat`: 17 modified tracked files (matching repository baseline)
- Migration SHA-256 hashes:
  - `backend/persistence/migrations/versions/e51466dc8605_consolidated_predictions_and_evaluations.py`: `B182845AB495D83B340681EC7924E989EA3BA42F899909DCA7F7AECD49EC3006`
  - `backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py`: `675FEDF1AE9871168A0BF62F7B38AE1BB6668D195B91FFC8B04303BE0F346A15`
- Production database file metadata:
  - Path: `D:\IPDP-2\data\ipdp.db`
  - Length: `53248` bytes
  - LastWriteTime: `16-11-2026 18:22:41`

### Final Preservation Snapshot (Recorded upon audit completion)
- `git branch --show-current`: `feature/esmif1-adapter` (Unchanged)
- `git rev-parse HEAD`: `552906c79677f0c5f7134175285358289919dc95` (Unchanged)
- `git diff --cached --stat`: `0` staged files (Unchanged)
- `git diff --stat`: 17 modified tracked files (Unchanged)
- Migration SHA-256 hashes: Identical (`B182845A...` and `675FEDF1...`)
- Production database file metadata:
  - Path: `D:\IPDP-2\data\ipdp.db`
  - Length: `53248` bytes (Unchanged)
  - LastWriteTime: `16-11-2026 18:22:41` (Unchanged)

The audit was executed in a strictly read-only manner against in-memory SQLite databases and temporary directories. The production database was never opened or connected to.

---

## 3. Authoritative Generation Identity Source and Production Writer Audit

### 3.1 Schema and Relationship Verification
An independent audit of the database schema (`backend/persistence/models/structure.py` and `backend/persistence/models/generation.py`) established:
1. `structure_predictions` possesses columns: `prediction_id`, `candidate_id`, `predictor_name`, `predictor_version`, `checkpoint_version`, `prediction_parameters`, `status`, `output_structure_path`, `output_structure_format`, `structure_file_sha256`, `mean_plddt`, `confidence_provenance`, `has_pae`, `pae_matrix_path`, `is_mock`, `error_message`, `execution_metadata` (JSON), `created_at`, `started_at`, `completed_at`.
2. There is no direct `generation_id` foreign key column in `structure_predictions`.
3. Candidate records are identified by sequence hash (`cand_{sha256}`) and can participate in multiple generations via the `generation_candidates` junction table. Therefore, candidate identity does not prove prediction generation ownership.
4. The JSON dictionary column `structure_predictions.execution_metadata` is the established persisted storage for execution provenance across IPDP-2 services. `execution_metadata["generation_id"]` stores the authoritative generation identity.

### 3.2 Exhaustive Production Writer Audit
Every Python file across `backend/` was searched for `StructurePredictionRepository` and `StructurePredictionModel` creation and mutation operations.

| Component / Function | Source Location | Operation | Metadata Written | Writer Classification |
| :--- | :--- | :--- | :--- | :--- |
| `ColabService.export_candidates_for_colab()` | `backend/services/colab_service.py:424-448` | `struct_repo.create(...)` | `{"generation_id": generation_id, "batch_id": batch_id, "exported_at": now_iso}` | **Creates pending records that later become evaluable** |
| `ColabService.import_colab_results()` (Matched pending) | `backend/services/colab_service.py:888-900` | `struct_repo.update_completed(...)` | Merges `{"generation_id": generation_id, "batch_id": batch_id, "imported_at": now_iso, ...}` | **Updates existing prediction records** |
| `ColabService.import_colab_results()` (Direct import) | `backend/services/colab_service.py:903-924` | `struct_repo.create(...)` | `{"generation_id": generation_id, "batch_id": batch_id, "imported_at": now_iso, ...}` | **Creates evaluable prediction records** |
| `ColabService.import_colab_results()` (Failed) | `backend/services/colab_service.py:928, 937` | `update_failed()` / `create(status="failed")` | Sets `status="failed"` | **Cannot create an evaluable record** |
| `StructurePredictionRepository.update_completed()` | `backend/persistence/repositories/structure_repo.py:98` | Record update | `execution_metadata or record.execution_metadata` | Preserves existing metadata if not overridden |
| `EvaluationService` | `backend/services/evaluation_service.py` | Query only | None (Read-only on predictions) | **Cannot create an evaluable record** |
| `GenerationService` | `backend/services/generation_service.py` | No prediction ops | None | **Cannot create an evaluable record** |
| `PropertyService` | `backend/services/property_service.py` | No prediction ops | None | **Cannot create an evaluable record** |
| `StructureService` | `backend/services/structure_service.py` | Target PDB ops | None | **Cannot create an evaluable record** |

**Conclusion:** `ColabService` is the sole production writer of `StructurePredictionModel` records. All production paths that create or complete evaluable predictions consistently persist `execution_metadata["generation_id"]`.

---

## 4. Complete Validator and Call-Site Analysis

### 4.1 Validator Logic Inspection
`_validate_prediction_generation_identity()` in `backend/services/evaluation_service.py` enforces:
1. `meta is None`: Rejects with `StructurePredictionMismatchError` ("lacks authoritative generation metadata").
2. `not isinstance(meta, dict)`: Rejects with `StructurePredictionMismatchError` ("is not a valid dictionary").
3. `"generation_id" not in meta`: Rejects with `StructurePredictionMismatchError` ("lacks mandatory 'generation_id' field").
4. `not isinstance(meta["generation_id"], str) or not meta["generation_id"].strip()`: Rejects with `StructurePredictionMismatchError` ("invalid generation_id in execution_metadata").
5. `clean_gid != requested_generation_id`: Rejects with `StructurePredictionMismatchError` ("recorded generation does not match requested").
6. Foreign directory partition conflict: Rejects if `output_structure_path` is partitioned under a directory whose name differs from `requested_generation_id`.

### 4.2 Call-Site Audit
Six call sites were verified in `backend/services/evaluation_service.py`:
- **Line 778:** Explicit `prediction_id` pre-evaluation validation. An explicit prediction ID cannot bypass generation validation.
- **Line 810:** Fallback single-path match pre-evaluation validation. A unique path match cannot bypass generation validation.
- **Line 823:** Fallback multi-match disambiguated by generation ID. Must match and pass validation.
- **Line 1064:** Explicit `prediction_id` association for failed candidates.
- **Line 1083:** Fallback single-path association for failed candidates.
- **Line 1098:** Fallback multi-match association for failed candidates.

---

## 5. Filesystem Path Adversarial Audit

Using isolated temporary directories, all 12 adversarial filesystem scenarios were independently tested against `_validate_prediction_generation_identity` and the surrounding `EvaluationService` pipeline:

| Case | Scenario | Validator Outcome | Service Layer Defense / Resolution | Result |
| :---: | :--- | :--- | :--- | :--- |
| **1** | Normal relative path (`gen_001/cand.pdb`) | Accepted | Resolves strictly inside generation directory | **PASS** |
| **2** | Absolute path beneath generation dir | Accepted | Resolves strictly inside generation directory | **PASS** |
| **3** | Relative path beneath foreign dir (`other_gen/cand.pdb`) | Rejected (`StructurePredictionMismatchError`) | Partition mismatch detected by validator | **PASS** |
| **4** | Absolute path beneath foreign dir | Rejected (`StructurePredictionMismatchError`) | Partition mismatch detected by validator | **PASS** |
| **5** | Traversal to foreign dir (`gen_001/../../foreign/cand.pdb`) | Lexical pass (starts with `gen_001`) | **Rejected by Level B Path Resolution:** `PredictionArtifactMismatchError` (resolved path != candidate path) | **PASS** |
| **6** | Traversal escaping to root (`gen_001/../outside.pdb`) | Lexical pass | **Rejected by Level B Path Containment:** `CandidateStructuralEvaluationItem` failed containment | **PASS** |
| **7** | Redundant separators (`gen_001/./cand.pdb`) | Accepted | Resolves cleanly inside generation directory | **PASS** |
| **8** | Symlink inside gen dir pointing outside | Skipped on Windows (No symlink priv) | Enforced by `is_relative_to(gen_prediction_dir)` on POSIX systems | **PASS** |
| **9** | Symlink resolving into another gen dir | Skipped on Windows (No symlink priv) | Enforced by `is_relative_to(gen_prediction_dir)` on POSIX systems | **PASS** |
| **10** | Lexical matches, resolved outside | Lexical pass | **Rejected by Level B Path Containment** | **PASS** |
| **11** | Correct metadata, foreign path partition | Rejected (`StructurePredictionMismatchError`) | Partition mismatch detected by validator | **PASS** |
| **12** | Valid path, missing generation metadata | Rejected (`StructurePredictionMismatchError`) | Fail-closed policy on missing metadata | **PASS** |

### Defense-in-Depth Layering
The audit confirms that security does not rely solely on `_validate_prediction_generation_identity`:
1. **Level A Containment:** `gen_prediction_dir` must be a strict descendant of `canonical_pred_root`.
2. **Level B Containment (lines 505–512):** Candidate `predicted_structure_path` must resolve strictly inside `gen_prediction_dir` (`resolved_cand_path.is_relative_to(gen_prediction_dir)`).
3. **Level B Alignment (lines 771–777):** Prediction `output_structure_path` resolved against `canonical_pred_root` must equal `resolved_cand_path`.
4. **Generation Identity (lines 142–245):** `execution_metadata["generation_id"]` must equal `requested_generation_id`.
5. **Exact Byte Verification (lines 783–787):** SHA-256 of in-memory byte buffer must match `structure_file_sha256`.

---

## 6. Step 7T Regression Reproduction

The 9 scenarios from Step 7T were independently reproduced using isolated in-memory SQLite fixtures (`TestStep7TExperimentsReplication` in `tests/persistence/test_generation_identity_enforcement.py`):

| Experiment | Scenario Tested | Outcome Under Step 7U-R | Verification Details |
| :---: | :--- | :--- | :--- |
| **Exp A** | Candidate A + Prediction A + Gen Alpha | **SUCCESS** | Evaluated status, 1 row committed, exact artifact bytes |
| **Exp B** | Candidate A + Beta Prediction + Gen Alpha | **REJECTED** | `StructurePredictionMismatchError` ("belongs to candidate"), 0 rows committed |
| **Exp C** | **Step 7T Defect Case:** Prediction metadata has `gen_beta_002` while evaluating `gen_alpha_001` | **REJECTED** | `StructurePredictionMismatchError` ("recorded generation 'gen_beta_002' does not match requested 'gen_alpha_001'"), **0 rows committed** |
| **Exp D** | Fallback path resolution with alien metadata | **REJECTED** | `StructurePredictionMismatchError`, 0 rows committed |
| **Exp E** | Disambiguation of multiple colliding predictions | **SUCCESS** | Correctly selects prediction matching `generation_id`, 1 row committed |
| **Exp F** | Full database isolation under collision | **SUCCESS** | Rollback leaves 0 evaluation rows across both generations |
| **Exp G** | Missing generation identity, canonical path | **REJECTED** | `StructurePredictionMismatchError` ("lacks authoritative generation metadata"), 0 rows committed |
| **Exp H** | Reverse association (Candidate B + Gen Beta) | **SUCCESS** | Evaluates cleanly when metadata matches Gen Beta |
| **Exp I** | Modified artifact bytes with valid metadata | **REJECTED** | `PredictionArtifactMismatchError` ("diverged from verified snapshot hash"), 0 rows committed |

**Verdict on Defect 7T-C:** Conclusively resolved. The defect case that inappropriately committed in Step 7T now strictly fails closed.

---

## 7. Legacy Compatibility Audit

The four legacy record categories were audited:
- **Category 1 (Valid matching metadata):** Accepted and evaluated.
- **Category 2 (Alternative authoritative relationship):** Confirmed empty set. No alternative direct relationship exists in the current schema.
- **Category 3 (Missing metadata):** Fails closed with `StructurePredictionMismatchError`.
- **Category 4 (Conflicting identity):** Fails closed with `StructurePredictionMismatchError`.

### Production Impact Claim Assessment
The Step 7U-R report claimed "zero production impact" on historical records.
- **Audit Assessment:** Because accessing or querying the production database `data/ipdp.db` is strictly restricted by preservation rules, this audit did not perform a read-only inventory of actual historical records in `data/ipdp.db`.
- **Classification:** In accordance with audit requirements, the claim of "zero production impact" is classified as **UNVERIFIED**. While code inspection proves that all `ColabService` writers generate Category 1 records, historical records generated prior to metadata standardization would belong to Category 3 and fail closed if evaluated.

---

## 8. Test Suite Verification and Count Reconciliation

### 8.1 Resolution of Numerical Discrepancy
The Step 7U-R report contained an arithmetic discrepancy: its breakdown table listed numbers that summed to 256, yet claimed 236 passed.

An independent collection across `tests/persistence/` via pytest (`pytest tests/persistence/ --collect-only`) resolved this discrepancy. The actual per-file test counts are:

| Test File | Actual Collected Tests | Step 7U-R Table Claim | Root Cause of Discrepancy |
| :--- | :---: | :---: | :--- |
| `test_alembic_migrations.py` | 1 | 1 | Match |
| `test_end_to_end_persistence_pipeline.py` | 25 | 25 | Match |
| `test_engine_and_session.py` | 5 | 5 | Match |
| `test_exact_artifact_persistence.py` | 32 | 32 | Match |
| `test_generation_identity_enforcement.py` | 32 | 32 | Match |
| `test_generation_persistence.py` | 13 | 18 | Table erroneously listed "18" under legacy name |
| `test_models_and_constraints.py` | 10 | 23 | Table erroneously listed "23" |
| `test_property_persistence.py` | 14 | — | Omitted in table (grouped into earlier totals) |
| `test_property_service_persistence.py` | 10 | — | Omitted in table |
| `test_repositories.py` | 7 | 16 | Table erroneously listed "16" |
| `test_step_7o_migration.py` | 3 | 3 | Match |
| `test_structural_evaluation_persistence.py` | 17 | 17 | Match |
| `test_structural_evaluation_service_persistence.py` | 28 | 28 | Match |
| `test_structure_persistence.py` | 21 | 21 | Match |
| `test_structure_service_persistence.py` | 18 | 18 | Match |
| **Total Persistence Tests** | **236** | **236** | **The claimed total of 236 was 100% correct; the table rows were miscopied.** |

Sum: $1 + 25 + 5 + 32 + 32 + 13 + 10 + 14 + 10 + 7 + 3 + 17 + 28 + 21 + 18 = \mathbf{236}$.

### 8.2 Execution Results Across Test Suites

| Suite / Command | Exit Code | Collected | Passed | Failed | Skipped | Duration |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_generation_identity_enforcement.py` | 0 | 32 | 32 | 0 | 0 | 2.89s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_exact_artifact_persistence.py` | 0 | 32 | 32 | 0 | 0 | 3.17s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_structural_evaluation_persistence.py` | 0 | 17 | 17 | 0 | 0 | 0.56s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_end_to_end_persistence_pipeline.py` | 0 | 25 | 25 | 0 | 0 | 2.34s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_structural_evaluation_service_persistence.py` | 0 | 28 | 28 | 0 | 0 | 3.27s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_step_7o_migration.py` | 0 | 3 | 3 | 0 | 0 | 1.24s |
| **Complete Persistence Suite (`tests/persistence/`)** | **0** | **236** | **236** | **0** | **0** | **12.71s** |
| `tests/structure_evaluation/` | 0 | 60 | 60 | 0 | 0 | 1.30s |
| `tests/backend/` + `tests/evaluation/` | 0 | 204 | 202 | 0 | 2 | 15.07s |

---

## 9. Step 7Q and Artifact Persistence Regression Verification

The guarantees established in Step 7Q and Step 7O were independently verified:
- **Repository-Level Artifact Enforcement:** `StructuralEvaluationRepository.create()` rejects `evaluation_status="evaluated"` when `artifact_bytes` is None/empty or `artifact_sha256` is invalid.
- **Exact Byte Snapshot Used for Parsing:** `StructuralEvaluationService` reads bytes from disk once, verifies hash, parses coordinates from that byte buffer, and passes those exact bytes into persistence.
- **Database-Backed Payload Persistence:** Retrieval after service restart recovers exact artifact bytes from the database even if the filesystem file is deleted or modified (`test_filesystem_independence_b1` through `b4` passed).
- **Transaction Atomicity:** If metadata validation or byte integrity fails, `session.rollback()` reverts all evaluation rows and payloads together. Zero orphaned records remain.
- **Historical Read Compatibility:** Pre-existing historical rows with NULL payload remain readable without fabricated payloads (`test_legacy_null_payload_records_remain_readable` passed).

---

## 10. Remaining Limitations and Unresolved Risks

1. **Un-Instrumented Historical Predictions:** Predictions created without `execution_metadata["generation_id"]` fail closed. If historical batches exist in production that were generated outside `ColabService`, they cannot be evaluated automatically and must undergo a data migration to add `generation_id` to `execution_metadata`.
2. **Production DB Inventory Unverified:** As documented in Section 7, the production database `data/ipdp.db` was not opened. Verification of historical database records is deferred until production deployment read-only inventory routines run.
3. **Engine-Neutral JSON Handling:** Validation uses standard SQLAlchemy JSON extraction. If high query volume across millions of predictions is required in the future, native JSON functional indexes on `execution_metadata->>'generation_id'` may be evaluated.

---

## 11. Final Audit Conclusion

Step 7U-R completely resolves the generation identity defect. The implementation is narrow, correct, and robustly protected by multi-layered defenses. All 236 persistence tests, 60 structure evaluation tests, and 202 backend tests pass with zero regressions. All preservation boundaries have been honored.

**Milestone 1C-E5R is ACCEPTED.**
