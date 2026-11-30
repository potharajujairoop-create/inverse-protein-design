# Stage 2B – Step 7Q: Corrective Enforcement of Exact Artifact Persistence Invariants

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration Baseline:** `e51466dc8605`  
**Step 7O Migration:** `f7a281c901e4`  
**Previous Audit:** Step 7P (`docs/STAGE_2B_STEP_7P_MILESTONE_1C-E5R_STEP_7O_INDEPENDENT_ACCEPTANCE_AUDIT.md`)  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Task Type:** Narrowly Scoped Corrective Implementation  
**Date:** 2026-11-17  

---

## 1. Executive Summary

This corrective implementation addresses the two defects identified in the **Stage 2B – Step 7P Independent Acceptance Audit**:

1. **DEFECT-7P-CRIT-01:** `StructuralEvaluationRepository.create()` previously permitted newly created evaluated records to be persisted without artifact bytes and SHA-256 digest (violating Acceptance Criterion 1).
2. **DEFECT-7P-MAJ-01:** `EvaluationService.evaluate_generation_candidate_structures()` retained a pre-commit filesystem snapshot existence check (`if not snap_path.exists(): raise PredictionArtifactMismatchError(...)`), creating a mid-flight dependency on optional convenience files on disk.

### Core Outcomes of Step 7Q:
- **Strict Repository Guard:** [`StructuralEvaluationRepository.create()`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L40-L135) now strictly enforces that any newly created record with `evaluation_status="evaluated"` must provide non-empty `artifact_bytes` and a 64-character hex `artifact_sha256` matching the calculated SHA-256 digest of those bytes. Any attempt to persist an evaluated record with missing, empty, malformed, or mismatched artifact payloads is rejected immediately with `PredictionArtifactMismatchError`, and zero evaluation rows are inserted.
- **Pre-Commit Filesystem Decoupling:** The pre-commit check in [`EvaluationService.evaluate_generation_candidate_structures()`](file:///D:/IPDP-2/backend/services/evaluation_service.py) was completely removed. Database persistence is now self-contained: the authoritative in-memory byte buffer captured during initial read is persisted atomically with evaluation metrics, independent of whether convenience snapshot files in `.snapshots/` are present, missing, or removed during execution.
- **Historical Compatibility Maintained:** Historical evaluation rows created before Step 7O with `NULL` artifact payloads remain fully compatible and readable through standard repository query methods (`get_by_id`, `list_history`, etc.). `get_artifact_payload()` continues to return `None` for legacy rows without throwing exceptions.
- **Zero Regression:** All 428 collected tests across persistence (204), structure evaluation (60), and backend (164) pass with 0 failures (426 passed, 2 skipped, 0 failed).

---

## 2. Exact Files Modified

| File Path | Nature of Modification |
| :--- | :--- |
| [`backend/persistence/repositories/structural_evaluation_repository.py`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py) | Enforce mandatory non-empty `artifact_bytes`, valid 64-char hex format, and matching digest in `create()` for `evaluation_status == 'evaluated'`. |
| [`backend/services/evaluation_service.py`](file:///D:/IPDP-2/backend/services/evaluation_service.py) | Removed residual pre-commit filesystem snapshot hook (lines 1042–1059) to decouple database persistence from `.snapshots/` disk state. |
| [`tests/persistence/test_structural_evaluation_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_structural_evaluation_persistence.py) | Updated test fixtures to provide deterministic test PDB bytes and matching SHA-256 digest for `evaluated` status records. |
| [`tests/persistence/test_structural_evaluation_service_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_structural_evaluation_service_persistence.py) | Supplied valid deterministic PDB bytes and digest in constraint enforcement tests (`test_13`). |
| [`tests/persistence/test_end_to_end_persistence_pipeline.py`](file:///D:/IPDP-2/tests/persistence/test_end_to_end_persistence_pipeline.py) | Supplied valid payload in `test_scenario_h`; updated `scenario_n` and `scenario_o` to verify snapshot independence and genuine rollback semantics. |
| [`tests/persistence/test_exact_artifact_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_exact_artifact_persistence.py) | Added 12 new comprehensive regression tests across Group F (Repository Invariant Enforcement) and Group G (Filesystem Independence). |

---

## 3. CRITICAL-01 Correction: Enforcing Artifact Requirements in `StructuralEvaluationRepository.create()`

### 3.1 Problem Analysis
In Step 7O, `StructuralEvaluationRepository.create()` only asserted:
```python
if (artifact_bytes is None) != (artifact_sha256 is None):
    raise PredictionArtifactMismatchError(...)
```
This allowed callers to omit both `artifact_bytes` and `artifact_sha256` when inserting newly created evaluations with `evaluation_status == 'evaluated'`.

### 3.2 Corrective Implementation
[`backend/persistence/repositories/structural_evaluation_repository.py`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py) was updated with strict input validation before session insertion:

```python
hex_digits = set("0123456789abcdef")

if evaluation_status == "evaluated":
    if artifact_bytes is None:
        raise PredictionArtifactMismatchError(
            "Newly created structural evaluation with evaluation_status='evaluated' requires artifact_bytes."
        )
    if not isinstance(artifact_bytes, (bytes, bytearray, memoryview)) or len(artifact_bytes) == 0:
        raise PredictionArtifactMismatchError(
            "Newly created structural evaluation with evaluation_status='evaluated' requires non-empty artifact_bytes."
        )
    if artifact_sha256 is None or not isinstance(artifact_sha256, str) or not artifact_sha256.strip():
        raise PredictionArtifactMismatchError(
            "Newly created structural evaluation with evaluation_status='evaluated' requires artifact_sha256."
        )
    clean_sha = artifact_sha256.strip().lower()
    if len(clean_sha) != 64 or not all(c in hex_digits for c in clean_sha):
        raise PredictionArtifactMismatchError(
            f"Provided artifact_sha256 '{artifact_sha256}' is not a valid 64-character lowercase hex SHA-256 digest."
        )
    calc_sha = hashlib.sha256(artifact_bytes).hexdigest().lower()
    if calc_sha != clean_sha:
        raise PredictionArtifactMismatchError(
            f"Provided artifact_sha256 '{artifact_sha256}' does not match digest of provided artifact_bytes '{calc_sha}'."
        )
    artifact_bytes = bytes(artifact_bytes)
    artifact_sha256 = calc_sha
else:
    # Non-evaluated status (e.g. 'skipped', 'failed'):
    # Artifact fields may be None, but if provided, must satisfy coexistence and match.
    if (artifact_bytes is None) != (artifact_sha256 is None):
        raise PredictionArtifactMismatchError(
            "Both artifact_bytes and artifact_sha256 must be provided together, or both must be None."
        )
    if artifact_bytes is not None:
        if not isinstance(artifact_bytes, (bytes, bytearray, memoryview)) or len(artifact_bytes) == 0:
            raise PredictionArtifactMismatchError("If artifact_bytes is provided, it must be non-empty.")
        if not isinstance(artifact_sha256, str) or not artifact_sha256.strip():
            raise PredictionArtifactMismatchError("If artifact_bytes is provided, artifact_sha256 must be a non-empty string.")
        clean_sha = artifact_sha256.strip().lower()
        if len(clean_sha) != 64 or not all(c in hex_digits for c in clean_sha):
            raise PredictionArtifactMismatchError(
                f"Provided artifact_sha256 '{artifact_sha256}' is not a valid 64-character lowercase hex SHA-256 digest."
            )
        calc_sha = hashlib.sha256(artifact_bytes).hexdigest().lower()
        if calc_sha != clean_sha:
            raise PredictionArtifactMismatchError(
                f"Provided artifact_sha256 '{artifact_sha256}' does not match digest of provided artifact_bytes '{calc_sha}'."
            )
        artifact_bytes = bytes(artifact_bytes)
        artifact_sha256 = calc_sha
```

---

## 4. MAJOR-01 Correction: Removing Pre-Commit Filesystem Dependency

### 4.1 Problem Analysis
In Step 7O, lines 1042–1059 of `EvaluationService.evaluate_generation_candidate_structures()` contained:
```python
for op in db_ops:
    if op["item"].status == "evaluated":
        snap_path = op.get("snapshot_path")
        snap_sha = op.get("snapshot_sha256")
        if snap_path is not None and snap_sha is not None:
            if not snap_path.exists():
                raise PredictionArtifactMismatchError(...)
            current_snap_bytes = snap_path.read_bytes()
            if hashlib.sha256(current_snap_bytes).hexdigest().lower() != snap_sha.lower():
                raise PredictionArtifactMismatchError(...)
```
This made database transaction commits dependent on the existence of the temporary convenience file on disk.

### 4.2 Corrective Implementation
This pre-commit hook was completely removed from [`backend/services/evaluation_service.py`](file:///D:/IPDP-2/backend/services/evaluation_service.py).
- **In-Memory Authority:** The authoritative `artifact_bytes` and `snapshot_sha256` are captured once in memory at lines 564–574.
- **Parsing from Buffer:** `StructureParser.parse()` uses `file_input=cand_bytes`.
- **Atomic Database Commit:** `artifact_bytes` and `snapshot_sha256` are supplied directly to `eval_repo.create()`, committing within `session_scope`.
- **Optional Snapshot Handling:** Filesystem convenience snapshot writing (lines 726–746) remains a best-effort convenience operation wrapped in a `try...except` block that logs a warning if writing fails, without interrupting or rolling back database persistence.

---

## 5. Repository Caller Audit

A comprehensive codebase audit confirmed all callers of `StructuralEvaluationRepository.create()`:

1. **`backend/services/evaluation_service.py`:**
   - Evaluated records (line 988): passes `artifact_bytes=op.get("artifact_bytes")` and `artifact_sha256=snap_sha`.
   - Non-evaluated records (line 1015): passes `artifact_bytes=None, artifact_sha256=None` for skipped/failed records.
2. **`tests/persistence/test_structural_evaluation_persistence.py`:**
   - Updated `_setup_candidate_and_prediction` and all `evaluated` test records (`test_1`, `test_3`, `test_4`, `test_6`, `test_7`, `test_8`, `test_10`, `test_12`) to provide deterministic valid test PDB bytes (`DUMMY_PDB_BYTES`) and their actual SHA-256 digest (`DUMMY_PDB_SHA256`).
3. **`tests/persistence/test_structural_evaluation_service_persistence.py`:**
   - Updated `test_13` to supply `cand1_bytes` and `cand1_sha` so that database constraint tests execute against SQLite check constraints without repository validation error.
4. **`tests/persistence/test_end_to_end_persistence_pipeline.py`:**
   - Updated `test_scenario_h` to pass `artifact_bytes=pdb_file.read_bytes(), artifact_sha256=file_sha`.

---

## 6. Historical Compatibility Verification

1. **Table Schema Unaltered:** Columns `artifact_bytes` and `artifact_sha256` remain `nullable=True` in migration `f7a281c901e4`. No new database migration was created.
2. **Read-Side Compatibility:** Querying historical records created before Step 7O (`artifact_bytes IS NULL` and `artifact_sha256 IS NULL`) via `repo.get_by_id()` or `repo.list_history()` succeeds without error.
3. **Payload Retrieval Safety:** `repo.get_artifact_payload()` returns `None` for historical records without payload, preserving the established API contract.
4. **Automated Verification:** Verified via new test `test_repo_enforcement_f8_historical_artifactless_records_retrievable`.

---

## 7. Transaction and Rollback Verification

1. **Atomic Insertion:** Both evaluation metrics and artifact bytes are stored in the same row within a single committed database transaction.
2. **Failure Handling:** If an insertion fails validation (e.g. mismatched digest or empty bytes) or database constraints (e.g. foreign keys or range checks), SQLAlchemy rolls back the transaction. Zero partial rows or orphaned artifact payloads are persisted.
3. **Candidate State Consistency:** In-memory candidate structural metrics (`aligned_rmsd`, `tm_score`) are updated only after a successful commit.

---

## 8. New Regression Tests

Twelve new comprehensive regression tests were added to [`tests/persistence/test_exact_artifact_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_exact_artifact_persistence.py):

### Group F: Repository Invariant Enforcement
- `test_repo_enforcement_f1_valid_evaluated_record_succeeds`: Verifies that a valid evaluated record with matching bytes and digest succeeds and commits to DB.
- `test_repo_enforcement_f2_missing_bytes_rejected`: Verifies that `artifact_bytes=None` is rejected with `PredictionArtifactMismatchError` and zero DB rows are inserted.
- `test_repo_enforcement_f3_missing_digest_rejected`: Verifies that `artifact_sha256=None` is rejected with `PredictionArtifactMismatchError` and zero DB rows are inserted.
- `test_repo_enforcement_f4_empty_bytes_rejected`: Verifies that `artifact_bytes=b""` is rejected and zero DB rows are inserted.
- `test_repo_enforcement_f5_malformed_digest_rejected`: Verifies that non-64 hex char digests are rejected and zero DB rows are inserted.
- `test_repo_enforcement_f6_mismatched_digest_rejected`: Verifies that an incorrect digest is rejected and zero DB rows are inserted.
- `test_repo_enforcement_f7_non_evaluated_records_retain_status_behavior`: Verifies that non-evaluated records (`skipped`, `failed`) can be persisted with `NULL` artifact payloads.
- `test_repo_enforcement_f8_historical_artifactless_records_retrievable`: Verifies that historical records with `NULL` artifact fields remain compatible and retrievable.

### Group G: Filesystem Snapshot Independence
- `test_snapshot_independence_g1_valid_evaluation_when_snapshot_exists`: Verifies evaluation succeeds when convenience snapshot exists.
- `test_snapshot_independence_g2_valid_evaluation_when_snapshot_absent_before_commit`: Verifies evaluation succeeds and persists database payload when snapshot is deleted mid-flight before commit.
- `test_snapshot_independence_g3_absence_of_snapshot_does_not_cause_rollback`: Verifies that failure to write snapshot to disk does not trigger database rollback.
- `test_snapshot_independence_g4_retrieved_database_bytes_identical_to_parser_input`: Verifies byte-for-byte equality between parser input and retrieved database payload.

---

## 9. Exact Test Commands and Results

All test suites were executed using the project's Python 3.13.14 virtual environment:

### 9.1 Focused Persistence Suites
```powershell
& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/test_exact_artifact_persistence.py -v
# Result: 32 passed in 1.92s (exit code 0)

& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/test_structural_evaluation_persistence.py -v
# Result: 17 passed in 0.36s (exit code 0)

& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/test_step_7o_migration.py -v
# Result: 3 passed in 0.77s (exit code 0)

& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/test_end_to_end_persistence_pipeline.py -v
# Result: 25 passed in 1.70s (exit code 0)

& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/test_structural_evaluation_service_persistence.py -v
# Result: 28 passed in 2.42s (exit code 0)
```

### 9.2 Complete Domain Regression Suites
```powershell
& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/
# Result: 204 passed, 1 warning in 8.24s (exit code 0)

& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/structure_evaluation/
# Result: 60 passed, 3 warnings in 0.78s (exit code 0)

& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/backend/
# Result: 162 passed, 2 skipped, 1 warning in 10.67s (exit code 0)
```

### 9.3 Reconciled Test Total
- **Total Tests Collected:** **428 unique tests**
- **Passed:** **426**
- **Skipped:** **2** (Colab live-session integration markers)
- **Failed:** **0**

---

## 10. Git Preservation Evidence

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Tracked Modified Files:** Exactly 17 files, preserved without change:
  - `ARCHITECTURE.md`
  - `README.md`
  - `backend/schemas/__init__.py`
  - `backend/schemas/candidate.py`
  - `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`
  - `property_prediction/solubility/__init__.py`
  - `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`
  - `sequence_generation/esmif1/adapter.py`
  - `sequence_generation/proteinmpnn/adapter.py`
  - `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`
  - `stability_analysis/__init__.py`
  - `structure_evaluation/__init__.py`
  - `structure_prediction/__init__.py`
- **Staging / Commit Status:** Zero files staged; zero commits created (`git status` clean of staged changes).
- **Migration Preservation:** Both `e51466dc8605` and `f7a281c901e4` remain unaltered. No new migrations introduced.

---

## 11. Production Database Preservation Evidence

The production database was verified before and after implementation:
- **File:** `D:\IPDP-2\data\ipdp.db`
- **Length:** 53,248 bytes
- **LastWriteTime:** `16-11-2026 18:22:41`
- **Status:** **Untouched and pristine** (Zero connections, zero migrations, zero modifications).

---

## 12. Remaining Limitations & Architectural Observations

1. **Dual Storage:** Convenience snapshots in `.snapshots/` continue to be written on a best-effort basis alongside database BLOBs. While disk space is duplicated, snapshot failures do not affect database persistence.
2. **SQLite GLOB Syntax:** The check constraint `chk_seval_artifact_sha256_format` uses SQLite's native `GLOB` pattern. For multi-database engines (PostgreSQL/MySQL), dialect-conditional constraints should be adopted in future deployment stages.
3. **Execution Stop:** As instructed, implementation is complete and stopped. No audit is performed and Step 7R has not been started.
