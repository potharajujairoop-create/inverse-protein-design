# Stage 2B – Step 7K: Milestone 1C-E5R Critical Legacy Artifact Hash Integrity Correction Implementation Report

**Milestone:** Stage 2B – Step 7K (Corrective Implementation for Milestone 1C-E5R)  
**Project Directory:** `D:\IPDP-2\`  
**Target Branch:** `feature/esmif1-adapter`  
**Base / Audited HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Current HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Status:** IMPLEMENTED — READY FOR INDEPENDENT AUDIT  
**Date:** 2026-11-17  

---

## 1. Initial Branch, HEAD, and Git Status

Prior to executing any modifications in Step 7K, the environment state was strictly verified:

- **Repository Path:** `D:\IPDP-2\`
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Alembic Migration:** `e51466dc8605` (consolidated predictions and evaluations)
- **Pre-existing Working Tree State:** 17 modified tracked files (adapter interfaces, property prediction adapters, schemas), existing untracked files from prior accepted milestones E1–E4 and E5R.
- **Production Database State:** `data/ipdp.db` size: 53,248 bytes, timestamp: `16-11-2026 18:22:41`, untouched and untouched during all tests.

---

## 2. Root Cause of the Artifact Integrity Bypass

In Step 7J (`docs/STAGE_2B_STEP_7J_MILESTONE_1C_E5R_LEGACY_HASH_INTEGRITY_AUDIT.md`), the independent audit uncovered a critical cryptographic verification bypass:

In `backend/services/evaluation_service.py`, SHA-256 hash comparison against `StructurePredictionModel.structure_file_sha256` was guarded by a permissive conditional:

```python
# DEFECTIVE CODE IDENTIFIED IN STEP 7J:
if exact_pred.structure_file_sha256 and artifact_sha256:
    if exact_pred.structure_file_sha256 != artifact_sha256:
        raise PredictionArtifactMismatchError(...)
```

Because `StructurePredictionModel.structure_file_sha256` is nullable in the database schema (`nullable=True`), whenever `structure_file_sha256 IS NULL`:
1. The truthiness check evaluated to `False`.
2. SHA-256 verification was silently skipped.
3. The service proceeded to calculate 3D structural superposition, RMSD, TM-score, and rotation/translation matrices against whichever file happened to reside on disk.
4. It then permanently persisted a row into `structural_evaluations` linked to that prediction ID.

This violated the core scientific requirement of exact-artifact provenance: without a recorded hash, the system possessed zero cryptographic proof that the evaluated structure file matched the structure predicted by ESMFold. If the artifact on disk had been altered, substituted, or corrupted, the evaluation still succeeded.

---

## 3. Exact Source Files Modified

Strictly adhering to the milestone's narrow scope:

1. `backend/services/evaluation_service.py`:
   - Added robust helper `_verify_artifact_sha256(prediction_id, stored_hash, artifact_path, calculated_hash=None)`.
   - Enforced fail-closed validation: rejects `None` (missing), empty/whitespace strings, and non-64-character hexadecimal digests with explicit `PredictionArtifactMismatchError`.
   - Enforced pre-evaluation cryptographic verification before structural comparison begins.
   - Enforced pre-persistence re-verification before committing database writes.
   - Re-raised `PredictionArtifactMismatchError` cleanly in persistence exception handler.

2. `tests/persistence/test_end_to_end_persistence_pipeline.py`:
   - Added 11 focused regression tests covering Scenarios A through K mandated by Section 4 of the specification.
   - Preserved all 10 existing pipeline scenarios (Scenarios A through J from Milestone 1C-E5R).

**Files NOT Modified:**
- Database models (`backend/persistence/models/`): Untouched.
- Database migrations (`backend/persistence/migrations/`): Untouched (`e51466dc8605` active).
- Production database (`data/ipdp.db`): Untouched.
- Other backend services (`colab_service.py`, `generation_service.py`, `property_service.py`): Untouched.

---

## 4. Description of the Correction

### 4.1 Cryptographic Verification Helper `_verify_artifact_sha256`

Defined at module level in `backend/services/evaluation_service.py`:

```python
def _verify_artifact_sha256(
    prediction_id: str,
    stored_hash: Optional[str],
    artifact_path: Path,
    calculated_hash: Optional[str] = None,
) -> str:
    """
    Strictly verifies that a structure prediction record has a valid, recorded SHA-256
    hash and that the calculated hash of the artifact on disk matches it.

    Enforces:
    1. stored_hash is not NULL / None.
    2. stored_hash is not empty or whitespace-only.
    3. stored_hash is a valid 64-character hexadecimal SHA-256 digest.
    4. calculated_hash (from artifact_path) strictly matches stored_hash.

    Raises:
        PredictionArtifactMismatchError: if any verification condition fails.
    """
    if stored_hash is None:
        raise PredictionArtifactMismatchError(
            f"Structure prediction '{prediction_id}' has missing recorded SHA-256 hash. "
            f"Exact artifact integrity cannot be established; evaluation rejected."
        )

    clean_hash = stored_hash.strip() if isinstance(stored_hash, str) else str(stored_hash).strip()
    if not clean_hash:
        raise PredictionArtifactMismatchError(
            f"Structure prediction '{prediction_id}' has empty recorded SHA-256 hash. "
            f"Exact artifact integrity cannot be established; evaluation rejected."
        )

    if len(clean_hash) != 64 or any(c not in "0123456789abcdefABCDEF" for c in clean_hash):
        raise PredictionArtifactMismatchError(
            f"Structure prediction '{prediction_id}' has invalid SHA-256 format '{stored_hash}'. "
            f"Recorded hash must be exactly 64 hexadecimal characters."
        )

    if calculated_hash is None:
        try:
            calculated_hash = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
        except Exception as e:
            raise PredictionArtifactMismatchError(
                f"Failed to read structure artifact at '{artifact_path}' for prediction '{prediction_id}': {str(e)}"
            )

    if calculated_hash.lower() != clean_hash.lower():
        raise PredictionArtifactMismatchError(
            f"Evaluated structure file hash '{calculated_hash}' does not match "
            f"prediction '{prediction_id}' recorded SHA-256 '{stored_hash}'."
        )

    return calculated_hash
```

### 4.2 Two-Stage Enforcement Lifecycle

1. **Pre-Evaluation Check (Before Structural Comparison):**
   - Candidate structure is parsed and sequence concordance is verified.
   - For parseable candidates, the service resolves the exact prediction record (via explicit `prediction_id` or unique legacy path fallback).
   - `_verify_artifact_sha256` is invoked. If the stored hash is NULL, empty, malformed, or does not match the file on disk, `PredictionArtifactMismatchError` is raised immediately.
   - This prevents invalid or unverified artifacts from ever entering the structural comparison or TM-score algorithms.

2. **Pre-Persistence Re-Verification (Before DB Commit):**
   - Before executing `eval_repo.create()`, the artifact on disk is re-read and its SHA-256 re-calculated.
   - `_verify_artifact_sha256` ensures the disk artifact has not been modified or replaced between initial verification and database write.
   - If a mismatch occurs, `PredictionArtifactMismatchError` is raised, triggering transaction rollback.

---

## 5. Explicit-ID Behavior After Correction

When `candidate.prediction_id` is provided:
1. Lookup: `struct_repo.get_by_id(candidate.prediction_id)`.
2. Validation:
   - Prediction exists (if not: `StructurePredictionNotFoundError`).
   - Prediction candidate matches canonical candidate ID (if not: `StructurePredictionMismatchError`).
   - Prediction status is `'completed'` (if not: `StructurePredictionMismatchError`).
   - Output path matches evaluated file path (if not: `PredictionArtifactMismatchError`).
   - Stored SHA-256 is NOT NULL, NOT empty, valid 64-hex format, and matches artifact bytes (if not: `PredictionArtifactMismatchError`).
3. Rejection Outcome: Aborts evaluation, writes 0 rows to `structural_evaluations`, leaves in-memory candidate metrics as `None`.

---

## 6. Legacy Fallback Behavior After Correction

When `candidate.prediction_id` is omitted:
1. Lookup: Completed predictions for the canonical candidate matching the exact normalized artifact path (`p_resolved == cand_artifact_path`).
2. Disambiguation:
   - Exactly 1 match $\rightarrow$ selected as fallback.
   - Multiple matches $\rightarrow$ disambiguated by `execution_metadata["generation_id"] == generation_id`. If still ambiguous $\rightarrow$ `StructurePredictionMismatchError`.
3. Validation:
   - Exactly identical SHA-256 integrity rules apply via `_verify_artifact_sha256`.
   - A unique path match with `structure_file_sha256 IS NULL` is **rejected** with `PredictionArtifactMismatchError`.
   - Missing, empty, malformed, or mismatched hashes fail closed.
4. Rejection Outcome: Aborts evaluation, writes 0 rows to `structural_evaluations`.

---

## 7. Hash Validation and Revalidation Behavior

- **Case 1 (Valid hash, unchanged artifact):** Initial check passes, comparison runs, re-verification passes, evaluation persisted.
- **Case 2 (Valid hash, modified artifact):** Initial check fails with `PredictionArtifactMismatchError`, 0 rows persisted.
- **Case 3 (NULL hash in DB):** Initial check fails with `PredictionArtifactMismatchError` ("missing recorded SHA-256 hash"), 0 rows persisted.
- **Case 4 (Empty/whitespace hash in DB):** Initial check fails with `PredictionArtifactMismatchError` ("empty recorded SHA-256 hash"), 0 rows persisted.
- **Case 5 (Malformed hash in DB):** Initial check fails with `PredictionArtifactMismatchError` ("invalid SHA-256 format"), 0 rows persisted.
- **Case 6 (Artifact modified between verification and persistence):** Initial check passes, comparison runs; pre-persistence check fails with `PredictionArtifactMismatchError`, transaction rolls back, 0 rows persisted.

---

## 8. Regression Tests Added

11 new regression tests were added to `tests/persistence/test_end_to_end_persistence_pipeline.py`:

| Test Function | Scenario Description | Tested Outcome | Result |
|---|---|---|---|
| `test_hash_integrity_scenario_a_explicit_valid_hash` | Explicit prediction ID, valid hash, unchanged artifact | Evaluation succeeds, 1 evaluation row persisted | **PASSED** |
| `test_hash_integrity_scenario_b_explicit_modified_artifact` | Explicit prediction ID, valid hash, modified artifact | Rejected with `PredictionArtifactMismatchError`, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_c_explicit_null_hash` | Explicit prediction ID, NULL hash in database | Rejected with `PredictionArtifactMismatchError`, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_d_legacy_fallback_null_hash` | Legacy fallback, NULL hash in database | Rejected with `PredictionArtifactMismatchError`, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_e_empty_or_whitespace_hash` | Empty or whitespace hash in database | Rejected with `PredictionArtifactMismatchError`, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_f_malformed_hash` | Malformed or non-64-character hash digest | Rejected with `PredictionArtifactMismatchError`, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_g_legacy_fallback_valid_hash` | Legacy fallback, valid hash, unchanged artifact | Evaluation succeeds, 1 evaluation row persisted | **PASSED** |
| `test_hash_integrity_scenario_h_legacy_fallback_modified_artifact` | Legacy fallback, valid hash, modified artifact | Rejected with `PredictionArtifactMismatchError`, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_i_two_predictions_missing_hashes` | Two matching predictions with missing hashes | Ambiguous association rejected, 0 evaluation rows | **PASSED** |
| `test_hash_integrity_scenario_j_modified_between_verify_and_persist` | Artifact modified between check and persistence | Rejected with `PredictionArtifactMismatchError`, rollback, 0 rows | **PASSED** |
| `test_hash_integrity_scenario_k_existing_imported_prediction` | Existing imported prediction with recorded hash | Evaluation succeeds, 1 evaluation row persisted | **PASSED** |

---

## 9. Actual Database-Row Verification Results

For every test scenario, the database was queried to verify actual persisted rows:

- **Scenario A:** Evaluated row created (`len(evals) == 1`), `prediction_id == pred_id`, metrics recorded.
- **Scenario B:** 0 rows created (`len(evals) == 0`). In-memory metrics remain `None`.
- **Scenario C:** 0 rows created (`len(evals) == 0`). In-memory metrics remain `None`.
- **Scenario D:** 0 rows created (`len(evals) == 0`).
- **Scenario E:** 0 rows created (`len(evals) == 0`).
- **Scenario F:** 0 rows created (`len(evals) == 0`).
- **Scenario G:** Evaluated row created (`len(evals) == 1`), `prediction_id == pred_id`.
- **Scenario H:** 0 rows created (`len(evals) == 0`). In-memory metrics remain `None`.
- **Scenario I:** 0 rows created (`len(evals) == 0`).
- **Scenario J:** 0 rows created (`len(evals) == 0`). In-memory metrics remain `None`.
- **Scenario K:** Evaluated row created (`len(evals) == 1`), `prediction_id == pred_id`.

---

## 10. Full Test Execution Results

All relevant test suites were executed with the project's virtual environment:

1. **End-to-End Persistence Pipeline Suite (`tests/persistence/test_end_to_end_persistence_pipeline.py`):**
   - **Collected:** 21 tests (10 previous Milestone 1C-E5R scenarios + 11 new Step 7K hash integrity scenarios).
   - **Passed:** 21.
   - **Failed:** 0.
   - **Execution Time:** 2.06s.

2. **Structural Evaluation Persistence Suite (`tests/persistence/test_structural_evaluation_service_persistence.py`):**
   - **Collected:** 28 tests.
   - **Passed:** 28.
   - **Failed:** 0.
   - **Execution Time:** 2.24s.

3. **Complete Persistence Suite (`tests/persistence/`):**
   - **Collected:** 165 tests.
   - **Passed:** 165.
   - **Failed:** 0.
   - **Execution Time:** 10.47s.

4. **Structure Evaluation Core Suite (`tests/structure_evaluation/`):**
   - **Collected:** 60 tests.
   - **Passed:** 60.
   - **Failed:** 0.
   - **Execution Time:** 0.95s.

5. **Backend API Suite (`tests/backend/`):**
   - **Collected:** 164 tests.
   - **Passed:** 162.
   - **Skipped:** 2 (Windows symlink capability skips).
   - **Failed:** 0.
   - **Execution Time:** 11.35s.

**Overall Test Total:** 416 tests executed, 414 passed, 2 skipped, 0 failed.

---

## 11. Final Git Status and Diff Summary

### 11.1 Git Status
```text
On branch feature/esmif1-adapter
Untracked files modified/created in Step 7K:
  backend/services/evaluation_service.py
  tests/persistence/test_end_to_end_persistence_pipeline.py
  docs/STAGE_2B_STEP_7K_MILESTONE_1C_E5R_LEGACY_HASH_INTEGRITY_CORRECTION.md
```

### 11.2 Diff Summary in Modified Files
- `backend/services/evaluation_service.py`:
  - Added `_verify_artifact_sha256` helper enforcing non-null, non-empty, 64-hex format, and byte match.
  - Added pre-evaluation verification before structural comparison begins.
  - Added pre-persistence re-verification before commit.
  - Re-raised `PredictionArtifactMismatchError` in persistence block.
- `tests/persistence/test_end_to_end_persistence_pipeline.py`:
  - Added Scenarios A through K (11 tests).

---

## 12. Confirmation of Strict Non-Modification

- **Models:** Zero modifications to `backend/persistence/models/`.
- **Migrations:** Zero modifications to `backend/persistence/migrations/`. Migration `e51466dc8605` remains the unchanged head.
- **Production Database:** `data/ipdp.db` verified unchanged:
  ```text
  Name     Length LastWriteTime
  ----     ------ -------------
  ipdp.db   53248 16-11-2026 18:22:41
  ```
- **Git HEAD:** Unchanged (`552906c79677f0c5f7134175285358289919dc95`). Zero commits or branch switches made.

---

## 13. Summary Conclusion

The critical artifact integrity bypass identified in Step 7J has been resolved:
- Structural evaluations are strictly prohibited from proceeding or persisting unless the exact structure artifact has a valid, recorded 64-character SHA-256 hash and its integrity is verified against disk.
- Both explicit-ID and legacy fallback pathways enforce fail-closed integrity.
- Artifact tampering prior to evaluation and between evaluation and persistence is rejected.
- All 11 new regression scenarios pass and all 414 existing tests pass with zero regressions.
- Awaiting independent technical acceptance audit.
