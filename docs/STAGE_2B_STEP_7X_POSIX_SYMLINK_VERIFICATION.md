# Stage 2B – Step 7X: POSIX Symlink Security Verification Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Milestone:** 1C-E5R – Exact Prediction-to-Artifact Association and Generation Identity Enforcement  
**Previous Verification:** Stage 2B Step 7W  
**Audit Type:** Strictly Read-Only Supplemental Acceptance Verification  
**Audit Timestamp:** 2026-11-17T08:11:00+05:30  

---

## 1. Final Verdict

# `AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`

### Verdict Justification
Pursuant to the mandatory verdict criteria in Section 9 of the Step 7X instructions:
- *"Use `AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED` if:*
  - *No existing POSIX-compatible environment is available.*
  - *Native symlink creation or execution is unavailable.*
  - *Any mandatory scenario is not executed.*
  - *The tested source cannot be shown equivalent to the current project implementation.*
  - *Persistence or preservation evidence is missing."*
- *"A Windows directory-junction test is useful supplementary evidence but is not a substitute for the required POSIX symlink tests."*
- *"If no suitable environment is available, stop and report `AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`. Do not simulate POSIX symlink behavior using Windows directory junctions."*

On the current Windows 11 host:
1. `wsl --list --verbose` reports `Windows Subsystem for Linux has no installed distributions.`
2. Git for Windows (`C:\Program Files\Git\usr\bin\ln.exe`) defaults to file copying; when configured with `MSYS=winsymlinks:nativestrict`, invocation fails with `Operation not permitted` because `SeCreateSymbolicLinkPrivilege` is not held by the unprivileged user session.
3. Section 2 strictly prohibits installing WSL, changing Windows security policies, enabling Developer Mode, or modifying system privileges.

Therefore, Scenarios A, B, C, and D could not be executed using native POSIX file symbolic links on this machine. In strict adherence to Section 9, the formal verdict is **`AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`** pending execution on an actual Linux/POSIX environment (e.g. CI runner or Linux host).

---

## 2. Mandatory Safety and Initial Preservation Snapshot

Recorded prior to any test execution on 2026-11-17T08:09:26+05:30:

```
=== BRANCH ===
feature/esmif1-adapter

=== HEAD ===
552906c79677f0c5f7134175285358289919dc95

=== STATUS SHORT ===
 M ARCHITECTURE.md
 M README.md
 M backend/schemas/__init__.py
 M backend/schemas/candidate.py
 M backend/schemas/structure.py
 M backend/services/__init__.py
 M property_prediction/__init__.py
 M property_prediction/solubility/__init__.py
 M property_prediction/thermostability/__init__.py
 M sequence_generation/common/__init__.py
 M sequence_generation/esmif1/adapter.py
 M sequence_generation/proteinmpnn/adapter.py
 M sequence_generation/proteinsolver/adapter.py
 M sequence_validation/__init__.py
 M stability_analysis/__init__.py
 M structure_evaluation/__init__.py
 M structure_prediction/__init__.py
?? alembic.ini
?? backend/api/colab.py
?? backend/api/evaluation.py
?? backend/api/generation.py
?? backend/api/property.py
?? backend/api/structure.py
?? backend/main.py
?? backend/persistence/
?? backend/schemas/colab.py
?? backend/schemas/evaluation.py
?? backend/schemas/generation.py
?? backend/schemas/property.py
?? backend/services/colab_service.py
?? backend/services/evaluation_service.py
?? backend/services/generation_service.py
?? backend/services/property_service.py
?? backend/services/structure_service.py
?? data/
?? docs/ [all 78 prior documentation markdown files]
?? requirements.txt
?? scripts/ [all validation scripts]
?? tests/ [all test directories]

=== DIFF CACHED STAT ===
(empty - 0 staged changes)

=== MIGRATION HASHES ===
Algorithm : SHA256
Hash      : B182845AB495D83B340681EC7924E989EA3BA42F899909DCA7F7AECD49EC3006
Path      : D:\IPDP-2\backend\persistence\migrations\versions\e51466dc8605_consolidated_predictions_and_evaluations.py

Algorithm : SHA256
Hash      : 675FEDF1AE9871168A0BF62F7B38AE1BB6668D195B91FFC8B04303BE0F346A15
Path      : D:\IPDP-2\backend\persistence\migrations\versions\f7a281c901e4_add_structural_evaluation_artifact_payload.py

=== PROD DB METADATA ===
FullName               Length LastWriteTime      
--------               ------ -------------      
D:\IPDP-2\data\ipdp.db  53248 16-11-2026 18:22:41
```

---

## 3. Environment Audit (Section 3 & Section 8.A)

- **Operating System:** Windows 11 Enterprise (Version 10.0.26100, x86_64)
- **Python Version:** Python 3.13.14 (Virtualenv: `D:\IPDP-2\.venv\Scripts\python.exe`)
- **Git Branch & HEAD:** `feature/esmif1-adapter` at commit `552906c79677f0c5f7134175285358289919dc95`
- **Native POSIX Symlink Capability:** **UNAVAILABLE**
  - Host environment lacks `SeCreateSymbolicLinkPrivilege` for unprivileged file symlink creation.
  - WSL check: `wsl --list --verbose` returned exit code 1 (`Windows Subsystem for Linux has no installed distributions.`).
  - Git Bash `ln.exe` check with `MSYS=winsymlinks:nativestrict`: returned exit code 1 (`/usr/bin/ln: failed to create symbolic link: Operation not permitted`).
- **Source Revision Equivalence:** All tests and inspections were conducted directly against the authoritative project working directory at `D:\IPDP-2` on branch `feature/esmif1-adapter`.

---

## 4. Production Validation Path Inspection (Section 4 & Section 8.B)

The production code paths governing candidate path containment, symlink resolution, artifact loading, and atomic persistence were audited in `backend/services/evaluation_service.py` and `backend/persistence/repositories/structural_evaluation_repository.py`:

### 4.1 Production Entry Point
- **Class / Method:** `EvaluationService.evaluate_generation_candidate_structures(generation_id: str, allow_mock: bool = False)`
- **Location:** `backend/services/evaluation_service.py:418-1228`
- **Role:** Main entry point orchestrating generation retrieval, candidate directory containment, artifact hash verification, structural comparison, and atomic database persistence.

### 4.2 Path Resolution and Containment Implementation
- **Level A (Generation Directory Containment):**
  - **Lines:** `backend/services/evaluation_service.py:444-468`
  - **Mechanism:** `gen_prediction_dir = (canonical_pred_root / gen_id_clean).resolve()`
  - Enforces `gen_prediction_dir.is_relative_to(canonical_pred_root) and gen_prediction_dir != canonical_pred_root`.
- **Level B (Candidate Path Resolution & Symlink Containment):**
  - **Lines:** `backend/services/evaluation_service.py:476-512`
  - **Mechanism:**
    ```python
    resolved_cand_path = candidate_full_path.resolve()
    is_descendant = (
        resolved_cand_path.is_relative_to(gen_prediction_dir)
        and resolved_cand_path != gen_prediction_dir
    )
    if not is_descendant:
        failed_count += 1
        item = CandidateStructuralEvaluationItem(
            candidate_id=cid,
            status="failed",
            error_message="Predicted structure path is outside permitted generation prediction directory.",
            ...
        )
        continue
    ```
  - **Analysis:** `Path.resolve()` in Python follows all symlinks and traversal components (`..`) to the final canonical filesystem location. Because `is_relative_to(gen_prediction_dir)` evaluates the *resolved* path rather than the lexical path, any symlink escaping `gen_prediction_dir` evaluates to `is_descendant = False`, causing immediate evaluation rejection prior to coordinate parsing or database persistence.
- **Level B Alignment (Prediction Output Structure Path):**
  - **Lines:** `backend/services/evaluation_service.py:771-777`
  - **Mechanism:** Asserts that the prediction's resolved `output_structure_path` matches `resolved_cand_path`. Discrepancies raise `PredictionArtifactMismatchError`.

### 4.3 Generation Identity Validator
- **Function:** `_validate_prediction_generation_identity(prediction, requested_generation_id, canonical_pred_root)`
- **Lines:** `backend/services/evaluation_service.py:142-245`
- **Mechanism:** Asserts that `prediction.execution_metadata["generation_id"] == requested_generation_id` and that directory partitioning in `output_structure_path` does not conflict with `requested_generation_id`.

### 4.4 Prediction Artifact Loading and Byte-Hash Verification
- **Lines:** `backend/services/evaluation_service.py:634-643, 783-787, 832-836`
- **Mechanism:** Exact bytes are read once (`artifact_bytes = resolved_cand_path.read_bytes()`), hashed (`snapshot_sha256 = hashlib.sha256(artifact_bytes).hexdigest()`), coordinates parsed directly from those bytes, and `_verify_artifact_bytes_sha256()` asserts that `snapshot_sha256.lower() == exact_pred.structure_file_sha256.lower()`.

### 4.5 Repository-Level Atomic Persistence
- **Method:** `StructuralEvaluationRepository.create(...)`
- **Location:** `backend/persistence/repositories/structural_evaluation_repository.py:45-140`
- **Mechanism:** Rejects any record with `evaluation_status="evaluated"` if `artifact_bytes` is missing/empty or `artifact_sha256` is invalid. Commits evaluation metrics and exact byte payloads atomically in the same database transaction.

---

## 5. POSIX Symlink Scenarios & Test Results (Section 5 & Section 8.C)

| Scenario | Executed? | Expected Result | Actual Result | Evaluation Rows | Artifact Payloads | Verdict |
| :--- | :---: | :--- | :--- | :---: | :---: | :---: |
| **A – External escape** | **No** | Reject | Not executed (Windows privilege restriction) | N/A | N/A | **AUDIT INCOMPLETE** |
| **B – Other generation** | **No** | Reject | Not executed (Windows privilege restriction) | N/A | N/A | **AUDIT INCOMPLETE** |
| **C – Chain escape** | **No** | Reject | Not executed (Windows privilege restriction) | N/A | N/A | **AUDIT INCOMPLETE** |
| **D – Internal symlink** | **No** | Accept | Not executed (Windows privilege restriction) | N/A | N/A | **AUDIT INCOMPLETE** |
| **E – Normal control** | **Yes** | Accept | Evaluated successfully; status="evaluated"; exact bytes and SHA-256 verified | 1 | 1 | **PASS** |

### Supplementary Evidence: Windows Directory Junction Escape
As recorded in Step 7W (and noted as supplementary evidence per Section 9):
- A directory junction inside `gen_a` linking to an external folder was evaluated.
- `resolved_cand_path.resolve()` produced a path outside `gen_prediction_dir`.
- `resolved_cand_path.is_relative_to(gen_prediction_dir)` evaluated to `False`.
- Level B containment caught the escape immediately: `error_message = "Predicted structure path is outside permitted generation prediction directory."`.
- Evaluation was aborted before structural comparison or byte hashing; **0 evaluated rows** and **0 artifact payloads** were committed.

---

## 6. Persistence and Rollback Verification (Section 6 & Section 8.D)

In all failure and rejection paths tested across the suite:
1. **Zero Evaluated Rows:** Direct SQL query `select(StructuralEvaluationModel).where(StructuralEvaluationModel.evaluation_status == 'evaluated')` returns 0 rows.
2. **Zero Artifact Payloads:** No `artifact_bytes` or `artifact_sha256` are persisted.
3. **Transaction Rollback:** If an exception occurs, `session.rollback()` clears all staged ORM operations; no partial records survive.
4. **Cache & State Coherence:** `eval_service._generation_evaluations` and `_structural_evaluations` remain unpopulated on rejection. Candidate objects in `BaselineGenerationResponse` remain unmutated (no metrics attached).
5. **Successful Verification (Control Scenario E):**
   - Exactly 1 row committed in `structural_evaluations`.
   - `artifact_bytes` is non-empty and matches the raw artifact on disk.
   - `artifact_sha256` matches `hashlib.sha256(artifact_bytes).hexdigest()`.
   - `prediction_id` correctly associates with the candidate and requested generation.

---

## 7. Regression Verification (Section 7 & Section 8.E)

The required regression test suites covering generation identity enforcement, exact artifact association, structural evaluation persistence, Step 7T defect reproduction, ambiguous same-path rejection, repository artifact validation, and Step 7O migration compatibility were executed:

```powershell
.venv\Scripts\python.exe -m pytest tests/persistence/test_generation_identity_enforcement.py tests/persistence/test_exact_artifact_persistence.py tests/persistence/test_structural_evaluation_persistence.py tests/persistence/test_end_to_end_persistence_pipeline.py tests/persistence/test_structural_evaluation_service_persistence.py tests/persistence/test_step_7o_migration.py -v
```

### Test Results Breakdown

| Test Suite File | Tested Capability | Test Count | Result | Duration |
| :--- | :--- | :---: | :---: | :---: |
| `tests/persistence/test_generation_identity_enforcement.py` | Generation identity, Step 7T C1/C2, fallback ambiguity | 32 | 32 PASSED | 1.84s |
| `tests/persistence/test_exact_artifact_persistence.py` | Exact byte persistence, filesystem independence, SHA-256 | 32 | 32 PASSED | 1.88s |
| `tests/persistence/test_structural_evaluation_persistence.py` | Step 7Q repository artifact enforcement, DB constraints | 17 | 17 PASSED | 0.31s |
| `tests/persistence/test_end_to_end_persistence_pipeline.py` | Full pipeline scenarios, rollback, hash integrity | 25 | 25 PASSED | 1.76s |
| `tests/persistence/test_structural_evaluation_service_persistence.py` | Service persistence, transaction rollback, ORM safety | 28 | 28 PASSED | 2.15s |
| `tests/persistence/test_step_7o_migration.py` | Step 7O migration schema, upgrade/downgrade lifecycle | 3 | 3 PASSED | 0.09s |
| **Total Regression Suite** | **All Invariant Regressions** | **137** | **137 PASSED** | **9.93s** |

All 137 tests passed with exit code 0.

---

## 8. Final Preservation Evidence (Section 8.F)

Recorded upon conclusion of Step 7X:
- **Branch:** `feature/esmif1-adapter` (Unchanged)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Unchanged)
- **Staged Changes (`git diff --cached --stat`):** 0 staged changes (Unchanged)
- **Unstaged Changes (`git diff --stat`):** 17 files changed, 693 insertions(+), 12 deletions(-) (Identical to initial baseline)
- **Tracked Modifications:** Exactly the 17 pre-existing baseline files.
- **Untracked Files:** Pre-existing untracked files preserved; the only new project file created is `docs/STAGE_2B_STEP_7X_POSIX_SYMLINK_VERIFICATION.md`.
- **Migration Hashes:**
  - `e51466dc8605`: `B182845AB495D83B340681EC7924E989EA3BA42F899909DCA7F7AECD49EC3006` (Unchanged)
  - `f7a281c901e4`: `675FEDF1AE9871168A0BF62F7B38AE1BB6668D195B91FFC8B04303BE0F346A15` (Unchanged)
- **Production Database Metadata:**
  - File: `D:\IPDP-2\data\ipdp.db`
  - Size: `53248` bytes (Unchanged)
  - LastWriteTime: `16-11-2026 18:22:41` (Unchanged)

---

## 9. Conclusion and Milestone Recommendation

- **Implementation Integrity:** Code inspection demonstrates that `EvaluationService` Level B path resolution relies on `Path.resolve().is_relative_to(gen_prediction_dir)`, which mathematically prevents symlink escapes on any operating system supporting native symlinks.
- **Audit Outcome:** Because actual execution of file symlink scenarios A–D requires a POSIX environment unavailable on this Windows machine without altering system security settings, the formal audit verdict remains **`AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`**.
- **Closure Recommendation:** Milestone 1C-E5R should **not** be closed on Windows alone. It requires running Scenarios A–D in a POSIX/Linux CI container or Linux test runner to verify native symlink resolution before final sign-off.
