# Stage 2B – Step 7P: Independent Acceptance Audit of Step 7O Database-Backed Exact Artifact Persistence

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Previously Accepted Migration:** `e51466dc8605`  
**Migration Under Audit:** `f7a281c901e4` (`backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py`)  
**Audit Type:** Strictly Read-Only, Independent Acceptance Audit  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Audit Date:** 2026-11-17  

---

## 1. Executive Summary

### 1.1 Milestone Identification and Context
This independent acceptance audit evaluates the deliverables of **Stage 2B – Step 7O: Database-Backed Exact Artifact Persistence and Atomic Evaluation Integrity**. Step 7O was tasked with resolving the critical filesystem-coupling and TOCTOU vulnerabilities demonstrated in Step 7N, where structural evaluations relied on mutable filesystem content-addressed snapshots (`.snapshots/`) rather than authoritative database-backed artifact payloads.

The mandatory invariant established for Step 7O is:
> **Every newly persisted structural evaluation must retain the exact artifact bytes used for parsing and metric calculation, together with their verified SHA-256 digest and prediction association, in the same committed database transaction as the evaluation. The database payload must remain independently retrievable and verifiable regardless of filesystem modification, truncation, or deletion.**

### 1.2 Core Audit Findings
1. **Durable Database-Backed Artifact Storage Implemented:** Step 7O introduces Alembic migration [`f7a281c901e4`](file:///D:/IPDP-2/backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py), adding `artifact_bytes` (`LargeBinary`/BLOB) and `artifact_sha256` (`String(64)`) columns, an index (`idx_seval_artifact_sha256`), and two check constraints (`chk_seval_artifact_sha256_format` and `chk_seval_artifact_payload_sha256_coexistence`) to `structural_evaluations`.
2. **Atomic Single-Transaction Persistence Established:** Evaluated artifact bytes and evaluation metrics reside in the exact same relational table row, guaranteeing atomic commit and rollback through SQLAlchemy's `session_scope`. Partial evaluation persistence without artifact bytes is structurally prevented when bytes are provided.
3. **Cryptographic Verification on Retrieval Active:** [`StructuralEvaluationRepository.get_artifact_payload()`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L182-L220) dynamically recomputes the SHA-256 digest of retrieved `artifact_bytes` and compares it against `artifact_sha256`. Bitwise or byte tampering in the database is detected immediately, raising a `PredictionArtifactMismatchError`.
4. **Filesystem Independence Post-Commit Verified:** Once committed, structural evaluation records and their artifact payloads can be retrieved and verified even when the original structure file and convenience snapshot in `.snapshots/` are completely deleted, truncated, or overwritten.
5. **CRITICAL INVARIANT GAP (Criterion 1 Violation):** Although the `EvaluationService` pipeline captures and attaches artifact bytes for evaluated candidates, **[`StructuralEvaluationRepository.create()`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L42-L130) does NOT enforce that newly created evaluations with `evaluation_status == 'evaluated'` must supply `artifact_bytes` and `artifact_sha256`**. Direct invocation of `repo.create(..., evaluation_status='evaluated', artifact_bytes=None, artifact_sha256=None)` succeeds without error. Furthermore, the database table allows both columns to be `NULL` (intended for historical rows), allowing newly inserted evaluated rows to completely bypass artifact retention.
6. **PRE-COMMIT FILESYSTEM DEPENDENCY DEFECT:** In [`EvaluationService.evaluate_generation_candidate_structures()`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L1042-L1059), a residual pre-commit hook still checks whether the convenience snapshot exists on disk (`if not snap_path.exists(): raise PredictionArtifactMismatchError(...)`). If an external process or cleanup routine removes the convenience copy on disk prior to commit, the entire database transaction is aborted, demonstrating that the service transaction is still coupled to filesystem state during execution.
7. **Redundant Storage Overhead:** Every evaluated candidate stores its PDB structure twice: once as a BLOB in the SQLite database and once as a flat file in `.snapshots/`.

### 1.3 Final Audit Verdict

```
╔═══════════════════════════════════════════════════════════════════════╗
║                                                                       ║
║   FINAL AUDIT VERDICT:                                                ║
║   REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED                       ║
║                                                                       ║
╚═══════════════════════════════════════════════════════════════════════╝
```

**Justification for Rejection:**  
Step 7O fails **Acceptance Criterion 1** (*"The database schema, repository, and service must not permit creating a new evaluation without persisting its artifact bytes and verified SHA-256 digest. Legacy rows may exist with NULL artifact bytes, but no new evaluation may be persisted in that state"*).  
While `EvaluationService` passes bytes during its batch flow, `StructuralEvaluationRepository.create()` explicitly permits creating new `evaluated` records with `artifact_bytes=None` and `artifact_sha256=None`. Furthermore, the persistence transaction retains an unmitigated filesystem dependency in its pre-commit hook that aborts valid evaluations if the temporary convenience file on disk is deleted before commit.

---

## 2. Audit Scope, Objectives & Methodology

### 2.1 Environmental and Repository State Verification
Before commencing inspection or test execution, the repository state was independently verified against mandatory audit preflight conditions:

| Parameter | Required Value | Observed Value | Verification Status |
| :--- | :--- | :--- | :--- |
| **Current Working Directory** | `D:\IPDP-2\` | `D:\IPDP-2\` | **MATCH** |
| **Current Git Branch** | `feature/esmif1-adapter` | `feature/esmif1-adapter` | **MATCH** |
| **Git HEAD Commit Hash** | `552906c79677f0c5f7134175285358289919dc95` | `552906c79677f0c5f7134175285358289919dc95` | **MATCH** |
| **Tracked Modified Files** | 17 specific files | 17 files, exactly matching baseline | **MATCH** |
| **Untracked Production DB** | `data/ipdp.db` (53,248 bytes, timestamp `16-11-2026 18:22:41`) | 53,248 bytes, `16-11-2026 18:22:41` | **PRISTINE & UNTOUCHED** |
| **Production Migration State** | No migration applied to `data/ipdp.db` | Zero connections, zero writes | **CONFIRMED** |

### 2.2 Preserved Repository Files Under Audit
The 17 modified tracked files present at HEAD were confirmed to remain unaltered throughout this audit:
1. `ARCHITECTURE.md`
2. `README.md`
3. `backend/schemas/__init__.py`
4. `backend/schemas/candidate.py`
5. `backend/schemas/structure.py`
6. `backend/services/__init__.py`
7. `property_prediction/__init__.py`
8. `property_prediction/solubility/__init__.py`
9. `property_prediction/thermostability/__init__.py`
10. `sequence_generation/common/__init__.py`
11. `sequence_generation/esmif1/adapter.py`
12. `sequence_generation/proteinmpnn/adapter.py`
13. `sequence_generation/proteinsolver/adapter.py`
14. `sequence_validation/__init__.py`
15. `stability_analysis/__init__.py`
16. `structure_evaluation/__init__.py`
17. `structure_prediction/__init__.py`

### 2.3 Audit Methodology
The audit adhered strictly to read-only independent verification procedures:
1. **Static Source Code Inspection:** Comprehensive analysis of models, schemas, repositories, service orchestrators, and Alembic version scripts.
2. **Isolated Database Sandboxing:** Controlled execution of migration chains and schema verification against temporary SQLite databases (`sqlite:///:memory:` and temporary disk DBs via `tempfile`).
3. **Cryptographic and Forensic Verification:** Independent verification of byte capture, hash computation, tamper rejection, and transaction rollback semantics.
4. **Test Suite Execution and Coverage Reconciliation:** Execution of all test suites across the persistence, evaluation, and backend domains to confirm claim accuracy and test independence.

---

## 3. Database Migration & Schema Audit (`f7a281c901e4`)

### 3.1 Migration Metadata and Revision Linkage
The migration file [`backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py`](file:///D:/IPDP-2/backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py) was inspected for compliance with Alembic standards:
- **Revision Identifier:** `f7a281c901e4`
- **Revises (Parent):** `e51466dc8605` (the accepted Step 7E/7G baseline)
- **Down Revision Chain:** `f7a281c901e4` -> `e51466dc8605` -> `2bbec4bcebfb` -> `4238510dc41d` -> `d4eb07fe13bf` -> `base`.
- **Branch Point:** Linear, no branching or divergence detected.

### 3.2 Schema Additions in `structural_evaluations`
Migration `f7a281c901e4` applies a batch alter to `structural_evaluations` with the following structural additions:

```python
with op.batch_alter_table("structural_evaluations", recreate="always") as batch_op:
    batch_op.add_column(sa.Column("artifact_bytes", sa.LargeBinary(), nullable=True))
    batch_op.add_column(sa.Column("artifact_sha256", sa.String(length=64), nullable=True))
    batch_op.create_index("idx_seval_artifact_sha256", ["artifact_sha256"])
    batch_op.create_check_constraint(
        "chk_seval_artifact_sha256_format",
        "artifact_sha256 IS NULL OR (length(artifact_sha256) = 64 AND NOT (artifact_sha256 GLOB '*[^0-9a-f]*'))"
    )
    batch_op.create_check_constraint(
        "chk_seval_artifact_payload_sha256_coexistence",
        "(artifact_bytes IS NULL AND artifact_sha256 IS NULL) OR (artifact_bytes IS NOT NULL AND artifact_sha256 IS NOT NULL)"
    )
```

### 3.3 Historical Row Compatibility & Clean Downgrade
1. **Historical Compatibility:** Because `artifact_bytes` and `artifact_sha256` are defined with `nullable=True`, existing rows created at revision `e51466dc8605` survive upgrade with both fields set to `NULL`. The coexistence constraint evaluates to `(NULL IS NULL AND NULL IS NULL)` which is `TRUE`.
2. **Clean Downgrade:** The `downgrade()` function drops the check constraints, drops index `idx_seval_artifact_sha256`, and drops both columns via batch alter (`recreate="always"`). Downgrade testing in [`tests/persistence/test_step_7o_migration.py::test_migration_downgrade_to_parent`](file:///D:/IPDP-2/tests/persistence/test_step_7o_migration.py#L173-L191) passed cleanly without data corruption.

---

## 4. CRITICAL-01: Invariant Gap: New Evaluations Without Artifacts

### 4.1 Audit Matrix of Creation Scenarios
To determine whether newly created evaluations can bypass artifact retention, all permutation states were tested using both raw SQL and repository calls against an isolated SQLite engine:

| Scenario | Raw SQL Behavior | `repo.create()` Behavior | Compliance Verdict |
| :--- | :--- | :--- | :--- |
| **1. Both Fields NULL (`artifact_bytes=None, artifact_sha256=None`)** | **ALLOWED** (Row inserted) | **ALLOWED** (Row inserted, eval_id returned) | **FAIL (Invariant Gap)** |
| **2. Bytes Present, Digest NULL (`artifact_bytes=b'...', artifact_sha256=None`)** | **REJECTED** (`IntegrityError`: check constraint failed) | **REJECTED** (`PredictionArtifactMismatchError`) | **PASS** |
| **3. Digest Present, Bytes NULL (`artifact_bytes=None, artifact_sha256='...'`)** | **REJECTED** (`IntegrityError`: check constraint failed) | **REJECTED** (`PredictionArtifactMismatchError`) | **PASS** |
| **4. Valid Bytes and Matching Digest** | **ALLOWED** (Row inserted) | **ALLOWED** (Row inserted) | **PASS** |
| **5. Valid Bytes and Mismatched Digest** | **ALLOWED** (DB does not compute hash) | **REJECTED** (`PredictionArtifactMismatchError`) | **PASS (Repo Protected)** |

### 4.2 Invariant Violation Analysis
Step 7O intended that:
> *"Every newly persisted structural evaluation must retain the exact artifact bytes used for parsing and metric calculation, together with their verified SHA-256 digest..."*

However, static analysis and experimental execution reveal:
1. **Repository Guard Gap:** In [`backend/persistence/repositories/structural_evaluation_repository.py`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L64-L77):
   ```python
   if (artifact_bytes is None) != (artifact_sha256 is None):
       raise PredictionArtifactMismatchError(
           "Both artifact_bytes and artifact_sha256 must be provided together, or both must be None."
       )
   ```
   If a caller invokes `repo.create(..., evaluation_status="evaluated", artifact_bytes=None, artifact_sha256=None)`, the repository permits the record to be created without artifact bytes.
2. **Database Schema Gap:** Neither `structural_evaluations` nor migration `f7a281c901e4` contains a constraint requiring `evaluation_status != 'evaluated' OR artifact_bytes IS NOT NULL`.
3. **Reason for Gap:** Existing tests in `tests/persistence/test_structural_evaluation_persistence.py` (e.g. `test_1_valid_evaluated_record`) call `repo.create()` without passing `artifact_bytes`. Step 7O relaxed `repo.create()` to allow `None` so that legacy unit tests would not fail.
4. **Architectural Impact:** This violates Criterion 1. While `EvaluationService` currently provides `artifact_bytes` during batch runs, the persistence layer itself fails closed only against asymmetric presence, not against omission.

---

## 5. CRITICAL-02: Atomicity & Transaction Lifecycle

### 5.1 Single-Transaction Persistence
In Step 7O, both the evaluation metadata (RMSD, TM-score, coordinate coverage, rotation matrix) and the evaluated artifact bytes reside as columns within the same table: `structural_evaluations`.
- **SQL Execution:** A single `INSERT INTO structural_evaluations (...)` statement persists both the metrics and the BLOB.
- **Transaction Scope:** Handled by [`backend.persistence.session.session_scope`](file:///D:/IPDP-2/backend/persistence/session.py). If any exception occurs before the transaction commits, SQLAlchemy issues `ROLLBACK`, purging both the evaluation record and the payload.

### 5.2 Failure Mode Testing
Experimental verification tested transaction failure modes in [`tests/persistence/test_exact_artifact_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_exact_artifact_persistence.py#L380-L460):
- **D1 (Repository Insertion Failure):** Database constraint violation triggers immediate rollback; zero rows persisted.
- **D2 (Post-Insertion Pre-Commit Failure):** Exception raised after `eval_repo.create()` but before session commit; transaction rolls back completely.
- **D3 (Database Commit Failure):** Simulated commit crash; zero orphan evaluation records or partial bytes remain.
- **D4 (State & Cache Consistency):** On rollback, in-memory caches and response objects are not corrupted.

---

## 6. CRITICAL-03: Structure Parser & Byte-Identity Provenance

### 6.1 Direct In-Memory Parsing
Static code inspection of [`backend/services/evaluation_service.py`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L564-L610) confirms that the candidate structure is read once from disk into an authoritative byte buffer:
```python
cand_bytes = resolved_cand_path.read_bytes()
snapshot_sha256 = hashlib.sha256(cand_bytes).hexdigest().lower()
...
cand_record = self.parser.parse(
    file_input=cand_bytes,
    structure_id=cid,
    candidate_sequence=cand.sequence,
    is_mock=detected_mock,
)
```
1. `StructureParser.parse()` receives `file_input=cand_bytes` (a Python `bytes` object), completely bypassing file path re-reading.
2. `cand_record.metadata.source_file_sha256` is extracted from the parsed buffer and asserted to match `snapshot_sha256` (lines 635-639).
3. The exact same `cand_bytes` buffer is captured in `db_ops` and passed directly to `eval_repo.create(..., artifact_bytes=op.get("artifact_bytes"))` (lines 985-1013).

### 6.2 TOCTOU Elimination Post-Capture
Test [`test_provenance_e3_source_file_mutation_after_byte_capture`](file:///D:/IPDP-2/tests/persistence/test_exact_artifact_persistence.py#L529-L566) verified that if the source structure file on disk is modified or overwritten with corrupted data *after* `cand_bytes` is captured, the evaluation succeeds, the metrics accurately reflect the original uncorrupted bytes, and the database payload contains the original uncorrupted bytes.

---

## 7. CRITICAL-04: Multi-Dialect Support & Check Constraint Portability

### 7.1 SQLite GLOB Pattern Usage
Migration `f7a281c901e4` adds the following format check constraint:
```sql
artifact_sha256 IS NULL OR (length(artifact_sha256) = 64 AND NOT (artifact_sha256 GLOB '*[^0-9a-f]*'))
```
- **SQLite Support:** The `GLOB` operator is native to SQLite and enforces that only lowercase hexadecimal characters (`0-9` and `a-f`) are accepted.
- **Dialect Portability Limitation:** `GLOB` is SQLite-specific. If the backend is deployed against PostgreSQL, MySQL, or Oracle, `GLOB` causes a syntax error.
  - *PostgreSQL equivalent:* `artifact_sha256 ~ '^[0-9a-f]{64}$'`
  - *MySQL equivalent:* `artifact_sha256 REGEXP '^[0-9a-f]{64}$'`
- **Current Project Dialect:** In [`backend/persistence/config.py`](file:///D:/IPDP-2/backend/persistence/config.py), the project is configured exclusively for SQLite (`sqlite:///data/ipdp.db`). Therefore, while non-portable, the constraint is functional in the current target runtime. However, a dialect-agnostic or Alembic-conditional constraint definition is strongly recommended for future cross-database deployment.

---

## 8. CRITICAL-05: Payload Retrieval & Cryptographic Verification

### 8.1 Retrieval Implementation
[`StructuralEvaluationRepository.get_artifact_payload()`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L182-L220) implements the following verification logic:
1. Retrieves the `StructuralEvaluationModel` row by `evaluation_id`.
2. Returns `None` if the row does not exist or if both `artifact_bytes` and `artifact_sha256` are `NULL` (legacy row).
3. Raises `PredictionArtifactMismatchError` if one column is present and the other is `NULL`.
4. Computes `calc_sha = hashlib.sha256(record.artifact_bytes).hexdigest().lower()`.
5. Compares `calc_sha` against `record.artifact_sha256.lower()`. If they do not match, raises `PredictionArtifactMismatchError` with expected vs calculated digests.
6. Returns an [`EvaluationArtifactPayload`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L28-L31) containing `artifact_bytes` and `artifact_sha256`.

### 8.2 Tamper Rejection and Immutability
- **Tamper Detection:** Verified experimentally. Direct database modification of `artifact_bytes` without updating `artifact_sha256` causes `get_artifact_payload()` to raise:
  `PredictionArtifactMismatchError: Stored artifact payload digest mismatch for evaluation '...': expected '...', calculated '...'`.
- **Immutability:** `EvaluationArtifactPayload` is defined as a `typing.NamedTuple`, which is immutable. The payload's `artifact_bytes` is a Python `bytes` instance, preventing in-place byte alteration by downstream consumers.

---

## 9. MAJOR-01: Redundant Snapshot Storage & Space Inefficiency

### 9.1 Dual-Storage Architecture
Step 7O maintains both:
1. **Database BLOB:** The exact evaluated PDB bytes stored in `structural_evaluations.artifact_bytes`.
2. **Filesystem Snapshot:** A content-addressed file written to `.snapshots/{sha256}.pdb` in [`EvaluationService`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L726-L746).

### 9.2 Impact and Growth Analysis
- **Disk Usage Doubling:** Every evaluated structure is stored twice. A typical AlphaFold/ESMFold PDB artifact is 50 KB to 500 KB. For 10,000 candidates, storing both BLOBs in SQLite and files in `.snapshots/` requires ~2 GB to ~10 GB of storage instead of ~1 GB to ~5 GB.
- **SQLite Page Bloat:** Large binary payloads increase SQLite B-tree overflow pages, increasing database file size and cache churn for metadata queries unless queries defer loading the `artifact_bytes` column. (Note: Step 7O properly configured `artifact_bytes = deferred(Column(LargeBinary, nullable=True))` in `StructuralEvaluationModel`, preventing automatic loading during simple queries).
- **Justification Deficit:** Because the database BLOB is the authoritative source of truth, maintaining `.snapshots/` as an uncoordinated secondary store introduces cache drift and redundant I/O.

---

## 10. MAJOR-02: Convenience Snapshot Lifecycle & Stale Snapshots

### 10.1 Pre-Commit Hook Filesystem Coupling
In [`backend/services/evaluation_service.py`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L1042-L1059):
```python
# Pre-Commit Snapshot Verification Hook (protects convenience copies from mid-flight tampering)
for op in db_ops:
    if op["item"].status == "evaluated":
        snap_path = op.get("snapshot_path")
        snap_sha = op.get("snapshot_sha256")
        if snap_path is not None and snap_sha is not None:
            if not snap_path.exists():
                raise PredictionArtifactMismatchError(
                    f"Snapshot artifact file missing at '{snap_path}' prior to commit..."
                )
```
**Defect Demonstration:**  
If a user or maintenance script clears `.snapshots/` during a batch evaluation run, the pre-commit hook raises `PredictionArtifactMismatchError` and **aborts the transaction**, rolling back the database write. This violates the primary objective of Step 7O: the persistence transaction must be self-contained and independent of external filesystem operations.

### 10.2 Downstream Consumer Risk
`warnings_json` in the evaluation record still stores:
```json
{
  "artifact_snapshot_path": ".snapshots/<sha256>.pdb"
}
```
If an external API client or downstream script relies on this path, it bypasses the verified database payload and reads from the unprotected filesystem. No automated regeneration mechanism exists to recreate `.snapshots/<sha256>.pdb` from the database if deleted.

---

## 11. MAJOR-03: Test Quality & Mocking Audit

### 11.1 Test Suite Inventory
The 23 new tests introduced in Step 7O were individually audited:

| Test File | Test Identifier | Real DB Engine | Mocking Status | Pass Status |
| :--- | :--- | :--- | :--- | :--- |
| `test_exact_artifact_persistence.py` | `test_exact_payload_a1_explicit_valid_artifact` | In-memory SQLite | Real sessions, real PDB | **PASS** |
| `test_exact_artifact_persistence.py` | `test_exact_payload_a2_legacy_fallback_valid_artifact` | In-memory SQLite | Real sessions, real PDB | **PASS** |
| `test_exact_artifact_persistence.py` | `test_exact_payload_a3_payload_retrieval_after_service_recreation` | In-memory SQLite | Real sessions, real PDB | **PASS** |
| `test_exact_artifact_persistence.py` | `test_filesystem_independence_b1_modify_snapshot_after_commit` | In-memory SQLite | Real sessions, disk mutation | **PASS** |
| `test_exact_artifact_persistence.py` | `test_filesystem_independence_b2_delete_snapshot_after_commit` | In-memory SQLite | Real sessions, disk deletion | **PASS** |
| `test_exact_artifact_persistence.py` | `test_filesystem_independence_b3_replace_snapshot_after_commit` | In-memory SQLite | Real sessions, disk replacement | **PASS** |
| `test_exact_artifact_persistence.py` | `test_filesystem_independence_b4_restart_service_and_retrieve_from_db` | In-memory SQLite | Real sessions, service restart | **PASS** |
| `test_exact_artifact_persistence.py` | `test_hash_integrity_c1_null_prediction_hash` | In-memory SQLite | Real sessions, foreign keys | **PASS** |
| `test_exact_artifact_persistence.py` | `test_hash_integrity_c2_empty_or_whitespace_hash` | In-memory SQLite | Real sessions, foreign keys | **PASS** |
| `test_exact_artifact_persistence.py` | `test_hash_integrity_c3_malformed_hash` | In-memory SQLite | Real sessions, foreign keys | **PASS** |
| `test_exact_artifact_persistence.py` | `test_hash_integrity_c4_modified_source_artifact` | In-memory SQLite | Real sessions, disk mutation | **PASS** |
| `test_exact_artifact_persistence.py` | `test_hash_integrity_c5_database_payload_digest_mismatch_rejected` | In-memory SQLite | Real sessions, raw SQL update | **PASS** |
| `test_exact_artifact_persistence.py` | `test_transaction_failure_d1_repo_insertion_failure_rollback` | In-memory SQLite | Real sessions, nested rollback | **PASS** |
| `test_exact_artifact_persistence.py` | `test_transaction_failure_d2_post_insertion_pre_commit_failure_rollback` | In-memory SQLite | Real sessions, session abort | **PASS** |
| `test_exact_artifact_persistence.py` | `test_transaction_failure_d3_commit_failure_rollback` | In-memory SQLite | Real sessions, flush exception | **PASS** |
| `test_exact_artifact_persistence.py` | `test_transaction_failure_d4_metrics_and_cache_consistency_on_failure` | In-memory SQLite | Real sessions, cache assert | **PASS** |
| `test_exact_artifact_persistence.py` | `test_provenance_e1_parser_byte_identity` | In-memory SQLite | Real Biotite PDB parser | **PASS** |
| `test_exact_artifact_persistence.py` | `test_provenance_e2_coordinate_provenance_distinguishes_metrics` | In-memory SQLite | Real Kabsch TM-score | **PASS** |
| `test_exact_artifact_persistence.py` | `test_provenance_e3_source_file_mutation_after_byte_capture` | In-memory SQLite | Real Biotite PDB parser | **PASS** |
| `test_exact_artifact_persistence.py` | `test_provenance_e4_explicit_and_fallback_equivalence` | In-memory SQLite | Real sessions & comparisons | **PASS** |
| `test_step_7o_migration.py` | `test_migration_upgrade_and_historical_row_compatibility` | Tempfile SQLite | Real Alembic migration | **PASS** |
| `test_step_7o_migration.py` | `test_migration_constraints_enforcement` | Tempfile SQLite | Real Alembic migration | **PASS** |
| `test_step_7o_migration.py` | `test_migration_downgrade_to_parent` | Tempfile SQLite | Real Alembic migration | **PASS** |

### 11.2 Mocking Assessment
The test implementation exhibits exemplary rigor:
- Zero persistence mocking: No `unittest.mock` applied to SQLAlchemy sessions, engines, or queries.
- Real 3D Coordinate Computation: Uses realistic helical C-alpha coordinates generated by `make_test_pdb()` with Kabsch superposition and Biotite parsing.
- Real Alembic Migration Runner: `test_step_7o_migration.py` applies genuine Alembic upgrades and downgrades against temporary disk SQLite databases.

---

## 12. Comprehensive Test Execution & Results

All relevant test suites were executed independently in the verified Python 3.13.14 virtual environment.

### 12.1 Suite Execution Summary

| Suite Name | Command | Tests Run | Passed | Failed | Skipped | Runtime |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Exact Artifact Persistence** | `pytest tests/persistence/test_exact_artifact_persistence.py` | 20 | 20 | 0 | 0 | 1.59s |
| **Step 7O Migration** | `pytest tests/persistence/test_step_7o_migration.py` | 3 | 3 | 0 | 0 | 0.77s |
| **End-to-End Pipeline** | `pytest tests/persistence/test_end_to_end_persistence_pipeline.py` | 25 | 25 | 0 | 0 | 1.47s |
| **Evaluation Service Persistence**| `pytest tests/persistence/test_structural_evaluation_service_persistence.py` | 28 | 28 | 0 | 0 | 2.21s |
| **All Persistence Tests** | `pytest tests/persistence/` | 192 | 192 | 0 | 0 | 7.76s |
| **Structure Evaluation Tests** | `pytest tests/structure_evaluation/` | 60 | 60 | 0 | 0 | 0.76s |
| **Backend API & Service Tests**| `pytest tests/backend/` | 164 | 162 | 0 | 2 | 11.15s |

### 12.2 Reconciled Total Count
- **Total Unique Tests Collected:** **416**
- **Total Passed:** **414**
- **Total Skipped:** **2** (Colab live-session integration markers)
- **Total Failed:** **0**

---

## 13. Acceptance Criteria Evaluation

The implementation is evaluated against the 6 acceptance criteria established in Section 14 of the audit specification:

| Criterion | Requirement Summary | Audit Assessment | Status |
| :--- | :--- | :--- | :---: |
| **Criterion 1** | **Exact Artifact Bytes Required for All New Evaluations:** Schema, repository, and service must not permit creating a new evaluation without persisting its artifact bytes and verified digest. | `StructuralEvaluationRepository.create()` permits creating `evaluated` records with `artifact_bytes=None, artifact_sha256=None`. The DB schema allows new null inserts. | **FAIL** |
| **Criterion 2** | **Single Committed Database Transaction:** Exact bytes and evaluation row persist atomically within one transaction. | Verified. Both reside in `structural_evaluations`; failure rolls back both simultaneously. | **PASS** |
| **Criterion 3** | **Independent Database-Backed Verification:** Retrieved payload must be dynamically verifiable from DB bytes alone; tamper-evident. | Verified. `get_artifact_payload()` recalculates SHA-256 and detects bitwise modifications. | **PASS** |
| **Criterion 4** | **Post-Commit Filesystem Independence:** Deleting, modifying, or truncating filesystem files after commit does not affect retrieval. | Verified post-commit. However, mid-flight pre-commit hook still depends on filesystem snapshot existence. | **PASS (Qualified)** |
| **Criterion 5** | **Direct Byte-Buffer Coordinate Provenance:** Coordinates parsed directly from verified byte buffer; digest verified against prediction record. | Verified. `parser.parse(file_input=cand_bytes)` used exclusively; hash cross-checked. | **PASS** |
| **Criterion 6** | **Zero Regression across E1–E4 Baselines:** All 192 persistence, 60 evaluation, and 162 backend tests pass without failure. | Verified. Full test suite passes 414/416 tests with zero regressions. | **PASS** |

---

## 14. Defect Inventory

### 14.1 Critical Defects

#### [DEFECT-7P-CRIT-01] Repository Permits Creation of New Evaluated Records Without Artifact Bytes
- **Severity:** CRITICAL
- **Location:** [`backend/persistence/repositories/structural_evaluation_repository.py#L64-L77`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py#L64-L77)
- **Description:** `StructuralEvaluationRepository.create()` only asserts `(artifact_bytes is None) == (artifact_sha256 is None)`. If a caller passes `None` for both fields, a new evaluation with `evaluation_status="evaluated"` is successfully created and persisted without an evaluated artifact payload.
- **Reproduction:**
  ```python
  repo.create(
      evaluation_id="eval_test",
      prediction_id="pred_test",
      candidate_id="cand_test",
      target_structure_id="tgt_1",
      target_chain_id="A",
      evaluation_status="evaluated",
      artifact_bytes=None,
      artifact_sha256=None,
      **valid_metrics
  )
  session.commit() # Succeeded! Evaluated row persisted without artifact payload.
  ```
- **Impact:** Violates the mandatory durability invariant. Direct API callers or internal repositories can insert artifact-less evaluations into the database.

---

### 14.2 Major Defects

#### [DEFECT-7P-MAJ-01] Residual Pre-Commit Filesystem Snapshot Dependency in `EvaluationService`
- **Severity:** MAJOR
- **Location:** [`backend/services/evaluation_service.py#L1042-L1059`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L1042-L1059)
- **Description:** A pre-commit loop checks `if not snap_path.exists(): raise PredictionArtifactMismatchError(...)`. If an external process or temporary file cleanup deletes `.snapshots/{sha}.pdb` before the database transaction commits, the valid in-memory evaluation is aborted and rolled back.
- **Impact:** Persisting evaluations to the database remains vulnerable to filesystem I/O conditions and disk cleanup during mid-flight execution.

#### [DEFECT-7P-MAJ-02] Redundant Dual-Storage Overhead
- **Severity:** MAJOR
- **Location:** [`backend/services/evaluation_service.py#L726-L746`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L726-L746)
- **Description:** Every candidate structure is written to `.snapshots/{sha}.pdb` on disk and simultaneously stored as a BLOB in SQLite.
- **Impact:** 100% duplicate disk storage overhead for every evaluated candidate across the pipeline.

---

### 14.3 Minor Concerns

#### [DEFECT-7P-MIN-01] Non-Portable SQLite `GLOB` Syntax in Table Check Constraint
- **Severity:** MINOR
- **Location:** [`backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py#L38`](file:///D:/IPDP-2/backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py#L38)
- **Description:** `artifact_sha256 GLOB '*[^0-9a-f]*'` is SQLite-specific syntax that will fail if deployed to PostgreSQL or MySQL.
- **Impact:** Inhibits cross-dialect migration without dialect-conditional branching.

---

## 15. Concrete Corrective Action Plan

To transition Milestone 1C-E5R from REJECTED to ACCEPTED, the following corrective implementation is required:

### 15.1 Step 1: Enforce Mandatory Artifact Retention in `StructuralEvaluationRepository.create()`
Update [`backend/persistence/repositories/structural_evaluation_repository.py`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py):
```python
if evaluation_status == "evaluated":
    if artifact_bytes is None or artifact_sha256 is None:
        raise PredictionArtifactMismatchError(
            "Newly created evaluations with status 'evaluated' must supply non-null "
            "artifact_bytes and artifact_sha256."
        )
```
*Note:* Update the legacy unit test fixtures in [`tests/persistence/test_structural_evaluation_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_structural_evaluation_persistence.py) so they pass valid dummy artifact bytes and matching SHA-256 digests when creating `evaluated` test records.

### 15.2 Step 2: Remove Pre-Commit Filesystem Dependency in `EvaluationService`
In [`backend/services/evaluation_service.py`](file:///D:/IPDP-2/backend/services/evaluation_service.py#L1042-L1059), remove the pre-commit loop that checks `snap_path.exists()` and reads from disk. Because `artifact_bytes` is already captured in `db_ops` and passed into `eval_repo.create()`, disk snapshot integrity checks are redundant and reintroduce filesystem coupling.

### 15.3 Step 3: Streamline Snapshot Storage
Make filesystem snapshot writing strictly best-effort or configurable, and ensure downstream consumers obtain payloads via `get_evaluation_artifact_payload()` rather than reading from `.snapshots/`.

---

## 16. Production Readiness & Performance Considerations

1. **BLOB Deferral in SQLAlchemy:** `StructuralEvaluationModel.artifact_bytes` uses `deferred(Column(LargeBinary))`, ensuring that standard queries listing evaluations do not load multi-hundred-kilobyte BLOBs into memory.
2. **Vacuum and Page Size:** SQLite page size of 4096 bytes handles typical PDB sizes (20–100 KB) with 5–25 overflow pages per row. For large datasets (>100,000 evaluations), periodic `VACUUM` and SQLite `auto_vacuum = INCREMENTAL` are recommended to reclaim space when evaluations are deleted.
3. **Database Backup Strategy:** Because artifact bytes reside directly within `ipdp.db`, SQLite online backup API (`VACUUM INTO` or `sqlite3_backup`) provides a mathematically consistent snapshot of both evaluation metrics and artifact bytes in a single file.

---

## 17. Backward Compatibility & Migration Safety

1. **Historical Records:** Historical evaluation rows created under revision `e51466dc8605` with `NULL` artifact payloads remain fully accessible.
2. **Safe Downgrade:** Migration `f7a281c901e4` downgrades cleanly back to `e51466dc8605` via `alembic downgrade e51466dc8605`, dropping the added columns and constraints without breaking existing columns.
3. **Production Database Untouched:** Production database [`data/ipdp.db`](file:///D:/IPDP-2/data/ipdp.db) remains strictly untouched at 53,248 bytes.

---

## 18. Deliverables & Artifacts Verification

| Deliverable Path | Expected Status | Audit Verification |
| :--- | :--- | :--- |
| [`backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py`](file:///D:/IPDP-2/backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py) | Present, valid Alembic migration | **VERIFIED (Valid)** |
| [`backend/persistence/models/structural_evaluation.py`](file:///D:/IPDP-2/backend/persistence/models/structural_evaluation.py) | Present, `artifact_bytes`/`artifact_sha256` columns | **VERIFIED (Valid)** |
| [`backend/persistence/repositories/structural_evaluation_repository.py`](file:///D:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py) | Present, `get_artifact_payload`, payload validation | **VERIFIED (Valid)** |
| [`backend/services/evaluation_service.py`](file:///D:/IPDP-2/backend/services/evaluation_service.py) | Present, in-memory parsing, atomic payload commit | **VERIFIED (Valid)** |
| [`tests/persistence/test_exact_artifact_persistence.py`](file:///D:/IPDP-2/tests/persistence/test_exact_artifact_persistence.py) | Present, 20 passing unit/integration tests | **VERIFIED (20/20 Passed)** |
| [`tests/persistence/test_step_7o_migration.py`](file:///D:/IPDP-2/tests/persistence/test_step_7o_migration.py) | Present, 3 passing migration tests | **VERIFIED (3/3 Passed)** |
| [`docs/STAGE_2B_STEP_7O_MILESTONE_1C-E5R_DATABASE_BACKED_EXACT_ARTIFACT_PERSISTENCE.md`](file:///D:/IPDP-2/docs/STAGE_2B_STEP_7O_MILESTONE_1C-E5R_DATABASE_BACKED_EXACT_ARTIFACT_PERSISTENCE.md) | Present, Step 7O implementation report | **VERIFIED (Valid)** |

---

## 19. Final Audit Sign-Off

**Audit Result:** REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED  
**Reason:** Incomplete invariant enforcement in `StructuralEvaluationRepository.create()` permitting newly created evaluated records with NULL artifact payloads (Criterion 1 violation), and residual pre-commit filesystem coupling in `EvaluationService`.  

**Lead Independent Auditor:** Antigravity Autonomous Audit Agent  
**Date of Audit:** 2026-11-17  
**Repository State:** `feature/esmif1-adapter` at HEAD commit `552906c79677f0c5f7134175285358289919dc95`
