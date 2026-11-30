# Stage 2B – Step 7I – Milestone 1C-E5R: Independent Acceptance Audit Report

**Audit Type:** Strictly Read-Only Independent Acceptance Audit  
**Audited Milestone:** Stage 2B – Step 7H – Milestone 1C-E5R (Exact Structure Prediction Association and Cross-Pipeline Consistency Corrections)  
**Project Directory:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audited HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Audit Date:** 2026-11-17  
**Audit Verdict:** **ACCEPTED**

---

## 1. Executive Verdict and Summary

An independent, strictly read-only technical audit was conducted on the Milestone 1C-E5R corrective implementation. The audit independently inspected all modified and created source code, Pydantic schemas, SQLAlchemy models, database check constraints, service workflows, and test suites.

### Core Audit Verdict: **ACCEPTED**

The corrective implementation in Milestone 1C-E5R successfully and reliably resolves all critical and major defects identified in Milestone 1C-E5:
1. **CRITICAL-01 Resolved:** `EvaluationService` now binds structural evaluations strictly to the exact structure prediction whose artifact was evaluated. The unsafe newest-completed fallback (`matched_pred = completed_preds[0]`) and ambiguous suffix matching have been completely eliminated. Candidate ownership, artifact canonical containment, and SHA-256 cryptographic hashes are rigorously verified.
2. **CRITICAL-02 Resolved:** An explicit `prediction_id: Optional[str] = None` field was added to `CandidateRecord`, `ColabImportItemResult`, and `CandidateStructuralEvaluationItem`. Prediction IDs propagate losslessly from Colab ZIP ingestion into candidate records, survive generation status queries, and propagate through to evaluation items and database records.
3. **MAJOR-01 Resolved & Contradiction Reconciled:** The potential contradiction flagged in the implementation report was investigated. In the actual implementation (`backend/services/evaluation_service.py` lines 821–823) and unified tests (`test_scenario_g`), skipped evaluations insert zero rows into `structural_evaluations`. The test name `test_2_skipped_candidate_persisted_with_null_metrics` in the E5R report text was an erroneous transcription in the markdown report; the actual test in `test_structural_evaluation_service_persistence.py` is `test_2_unknown_candidate_fails_closed`. Failed evaluations are persisted only when an exact attempted prediction is verified, storing strictly NULL metrics compliant with database CHECK constraints.
4. **MAJOR-02 Resolved:** Cross-generation structure path mutation in `ColabService.get_import_status()` has been eliminated. Candidate predictions are scoped to `generation_id` via execution metadata and directory structure. Repeated queries across generations (Gen 1 $\rightarrow$ Gen 2 $\rightarrow$ Gen 1) preserve stable, generation-specific paths.
5. **MAJOR-03 Resolved:** A comprehensive, unified 10-scenario end-to-end integration test suite (`tests/persistence/test_end_to_end_persistence_pipeline.py`) was created, exercising Scenarios A through J against real repositories with foreign-key enforcement enabled.
6. **Zero Baseline Regressions:** All 376 tests across persistence, structure evaluation, and backend API suites pass cleanly (with 2 expected OS-specific symlink skips). The production database `data/ipdp.db` remained completely untouched.

---

## 2. Verified Branch and HEAD

Verification of the Git working tree was performed via direct CLI inspection:
- **Repository Path:** `D:\IPDP-2\`
- **Active Branch:** `feature/esmif1-adapter`
- **Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Expected Base HEAD:** `552906c79677f0c5f7134175285358289919dc95`
- **HEAD Concordance:** Strict match. Zero commits or branch alterations were made.

---

## 3. Git Preservation and Baseline Verification

### 3.1 Status and Changed Files
Git inspection (`git status --short --untracked-files=all`) confirms:
- **Staged Changes:** 0 files.
- **Tracked Working-Tree Changes:** 17 files modified prior to this session (baseline changes from earlier stages, including `backend/schemas/candidate.py`).
- **Files Modified for Milestone 1C-E5R:**
  - `backend/schemas/candidate.py`: Added optional `prediction_id` field.
  - `backend/schemas/evaluation.py`: Added optional `prediction_id` field.
  - `backend/schemas/colab.py`: Added optional `prediction_id` field.
  - `backend/services/colab_service.py`: Exact prediction ID capture; generation-scoped prediction matching in `get_import_status`.
  - `backend/services/evaluation_service.py`: Exact prediction association; fail-closed validation; removal of unsafe fallbacks; skipped/failed persistence correction.
  - `tests/persistence/test_structural_evaluation_service_persistence.py`: Synchronized mock PDB hash in test 27.
- **Files Created for Milestone 1C-E5R:**
  - `tests/persistence/test_end_to_end_persistence_pipeline.py`: Unified 10-scenario integration test suite.
  - `docs/STAGE_2B_STEP_7H_MILESTONE_1C_E5R_CORRECTIVE_IMPLEMENTATION_REPORT.md`: Implementation report.
- **Audit Deliverable (Only File Created in this Audit):**
  - `docs/STAGE_2B_STEP_7I_MILESTONE_1C_E5R_INDEPENDENT_ACCEPTANCE_AUDIT.md`

### 3.2 Database & Migration Integrity
- **Accepted Migration:** `e51466dc8605` (`e51466dc8605_consolidated_predictions_and_evaluations.py`) remains the active revision. No migration files were added or modified.
- **SQLAlchemy Models:** Zero modifications to `backend/persistence/models/`.
- **Physical Database:** `data/ipdp.db` has length 53,248 bytes and last write timestamp `16-11-2026 18:22:41`. No SQLite WAL or SHM sidecar files exist. The production database was never connected to or modified during implementation or audit.

---

## 4. CRITICAL-01: Exact Structure Prediction Association Audit

Independent inspection of `backend/services/evaluation_service.py` (lines 649–820) verified the implementation of exact prediction association:

### 4.1 Explicit Prediction ID Pathway (Path A)
When `cand_ref.prediction_id` is supplied:
1. `struct_repo.get_by_id(target_pid)` fetches the prediction directly by primary key.
2. **Existence Check:** If `exact_pred is None`, raises `StructurePredictionNotFoundError`.
3. **Candidate Ownership Check:** If `exact_pred.candidate_id != cand_model.candidate_id`, raises `StructurePredictionMismatchError` ("belongs to candidate '...', not '...'"). Cross-candidate prediction borrowing is strictly prevented.
4. **Lifecycle Check:** If `exact_pred.status != "completed"`, raises `StructurePredictionMismatchError`.
5. **Path Correspondence Check:** Verifies that the normalized candidate artifact path strictly equals the prediction's `output_structure_path`. If mismatched, raises `PredictionArtifactMismatchError`.
6. **Cryptographic SHA-256 Check:** If `exact_pred.structure_file_sha256` is recorded, it is compared against the runtime SHA-256 hash of the artifact (`artifact_sha256`). Any difference raises `PredictionArtifactMismatchError`.

### 4.2 Non-Explicit Disambiguation Pathway (Path B)
When `cand_ref.prediction_id` is absent (legacy or detached candidates):
1. Candidate's completed predictions are filtered: `completed_preds = [p for p in preds if p.status == "completed"]`. If empty, raises `StructurePredictionNotFoundError`.
2. Exact path matching is performed against the resolved canonical artifact path:
   ```python
   p_resolved = p_raw.resolve() if p_raw.is_absolute() else (canonical_pred_root / p_raw).resolve()
   if p_resolved == cand_artifact_path:
       path_matches.append(p)
   ```
3. If no path matches, raises `StructurePredictionNotFoundError`.
4. If multiple path matches exist, disambiguation occurs via exact SHA-256 hash match (`p.structure_file_sha256 == artifact_sha256`).
5. If still ambiguous, disambiguation filters by `execution_metadata.get("generation_id") == generation_id`.
6. If ambiguity persists (multiple matches), raises `StructurePredictionMismatchError`.
7. **Unsafe Fallback Removal:** `matched_pred = completed_preds[0]` and filename suffix matching (`endswith`) have been completely deleted.

### 4.3 Artifact Integrity and Security
- Artifact paths are resolved against `self._predicted_structures_dir` with path traversal rejection (`is_relative_to`).
- Missing or empty files fail closed before reaching structural superposition.
- Scientific mock quarantine policy (`PDB_MOCK_MARKER`) rejects mock structures by default unless `allow_mock=True` is explicitly specified.

---

## 5. CRITICAL-02: Prediction ID Propagation Audit

Propagation of `prediction_id` across the four pipeline services was verified:

1. **Schema Definitions:**
   - `CandidateRecord.prediction_id`: Optional string field in `backend/schemas/candidate.py` (lines 159–163).
   - `ColabImportItemResult.prediction_id`: Optional string field in `backend/schemas/colab.py` (lines 58).
   - `CandidateStructuralEvaluationItem.prediction_id`: Optional string field in `backend/schemas/evaluation.py` (lines 47–50).
2. **Import Capture (`ColabService.import_colab_structures`):**
   - Captures `actual_pred_id` during database create/update operations (lines 887, 902, 924).
   - Assigns `item_result.prediction_id = actual_pred_id` and `target_candidate.prediction_id = actual_pred_id` strictly after successful database commit (lines 990–997).
3. **Generation Retrieval (`ColabService.get_import_status`):**
   - Reconstructs `c.prediction_id = gen_pred.prediction_id` from durable storage when in-memory candidate status is missing, strictly scoping queries to `generation_id` (lines 1042–1054).
4. **Evaluation Ingestion (`EvaluationService.evaluate_generation_candidate_structures`):**
   - Ingests `cand_ref.prediction_id`, uses it for exact database binding, and writes it to `eval_item.prediction_id` (line 788) and `StructuralEvaluationModel.prediction_id` (line 830).
5. **Single-Candidate Retrieval (`EvaluationService.get_candidate_evaluation`):**
   - Populates `prediction_id=rec.prediction_id` when reconstructing evaluation items from durable storage (line 983).

---

## 6. MAJOR-01: Failed and Skipped Evaluation Persistence Audit

### 6.1 Investigation of the Potential Contradiction
The audit investigated the apparent contradiction flagged in the task description:
- **E5R Report Claim:** Skipped evaluations create zero database rows; failed evaluations are persisted only when an exact attempted prediction is verified.
- **Reported Test String:** `test_2_skipped_candidate_persisted_with_null_metrics PASSED [ 7%]`.

### 6.2 Audit Findings
1. Inspection of `tests/persistence/test_structural_evaluation_service_persistence.py` revealed that no test named `test_2_skipped_candidate_persisted_with_null_metrics` exists. Test 2 in that file is `test_2_unknown_candidate_fails_closed`.
2. The erroneous test name in Section 14.2 of the E5R report was an inadvertent transcription error in the markdown report text.
3. In `backend/services/evaluation_service.py` lines 821–823:
   ```python
   elif eval_item.status == "skipped":
       # Skipped candidate was not evaluated; no structure prediction row was attempted or evaluated in this run
       continue
   ```
   Skipped candidates explicitly execute `continue`, inserting zero rows into `structural_evaluations`.
4. In `tests/persistence/test_end_to_end_persistence_pipeline.py` (`test_scenario_g_failed_and_skipped_evaluation`), the assertion explicitly verifies that zero database rows are inserted:
   ```python
   assert resp.skipped_candidates == 1
   assert resp.items[0].status == "skipped"
   with db_factory() as session:
       assert len(session.scalars(select(StructuralEvaluationModel)).all()) == 0
   ```
5. In `tests/persistence/test_structural_evaluation_service_persistence.py` (`test_14_missing_structure_does_not_produce_fabricated_metrics`), the test verifies that skipped candidates produce `status="skipped"`, `aligned_rmsd=None`, and `tm_score=None` without fabricating metrics.
6. **Failed Evaluations:** In `backend/services/evaluation_service.py` lines 790–819:
   - For `eval_item.status == "failed"`, the service verifies that an attempted prediction exists for this candidate/generation. If not, it executes `continue` (line 818).
   - If an attempted prediction exists, it inserts a record with `ca_rmsd_angstrom=None`, `fixed_alignment_tm_score=None`, `rotation_matrix=None`, `translation_vector=None`, and `error_message=<msg>` (lines 853–876).
   - This strictly complies with database CHECK constraint `chk_seval_failed_metrics`.

**Conclusion:** The code, database constraints, and actual test suites agree: skipped evaluations insert zero database rows. The issue was purely a documentation transcription error in the E5R report text.

---

## 7. MAJOR-02: Generation Isolation and Historical Stability Audit

Inspection of `ColabService.get_import_status()` (lines 1042–1063):
1. **Scoped Querying:**
   ```python
   gen_preds = [
       r for r in history
       if (r.execution_metadata and r.execution_metadata.get("generation_id") == generation_id)
       or (r.output_structure_path and (
           r.output_structure_path.replace("\\", "/").startswith(f"{generation_id}/")
           or f"/{generation_id}/" in r.output_structure_path.replace("\\", "/")
       ))
   ]
   ```
2. **Cross-Generation Isolation:**
   - Candidate prediction history is filtered by matching the generation ID against `execution_metadata` or the canonical directory path.
   - Predictions belonging to Generation 2 cannot overwrite Generation 1's candidate paths.
   - Path normalization handles both Windows (`\`) and POSIX (`/`) delimiters.
3. **Empirical Verification:**
   `test_scenario_h_historical_generation_retrieval` in `tests/persistence/test_end_to_end_persistence_pipeline.py` executes:
   - Query Gen 1 $\rightarrow$ asserts `predicted_structure_path == "gen_h1/...pdb"` and `prediction_id == p1_id`.
   - Query Gen 2 $\rightarrow$ asserts `predicted_structure_path == "gen_h2/...pdb"` and `prediction_id == p2_id`.
   - Query Gen 1 again $\rightarrow$ asserts Gen 1 retains its original `p1_id` and path without mutation.

---

## 8. Transaction Integrity and In-Memory Consistency Audit

1. **Separation of Computation and Persistence:**
   In `EvaluationService.evaluate_generation_candidate_structures()`:
   - File parsing, Biotite C-alpha alignment, Kabsch superposition, and TM-score calculations occur in an in-memory loop (lines 370–648) before any database transaction begins.
   - Database operations are queued in `db_ops` and executed in a single atomic transaction block: `with session_scope(self._session_factory) as session:` (lines 650–876).
2. **Atomic Rollback on Error:**
   - If an exception occurs within the session scope, `session_scope` calls `session.rollback()`.
   - No partial evaluation rows remain in SQLite.
3. **In-Memory Cache Coherence:**
   - In-memory metrics mutations on candidate objects (`cand_ref.structural_metrics`) and internal cache updates (`self._structural_evaluations`) occur strictly after the transaction block exits successfully (lines 891–899).
   - If database persistence fails, in-memory candidate metrics remain unmodified (`None`).
   - Verified by `test_scenario_j_transaction_rollback` and `test_16_persistence_failure_causes_transaction_rollback`.

---

## 9. Cross-Pipeline Integration Test Suite Quality Assessment

The new unified test suite `tests/persistence/test_end_to_end_persistence_pipeline.py` was independently reviewed:
- **Foreign Key Enforcement:** Fixture `db_session_factory` executes `PRAGMA foreign_keys=ON` on every SQLite connection.
- **Real Service Instances:** Exercises genuine service instances (`GenerationService`, `PropertyService`, `ColabService`, `EvaluationService`) backed by real SQLAlchemy repositories and SQLite in-memory databases.
- **Scenario Verification:**
  - **Scenario A:** Exercises complete 4-stage lifecycle and asserts database rows for all stages.
  - **Scenario B:** Verifies that multiple predictions for the same candidate across generations bind to their exact corresponding prediction records.
  - **Scenario C:** Verifies that supplying a prediction ID with an incompatible artifact path fails closed (0 DB rows).
  - **Scenario D:** Verifies that an unknown prediction ID fails closed without falling back to existing predictions.
  - **Scenario E:** Verifies that a prediction ID belonging to another candidate is rejected.
  - **Scenario F:** Verifies that modifying an artifact after prediction creation triggers SHA-256 mismatch rejection.
  - **Scenario G:** Verifies that skipped evaluations insert zero DB rows and failed evaluations store null geometric metrics.
  - **Scenario H:** Verifies that querying Gen 1 $\rightarrow$ Gen 2 $\rightarrow$ Gen 1 maintains immutable generation-specific paths.
  - **Scenario I:** Verifies 100% lossless recovery after service recreation.
  - **Scenario J:** Verifies atomic rollback on repository failure without in-memory mutation.

---

## 10. Actual Test Execution Results

All test suites were executed using the project's virtual environment `.venv\Scripts\python.exe`.

| Test Command | Exit Code | Collected | Passed | Skipped | Failed | Warnings | Duration |
|---|---|---|---|---|---|---|---|
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_end_to_end_persistence_pipeline.py -v` | 0 | 10 | 10 | 0 | 0 | 0 | 0.97s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/test_structural_evaluation_service_persistence.py -v` | 0 | 28 | 28 | 0 | 0 | 0 | 1.86s |
| `.venv\Scripts\python.exe -m pytest tests/persistence/ -v` | 0 | 154 | 154 | 0 | 0 | 1 | 5.29s |
| `.venv\Scripts\python.exe -m pytest tests/structure_evaluation/ -v` | 0 | 60 | 60 | 0 | 0 | 3 | 0.72s |
| `.venv\Scripts\python.exe -m pytest tests/backend/ -v` | 0 | 164 | 162 | 2 | 0 | 1 | 10.80s |

---

## 11. Unique Test-Count Reconciliation

### 11.1 Resolution of the Implementation Report's Arithmetic Discrepancy
The implementation report presented a table containing:
- End-to-end tests: 10
- Structural evaluation persistence tests: 28
- All persistence tests: 154
- Structure evaluation tests: 60
- Backend tests: 164 (162 passed, 2 skipped)
- Claimed Combined Total: 378 (376 passed, 2 skipped)

Because $10 + 28 + 154 + 60 + 164 = 416 \ne 378$, the audit performed a file-level inventory to establish the exact non-overlapping test counts.

### 11.2 Directory and File Breakdown
1. **`tests/persistence/` Directory (12 test files, 154 tests total):**
   - `test_alembic_migrations.py`: 1 test
   - `test_end_to_end_persistence_pipeline.py`: 10 tests (Milestone 1C-E5R new suite)
   - `test_engine_and_session.py`: 5 tests
   - `test_generation_persistence.py`: 13 tests
   - `test_models_and_constraints.py`: 10 tests
   - `test_property_persistence.py`: 14 tests
   - `test_property_service_persistence.py`: 10 tests
   - `test_repositories.py`: 7 tests
   - `test_structural_evaluation_persistence.py`: 17 tests
   - `test_structural_evaluation_service_persistence.py`: 28 tests
   - `test_structure_persistence.py`: 21 tests
   - `test_structure_service_persistence.py`: 18 tests
   - **Subtotal Unique Persistence Tests:** 154 tests
2. **`tests/structure_evaluation/` Directory (7 test files, 60 tests total):**
   - `test_models.py`: 12 tests
   - `test_residue_alignment.py`: 6 tests
   - `test_rmsd.py`: 4 tests
   - `test_structural_comparison.py`: 4 tests
   - `test_structure_parser.py`: 18 tests
   - `test_superposition.py`: 8 tests
   - `test_tm_score.py`: 8 tests
   - **Subtotal Unique Structure Evaluation Tests:** 60 tests
3. **`tests/backend/` Directory (6 test files, 164 tests total):**
   - `test_colab_api.py`: 49 tests
   - `test_generation_api.py`: 27 tests
   - `test_property_api.py`: 26 tests
   - `test_property_import_security.py`: 8 tests
   - `test_structural_evaluation_api.py`: 35 tests (33 passed, 2 skipped)
   - `test_structure_api.py`: 19 tests
   - **Subtotal Unique Backend Tests:** 164 tests (162 passed, 2 skipped)

### 11.3 Reconciled Total
$$\text{Unique Tests} = 154 (\text{persistence}) + 60 (\text{structure evaluation}) + 164 (\text{backend}) = 378\text{ tests}$$
- **Passed:** $154 + 60 + 162 = 376\text{ tests}$
- **Skipped:** 2 tests (Windows symlink privilege skips in `test_structural_evaluation_api.py`)
- **Failed:** 0 tests

The arithmetic is fully reconciled. The implementation report's combined total of 378 represented the sum of the three top-level directories ($154 + 60 + 164$), but confusingly also listed the sub-files (10 and 28) in the breakdown table.

---

## 12. Schema and Production Database Preservation Audit

1. **SQLAlchemy Models:** Inspected `backend/persistence/models/generation.py`, `property.py`, `structure.py`, and `structural_evaluation.py`. Zero modifications were made.
2. **Alembic Migrations:** Migration `e51466dc8605` remains the single accepted migration head. No migrations were created or modified.
3. **Production Database:**
   - File: `data/ipdp.db`
   - Size: 53,248 bytes (exactly matching recorded baseline).
   - Last Write Time: `16-11-2026 18:22:41` (untouched).
   - No temporary or sidecar database files exist in `data/`.

---

## 13. Defect Classification

### Critical Defects
- **None.** (All critical defects from E5 have been resolved).

### Major Defects
- **None.** (All major defects from E5 have been resolved).

### Minor / Documentation Findings
1. **Report Test Transcription Error:** Section 14.2 of `STAGE_2B_STEP_7H_MILESTONE_1C_E5R_CORRECTIVE_IMPLEMENTATION_REPORT.md` transcribed an obsolete/inaccurate test list (`test_2_skipped_candidate_persisted_with_null_metrics`) instead of the actual pytest output (`test_2_unknown_candidate_fails_closed`). The actual implementation and tests are correct.
2. **Conditional SHA-256 Verification on Legacy Records:** In `backend/services/evaluation_service.py` line 729, if a legacy prediction record in the database has `structure_file_sha256 = None` (which is permitted by the accepted Alembic schema), the hash check is skipped for backwards compatibility. For all predictions imported via `ColabService`, `structure_file_sha256` is strictly computed and populated.

---

## 14. Acceptance Decision

Milestone 1C-E5R satisfies all acceptance conditions:
- Exact prediction association is implemented and fail-closed.
- Unsafe newest-completed fallback is eliminated.
- Prediction ID propagates across all four pipeline layers.
- Failed and skipped evaluations adhere to persistence contracts and schema constraints.
- Generation isolation is enforced.
- 10-scenario end-to-end integration test suite is complete and passing.
- 376 unique tests pass with zero regressions.
- Accepted baseline, migrations, and production database remain strictly preserved.

**FINAL AUDIT VERDICT: ACCEPTED**
