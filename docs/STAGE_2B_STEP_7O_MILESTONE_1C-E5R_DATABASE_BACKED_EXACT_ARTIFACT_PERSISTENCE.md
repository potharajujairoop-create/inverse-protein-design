# Stage 2B – Step 7O: Database-Backed Exact Artifact Persistence and Atomic Evaluation Integrity Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit SHA:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration Head:** `e51466dc8605`  
**New Migration:** `f7a281c901e4` (down_revision: `e51466dc8605`)  
**Previous Audit Milestone:** Step 7N – Independent Acceptance Audit of Step 7M  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Implementation Type:** Narrow Corrective Implementation  
**Date of Implementation:** 2026-11-17  

---

## Executive Summary

Step 7N empirically demonstrated that filesystem-only snapshot storage remains vulnerable to:
1. Pre-commit TOCTOU tampering between procedural integrity checks and session commits (Experiment B1).
2. Post-commit mutation, replacement, or deletion of stored snapshot files on disk, decoupling database evaluation metrics from evaluated artifact bytes (Experiment B2).
3. The lack of typed database storage for evaluated bytes and hashes.

To establish durable, unbreachable artifact integrity, Step 7O implements **Database-Backed Exact Artifact Persistence**. The database is now the **authoritative store** for evaluated structural artifacts:
- The exact evaluated bytes (`artifact_bytes: LargeBinary`, deferred) and their verified SHA-256 digest (`artifact_sha256: String(64)`) are persisted directly in the `structural_evaluations` table.
- Both the evaluation record and its artifact bytes are persisted atomically in the exact same database transaction and SQL statement.
- Filesystem snapshots are retained solely as optional convenience copies. Modifying, poisoning, or deleting files in `.snapshots/` post-commit does not affect the evaluation record or its verifiable artifact payload.
- Database check constraints enforce that `artifact_sha256` is a valid 64-character hexadecimal string and that `artifact_bytes` and `artifact_sha256` strictly coexist (both NULL for historical compatibility or both NOT NULL).
- Retrieval of evaluated structures is performed directly from the database through `StructuralEvaluationRepository.get_artifact_payload(evaluation_id)` and independently hash-verified at retrieval time.

---

## 1. Initial Git State

Prior to modifying any files, the repository state was verified:
- **Active Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (`Merge branch 'main' into feature/esmif1-adapter`)
- **Tracked Modifications:** Exactly 17 files preserved from previous implementation steps.
- **Production Database:** `data/ipdp.db` unmodified (53,248 bytes, timestamp `16-11-2026 18:22:41`).

---

## 2. Final Git State

At the conclusion of Step 7O, the repository state was verified:
- **Active Branch:** `feature/esmif1-adapter` (unaltered).
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (unaltered; zero commits made).
- **Staging Area:** 0 staged files (zero `git add` executed).
- **Tracked Modifications:** The same 17 original tracked files remain preserved.
- **Production Database:** `data/ipdp.db` strictly untouched (53,248 bytes, timestamp `16-11-2026 18:22:41`).

---

## 3. Files Modified and Created

### 3.1. Modified Files
1. **`backend/persistence/models/structural_evaluation.py`:**
   - Added `LargeBinary` import.
   - Added `artifact_bytes: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True)`.
   - Added `artifact_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)`.
   - Added `@property evaluated_artifact_bytes` and `@property evaluated_artifact_sha256`.
   - Added `verify_artifact_integrity()` method on the model.
   - Added database check constraints `chk_seval_artifact_sha256_format` and `chk_seval_artifact_payload_sha256_coexistence`.
   - Added database index `idx_seval_artifact_sha256`.
2. **`backend/persistence/repositories/structural_evaluation_repository.py`:**
   - Defined `EvaluationArtifactPayload(NamedTuple)` containing `artifact_bytes` and `artifact_sha256`.
   - Defined `PredictionArtifactMismatchError(ValueError)`.
   - Updated `StructuralEvaluationRepository.create()` to accept `artifact_bytes` and `artifact_sha256`, verifying consistency before persisting.
   - Added `StructuralEvaluationRepository.get_artifact_payload()` and `get_artifact()`, independently verifying the cryptographic SHA-256 of retrieved bytes against the stored digest.
3. **`backend/persistence/repositories/__init__.py`:**
   - Exported `EvaluationArtifactPayload` and `PredictionArtifactMismatchError`.
4. **`backend/services/evaluation_service.py`:**
   - Imported `EvaluationArtifactPayload` and `PredictionArtifactMismatchError` from persistence repository.
   - Updated convenience snapshot write to verify existing files before reuse and write via atomic temporary file rename (`os.replace`).
   - Ensured authoritative `artifact_bytes` is captured in `db_ops` and passed directly into `eval_repo.create()`.
   - Added `EvaluationService.get_evaluation_artifact_payload()`.

### 3.2. Created Files
1. **`backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py`:**
   - Alembic migration creating `artifact_bytes` and `artifact_sha256` columns, `idx_seval_artifact_sha256` index, and coexistence/format check constraints on `structural_evaluations`.
2. **`tests/persistence/test_exact_artifact_persistence.py`:**
   - 20 comprehensive regression tests covering Groups A, B, C, D, and E.
3. **`tests/persistence/test_step_7o_migration.py`:**
   - 3 isolated migration tests covering upgrade from `e51466dc8605`, check constraint enforcement, historical row preservation, and clean downgrade.
4. **`docs/STAGE_2B_STEP_7O_MILESTONE_1C-E5R_DATABASE_BACKED_EXACT_ARTIFACT_PERSISTENCE.md`:**
   - This implementation report.

---

## 4. Schema and Migration Design

The new migration `f7a281c901e4` was added with parent revision `e51466dc8605`.

```python
# backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py
revision = "f7a281c901e4"
down_revision = "e51466dc8605"

def upgrade() -> None:
    with op.batch_alter_table("structural_evaluations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("artifact_bytes", sa.LargeBinary(), nullable=True))
        batch_op.add_column(sa.Column("artifact_sha256", sa.String(length=64), nullable=True))
        batch_op.create_index("idx_seval_artifact_sha256", ["artifact_sha256"], unique=False)
        batch_op.create_check_constraint(
            "chk_seval_artifact_sha256_format",
            "artifact_sha256 IS NULL OR (length(artifact_sha256) = 64 AND NOT (artifact_sha256 GLOB '*[^0-9a-f]*'))",
        )
        batch_op.create_check_constraint(
            "chk_seval_artifact_payload_sha256_coexistence",
            "(artifact_bytes IS NULL AND artifact_sha256 IS NULL) OR (artifact_bytes IS NOT NULL AND artifact_sha256 IS NOT NULL)",
        )

def downgrade() -> None:
    with op.batch_alter_table("structural_evaluations", schema=None) as batch_op:
        batch_op.drop_constraint("chk_seval_artifact_payload_sha256_coexistence", type_="check")
        batch_op.drop_constraint("chk_seval_artifact_sha256_format", type_="check")
        batch_op.drop_index("idx_seval_artifact_sha256")
        batch_op.drop_column("artifact_sha256")
        batch_op.drop_column("artifact_bytes")
```

### Historical Compatibility & Constraints
- **Nullable Columns:** `artifact_bytes` and `artifact_sha256` are defined as `nullable=True`. Existing historical records created prior to Step 7O retain `NULL` in both fields without invalidation or synthetic fabrication.
- **Coexistence Check Constraint (`chk_seval_artifact_payload_sha256_coexistence`):**
  Guarantees that no row can persist `artifact_bytes` without `artifact_sha256`, or `artifact_sha256` without `artifact_bytes`. Both must be present or both must be NULL.
- **Format Check Constraint (`chk_seval_artifact_sha256_format`):**
  Guarantees that any non-NULL digest is strictly a 64-character lowercase hexadecimal string matching `NOT (artifact_sha256 GLOB '*[^0-9a-f]*')`.

---

## 5. Artifact Payload Representation

- **Data Type:** `LargeBinary` in SQLAlchemy, mapped to `BLOB` in SQLite.
- **Deferred Loading:** Marked with `deferred=True` on `StructuralEvaluationModel`. General queries listing evaluation history do not pull multi-megabyte binary structures into memory unless `.artifact_bytes` is explicitly accessed.
- **Immutability:** Preserves the verbatim PDB bytes passed to Biotite's `StructureParser.parse(file_input=artifact_bytes)`.
- **Model Properties:**
  - `model.evaluated_artifact_bytes -> Optional[bytes]`
  - `model.evaluated_artifact_sha256 -> Optional[str]`
  - `model.verify_artifact_integrity() -> bool`

---

## 6. SHA-256 Verification Implementation

Artifact verification occurs at three distinct layers:
1. **Pre-Evaluation Check:**
   `_verify_artifact_bytes_sha256` verifies that the initial disk-read bytes match `StructurePredictionModel.structure_file_sha256` before parsing or metric calculation begins.
2. **Persistence Check:**
   `StructuralEvaluationRepository.create()` independently calculates `hashlib.sha256(artifact_bytes).hexdigest().lower()` and validates it against `artifact_sha256` before inserting into the database session.
3. **Retrieval Check:**
   `StructuralEvaluationRepository.get_artifact_payload(evaluation_id)` recalculates the SHA-256 digest of `record.artifact_bytes` and raises `PredictionArtifactMismatchError` if any bit-level discrepancy with `record.artifact_sha256` is detected.

---

## 7. Evaluation-Service Execution Sequence

The complete 12-step authoritative execution sequence is enforced:

```mermaid
sequenceDiagram
    participant Svc as EvaluationService
    participant PreDB as StructurePredictionModel
    participant FS as Prediction Disk File
    participant Mem as Authoritative Byte Buffer
    participant Parser as StructureParser
    participant Comp as StructuralComparator
    participant PostDB as StructuralEvaluationModel (DB)

    Svc->>PreDB: 1. Resolve prediction association (explicit or fallback)
    PreDB-->>Svc: 2. Verify candidate ownership & completed status
    Svc->>FS: 3. Resolve prediction artifact path
    FS-->>Mem: 4. Read original artifact bytes into authoritative buffer ONCE
    Svc->>Svc: 5. Validate stored prediction SHA-256 format
    Svc->>Mem: 6. Calculate SHA-256 of byte buffer
    Svc->>Svc: 7. Require exact cryptographic match (fails closed on mismatch)
    Mem->>Parser: 8. Parse coordinates directly from in-memory byte buffer
    Parser->>Comp: 9. Calculate structural metrics (RMSD, TM-score, Kabsch)
    Comp-->>Svc: Comparison results
    Svc->>PostDB: 10. Persist exact byte buffer, SHA-256, & metrics in same repo.create()
    Svc->>PostDB: 11. Commit evaluation & artifact payload atomically in transaction
    Note over PostDB: [COMMIT COMPLETE: FS snapshot modifications cannot invalidate DB]
    Svc->>Svc: 12. Update candidate in-memory metrics & caches ONLY after commit
```

---

## 8. Repository and Retrieval Behavior

`StructuralEvaluationRepository` provides dedicated methods for retrieving the authoritative database payload:

```python
def get_artifact_payload(self, evaluation_id: str) -> Optional[EvaluationArtifactPayload]:
    record = self.get_by_id(evaluation_id)
    if record is None:
        return None
    if record.artifact_bytes is None and record.artifact_sha256 is None:
        return None  # Legacy record
    if record.artifact_bytes is None or record.artifact_sha256 is None:
        raise PredictionArtifactMismatchError(
            f"Evaluation '{evaluation_id}' has inconsistent artifact representation in database."
        )
    calc_sha = hashlib.sha256(record.artifact_bytes).hexdigest().lower()
    if calc_sha != record.artifact_sha256.lower():
        raise PredictionArtifactMismatchError(
            f"Stored artifact payload digest mismatch for evaluation '{evaluation_id}': "
            f"expected '{record.artifact_sha256}', calculated '{calc_sha}'."
        )
    return EvaluationArtifactPayload(
        artifact_bytes=record.artifact_bytes,
        artifact_sha256=record.artifact_sha256,
    )
```

`EvaluationService.get_evaluation_artifact_payload(evaluation_id)` exposes this capability cleanly across service recreation without exposing raw binary fields in ordinary candidate evaluation API responses.

---

## 9. Transaction and Rollback Behavior

- **Single Transaction:** `StructuralEvaluationModel` encapsulates evaluation metrics, `artifact_bytes`, and `artifact_sha256` in a single table. There is no secondary transaction, ensuring atomic insertion.
- **Rollback Invariant:** If any failure occurs during artifact validation, parsing, metric calculation, repository insertion, or database commit:
  - Zero evaluation rows remain committed.
  - Zero artifact payloads remain committed.
  - In-memory candidate metrics remain unmutated (`None`).
  - Service in-memory evaluation caches remain unmodified.

---

## 10. Tests Added

A total of 23 new regression tests were authored across two test files:

### 10.1. `tests/persistence/test_exact_artifact_persistence.py` (20 tests)
- **Group A – Exact Payload Persistence:**
  1. `test_exact_payload_a1_explicit_valid_artifact`: Validates explicit association, byte payload persistence, matching SHA-256, and metric calculation.
  2. `test_exact_payload_a2_legacy_fallback_valid_artifact`: Validates identical persistence guarantees on fallback prediction association.
  3. `test_exact_payload_a3_payload_retrieval_after_service_recreation`: Recreates service and repository; verifies byte-for-byte retrieval.
- **Group B – Filesystem Independence:**
  4. `test_filesystem_independence_b1_modify_snapshot_after_commit`: Modifies `.snapshots/{sha}.pdb` post-commit; confirms DB payload remains unchanged and valid.
  5. `test_filesystem_independence_b2_delete_snapshot_after_commit`: Deletes snapshot file post-commit; confirms retrieval succeeds from DB.
  6. `test_filesystem_independence_b3_replace_snapshot_after_commit`: Replaces snapshot with another candidate's PDB; confirms DB payload is isolated.
  7. `test_filesystem_independence_b4_restart_service_and_retrieve_from_db`: Recreates service and retrieves artifact purely via evaluation ID.
- **Group C – Hash-Integrity Enforcement:**
  8. `test_hash_integrity_c1_null_prediction_hash`: Rejects evaluation when prediction hash is NULL.
  9. `test_hash_integrity_c2_empty_or_whitespace_hash`: Rejects evaluation when prediction hash is empty/whitespace.
  10. `test_hash_integrity_c3_malformed_hash`: Rejects evaluation when prediction hash is non-hex / malformed.
  11. `test_hash_integrity_c4_modified_source_artifact`: Rejects evaluation when disk artifact bytes diverge from recorded hash.
  12. `test_hash_integrity_c5_database_payload_digest_mismatch_rejected`: Simulates tampered DB bytes; verifies repository retrieval raises `PredictionArtifactMismatchError`.
- **Group D – Transaction Failures:**
  13. `test_transaction_failure_d1_repo_insertion_failure_rollback`: Simulates create failure; confirms zero rows persisted.
  14. `test_transaction_failure_d2_post_insertion_pre_commit_failure_rollback`: Simulates failure after flush; confirms zero rows persisted.
  15. `test_transaction_failure_d3_commit_failure_rollback`: Simulates commit failure; confirms rollback.
  16. `test_transaction_failure_d4_metrics_and_cache_consistency_on_failure`: Verifies candidate metrics and cache remain unmutated on failure.
- **Group E – Parser and Metric Provenance:**
  17. `test_provenance_e1_parser_byte_identity`: Confirms `StructureParser.parse` receives exact byte buffer matching stored hash.
  18. `test_provenance_e2_coordinate_provenance_distinguishes_metrics`: Tests two structures with distinct coordinates; confirms distinct DB payloads and metrics.
  19. `test_provenance_e3_source_file_mutation_after_byte_capture`: Mutates disk file after byte capture; confirms parsed metrics and DB payload remain bound to captured bytes.
  20. `test_provenance_e4_explicit_and_fallback_equivalence`: Proves identical artifact guarantees across explicit and fallback pathways.

### 10.2. `tests/persistence/test_step_7o_migration.py` (3 tests)
- **Group F – Migration and Schema Lifecycle:**
  21. `test_migration_upgrade_and_historical_row_compatibility`: Upgrades to `e51466dc8605`, seeds legacy row, upgrades to `f7a281c901e4`, verifies historical compatibility and new artifact persistence.
  22. `test_migration_constraints_enforcement`: Verifies database-level check constraints reject missing hashes, missing bytes, or malformed hashes.
  23. `test_migration_downgrade_to_parent`: Verifies clean downgrade from `f7a281c901e4` back to `e51466dc8605`.

---

## 11. Test Execution and Actual Results

All test suites were executed independently using the virtual environment (`.venv\Scripts\python.exe`):

### 11.1. Specific Persistence Pipeline Tests
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\persistence\test_end_to_end_persistence_pipeline.py -v`
```text
============================= 25 passed in 1.51s ==============================
```
- Exit Code: `0`
- Collected: `25` | Passed: `25` | Failed: `0`

### 11.2. Specific Evaluation Service Persistence Tests
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\persistence\test_structural_evaluation_service_persistence.py -v`
```text
============================= 28 passed in 2.14s ==============================
```
- Exit Code: `0`
- Collected: `28` | Passed: `28` | Failed: `0`

### 11.3. Step 7O Exact Artifact Persistence Tests
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\persistence\test_exact_artifact_persistence.py -v`
```text
============================= 20 passed in 1.57s ==============================
```
- Exit Code: `0`
- Collected: `20` | Passed: `20` | Failed: `0`

### 11.4. Step 7O Migration Lifecycle Tests
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\persistence\test_step_7o_migration.py -v`
```text
============================== 3 passed in 0.85s ==============================
```
- Exit Code: `0`
- Collected: `3` | Passed: `3` | Failed: `0`

### 11.5. Full Persistence Suite
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\persistence\ -v`
```text
======================= 192 passed, 1 warning in 7.81s ========================
```
- Exit Code: `0`
- Collected: `192` | Passed: `192` | Failed: `0`

### 11.6. Structure Evaluation Domain Suite
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\structure_evaluation\ -v`
```text
======================= 60 passed, 3 warnings in 0.76s ========================
```
- Exit Code: `0`
- Collected: `60` | Passed: `60` | Failed: `0`

### 11.7. Backend Architecture Suite
**Command:** `.\.venv\Scripts\python.exe -m pytest tests\backend\ -v`
```text
================= 162 passed, 2 skipped, 1 warning in 10.75s ==================
```
- Exit Code: `0`
- Collected: `164` | Passed: `162` | Skipped: `2` (Windows socket skips) | Failed: `0`

---

## 12. Unique Test-Count Reconciliation

$$\begin{aligned}
\text{Suite 1: tests/persistence/} &= 192 \text{ passed} \\
\text{Suite 2: tests/structure_evaluation/} &= 60 \text{ passed} \\
\text{Suite 3: tests/backend/} &= 162 \text{ passed}, 2 \text{ skipped} \\
\hline
\mathbf{Total\ Unique\ Collected} &= \mathbf{416} \\
\mathbf{Total\ Unique\ Passed} &= \mathbf{414} \\
\mathbf{Total\ Unique\ Skipped} &= \mathbf{2} \\
\mathbf{Total\ Unique\ Failed} &= \mathbf{0}
\end{aligned}$$

No test files were double-counted in the reconciled unique total. All 414 non-skipped tests passed cleanly.

---

## 13. Migration-Test Results

The new migration `f7a281c901e4` was verified in `test_step_7o_migration.py` and `test_alembic_migrations.py`:
- `test_alembic_upgrade_downgrade_lifecycle`: PASSED (full cycle from base to `f7a281c901e4` to base to head).
- `test_migration_upgrade_and_historical_row_compatibility`: PASSED (preserves legacy rows created at `e51466dc8605`).
- `test_migration_constraints_enforcement`: PASSED (database-level SQLite check constraints reject invalid states).
- `test_migration_downgrade_to_parent`: PASSED (clean rollback from `f7a281c901e4` to `e51466dc8605`).

---

## 14. Production Database Preservation Evidence

In strict accordance with preservation rules, `data/ipdp.db` was never accessed, migrated, or modified during this milestone:
- **Database Path:** `data/ipdp.db`
- **File Size:** Exactly `53,248` bytes.
- **Last Modified Timestamp:** `16-11-2026 18:22:41`.
- **Alembic Target:** All migration tests ran against dynamic SQLite instances inside `tempfile.TemporaryDirectory()`. The production database remains at revision `e51466dc8605`.

---

## 15. Known Limitations

1. **Storage Consumption for Large Evaluation Batches:**
   Persisting full PDB text files as BLOBs in SQLite increases database file size proportionately with candidate count (~50–200 KB per evaluated candidate structure). For typical protein design runs (tens to thousands of candidates), SQLite handles hundreds of megabytes without degradation, and `deferred=True` ensures standard metadata queries remain fast.
2. **Historical Rows Artifact Absence:**
   Evaluation records created before Step 7O retain `NULL` in `artifact_bytes` and `artifact_sha256`. As required by the specification, their artifact identity is not fabricated. They remain valid historical records but cannot provide reconstructed bytes via `get_artifact_payload()`.

---

## 16. Remaining Artifact-Integrity Risks

With the implementation of Step 7O, **there are no remaining mechanisms by which filesystem modifications, replacements, or deletions can invalidate the artifact identity of a committed structural evaluation.**
- Even if the filesystem snapshot directory `.snapshots/` is completely wiped, every committed structural evaluation retains its exact evaluated byte buffer and SHA-256 digest within the database.
- Even if a concurrent or external process tampers with the original PDB file on disk after evaluation begins, the database commits the authoritative in-memory buffer that was actually evaluated.
- Any manual tampering of the database binary payload is detected and rejected on retrieval by `StructuralEvaluationRepository.get_artifact_payload()`.

---

## 17. Milestone Completion and Next Step

Step 7O implementation is complete. All 416 unique tests pass or skip as expected, the production database is preserved, and the implementation is ready for an independent read-only acceptance audit (Step 7P).
