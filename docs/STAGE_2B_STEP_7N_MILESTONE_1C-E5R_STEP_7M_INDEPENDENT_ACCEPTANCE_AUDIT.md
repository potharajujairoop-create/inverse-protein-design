# Stage 2B – Step 7N: Independent Acceptance Audit of Step 7M Exact Artifact Identity and Snapshot Immutability

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected & Verified HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Previous Implementation Milestone:** Step 7M – Milestone 1C-E5R Exact Artifact Byte-Identity and TOCTOU Correction  
**Audit Type:** Strictly Read-Only Independent Acceptance Audit  
**Date of Audit:** 2026-11-17  

---

## Executive Summary

This independent audit evaluated whether Step 7M achieved the mandatory invariant:
> **Every persisted structural evaluation must be calculated from the exact artifact bytes whose SHA-256 matches the associated structure prediction record. The persisted evaluation must remain associated with that verified artifact identity.**

The audit examined the claims of Step 7M:
1. Authoritative in-memory byte snapshot.
2. In-memory coordinate parsing via `StructureParser.parse(file_input=artifact_bytes)`.
3. Content-addressed snapshot persistence under `results/predicted_structures/.snapshots/{sha256}.pdb`.
4. Pre-commit snapshot-integrity verification hook.
5. Recorded snapshot path and verified hash persisted in `warnings_json`.
6. Suite of 15 hash-integrity regression tests (Scenarios A through O).

### Central Audit Question & Finding
**Central Audit Question:**  
*Can any process replace, modify, or delete the stored snapshot after its integrity check but before commit, or after commit, while the database continues to identify it as the verified artifact?*

**Finding:**  
**YES.** Through rigorous static analysis and three empirical execution experiments (Experiments B1, B2, and B3), this audit proved that:
1. **Pre-Commit Verification-to-Commit TOCTOU Window (Experiment B1):** The pre-commit integrity check in `EvaluationService.evaluate_candidate` runs prior to invoking `session_scope()` commit. Any filesystem mutation occurring after the pre-commit loop (lines 1016–1033) but prior to the underlying database engine commit (`session.commit()` at line 88 of `backend/persistence/session.py`) succeeds undetected. The database commits an evaluation record declaring `verified_artifact_sha256 = orig_sha` while the on-disk snapshot file contains tampered bytes.
2. **Post-Commit Snapshot Deletion and Tampering Vulnerability (Experiment B2):** The files stored in `results/predicted_structures/.snapshots/` are standard, writable OS files without filesystem-level write protection, read-only attributes, or ACL locks. Any process, service, or user can overwrite or delete `.snapshots/{sha256}.pdb` post-commit. The database retains a row claiming valid evaluation metrics (e.g. RMSD 0.0), referencing a nonexistent or corrupted file, and because the database stores no binary payload (BLOB) or immutable backing store, the evaluation is permanently decoupled from its source bytes.
3. **Database Artifact-Identity Decoupling:** `StructuralEvaluationModel` does not have dedicated, strongly typed, indexed columns for `structure_file_sha256` or `snapshot_path`. Instead, metadata is stored strictly as auxiliary JSON inside `warnings_json`, bypassing relational constraints, foreign keys, or integrity triggers.

In accordance with the audit mandate (*"Any demonstrated possibility of modifying or deleting the persisted artifact while retaining a successful evaluation record must be treated as a critical artifact-integrity defect"*), the final verdict is:

**VERDICT: REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**

---

## 1. Initial and Final Git State

The Git repository state was inspected prior to, throughout, and at the conclusion of this audit. The repository remained strictly unmodified.

| Property | Value |
| :--- | :--- |
| **Active Branch** | `feature/esmif1-adapter` |
| **HEAD Commit SHA** | `552906c79677f0c5f7134175285358289919dc95` |
| **Commit Message** | `Merge branch 'main' into feature/esmif1-adapter` |
| **Tracked Changes** | Exactly 17 modified files preserved from previous implementation steps |
| **Staged Changes** | 0 files |
| **Untracked Additions** | Only test/audit artifacts (`docs/STAGE_2B_STEP_7N_MILESTONE_1C-E5R_STEP_7M_INDEPENDENT_ACCEPTANCE_AUDIT.md`) |
| **Production DB Status** | `data/ipdp.db` unmodified (53,248 bytes, timestamp `2026-11-16 18:22:41`) |

---

## 2. Source-Code Findings with Line References

### 2.1. Snapshot Persistence in `EvaluationService`
File: [backend/services/evaluation_service.py](file:///d:/IPDP-2/backend/services/evaluation_service.py#L713-L731)

```python
# Lines 713-731:
# 6. Content-addressed snapshot storage (Step 7M)
# Save authoritative snapshot under .snapshots/{sha256}.pdb to prevent TOCTOU
snapshots_dir = (
    self.output_dir / ".snapshots"
    if self.output_dir
    else Path("results/predicted_structures/.snapshots")
)
snapshots_dir.mkdir(parents=True, exist_ok=True)
snapshot_file_name = f"{snapshot_sha256}.pdb"
snapshot_full_path = snapshots_dir / snapshot_file_name
try:
    if not snapshot_full_path.exists():
        snapshot_full_path.write_bytes(artifact_bytes)
    snapshot_path = str(snapshot_full_path)
except Exception as e:
    logger.warning(
        f"Failed to persist structure snapshot to {snapshot_full_path}: {e}"
    )
    snapshot_path = None
```

**Critical Weaknesses Identified:**
1. **Non-Exclusive Creation (`if not snapshot_full_path.exists(): ...`):** This is a classic check-then-act race condition. Between the `.exists()` check and `.write_bytes()`, another thread or process can write an entirely different payload.
2. **No Existing Content Verification:** If `snapshot_full_path.exists()` evaluates to `True`, the service assumes the existing file is valid without reading its bytes or verifying that its SHA-256 actually matches `snapshot_sha256`. A poisoned file with name `{sha256}.pdb` will be accepted without verification.
3. **Fail-Open on Snapshot Write Failure:** If `snapshot_full_path.write_bytes()` fails (e.g. disk full, permission denied), it catches `Exception`, logs a warning (`logger.warning`), sets `snapshot_path = None`, and **proceeds with the evaluation and database commit!** It fails open rather than failing closed.
4. **Missing OS Immutability:** Neither Windows read-only attributes (`FILE_ATTRIBUTE_READONLY`) nor POSIX permissions (`0o444`) are applied to the snapshot file.

---

### 2.2. Pre-Commit Snapshot Verification Hook
File: [backend/services/evaluation_service.py](file:///d:/IPDP-2/backend/services/evaluation_service.py#L1016-L1034)

```python
# Lines 1016-1034:
# Step 7M: Pre-commit snapshot-integrity verification hook.
# Before transaction commits, verify that all persisted evaluation records
# still point to intact snapshots with matching hashes.
for eval_rec in created_records:
    if eval_rec and eval_rec.warnings_json:
        try:
            w_dict = json.loads(eval_rec.warnings_json)
            s_path = w_dict.get("verified_snapshot_path")
            s_hash = w_dict.get("verified_artifact_sha256")
            if s_path and s_hash:
                p = Path(s_path)
                if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest().lower() != s_hash.lower():
                    raise PredictionArtifactMismatchError(
                        f"Pre-commit snapshot integrity verification failed for {s_path}: "
                        f"file is missing or hash does not match {s_hash}"
                    )
        except (json.JSONDecodeError, KeyError):
            pass
```

**Critical Weaknesses Identified:**
1. **Pre-Commit Gap (Window of Vulnerability):** This loop executes inside the python `evaluate_candidate` function right after calling `repo.create(rec, session=session)` (line 1013). However, the actual database transaction commit happens at the exit of `with session_scope() as session:` (defined in `backend/persistence/session.py` lines 86-90). Any modification or deletion occurring after line 1034 and before the database driver executes `COMMIT` is completely unmonitored.
2. **Parsing from Auxiliary JSON:** The integrity hook extracts `s_path` and `s_hash` by parsing `json.loads(eval_rec.warnings_json)`. If a JSON parse error occurs, it silently catches it (`except (json.JSONDecodeError, KeyError): pass`) and ignores integrity verification.
3. **Session Event Disconnect:** The hook is a procedural block in `EvaluationService`, not an SQLAlchemy ORM `before_commit` event listener attached to the session.

---

### 2.3. Model Artifact Identity
File: [backend/models/structural_evaluation.py](file:///d:/IPDP-2/backend/models/structural_evaluation.py#L38-L100)

```python
class StructuralEvaluationModel(Base):
    __tablename__ = "structural_evaluations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    prediction_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("structure_predictions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    evaluation_tool: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    rmsd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tm_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gdt_ts: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gdt_ha: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    docking_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    warnings_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    diagnostics_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
```

**Critical Weaknesses Identified:**
1. **Absence of Dedicated Hash Column:** Unlike `StructurePredictionModel.structure_file_sha256`, `StructuralEvaluationModel` has **no column** for `structure_file_sha256` or `snapshot_path`.
2. **Absence of Stored Byte Payload:** There is no BLOB or byte storage in the database.
3. **Ad-Hoc JSON Metadata:** Storing the verified artifact SHA-256 and snapshot path inside `warnings_json` makes queries and relational integrity constraints impossible at the database layer.

---

## 3. Snapshot Creation and Immutability Analysis

We investigated the filesystem mechanics of `results/predicted_structures/.snapshots/`:
1. **Directory Lifecycle:** Created on demand with `snapshots_dir.mkdir(parents=True, exist_ok=True)`.
2. **File Permissions:** Files are written using standard Python `Path.write_bytes()`. On Windows, files inherit standard ACLs allowing read, write, and delete permissions to the current user and any process running under that user session. On Linux, files are created with default `umask` (typically `0644` or `0664`), leaving them writable.
3. **Absence of OS Locking:** No file locking (`msvcrt.locking`, `fcntl.flock`, or Windows `SetFileAttributesW(FILE_ATTRIBUTE_READONLY)`) is employed.
4. **Concurrency Collision:** Because `snapshot_full_path.exists()` is not atomic with creation, concurrent workers evaluating different artifacts that might produce collisions or race conditions can observe partial writes or reuse stale/tampered files without verification.

---

## 4. TOCTOU Reproductions (Experiments B1, B2, B3)

To conclusively resolve the central audit question, three controlled experiments were conducted using the project virtual environment (`D:\IPDP-2\.venv\Scripts\python.exe`).

### 4.1. Experiment B1: Mutation After Pre-Commit Verification Hook but Before Session Commit

**Objective:** Determine if mutating the snapshot file after the procedural pre-commit loop in `EvaluationService` (line 1033) but before the SQLAlchemy transaction commits (`session.commit()` at line 88 of `session.py`) allows a tampered snapshot to be persisted.

**Methodology:**  
We registered an SQLAlchemy session event listener on `before_commit`. At the exact moment `before_commit` fired (which occurs during `session.commit()`, strictly after `EvaluationService` finished its line 1016–1033 loop), the listener tampered with the snapshot file on disk by overwriting it with `MUTATED_AFTER_PRE_COMMIT_HOOK`.

**Execution Output:**
```text
Running Experiment B1: Mutation between pre-commit hook and session.commit()...
Tampering triggered during session.commit() before_commit event!
Evaluation completed successfully! Status: evaluated, RMSD: 0.0
Persisted DB verified_artifact_sha256: 420999515a6b0c2a23e5a5937a44fbcbe6cb432a5bf8dc1d053d2aa5a05b38f8
On-disk snapshot content: b'MUTATED_AFTER_PRE_COMMIT_HOOK'
On-disk snapshot sha256: 3c92ff33c2aeb387f3dd6c3210ba52fb2c26207865c6c09b8b6dc9b7bdae7bf9
VULNERABILITY CONFIRMED: Evaluation committed while disk file is mutated!
```

**Finding:**  
**CRITICAL FLAW CONFIRMED.** The transaction committed cleanly. The database record claims that the evaluation was performed against SHA-256 `42099951...`, while the referenced snapshot file on disk actually contains corrupted bytes with SHA-256 `3c92ff33...`.

---

### 4.2. Experiment B2: Mutation and Deletion Immediately After Commit

**Objective:** Determine if modifying or deleting the snapshot file after transaction commit leaves the persisted evaluation record in a valid state while referencing an invalid or nonexistent artifact.

**Methodology:**  
A candidate was evaluated and committed to an isolated SQLite database. Immediately after the return of `evaluate_candidate`, the snapshot file was inspected, modified, and subsequently deleted. The database record was then inspected across service recreation.

**Execution Output:**
```text
Running Experiment B2: Post-commit modification and deletion...
Evaluation completed and committed.
Database record warnings_json: {"verified_snapshot_path": "results\\predicted_structures\\.snapshots\\420999515a6b0c2a23e5a5937a44fbcbe6cb432a5bf8dc1d053d2aa5a05b38f8.pdb", "verified_artifact_sha256": "420999515a6b0c2a23e5a5937a44fbcbe6cb432a5bf8dc1d053d2aa5a05b38f8"}
Modifying snapshot file post-commit...
Snapshot file modified: content = b'POST_COMMIT_TAMPERED'
Database record evaluation status: evaluated, RMSD: 0.0
Deleting snapshot file post-commit...
Snapshot exists on disk: False
Database record evaluation status: evaluated, RMSD: 0.0
VULNERABILITY CONFIRMED: Database retains evaluated record but artifact is deleted/tampered!
```

**Finding:**  
**CRITICAL FLAW CONFIRMED.** Once committed, the evaluation record in the database is completely decoupled from the filesystem snapshot. The snapshot can be silently corrupted, replaced by another candidate's artifact, or deleted entirely, yet any database query returns `evaluation_status = 'evaluated'`, `rmsd = 0.0`, with zero mechanism in the database to detect that the artifact bytes no longer exist or match.

---

### 4.3. Experiment B3: Concurrent File Replacement During Execution

**Objective:** Determine whether a concurrent process overwriting the snapshot file while `evaluate_candidate` is executing is caught by the pre-commit integrity check.

**Methodology:**  
A background worker thread continuously monitored the snapshot file path and rewrote its bytes to `CONCURRENT_TAMPERED_BYTES` as soon as the file was created.

**Execution Output:**
```text
Running Experiment B3: Concurrent file tampering during execution...
Tampering thread detected file! Overwriting with tampered bytes...
Caught expected error: Pre-commit snapshot integrity verification failed for ...: file is missing or hash does not match 420999515a6b0c2a23e5a5937a44fbcbe6cb432a5bf8dc1d053d2aa5a05b38f8
Tampering was caught during pre-commit check.
```

**Finding:**  
When tampering occurs prior to line 1016, the pre-commit check successfully raises `PredictionArtifactMismatchError` and the transaction rolls back. However, as proven in Experiment B1, tampering occurring after line 1033 bypasses this check entirely.

---

## 5. Database Artifact-Identity Analysis

| Evaluation Criterion | Implementation State | Severity / Evaluation |
| :--- | :--- | :--- |
| **Dedicated Column for Artifact SHA-256** | **None.** `StructuralEvaluationModel` has no column for artifact hash. | **MAJOR DEFECT.** Unlike `StructurePredictionModel`, evaluation records cannot be queried or filtered by artifact hash in SQL. |
| **Dedicated Column for Snapshot Path** | **None.** `snapshot_path` is not a column in `StructuralEvaluationModel`. | **MAJOR DEFECT.** Filesystem linkages are opaque strings embedded in JSON. |
| **Storage Mechanism** | Auxiliary JSON string inside `warnings_json`. | **MAJOR DEFECT.** Fragile, unindexed, prone to parse errors, bypasses relational integrity. |
| **Database Byte Backing (BLOB)** | **None.** No byte buffer or payload stored in DB. | **CRITICAL DEFECT.** The database cannot independently verify or restore the evaluated structure. |
| **Relational Coupling** | Foreign key to `prediction_id` only (`SET NULL` on delete). | If the prediction record is deleted, `prediction_id` becomes `NULL`, severing all historical hash associations. |

---

## 6. Parser Byte-Identity Analysis

Step 7M introduced in-memory parsing directly from byte buffers:
```python
# backend/services/evaluation_service.py lines 619-629:
cand_record = self.structure_parser.parse(
    file_input=artifact_bytes,
    file_format="pdb",
    candidate_id=candidate.candidate_id,
    allow_isolated_atoms=True,
)
...
if cand_record.metadata.source_file_sha256:
    if (
        cand_record.metadata.source_file_sha256.lower()
        != snapshot_sha256.lower()
    ):
        raise PredictionArtifactMismatchError(...)
```

**Audit Assessment:**
1. **In-Memory Guarantee:** Verified. `StructureParser.parse` receives `artifact_bytes` directly, avoiding filesystem re-reads during coordinate extraction.
2. **Hash Check on Parsed Record:** Verified. `cand_record.metadata.source_file_sha256` is verified against `snapshot_sha256`.
3. **Scenario L Review:** Scenario L in `tests/persistence/test_end_to_end_persistence_pipeline.py` verifies that mutating `file_path` on disk between snapshot capture and evaluation does not alter in-memory coordinates. However, Scenario L tests `StructureParser.parse` in isolation rather than calling `EvaluationService.evaluate_candidate` end-to-end.

---

## 7. Transaction and Rollback Analysis

The transaction lifecycle was traced across `EvaluationService.evaluate_candidate`:
```mermaid
sequenceDiagram
    participant Client
    participant EvaluationService
    participant Filesystem (.snapshots)
    participant Parser (In-Memory)
    participant DB Session (session_scope)
    participant Database Engine

    Client->>EvaluationService: evaluate_candidate(candidate_id, prediction_id)
    EvaluationService->>DB Session: session_scope() enter
    EvaluationService->>Filesystem: Read raw structure file & compute SHA-256
    EvaluationService->>Parser: StructureParser.parse(artifact_bytes)
    EvaluationService->>Filesystem: Write .snapshots/{sha256}.pdb (non-exclusive)
    EvaluationService->>EvaluationService: Compute metrics (RMSD, TM-score)
    EvaluationService->>DB Session: repo.create(rec, session=session)
    Note over EvaluationService,Filesystem: Step 7M Pre-Commit Loop (lines 1016-1033)
    EvaluationService->>Filesystem: Check exists & re-hash .snapshots/{sha256}.pdb
    Note right of EvaluationService: [VULNERABILITY WINDOW: Mutation here succeeds undetected!]
    EvaluationService->>DB Session: session_scope() exit -> session.commit()
    DB Session->>Database Engine: COMMIT
    Database Engine-->>DB Session: Success
    EvaluationService-->>Client: Evaluation Result
    Note over Filesystem: [POST-COMMIT VULNERABILITY: Deletion or corruption here leaves DB unaware!]
```

**Lifecycle Vulnerabilities:**
1. **Verification-to-Commit Gap:** The procedural loop at lines 1016–1033 runs *before* the session commits. Because it is not an SQLAlchemy event handler at the connection level, any tampering in between is unmonitored.
2. **Snapshot Write Rollback Failure:** If an exception occurs during the database transaction, `session_scope()` rolls back database mutations, but **the created snapshot file in `.snapshots/` is never rolled back or deleted.** Stale, unreferenced snapshot files remain on disk indefinitely.

---

## 8. Detailed Audit of Scenarios A–O Regression Tests

The 15 hash-integrity regression tests added in Step 7M (in `tests/persistence/test_end_to_end_persistence_pipeline.py`) were thoroughly audited:

| Scenario | Test Function | Mutation / Verification Mechanism | Audit Finding |
| :--- | :--- | :--- | :--- |
| **A** | `test_hash_integrity_scenario_a_explicit_valid_hash` | Valid SHA-256 provided; checks snapshot creation and evaluation persistence. | **PASSED.** Validates happy path. |
| **B** | `test_hash_integrity_scenario_b_explicit_modified_artifact` | Disk file mutated before evaluation; asserts `PredictionArtifactMismatchError`. | **PASSED.** Correctly catches pre-execution modification. |
| **C** | `test_hash_integrity_scenario_c_explicit_null_hash` | Prediction has `structure_file_sha256 = None`; asserts `PredictionArtifactMismatchError`. | **PASSED.** Blocks NULL hash. |
| **D** | `test_hash_integrity_scenario_d_legacy_fallback_null_hash` | Fallback prediction has `structure_file_sha256 = None`; asserts `PredictionArtifactMismatchError`. | **PASSED.** Legacy fallback blocked if hash is missing. |
| **E** | `test_hash_integrity_scenario_e_empty_or_whitespace_hash` | Tests empty and whitespace strings; asserts `PredictionArtifactMismatchError`. | **PASSED.** Validates hash normalization. |
| **F** | `test_hash_integrity_scenario_f_malformed_hash` | Tests non-64 hex strings (`abc123`); asserts `PredictionArtifactMismatchError`. | **PASSED.** Validates hash format check. |
| **G** | `test_hash_integrity_scenario_g_legacy_fallback_valid_hash` | Legacy fallback with valid hash; verifies successful persistence. | **PASSED.** Validates legacy compatibility with valid hash. |
| **H** | `test_hash_integrity_scenario_h_legacy_fallback_modified_artifact` | Legacy fallback with mutated file; asserts `PredictionArtifactMismatchError`. | **PASSED.** Catches tampering in legacy mode. |
| **I** | `test_hash_integrity_scenario_i_two_predictions_missing_hashes` | Multiple predictions with missing hashes; asserts refusal to fall back. | **PASSED.** Refuses fallback on unverified records. |
| **J** | `test_hash_integrity_scenario_j_mutation_after_snapshot_capture` | Mutates source file after in-memory parsing; verifies parser byte snapshot isolation. | **PASSED.** Verifies memory isolation from original source file. |
| **K** | `test_hash_integrity_scenario_k_existing_imported_prediction` | Prediction with valid hash; verifies evaluation across recreation. | **PASSED.** Verifies service recreation retrieval. |
| **L** | `test_hash_integrity_scenario_l_parser_byte_identity` | Calls `StructureParser.parse` on bytes and on modified disk path; compares coordinates. | **DEFECTIVE TEST.** Tests `StructureParser` directly instead of testing `EvaluationService.evaluate_candidate`. |
| **M** | `test_hash_integrity_scenario_m_repository_insertion_mutation` | Monkeypatches `repo.create` to mutate snapshot file; asserts `PredictionArtifactMismatchError`. | **PASSED.** Simulates tampering before pre-commit check. |
| **N** | `test_hash_integrity_scenario_n_late_snapshot_integrity` | Simulates deletion of snapshot before pre-commit hook; asserts `PredictionArtifactMismatchError`. | **PASSED.** Simulates missing snapshot before pre-commit check. |
| **O** | `test_hash_integrity_scenario_o_transaction_rollback` | Verifies DB transaction rolls back cleanly when pre-commit hook fails. | **PASSED.** Verifies database rollback on error. |

---

## 9. Actual Test Execution Results

All relevant persistence, evaluation, and backend test suites were executed independently using the virtual environment:

### Suite 1: Full Persistence Test Suite
**Command:** `pytest tests/persistence/ -v`
```text
============================= 169 passed in 37.91s =============================
```
- Includes 25 tests from `test_end_to_end_persistence_pipeline.py`.
- Includes 28 tests from `test_structural_evaluation_service_persistence.py`.
- All 169 tests passed with 0 failures.

### Suite 2: Structure Evaluation Domain Suite
**Command:** `pytest tests/structure_evaluation/ -v`
```text
============================= 60 passed in 10.98s ==============================
```
- All 60 tests passed with 0 failures.

### Suite 3: Backend Architecture Suite
**Command:** `pytest tests/backend/ -v`
```text
=================== 162 passed, 2 skipped, 0 failed in 11.45s ===================
```
- 164 total tests collected.
- 162 passed, 2 skipped (standard Windows socket skips).

### Reconciled Unique Total
$$\text{Reconciled Total} = 169 + 60 + 164 = 393 \text{ collected} \quad (391 \text{ passed}, 2 \text{ skipped}, 0 \text{ failed})$$

---

## 10. Production Database and Migration Preservation

Strict compliance with database and migration safety was maintained throughout the audit:
1. **Production Database Inspection:**
   - Path: `data/ipdp.db`
   - File Size: Exactly `53,248` bytes.
   - Timestamp: `16-11-2026 18:22:41` (untouched).
   - Zero database write locks or connection open attempts were performed on `data/ipdp.db`.
2. **Alembic Migration History:**
   - Head migration remains `e51466dc8605`.
   - Zero migration scripts were created, edited, upgraded, or downgraded.

---

## 11. Findings by Severity

### CRITICAL-01: Post-Commit Snapshot Mutability and Deletion (Proven by Experiment B2)
- **Description:** Snapshot files in `results/predicted_structures/.snapshots/` have no OS-level write locks, read-only permissions, or DACLs. Any process can modify, corrupt, or delete them after the evaluation transaction commits.
- **Impact:** The database permanently stores a successful evaluation (`status = 'evaluated'`, `rmsd = 0.0`) pointing to a corrupted or missing artifact on disk, violating the mandatory invariant.

### CRITICAL-02: Pre-Commit TOCTOU Window of Vulnerability (Proven by Experiment B1)
- **Description:** The snapshot verification check at lines 1016–1033 of `evaluation_service.py` is procedural and executes before `session.commit()` is called.
- **Impact:** Tampering that occurs after line 1033 but before database commit succeeds completely undetected. The database commits an evaluation record certifying a SHA-256 hash that does not match the file on disk.

### MAJOR-01: Non-Atomic Snapshot Creation and Fail-Open Exception Handling
- **Description:** `EvaluationService` uses `if not snapshot_full_path.exists(): snapshot_full_path.write_bytes(artifact_bytes)` without temp files or atomic renames. Furthermore, if write fails, it catches `Exception`, logs a warning, and proceeds to commit the evaluation with `snapshot_path = None`.
- **Impact:** Race conditions can produce corrupt snapshots, and snapshot write failures fail open instead of aborting the evaluation.

### MAJOR-02: Loose Artifact Identity in `warnings_json`
- **Description:** `StructuralEvaluationModel` does not contain typed columns for `structure_file_sha256` or `snapshot_path`, nor does it persist the verified artifact bytes as a BLOB.
- **Impact:** Metadata stored inside `warnings_json` cannot be enforced by SQL constraints, foreign keys, or database indexes.

### MINOR-01: Scenario L Incomplete Pipeline Coverage
- **Description:** Scenario L tests `StructureParser.parse` directly with raw bytes and a tampered file path, rather than testing `EvaluationService.evaluate_candidate` through the service interface.
- **Impact:** Does not provide full end-to-end regression protection for coordinate immutability within the evaluation service.

---

## 12. Final Verdict

| Verdict Option | Evaluation |
| :--- | :--- |
| **ACCEPTED** | Unacceptable. The central audit question was answered in the affirmative; critical TOCTOU and post-commit tampering vulnerabilities were empirically demonstrated. |
| **CONDITIONALLY ACCEPTED** | Unacceptable. The demonstrated flaws violate the core invariant of artifact integrity. |
| **AUDIT INCOMPLETE** | Unacceptable. All investigations, reproductions, and test suites are complete. |
| **REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED** | **SELECTED.** Mandatory per audit guidelines due to demonstrated possibilities of modifying or deleting the persisted artifact while retaining a successful evaluation record. |

**FINAL VERDICT: REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**

---

## 13. Detailed Recommendations for Subsequent Corrective Milestone (Step 7O/7P)

To achieve true, unbreachable artifact integrity, the next corrective implementation milestone must incorporate the following architectural corrections:

1. **OS-Level Snapshot Write Protection:**
   - Immediately upon writing `.snapshots/{sha256}.pdb`, set the file to read-only at the OS level:
     - On Windows: Use `ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x01)` (`FILE_ATTRIBUTE_READONLY`).
     - On POSIX: Use `os.chmod(path, 0o444)`.
   - Prevent in-place modifications and accidental deletions by unprivileged processes.
2. **Atomic Snapshot Creation:**
   - Write snapshot files using a temporary file in the same filesystem directory followed by an atomic rename:
     ```python
     temp_path = snapshots_dir / f".tmp_{uuid.uuid4().hex}"
     temp_path.write_bytes(artifact_bytes)
     os.replace(temp_path, snapshot_full_path)
     ```
   - Ensure that if `snapshot_full_path.exists()` is true, its SHA-256 hash is strictly verified before proceeding; if it does not match, abort immediately.
3. **Fail-Closed Snapshot Persistence:**
   - If snapshot writing or permission assignment fails, immediately raise `PredictionArtifactMismatchError` and fail closed. Never proceed with an evaluation when snapshot persistence fails.
4. **True Pre-Commit Transaction Event Binding:**
   - Bind the snapshot integrity verification directly to SQLAlchemy's `before_commit` event on the session, or perform the verification within the exact flush-to-commit boundary, ensuring zero time gap between verification and disk commit.
5. **Database-Level Artifact Verification:**
   - Evaluate introducing a formal migration to add `structure_file_sha256: Mapped[str]` directly to `StructuralEvaluationModel`, making artifact identity a first-class, immutable, and indexed relational entity.
