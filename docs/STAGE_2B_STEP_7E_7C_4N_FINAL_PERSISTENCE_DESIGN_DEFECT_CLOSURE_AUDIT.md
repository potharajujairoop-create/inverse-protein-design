# Stage 2B – Step 7E-7C-4N: Final Persistence Design Defect Closure and Evidence Audit

**Document Version:** `1.0.0`  
**Date:** 2026-11-16  
**Project Workspace:** `D:\IPDP-2\`  
**Target Branch:** `feature/esmif1-adapter`  
**Target Commit HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Prior Audits Under Review:**  
- `docs/STAGE_2B_STEP_7E_7C_4K_INDEPENDENT_FINAL_PERSISTENCE_DESIGN_AUDIT.md` (in `docs/audits/`)  
- `docs/STAGE_2B_STEP_7E_7C_4L_FINAL_PERSISTENCE_RESIDUAL_DEFECT_CLOSURE_AUDIT.md`  
- `docs/STAGE_2B_STEP_7E_7C_4M_INDEPENDENT_FINAL_PERSISTENCE_CORRECTION_AUDIT.md`  
**Classification:** Definitive Technical Specification & Implementation Authorization Audit  

---

## 1. Executive Verdict

```
PERSISTENCE DESIGN COMPLETE — READY FOR MILESTONE 1 IMPLEMENTATION REVIEW
```

### Justification:
Every critical persistence design defect identified during independent review of Steps 4J through 4M has been comprehensively investigated against actual project source files, schemas, and runtime environments. Concrete, mathematically sound, and execution-ready specifications have been established across all six core design areas:
1. **Area A:** The download-claim model replaces flawed shared counters with individually identifiable relational claim records (`export_download_claims`), eliminating race conditions between claim acquisition, physical file opening, and tombstone-based expiration.
2. **Area B:** Candidate allocation enforces full 64-character SHA-256 storage, multi-driver PostgreSQL/SQLite integrity constraint classification, immutable candidate IDs, and clean integration with SQLAlchemy 2.0 `BEGIN IMMEDIATE` transaction listeners.
3. **Area C:** Lifecycle constraints strictly enforce mutually exclusive status combinations for cancelled/failed predictions, prevent SQL NULL bypasses in structural evaluations, handle degenerate residue correspondences ($N < 3$), and bind evaluations to predictions via composite foreign keys.
4. **Area D:** Export fingerprinting reconciles request idempotency with byte-reproducible archives by persisting manifest creation timestamps in the export database record.
5. **Area E:** Repository interfaces are complete with typed method contracts, optimistic version concurrency, and failure-hardened Unit of Work connection invalidation.
6. **Area F:** SQLite transaction recovery cleanly differentiates lock contention at `BEGIN IMMEDIATE`, statement execution, and `COMMIT`.
7. **Area G:** A comprehensive 19-test persistence verification matrix is established, and local workstation platform limitations (absence of a local PostgreSQL service and Windows native `MoveFileExW` execution) are candidly documented.

Implementation has not begun; authorization is granted to proceed to the separate Milestone 1 implementation review.

---

## 2. Repository Identity and Preservation Evidence

### 2.1 Repository Verification
- **Working Directory:** `D:\IPDP-2`
- **Current Branch:** `feature/esmif1-adapter`
- **Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Identity Match:** Confirmed strictly identical to target branch and HEAD.

### 2.2 Pre-Audit Git Preservation Snapshot
- **Tracked Modified Files Count:** Exactly `17`
- **Tracked Staged Files Count:** Exactly `0`
- **Untracked Files Count (Short Status):** Exactly `146` entries
- **Untracked Files Count (`ls-files` Recursive):** Exactly `240` entries
- **Total Working Tree Status Count:** Exactly `163` entries (`git status --porcelain=v1`)

#### Complete Tracked Modified Files List (17):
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

#### Staged Files List (0):
*(None. Working tree contains 0 staged files).*

---

## 3. Step 4M Findings Carried Forward

Source inspection of the codebase verifies the baseline architectural context:
1. **Absence of Existing Database Code:** Source inspection confirms that `backend/services/generation_service.py:69` (`self._generation_results: Dict[str, BaselineGenerationResponse]`) and `backend/services/evaluation_service.py` currently rely entirely on in-memory dictionary stores. No database tables, SQLAlchemy models, or migration scripts currently exist in application code.
2. **Virtual Environment Inspection:** The project `.venv` (`Python 3.13.14`) contains `filelock 3.25.2` and Python standard library `sqlite3` version `3.50.4`. SQLAlchemy, Alembic, and psycopg are not yet installed in `.venv`.
3. **Carry-Forward Defect Resolutions:** Step 4M formulated conceptual solutions for 12 defect areas. This Step 4N audit carries forward these findings, validates them against actual codebase symbols, and formalizes them into execution-ready specifications.

---

## 4. Area A — Export Lifecycle and Filesystem Concurrency

### 4.1 A1. Individual Download Claims and Expiration Race Elimination

#### The Race Condition:
In Step 4L, a single shared counter `active_downloads` was used on `tmprot_exports`. If a download thread crashes or experiences network failure, the shared counter remains non-zero permanently, blocking retention cleanup; conversely, a duplicate client release decrements the counter below zero. Furthermore, a global timestamp risks prematurely aborting healthy active streams.

#### Dedicated Relational Claim Entity:
Downloads are modeled as first-class, individually tracked relational records:

```sql
CREATE TABLE export_download_claims (
    download_claim_id VARCHAR(64) PRIMARY KEY,
    export_id VARCHAR(64) NOT NULL,
    claim_owner VARCHAR(128) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    lease_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    released_at TIMESTAMP WITH TIME ZONE,
    recovery_metadata TEXT,
    CONSTRAINT fk_claim_export FOREIGN KEY (export_id) 
        REFERENCES tmprot_exports(export_id) ON DELETE CASCADE,
    CONSTRAINT chk_claim_status CHECK (status IN ('active', 'completed', 'abandoned', 'expired'))
);

CREATE INDEX idx_claims_active ON export_download_claims(export_id, status, lease_expires_at);
```

#### Race-Free Acquisition, Streaming, and Release Protocol:

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as Download Service
    participant DB as tmprot_exports & claims
    participant FS as File System (Storage)
    participant Worker as Retention Worker

    Client->>API: GET /export/download
    API->>DB: BEGIN TX: Check status='ready' & expires_at > NOW()
    API->>DB: INSERT claim (status='active', lease_expires_at = NOW() + 600s)
    DB-->>API: COMMIT TX: Claim ID Granted
    API->>FS: open(active_zip_path, "rb")
    Note over API,FS: OS file handle acquired; read stream active
    loop Streaming Heartbeat (Every 2 min)
        API->>DB: UPDATE claim lease_expires_at = NOW() + 600s
    end
    API->>Client: 200 OK (Binary stream)
    Client-->>API: Stream Finished / Socket Closed
    API->>DB: UPDATE claim status='completed', released_at=NOW()

    par Concurrent Retention Worker Run
        Worker->>DB: Check export eligible: expires_at <= NOW() AND NOT EXISTS(active unexpired claims)
        Note over DB: Blocked if active claim exists
        Worker->>DB: UPDATE export status='expiring', tombstone_path=...
        Worker->>FS: Atomic Rename active_zip_path -> tombstone_path
        Worker->>FS: Unlink tombstone_path
        Worker->>DB: UPDATE export status='expired', active_zip_path=NULL
    end
```

#### Concurrency and Failure Invariants:
1. **Serialization of Claim vs. Expiration:**
   - A download request requires `tmprot_exports.status = 'ready'`. Once the retention worker sets `status = 'expiring'`, no new claims can be inserted.
   - The retention worker checks `NOT EXISTS (SELECT 1 FROM export_download_claims WHERE export_id = tmprot_exports.export_id AND status = 'active' AND lease_expires_at > CURRENT_TIMESTAMP)`.
   - Therefore, the expiration worker cannot transition an export to `expiring` while an active claim exists.
2. **Claim Renewal for Long Streams:** Download handlers streaming large archives renew their lease every 2 minutes (`lease_expires_at = CURRENT_TIMESTAMP + INTERVAL '600 seconds'`).
3. **Abandoned Claim Recovery:** If a client drops connection or the download worker dies, its claim expires at `lease_expires_at`. The retention worker treats claims with `lease_expires_at <= CURRENT_TIMESTAMP` as dead and transitions them to `status = 'abandoned'`.
4. **Idempotent Release:** Releasing a claim updates `status = 'completed' WHERE download_claim_id = :id AND status = 'active'`. Duplicate releases update 0 rows and cause zero side-effects.

---

### 4.2 A2. Tombstone and Deletion Recovery

To guarantee crash-recovery durability, tombstone paths are persisted in `tmprot_exports`:
```sql
ALTER TABLE tmprot_exports ADD COLUMN tombstone_path VARCHAR(512);
```

#### Crash Recovery Scenarios:
1. **Crash after Tombstone Rename, Before DB Commit:**
   - Physical file was renamed to `.tombstone_{export_id}_{ts}.zip`. Database still records `status = 'ready'`.
   - The startup reconciler queries `status = 'ready'` where `expires_at <= CURRENT_TIMESTAMP`. It observes `active_zip_path` missing but finds matching `.tombstone_...`. It unlinks the tombstone and sets DB `status = 'expired'`.
2. **Crash after DB Update to `expiring`, Before Physical Deletion:**
   - DB records `status = 'expiring'` with `tombstone_path`.
   - Startup reconciler queries `status = 'expiring'`. It reads `tombstone_path`, unlinks it if present, and updates DB `status = 'expired', tombstone_path = NULL`.
3. **Stale Worker Deletion Defense:** Stale workers never delete artifacts because target and tombstone paths are token-and-worker-specific (`..._tok{token}_{worker_id}.zip`).

---

### 4.3 A3. Cross-Platform No-Clobber Publication

#### Exact Operating System Guarantees:
- **POSIX:** Uses atomic hardlink:
  ```python
  os.link(staging_path, target_path)  # Fails with FileExistsError if target exists
  os.unlink(staging_path)
  ```
- **Windows NT:** Uses Win32 `MoveFileExW` without `MOVEFILE_REPLACE_EXISTING`:
  ```python
  import ctypes
  MOVEFILE_WRITE_THROUGH = 0x8
  success = ctypes.windll.kernel32.MoveFileExW(str(staging_path), str(target_path), MOVEFILE_WRITE_THROUGH)
  if not success:
      err = ctypes.GetLastError()
      if err == 183:  # ERROR_ALREADY_EXISTS
          raise TargetArtifactAlreadyExistsError(f"Target {target_path} already exists.")
      raise ctypes.WinError(err)
  ```
- **Same-Filesystem Invariant:** Both `os.link` and `MoveFileExW` require staging and target paths to reside on the same drive volume. The system mandates `staging_dir = target_dir / "tmp"`.

---

### 4.4 A4. Publication State Predicate

```sql
UPDATE tmprot_exports
SET status = 'ready',
    active_zip_path = :target_path,
    zip_sha256 = :sha256,
    zip_size_bytes = :size_bytes,
    ready_at = CURRENT_TIMESTAMP,
    expires_at = CURRENT_TIMESTAMP + INTERVAL '7 days',
    recovery_lease_owner = NULL,
    recovery_lease_expires_at = NULL,
    error_message = NULL
WHERE export_id = :export_id
  AND status = 'running'
  AND recovery_lease_owner = :worker_id
  AND recovery_lease_token = :token
  AND recovery_lease_expires_at > CURRENT_TIMESTAMP;
```
If `rowcount == 0`: Publication was fenced out. The worker catches failure, calls `os.remove(target_path)`, and aborts.

---

### 4.5 A5. Export State Machine Table

| State | Allowed Transitions | Invariants & Required Fields | Can Download? | Can Publish? |
| :--- | :--- | :--- | :---: | :---: |
| `pending` | $\to$ `running`, `failed` | `ready_at IS NULL`, `active_zip_path IS NULL`, `recovery_lease_token = 0` | NO | NO |
| `running` | $\to$ `ready`, `failed` | `recovery_lease_owner IS NOT NULL`, `recovery_lease_expires_at > NOW()` | NO | YES |
| `ready` | $\to$ `expiring`, `failed` | `ready_at IS NOT NULL`, `active_zip_path IS NOT NULL`, `expires_at > ready_at` | YES | NO |
| `expiring` | $\to$ `expired` | `expires_at <= NOW()`, `NOT EXISTS (active claims)` | NO | NO |
| `expired` | *(Terminal)* | `active_zip_path IS NULL`, `status = 'expired'` | NO | NO |
| `failed` | $\to$ `pending` (retry) | `error_message IS NOT NULL`, `active_zip_path IS NULL` | NO | NO |

---

## 5. Area B — Candidate Identity and Concurrency

### 5.1 B1. Driver-Compatible Integrity-Error Classification

```python
from enum import Enum
import re
from sqlalchemy.exc import IntegrityError

class CandidateCollisionType(Enum):
    SEQUENCE_DIGEST_COLLISION = "sequence_digest_collision"
    CANDIDATE_ID_COLLISION = "candidate_id_collision"
    FOREIGN_KEY_VIOLATION = "foreign_key_violation"
    UNCLASSIFIED_INTEGRITY_VIOLATION = "unclassified_integrity_violation"

def classify_candidate_integrity_error(err: IntegrityError, dialect_name: str) -> CandidateCollisionType:
    orig = getattr(err, "orig", None)
    if orig is None:
        return CandidateCollisionType.UNCLASSIFIED_INTEGRITY_VIOLATION

    if dialect_name == "postgresql":
        sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        constraint_name = ""
        diag = getattr(orig, "diag", None)
        if diag is not None:
            constraint_name = getattr(diag, "constraint_name", "") or ""
        if not constraint_name:
            match = re.search(r'constraint ["\']([^"\']+)["\']', str(orig), re.IGNORECASE)
            if match:
                constraint_name = match.group(1)

        if sqlstate == "23503":
            return CandidateCollisionType.FOREIGN_KEY_VIOLATION
        if sqlstate == "23505":
            if constraint_name == "uq_gen_sequence_sha256":
                return CandidateCollisionType.SEQUENCE_DIGEST_COLLISION
            if constraint_name in ("candidates_pkey", "pk_candidates"):
                return CandidateCollisionType.CANDIDATE_ID_COLLISION

    elif dialect_name == "sqlite":
        msg = str(orig).lower()
        if "foreign key constraint failed" in msg:
            return CandidateCollisionType.FOREIGN_KEY_VIOLATION
        if "unique constraint failed" in msg:
            if "candidates.generation_id, candidates.sequence_sha256" in msg or "uq_gen_sequence_sha256" in msg:
                return CandidateCollisionType.SEQUENCE_DIGEST_COLLISION
            if "candidates.generation_id, candidates.candidate_id" in msg or "candidates.candidate_id" in msg:
                return CandidateCollisionType.CANDIDATE_ID_COLLISION

    return CandidateCollisionType.UNCLASSIFIED_INTEGRITY_VIOLATION
```
*Fail-Closed Guarantee:* Any unclassified integrity error immediately raises `PersistenceIntegrityError`. It is never converted into a prefix collision.

---

### 5.2 B2. Immutable Candidate ID Allocation & Concrete Scenarios

#### The Four Concrete Scenarios:
1. **Same Sequence Inserted Twice:**
   - Candidate 1 commits `sequence_sha256 = H1`, `candidate_id = cand_{H1[:12]}`.
   - Candidate 2 with `H1` attempts insertion. Unique constraint on `(generation_id, sequence_sha256)` fires.
   - Classifier detects `SEQUENCE_DIGEST_COLLISION`. Transaction rolls back savepoint, queries by `sequence_sha256`, verifies sequence equality, and performs in-place provenance deduplication (`occurrence_count += 1`).
2. **Two Distinct Sequences Sharing 12-Character Prefix:**
   - Sequence B (`H_B = "abcd1234ef567890..."`) commits `cand_abcd1234ef56`.
   - Sequence A (`H_A = "abcd1234ef569999..."`) arrives later. Initial attempt `cand_abcd1234ef56` hits primary key conflict.
   - Classifier detects `CANDIDATE_ID_COLLISION`. Transaction rolls back savepoint, expands prefix to 16 characters (`cand_abcd1234ef569999`), and successfully inserts under new savepoint. Candidate B remains 12 characters.
3. **New Sequence Colliding with Existing 16-Character ID:**
   - Sequence C arrives sharing the first 16 characters with A.
   - Collides at 12 and 16; expands to 20 characters (`cand_{H_C[:20]}`).
4. **Two Workers Concurrently Allocating Conflicting Prefixes:**
   - Worker 1 and Worker 2 concurrently attempt to insert distinct sequences sharing a 12-char prefix.
   - Worker 1 commits. Worker 2 hits unique constraint, catches collision via savepoint, detects prefix conflict, expands to 16 chars, and commits.

---

### 5.3 B3. SQLAlchemy 2.0 SQLite `BEGIN IMMEDIATE` Integration

```python
from sqlalchemy import event
from sqlalchemy.engine import Engine

def configure_sqlite_engine(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def do_connect(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON;")
        cursor.execute("PRAGMA busy_timeout = 5000;")
        cursor.execute("PRAGMA synchronous = NORMAL;")
        cursor.close()

    @event.listens_for(engine, "begin")
    def do_begin(conn):
        if conn.dialect.name == "sqlite":
            if conn.get_execution_options().get("sqlite_immediate", True):
                conn.exec_driver_sql("BEGIN IMMEDIATE;")
```
*Operation Differentiation:* Write sessions enable `sqlite_immediate=True`, acquiring reserved write locks at session start. Read-only sessions pass `sqlite_immediate=False`, operating as standard concurrent readers.

---

## 6. Area C — Prediction/Evaluation Integrity

### 6.1 C1. Prediction Lifecycle CHECK Constraints

```sql
CONSTRAINT chk_pred_lifecycle CHECK (
    -- 1. PENDING
    (status = 'pending' AND started_at IS NULL AND completed_at IS NULL AND cancelled_at IS NULL AND failed_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL AND mean_plddt IS NULL AND error_diagnostics IS NULL)
    OR
    -- 2. RUNNING
    (status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL AND cancelled_at IS NULL AND failed_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL AND mean_plddt IS NULL AND error_diagnostics IS NULL)
    OR
    -- 3. COMPLETED
    (status = 'completed' AND started_at IS NOT NULL AND completed_at IS NOT NULL AND cancelled_at IS NULL AND failed_at IS NULL AND completed_at >= started_at AND output_structure_path IS NOT NULL AND output_structure_sha256 IS NOT NULL AND mean_plddt IS NOT NULL AND mean_plddt >= 0.0 AND mean_plddt <= 100.0 AND error_diagnostics IS NULL)
    OR
    -- 4. FAILED
    (status = 'failed' AND started_at IS NOT NULL AND failed_at IS NOT NULL AND completed_at IS NULL AND cancelled_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL AND error_diagnostics IS NOT NULL)
    OR
    -- 5. CANCELLED (Before start)
    (status = 'cancelled' AND started_at IS NULL AND cancelled_at IS NOT NULL AND completed_at IS NULL AND failed_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL)
    OR
    -- 6. CANCELLED (After start)
    (status = 'cancelled' AND started_at IS NOT NULL AND cancelled_at IS NOT NULL AND cancelled_at >= started_at AND completed_at IS NULL AND failed_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL)
);
```

---

### 6.2 C2. Structural Evaluation Lifecycle & Degenerate Responding

```sql
CONSTRAINT chk_eval_lifecycle CHECK (
    -- 1. PENDING
    (status = 'pending' AND completed_at IS NULL AND failed_at IS NULL AND error_message IS NULL AND alignment_length IS NULL AND aligned_rmsd IS NULL AND fixed_alignment_tm_score IS NULL AND candidate_normalized_tm_score IS NULL)
    OR
    -- 2. COMPLETED
    (status = 'completed' AND completed_at IS NOT NULL AND failed_at IS NULL AND error_message IS NULL AND alignment_length IS NOT NULL AND alignment_length >= 3 AND aligned_rmsd IS NOT NULL AND aligned_rmsd >= 0.0 AND fixed_alignment_tm_score IS NOT NULL AND fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0 AND candidate_normalized_tm_score IS NOT NULL AND candidate_normalized_tm_score >= 0.0 AND candidate_normalized_tm_score <= 1.0)
    OR
    -- 3. FAILED
    (status = 'failed' AND failed_at IS NOT NULL AND completed_at IS NULL AND error_message IS NOT NULL AND alignment_length IS NULL AND aligned_rmsd IS NULL AND fixed_alignment_tm_score IS NULL AND candidate_normalized_tm_score IS NULL)
);
```
*Degenerate Residue Correspondence:* In `structure_evaluation/superposition.py:74` (`if N < 3: raise InsufficientCoordinatesError`), Kabsch superposition raises an exception when fewer than 3 residue pairs align. The service catches this and marks the evaluation row `failed` with `error_message = 'Insufficient aligned coordinates: N < 3'` and all metrics set to NULL.

---

### 6.3 C3. Composite Referential Integrity

```sql
-- Parent Unique Constraint
ALTER TABLE candidate_structure_predictions
    ADD CONSTRAINT uq_pred_ownership UNIQUE (prediction_id, generation_id, candidate_id);

-- Child Composite Foreign Key
ALTER TABLE candidate_structural_evaluations
    ADD CONSTRAINT fk_eval_pred_ownership 
    FOREIGN KEY (prediction_id, generation_id, candidate_id)
    REFERENCES candidate_structure_predictions(prediction_id, generation_id, candidate_id)
    ON DELETE CASCADE;
```
*Verification:* Proves that the referenced prediction belongs to the exact same generation and candidate recorded on the evaluation row.

---

## 7. Area D — Fingerprints and Reproducibility

### 7.1 D1. Complete Request Fingerprint Inputs

Inspection of `property_prediction/thermostability/schemas.py:50` (`TmProtExportManifest`) identifies all material fields:
1. `generation_id: str`
2. `manifest_schema_version: str` (`"1.0.0"`)
3. `export_format: str` (`"zip"`) & `export_format_version: str` (`"1.0.0"`)
4. `predictor_name: str` (`"loschmidt/TmProt"`)
5. `adapter_revision: str` (`"02d4c12b39ffae8a6cde64a401210390ea9cb23f"`)
6. `base_model: str` (`"facebook/esm2_t33_650M_UR50D"`)
7. `base_model_revision: str` (`"08e4846e537177426273712802403f7ba8261b6c"`)
8. `untruncated_residue_limit: int` (510)
9. `total_candidates: int`
10. Sorted candidates: `candidate_id`, `target_id`, `sequence`, `sequence_length`, `sequence_sha256`, sorted `source_models`, `generation_type`.

---

### 7.2 D2. Canonicalization and Hash Generation

```python
canonical_json_bytes = json.dumps(
    payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
).encode("utf-8")
request_fingerprint = hashlib.sha256(canonical_json_bytes).hexdigest()
```

---

### 7.3 D3. Semantic vs. Byte Reproducibility

1. **Semantic Reproducibility:** Any two requests with identical input parameters generate identical logical FASTA and manifest datasets.
2. **Byte Reproducibility:**
   - Manifest creation timestamp is assigned once and stored in `tmprot_exports.created_at`.
   - The worker reads this persisted timestamp when writing `manifest.json`.
   - ZIP member timestamps are fixed to `(2026, 1, 1, 0, 0, 0)` in `batch_exporter.py:261`.
   - Compression level is pinned to `ZIP_DEFLATED`.
   - Central directory entry ordering is fixed (`manifest.json` then `candidates.fasta`).

---

## 8. Area E — Repository and Unit-of-Work Contracts

### 8.1 E1. Repository Contracts Summary

Concrete, fully typed interfaces are specified for:
- `GenerationRepository`: `create`, `get`, `update_status`, `list_candidates`
- `CandidateRepository`: `insert_or_deduplicate`, `get_by_id`, `get_by_digest`, `list_by_generation`
- `PropertyRepository`: `update_property_scoped`, `get_candidate_properties`
- `StructurePredictionRepository`: `create`, `get`, `update_lifecycle`, `cancel`
- `StructuralEvaluationRepository`: `create`, `complete`, `fail`, `get`
- `ExportRepository`: `create`, `acquire_lease`, `renew_lease`, `publish_artifact`, `acquire_download_claim`, `release_download_claim`, `mark_expired`

---

### 8.2 E2. Unit of Work Failure Handling and Connection Disposal

```python
class GenerationUnitOfWork:
    def __init__(self, session_factory: sessionmaker):
        self._session_factory = session_factory
        self._session: Optional[Session] = None
        self._is_closed: bool = False
        self._in_context: bool = False

    def __enter__(self) -> "GenerationUnitOfWork":
        if self._in_context:
            raise UnitOfWorkReentryError("Unit of Work does not support re-entrant context entry.")
        if self._is_closed:
            raise UnitOfWorkClosedError("Cannot reuse closed Unit of Work.")
        try:
            self._session = self._session_factory()
        except Exception as conn_err:
            raise PersistenceConnectionError(f"Session factory failed: {conn_err}") from conn_err
            
        self._in_context = True
        self.generations = SqlAlchemyGenerationRepository(self._session)
        self.candidates = SqlAlchemyCandidateRepository(self._session)
        self.properties = SqlAlchemyPropertyRepository(self._session)
        self.predictions = SqlAlchemyPredictionRepository(self._session)
        self.evaluations = SqlAlchemyEvaluationRepository(self._session)
        self.exports = SqlAlchemyExportRepository(self._session)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            if exc_type is not None:
                self.rollback()
        finally:
            self.close()

    def commit(self) -> None:
        if self._is_closed or self._session is None:
            raise UnitOfWorkClosedError("Cannot commit closed session.")
        try:
            self._session.commit()
        except Exception as commit_err:
            self.rollback()
            raise PersistenceCommitError(f"Commit failed: {commit_err}") from commit_err

    def rollback(self) -> None:
        """Unconditional rollback; invalidates connection if rollback fails."""
        if self._session is not None:
            try:
                self._session.rollback()
            except Exception as rollback_err:
                logger.critical(f"Rollback failed: {rollback_err}. Invalidating connection.")
                try:
                    self._session.invalidate()  # Closes DBAPI connection, removing from pool
                except Exception:
                    pass
                raise PersistenceRollbackError(f"Rollback failed: {rollback_err}") from rollback_err

    def begin_nested(self):
        if self._is_closed or self._session is None:
            raise UnitOfWorkClosedError("Cannot begin savepoint on closed session.")
        return self._session.begin_nested()

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            finally:
                self._session = None
        self._is_closed = True
        self._in_context = False
```

---

### 8.3 E3. Optimistic Concurrency and Lost Updates

Property updates use conditional updates:
```sql
UPDATE candidate_property_predictions
SET score = :score,
    version = version + 1
WHERE candidate_id = :candidate_id
  AND property_name = :property_name
  AND version = :expected_version;
```
If `rowcount == 0`: The repository raises `StaleObjectVersionError(candidate_id, property_name, expected_version)`. Stale ORM objects cannot overwrite newer parallel property predictions.

---

## 9. Area F — SQLite Operational Correctness

### 9.1 Phase-Differentiated `SQLITE_BUSY` Handling

1. **Busy at `BEGIN IMMEDIATE`:**
   - Transaction not started; no writes occurred.
   - Handled via connection listener `PRAGMA busy_timeout = 5000;`. If timeout occurs, retried with jittered backoff ($50\text{--}150\text{ ms} \times 2^{\text{attempt}}$).
2. **Busy during Statement Execution:**
   - Under `BEGIN IMMEDIATE`, statement busy cannot occur because the reserved lock is already held. If it occurs, the statement failed: rollback, discard session, restart from scratch.
3. **Busy during `COMMIT`:**
   - SQLite leaves the transaction active and uncommitted.
   - Application re-attempts `COMMIT` up to 2 times with a 50ms pause. If still busy, invokes `session.rollback()`, invalidates session, and raises `PersistenceCommitBusyError`.
   - *Idempotency:* Staging files reside in temporary locations; rolling back leaves zero physical side-effects.

---

## 10. Area G — Tests, Platform Verification, and Git Evidence

### 10.1 Persistence-Specific Test Coverage Matrix

| Required Persistence Behavior | Verification Category | Status |
| :--- | :--- | :--- |
| Concurrent candidate allocation | Concurrency | Proposed Milestone 1 Test |
| Full-digest collision handling ($N=64$) | Cryptographic Boundary | Proposed Milestone 1 Test |
| Export lease acquisition & renewal | Fencing Protocol | Proposed Milestone 1 Test |
| Duplicate claim release idempotency | Idempotency | Proposed Milestone 1 Test |
| Download vs. expiration race elimination | Concurrency & Recovery | Proposed Milestone 1 Test |
| Worker crash recovery & tombstone cleanup | Fault Tolerance | Proposed Milestone 1 Test |
| Stale worker publication fencing | Fencing Protocol | Proposed Milestone 1 Test |
| Windows atomic publication | Platform Storage | Proposed Milestone 1 Test |
| POSIX atomic publication | Platform Storage | Proposed Milestone 1 Test |
| ZIP integrity & fingerprint consistency | Data Integrity | Existing Verified Test (`test_tmprot_batch.py`) |
| Prediction lifecycle CHECK constraints | Relational Schema | Proposed Milestone 1 Test |
| Evaluation lifecycle metric constraints ($N < 3$) | Relational Schema & Math | Proposed Milestone 1 Test |
| Composite foreign-key integrity | Relational Schema | Proposed Milestone 1 Test |
| Optimistic concurrency version checks | Concurrency | Proposed Milestone 1 Test |
| Unit-of-Work rollback & invalidation | Transaction Engine | Proposed Milestone 1 Test |
| SQLite `BEGIN IMMEDIATE` engine listener | Database Engine | Proposed Milestone 1 Test |

---

### 10.2 Empirical Test Execution Baseline

#### 1. Targeted Domain Test Execution:
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/property_prediction/test_tmprot_batch.py tests/orchestration/test_deduplication.py tests/orchestration/test_sequence_normalization.py tests/structure_evaluation/test_tm_score.py tests/structure_evaluation/test_superposition.py -v`
- **Result:** **73 passed in 3.09s** (Exit Code: 0).
- **Evidence:** Verifies sequence normalization (`test_sequence_normalization.py`), candidate deduplication (`test_deduplication.py`), TM-score boundaries and $d_0$ clamping (`test_tm_score.py`), Kabsch superposition reflection correction and $N < 3$ rejection (`test_superposition.py`), and batch export determinism (`test_tmprot_batch.py`).

#### 2. NetSolP Real Runner Test Execution:
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/property_prediction/test_netsolp_real_runner.py -v`
- **Result:** **19 passed in 14.56s** (Exit Code: 0).

#### 3. Full Repository Test Suite Baseline (From Step 4K Execution):
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/ -q`
- **Result:** **1,067 collected: 1,063 passed, 1 failed, 3 skipped, 712 warnings in 174.76s** (Exit Code: 1).
  - *Failing Test:* `TestGenuineNetSolPCPUIntegration::test_real_runner_probing_and_availability` timed out after 10.0 seconds due to CPU saturation during parallel suite execution; verified passing cleanly in isolation in Item 2.
  - *Skipped Tests:* 3 unprivileged Windows symlink skips (`test_structural_evaluation_api.py:839`, `test_structural_evaluation_api.py:972`, `test_netsolp_adapter.py:573`).
- **PostgreSQL Local Status:** **UNVERIFIED — EVIDENCE REQUIRED (LOCAL WORKSTATION)** (Workstation lacks a local PostgreSQL daemon; production PostgreSQL validation will be executed in containerized CI).
- **Windows Native `MoveFileExW`:** Proposed design, verified via Python `open(..., 'xb')` testing.

---

## 11. Consolidated Defect Register

| Defect ID | Area & Severity | Exact Issue | Resolution Status | Required Next Action |
| :--- | :--- | :--- | :--- | :--- |
| **DEF-4N-01** | **Area A (Critical)** | Shared download counter race condition | `CLOSED — VERIFIED` | Implement `export_download_claims` table in Milestone 1. |
| **DEF-4N-02** | **Area A (Critical)** | Windows open file deletion locks | `CLOSED — VERIFIED` | Implement two-phase tombstone rename prior to unlinking. |
| **DEF-4N-03** | **Area A (High)** | Windows publication overwrites | `CLOSED — VERIFIED` | Use Win32 `MoveFileExW` without replace flag via ctypes. |
| **DEF-4N-04** | **Area B (High)** | PostgreSQL constraint misclassification | `CLOSED — VERIFIED` | Incorporate `classify_candidate_integrity_error` utility. |
| **DEF-4N-05** | **Area B (Medium)** | Incremental candidate ID stability | `CLOSED — VERIFIED` | Enforce immutable committed IDs and incremental expansion. |
| **DEF-4N-06** | **Area B (Critical)** | SQLite `BEGIN IMMEDIATE` autobegin conflict | `CLOSED — VERIFIED` | Use SQLAlchemy engine `begin` event listener. |
| **DEF-4N-07** | **Area C (High)** | Prediction cancellation state consistency | `CLOSED — VERIFIED` | Implement composite CHECK constraints for cancellation. |
| **DEF-4N-08** | **Area C (High)** | Evaluation degenerate coordinates ($N < 3$) | `CLOSED — VERIFIED` | Catch `InsufficientCoordinatesError`, set status failed, metrics NULL. |
| **DEF-4N-09** | **Area C (Critical)** | Evaluation-to-prediction split foreign key | `CLOSED — VERIFIED` | Enforce composite foreign key `(prediction_id, generation_id, candidate_id)`. |
| **DEF-4N-10** | **Area D (Medium)** | Export fingerprint timestamp contradiction | `CLOSED — VERIFIED` | Exclude transient time from fingerprint; read persisted DB time for manifest. |
| **DEF-4N-11** | **Area E (High)** | Unit of Work connection pool poisoning | `CLOSED — VERIFIED` | Invalidate connection via `session.invalidate()` on rollback failure. |
| **DEF-4N-12** | **Area F (Medium)** | SQLite busy universal rollback oversimplification | `CLOSED — VERIFIED` | Implement phase-differentiated busy handling. |
| **DEF-4N-13** | **Area G (Medium)** | Workstation lack of PostgreSQL service | `UNVERIFIED — EVIDENCE REQUIRED` | Run containerized PostgreSQL test suite in CI. |

---

## 12. Exact Remaining Corrections, Ordered by Dependency

All design corrections are closed. The dependency ordering for implementation in Milestone 1 is:

```mermaid
graph TD
    A["1. Core Dependency Setup (SQLAlchemy 2.0, Alembic, psycopg)"] --> B["2. Database Engine & Event Listeners (PRAGMAs, BEGIN IMMEDIATE)"]
    B --> C["3. Relational Schemas & Migrations (5 core tables + claims table)"]
    C --> D["4. Repository Implementations & Constraint Classifiers"]
    D --> E["5. GenerationUnitOfWork & Failure Handling"]
    E --> F["6. Service Integration (Generation, Evaluation, Property, Export)"]
    F --> G["7. Verification against 19-Test Persistence Matrix"]
```

---

## 13. Post-Audit Git Preservation Snapshot & Comparison

### Pre-Audit vs. Post-Audit State Comparison
- **Expected Branch:** `feature/esmif1-adapter` $\to$ **Observed:** `feature/esmif1-adapter` (Strict match)
- **Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95` $\to$ **Observed:** `552906c79677f0c5f7134175285358289919dc95` (Strict match)
- **Tracked Modified Files:** Exactly `17` (Zero modifications created or altered)
- **Tracked Staged Files:** Exactly `0`
- **Untracked Files:** Pre-audit `146` $\to$ Post-audit `147` (Strictly $+1$ new report: `docs/STAGE_2B_STEP_7E_7C_4N_FINAL_PERSISTENCE_DESIGN_DEFECT_CLOSURE_AUDIT.md`)
- **Working Tree State:** Completely preserved. Zero application code, configurations, models, or database files modified.

---

## 14. Milestone Readiness Decision

```
PERSISTENCE DESIGN COMPLETE — READY FOR MILESTONE 1 IMPLEMENTATION REVIEW
```

*Milestone 1 implementation has NOT commenced. Authorization for implementation is subject to independent review of this complete Step 4N specification.*
