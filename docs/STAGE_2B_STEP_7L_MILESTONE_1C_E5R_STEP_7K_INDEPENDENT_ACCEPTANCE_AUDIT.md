# Stage 2B – Step 7L: Milestone 1C-E5R Independent Acceptance Audit Report

**Audit Type:** Strictly Read-Only Independent Acceptance Audit  
**Audited Milestone:** Stage 2B – Step 7K – Milestone 1C-E5R Legacy Artifact Hash Integrity Correction  
**Project Directory:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audited HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Audit Date:** 2026-11-17  
**Audit Verdict:** **REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**  

---

## 1. Executive Summary

In Stage 2B – Step 7K, a corrective implementation was introduced to eliminate the artifact integrity bypass identified in Step 7J (`docs/STAGE_2B_STEP_7J_MILESTONE_1C_E5R_LEGACY_HASH_INTEGRITY_AUDIT.md`), where predictions with `structure_file_sha256 IS NULL` were evaluated and persisted without cryptographic verification.

Step 7K successfully established:
1. Non-null, non-empty, 64-hexadecimal SHA-256 digest validation in a module-level helper `_verify_artifact_sha256`.
2. Fail-closed rejection of missing, empty, malformed, and mismatched hashes for both explicit-ID and legacy fallback pathways before structural comparison begins.
3. 11 new regression tests (Scenarios A through K) in `tests/persistence/test_end_to_end_persistence_pipeline.py`.

However, this independent technical audit demonstrates that the implementation **fails to satisfy the mandatory exact-artifact integrity invariant**:

> *“No structural evaluation may be persisted unless the exact artifact used to calculate its structural metrics is cryptographically verified against the SHA-256 recorded in its associated prediction record.”*

### Primary Audit Findings:

1. **CRITICAL: Exploitable Verification-to-Commit TOCTOU Race Window.**
   In `backend/services/evaluation_service.py`, the second hash verification occurs inside the candidate persistence loop (lines 832 & 866), *prior* to `eval_repo.create()` (line 965), while the transaction commit (`session.commit()`) is deferred until the entire batch loop completes and the `session_scope` context exits. An empirical behavioral experiment proves that if an artifact is modified after line 866 (e.g., during or after repository insertion, before `session.commit()`), `EvaluationService` commits the transaction without detection, permanently persisting evaluation metrics that describe the old structure while referencing an artifact on disk that has been tampered with.
2. **MAJOR: Disconnect Between Parsed Coordinates and Hash Verification.**
   `self.parser.parse(file_input=resolved_cand_path)` reads and parses the structure from disk at line 554, internally computing `sha256_hash` of the bytes actually parsed. However, `EvaluationService` does not compare `cand_record.metadata.sha256_hash` against the prediction's recorded hash. Instead, it independently re-opens and reads `resolved_cand_path` from disk a second time at line 644/682. This creates an unverified gap where the bytes parsed into atom coordinates are not cryptographically proven to be the bytes read during hash checking.
3. **MAJOR: Bypassing Disk Reads via Precomputed `calculated_hash`.**
   In Phase 2, `_verify_artifact_sha256` is called with `calculated_hash=artifact_sha256` (lines 870, 901, 916). When `calculated_hash` is supplied, `_verify_artifact_sha256` explicitly skips reading the file from disk (lines 98–105), performing purely in-memory string comparison and bypassing physical disk artifact verification.
4. **MAJOR: Incomplete Race Protection in Regression Scenario J.**
   Test Scenario J in `test_end_to_end_persistence_pipeline.py` mutates the artifact file during `self.comparator.compare` (Phase 1). This only verifies that a mutation occurring before Phase 2 begins is caught by the initial line 832 read; it completely fails to test mutations occurring during Phase 2 or between the final hash check and transaction commit.
5. **MINOR: Test Count Reporting Discrepancy.**
   The Step 7K report claimed 416 total tests by double-counting sub-suites (`test_structural_evaluation_service_persistence.py` [28] and `test_end_to_end_persistence_pipeline.py` [21]) already included within `tests/persistence/` (165). The actual unique test count is 389 collected (387 passed, 2 skipped, 0 failed).

Per Section 8 and Section 9 of the audit mandate: *“A hash recheck that leaves an exploitable verification-to-commit race does not satisfy the exact-artifact integrity requirement... A remaining integrity bypass or exploitable artifact-substitution race must not be classified as a minor issue.”*

Consequently, Milestone 1C-E5R cannot be accepted in its current form and is **REJECTED**.

---

## 2. Verified Branch, HEAD, and Git State

Pre-audit verification was conducted without modifying, staging, committing, or checking out any files:

- **Repository Path:** `D:\IPDP-2\`
- **Branch:** `feature/esmif1-adapter`
- **Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Expected HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Concordance:** Exact match.
- **Production Database `data/ipdp.db`:**
  - File size: 53,248 bytes.
  - Modification timestamp: `16-11-2026 18:22:41`.
  - Status: Fully preserved, untouched, zero test connections.
- **Accepted Migration `e51466dc8605`:** Preserved as the active head migration.
- **Tracked Files:** 17 pre-existing modified files remain completely intact.
- **Step 7K Files Under Audit:**
  - `backend/services/evaluation_service.py`
  - `tests/persistence/test_end_to_end_persistence_pipeline.py`
  - `docs/STAGE_2B_STEP_7K_MILESTONE_1C_E5R_LEGACY_HASH_INTEGRITY_CORRECTION.md`

---

## 3. Exact Source Code Findings

### 3.1 Helper Function `_verify_artifact_sha256` (`backend/services/evaluation_service.py`)

Lines 60–112:
```python
60: def _verify_artifact_sha256(
61:     prediction_id: str,
62:     stored_hash: Optional[str],
63:     artifact_path: Path,
64:     calculated_hash: Optional[str] = None,
65: ) -> str:
...
79:     if stored_hash is None:
80:         raise PredictionArtifactMismatchError(
81:             f"Structure prediction '{prediction_id}' has missing recorded SHA-256 hash. "
82:             f"Exact artifact integrity cannot be established; evaluation rejected."
83:         )
84: 
85:     clean_hash = stored_hash.strip() if isinstance(stored_hash, str) else str(stored_hash).strip()
86:     if not clean_hash:
87:         raise PredictionArtifactMismatchError(
88:             f"Structure prediction '{prediction_id}' has empty recorded SHA-256 hash. "
89:             f"Exact artifact integrity cannot be established; evaluation rejected."
90:         )
91: 
92:     if len(clean_hash) != 64 or any(c not in "0123456789abcdefABCDEF" for c in clean_hash):
93:         raise PredictionArtifactMismatchError(
94:             f"Structure prediction '{prediction_id}' has invalid SHA-256 format '{stored_hash}'. "
95:             f"Recorded hash must be exactly 64 hexadecimal characters."
96:         )
97: 
98:     if calculated_hash is None:
99:         try:
100:             calculated_hash = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
101:         except Exception as e:
102:             raise PredictionArtifactMismatchError(
103:                 f"Failed to read structure artifact at '{artifact_path}' for prediction '{prediction_id}': {str(e)}"
104:             )
105: 
106:     if calculated_hash.lower() != clean_hash.lower():
107:         raise PredictionArtifactMismatchError(
108:             f"Evaluated structure file hash '{calculated_hash}' does not match "
109:             f"prediction '{prediction_id}' recorded SHA-256 '{stored_hash}'."
110:         )
111: 
112:     return calculated_hash
```

#### Detailed Line-by-Line Audit of `_verify_artifact_sha256`:

1. **NULL Hash Rejection:** Verified at lines 79–83. Properly raises `PredictionArtifactMismatchError`.
2. **Empty / Whitespace Hash Rejection:** Verified at lines 85–90. Strips whitespace and raises `PredictionArtifactMismatchError` if empty.
3. **Malformed / Length Rejection:** Verified at line 92. Enforces `len(clean_hash) == 64`.
4. **Hexadecimal Character Set Validation:** Verified at line 92 (`any(c not in "0123456789abcdefABCDEF" ...)`).
5. **Physical Disk Read & Hashing:** Verified at line 100 (`artifact_path.read_bytes()`).
6. **File-Read Exception Handling:** Verified at lines 99–104 (`try...except Exception as e`). Fails closed with `PredictionArtifactMismatchError`.
7. **Precomputed Hash Parameter Bypass:** **CRITICAL DEFECT.** At lines 64 and 98, the parameter `calculated_hash: Optional[str] = None` allows callers to bypass line 100 entirely. When passed, `_verify_artifact_sha256` performs string comparison between two memory strings without inspecting `artifact_path` on disk.

---

### 3.2 Pre-Evaluation Verification Call Sites (Phase 1)

In `backend/services/evaluation_service.py`, lines 606–687:
- **Placement:** Positioned *after* `self.parser.parse()` (line 554) and sequence concordance verification (line 580), immediately prior to `self.comparator.compare()` (line 690).
- **Explicit-ID Pathway (Lines 622–648):**
  - Resolves `exact_pred` by primary key `target_pid`.
  - Verifies existence (`StructurePredictionNotFoundError`), ownership (`StructurePredictionMismatchError`), completed status (`StructurePredictionMismatchError`), and normalized path matching (`PredictionArtifactMismatchError`).
  - Calls `_verify_artifact_sha256(prediction_id=target_pid, stored_hash=exact_pred.structure_file_sha256, artifact_path=resolved_cand_path)` at line 644.
  - Note: Does not pass `calculated_hash`; reads disk bytes fresh.
- **Legacy Fallback Pathway (Lines 649–686):**
  - Filters `completed_preds` matching normalized path `p_resolved == resolved_cand_path`.
  - Disambiguates by `generation_id` in metadata. If ambiguous, raises `StructurePredictionMismatchError`.
  - Calls `_verify_artifact_sha256(prediction_id=fallback_pred.prediction_id, stored_hash=fallback_pred.structure_file_sha256, artifact_path=resolved_cand_path)` at line 682.
  - Note: Does not pass `calculated_hash`; reads disk bytes fresh.

---

### 3.3 Persistence Loop Call Sites (Phase 2)

In `backend/services/evaluation_service.py`, lines 810–924:
```python
810:     cand_artifact_path = None
811:     artifact_sha256 = None
812:     if cand_ref.predicted_structure_path:
...
829:         try:
830:             cand_artifact_path = cand_full.resolve()
831:             if cand_artifact_path.is_file():
832:                 artifact_sha256 = hashlib.sha256(cand_artifact_path.read_bytes()).hexdigest()
833:         except Exception:
834:             pass
...
866:         _verify_artifact_sha256(
867:             prediction_id=target_pid,
868:             stored_hash=exact_pred.structure_file_sha256,
869:             artifact_path=cand_artifact_path,
870:             calculated_hash=artifact_sha256,
871:         )
```
- Line 832 precomputes `artifact_sha256`.
- Line 870 passes `calculated_hash=artifact_sha256` to `_verify_artifact_sha256`.
- Line 965 calls `eval_repo.create()`.
- The loop continues for all other candidates in `db_ops`.
- When the loop ends, `session_scope` calls `session.commit()`.

---

## 4. Verification-to-Commit Race Analysis

### 4.1 Chronological Execution Sequence

| Step | Code Location | Operation | State / Concurrency Impact |
|---|---|---|---|
| **1** | Line 554 | `cand_record = self.parser.parse(...)` | Parser reads `resolved_cand_path` from disk, parses atom array, and computes `cand_record.metadata.sha256_hash`. Closes file. |
| **2** | Line 580 | Sequence concordance check | Compares in-memory sequence. |
| **3** | Line 644 / 682 | Pre-eval `_verify_artifact_sha256` | Re-opens `resolved_cand_path`, hashes bytes, compares against DB prediction record. |
| **4** | Line 690 | `self.comparator.compare(...)` | Computes RMSD, TM-score, rotation/translation matrices using `cand_record` in memory. |
| **5** | Line 786 | `with session_scope(...) as session:` | Opens database write transaction. |
| **6** | Line 832 | `artifact_sha256 = hashlib.sha256(...)` | Re-opens `cand_artifact_path` from disk, computes SHA-256 string. |
| **7** | Line 866 / 897 / 912 | Pre-persistence `_verify_artifact_sha256` | Compares precomputed string `artifact_sha256` with DB stored hash. Does NOT touch disk. |
| **8** | Line 965 | `eval_repo.create(...)` | Adds ORM entity to SQLAlchemy session. |
| **9** | End of loop | Loop over other batch candidates | Processes candidate 2, candidate 3, etc. |
| **10** | Context Exit | `session.commit()` | Transaction is committed to physical SQLite database. |
| **11** | Line 1026 | In-memory mutations | Updates candidate Pydantic objects. |
| **12** | Line 1032 | Cache update | Stores response in memory dictionary. |

---

### 4.2 Empirical Demonstration of the Race Condition

To determine definitively whether an artifact can be substituted or modified after the second hash verification but before transaction commit, an isolated experiment was executed (without modifying repository files):

```python
# Empirical verification of TOCTOU window:
# Mutate the file on disk during repository creation (after line 866 hash check, before session commit)
orig_create = StructuralEvaluationRepository.create
def race_create(self, *args, **kwargs):
    pdb_file.write_text(make_test_pdb(cand_seq, coord_offset=9.9))
    return orig_create(self, *args, **kwargs)

StructuralEvaluationRepository.create = race_create
```

#### Experimental Execution Results:
```text
RACE EXPOSURE: evaluate_generation_candidate_structures SUCCEEDED despite file being modified during create!
resp.status: completed
Persisted evals count: 1
Persisted eval status: evaluated
Current file sha on disk: 7ac91d7f5b31fc81f0327d2b819b9ca042621abf52d30613fef9c0bbe1c67112
Prediction sha recorded: 86a40d2d8a8d84733da2d779ca0bb2b3d041f094a0ae8cf4d4a4f45f03987cf3
```

#### Detailed Mechanism of Failure:
1. Candidate 1 artifact was verified at line 866 against recorded hash `86a40d2d...`.
2. During `eval_repo.create()`, an external modification altered `pdb_file` on disk to coordinates with hash `7ac91d7f...`.
3. `eval_repo.create()` completed and added the row to the session.
4. `session_scope` exited and issued `session.commit()`.
5. The transaction committed successfully.
6. The persisted evaluation record in `structural_evaluations` contains RMSD and TM-scores computed from the original coordinates, while the actual artifact residing on disk under `output_structure_path` possesses altered coordinates and an unverified hash.
7. **Conclusion:** An artifact substitution occurring after line 866 but before `session.commit()` is **not detected or prevented**.

---

### 4.3 In-Memory Byte-Identity Disconnect

In `structure_evaluation/structure_parser.py`:
- Line 190 computes the exact SHA-256 of the bytes parsed by Biotite:
  ```python
  sha256_hash, file_size = self.compute_sha256(p)
  ```
- This hash is stored in `StructureRecord.metadata.sha256_hash`.
- In `backend/services/evaluation_service.py` (lines 644–686):
  `EvaluationService` completely ignores `cand_record.metadata.sha256_hash`.
  Instead of verifying that the in-memory object parsed by the structural parser matches `exact_pred.structure_file_sha256`, it re-opens the file from disk a second time.
  If a file on disk is modified between line 554 and line 644:
  - The parser reads version A.
  - The hash check reads version B.
  If version B somehow matched the prediction hash while version A did not, the evaluation would proceed on unverified coordinates.
  Comparing `cand_record.metadata.sha256_hash == exact_pred.structure_file_sha256` directly would guarantee cryptographic equivalence between the parsed in-memory coordinates and the ESMFold prediction record.

---

## 5. Independent Assessment of Step 7K Regression Tests

The 11 regression tests added to `tests/persistence/test_end_to_end_persistence_pipeline.py` were independently audited:

| Test Name | Tested Scenario | Setup & Verification Method | Database Assertion | Audit Assessment |
|---|---|---|---|---|
| `test_hash_integrity_scenario_a_explicit_valid_hash` | Scenario A: Explicit ID, valid hash, unchanged artifact | Seeds candidate & prediction with matching SHA-256. | Assert `len(evals) == 1`, `prediction_id == pred_id`. | **VERIFIED.** Correctly tests successful evaluation and exact association. |
| `test_hash_integrity_scenario_b_explicit_modified_artifact` | Scenario B: Explicit ID, valid hash, modified artifact | Mutates PDB file on disk before evaluation. | Assert `len(evals) == 0`. | **VERIFIED.** Correctly tests pre-evaluation fail-closed rejection. |
| `test_hash_integrity_scenario_c_explicit_null_hash` | Scenario C: Explicit ID, NULL hash | Prediction seeded with `structure_file_sha256=None`. | Assert `len(evals) == 0`. | **VERIFIED.** Proves Step 7J bypass is blocked for explicit IDs. |
| `test_hash_integrity_scenario_d_legacy_fallback_null_hash` | Scenario D: Legacy fallback, NULL hash | Omitted `prediction_id`, prediction has `NULL` hash. | Assert `len(evals) == 0`. | **VERIFIED.** Proves Step 7J bypass is blocked for fallback IDs. |
| `test_hash_integrity_scenario_e_empty_or_whitespace_hash` | Scenario E: Empty or whitespace hash | Seeds `structure_file_sha256='   '` via PRAGMA bypass. | Assert `len(evals) == 0`. | **VERIFIED.** Confirms defense-in-depth format validation. |
| `test_hash_integrity_scenario_f_malformed_hash` | Scenario F: Malformed hash | Seeds non-64-char string via PRAGMA bypass. | Assert `len(evals) == 0`. | **VERIFIED.** Confirms hexadecimal length validation. |
| `test_hash_integrity_scenario_g_legacy_fallback_valid_hash` | Scenario G: Legacy fallback, valid hash, unchanged | Omitted `prediction_id`, valid matching hash. | Assert `len(evals) == 1`, `prediction_id == pred_id`. | **VERIFIED.** Confirms valid legacy predictions continue to function. |
| `test_hash_integrity_scenario_h_legacy_fallback_modified_artifact` | Scenario H: Legacy fallback, valid hash, modified artifact | Mutates artifact on disk before evaluation. | Assert `len(evals) == 0`. | **VERIFIED.** Confirms fallback fail-closed rejection. |
| `test_hash_integrity_scenario_i_two_predictions_missing_hashes` | Scenario I: Ambiguous predictions with missing hashes | Seeds 2 completed predictions with NULL hashes. | Assert `len(evals) == 0`. | **VERIFIED.** Confirms ambiguous fallback rejection. |
| `test_hash_integrity_scenario_j_modified_between_verify_and_persist` | Scenario J: Artifact modified between check and persistence | Hooks `comparator.compare` to mutate disk file. | Assert `len(evals) == 0`. | **DEFECTIVE TEST.** The mutation occurs during comparison in Phase 1, *before* Phase 2 begins. It does not test mutations occurring during Phase 2 or between second hash check and commit. |
| `test_hash_integrity_scenario_k_existing_imported_prediction` | Scenario K: Imported prediction with recorded hash | Seeds prediction with `execution_metadata`. | Assert `len(evals) == 1`, `prediction_id == pred_id`. | **VERIFIED.** Confirms compatibility with Colab import pipeline. |

---

## 6. Test-Count Reconciliation

The Step 7K implementation report claimed:
- End-to-end persistence: 21 tests.
- Structural evaluation persistence: 28 tests.
- Complete persistence suite: 165 tests.
- Structure evaluation suite: 60 tests.
- Backend suite: 164 tests.
- Overall total claimed: *416 tests executed, 414 passed, 2 skipped, 0 failed.*

### Independent Collection & Execution Audit:

```bash
pytest tests/persistence/test_end_to_end_persistence_pipeline.py --collect-only
# -> 21 collected

pytest tests/persistence/test_structural_evaluation_service_persistence.py --collect-only
# -> 28 collected

pytest tests/persistence/ --collect-only
# -> 165 collected (includes the 21 and 28 above)

pytest tests/structure_evaluation/ --collect-only
# -> 60 collected

pytest tests/backend/ --collect-only
# -> 164 collected (162 passed, 2 skipped on Windows due to symlink security restrictions)
```

### Mathematical Reconciliation:

1. `test_end_to_end_persistence_pipeline.py` (21 tests) and `test_structural_evaluation_service_persistence.py` (28 tests) are files located inside `tests/persistence/`.
2. Running `pytest tests/persistence/` executes 165 tests, which already includes all 49 tests from those two files.
3. Summing unique suite roots:
   $$\text{Unique Tests} = \text{persistence} (165) + \text{structure\_evaluation} (60) + \text{backend} (164) = 389 \text{ unique tests}$$
4. The reported figure of 416 was obtained by double-counting sub-suites ($389 + 27 = 416$).
5. **Accurate Reconciled Total:**
   - **Unique Collected:** 389
   - **Unique Passed:** 387
   - **Unique Skipped:** 2
   - **Unique Failed:** 0

---

## 7. Production Database and Migration Preservation Evidence

- **Database Path:** `D:\IPDP-2\data\ipdp.db`
- **File Size:** 53,248 bytes (exact match with baseline).
- **Modification Timestamp:** `16-11-2026 18:22:41` (exact match with baseline).
- **Alembic History:** Migration `e51466dc8605` remains the active head. Zero new migrations created or applied.
- **SQLAlchemy Models:** Zero changes made to `backend/persistence/models/`.

---

## 8. Severity Classification of Audit Findings

| Finding ID | Severity | Description | Impact |
|---|---|---|---|
| **CRITICAL-01** | **Critical** | Verification-to-commit TOCTOU race: Second hash verification occurs at line 866 before repository insertion (line 965), while commit occurs after the entire batch loop. Mutating an artifact during or after insertion results in a committed evaluation linked to altered disk coordinates. | Permitted artifact substitution between verification and transaction commit violates the exact-artifact integrity invariant. |
| **MAJOR-01** | **Major** | Disconnect between parsed in-memory structure and hash verification: `cand_record.metadata.sha256_hash` (the actual parsed bytes evaluated by Kabsch/TM-score) is never compared with `exact_pred.structure_file_sha256`. The service re-reads the disk file independently. | Parsed coordinates are not cryptographically linked to the recorded prediction hash. |
| **MAJOR-02** | **Major** | Bypassing physical disk reads via precomputed `calculated_hash`: `_verify_artifact_sha256` accepts a string parameter that skips `artifact_path.read_bytes()`. | Callers can provide stale or synthetic hashes, bypassing actual disk validation. |
| **MAJOR-03** | **Major** | Incomplete race test coverage in Scenario J: Test mutates file during Phase 1 comparison, leaving the Phase 2 persistence-to-commit window completely unexercised. | False confidence regarding protection against late artifact modification. |
| **MINOR-01** | **Minor** | Test count reconciliation discrepancy: Step 7K reported 416 tests due to double-counting sub-suites; actual unique test count is 389 (387 passed, 2 skipped). | Minor documentation reporting error. |

---

## 9. Final Acceptance Verdict

### **REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**

Per the strict acceptance criteria of Step 7L:
1. Criterion 8 (*“No artifact substitution can occur between final verification and transaction commit without detection or prevention”*) is **NOT MET**.
2. Criterion 9 (*“Persisted metrics correspond to the exact verified artifact”*) is **NOT MET** in the presence of concurrent modification prior to commit.
3. The prompt explicitly specifies: *“A hash recheck that leaves an exploitable verification-to-commit race does not satisfy the exact-artifact integrity requirement... A remaining integrity bypass or exploitable artifact-substitution race must not be classified as a minor issue.”*

---

## 10. Recommended Corrective Actions (For Subsequent Implementation)

The following narrowly scoped corrections should be implemented in Step 7M:

1. **Verify Parsed Structure Record Hash Directly:**
   In Phase 1, assert `cand_record.metadata.sha256_hash.lower() == exact_pred.structure_file_sha256.lower()`. Because `cand_record.metadata.sha256_hash` was computed from the exact bytes parsed into atom coordinates, this guarantees that the evaluated coordinates match the ESMFold prediction record without reopening the file.
2. **Eliminate Precomputed Hash Parameter:**
   Remove `calculated_hash: Optional[str] = None` from `_verify_artifact_sha256`. The helper must always read bytes directly from `artifact_path.read_bytes()`.
3. **Atomic Pre-Commit Verification:**
   Immediately before `session.commit()` (or via an SQLAlchemy `before_commit` event / a final pre-commit verification loop inside `session_scope` after all repository inserts have been staged):
   Re-read and verify the SHA-256 of every evaluated artifact file in the transaction. If any artifact's disk bytes do not match the prediction's recorded hash at commit time, raise `PredictionArtifactMismatchError` and trigger rollback.
4. **Hardened Scenario J Test:**
   Update Scenario J to mutate the artifact during `eval_repo.create` or immediately before commit, demonstrating that mutation between insertion and commit fails closed and leaves 0 persisted rows.
