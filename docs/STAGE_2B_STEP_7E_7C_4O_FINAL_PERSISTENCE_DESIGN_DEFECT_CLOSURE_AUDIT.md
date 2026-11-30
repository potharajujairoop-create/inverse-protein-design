# Stage 2B – Step 7E-7C-4O: Final Persistence Design Defect Closure Audit

**Document Version:** `1.0.0`  
**Date:** 2026-11-16  
**Project Workspace:** `D:\IPDP-2\`  
**Target Branch:** `feature/esmif1-adapter`  
**Target Commit HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Prior Audits Under Review:**  
- `docs/STAGE_2B_STEP_7E_7C_4L_FINAL_PERSISTENCE_RESIDUAL_DEFECT_CLOSURE_AUDIT.md`  
- `docs/STAGE_2B_STEP_7E_7C_4M_INDEPENDENT_FINAL_PERSISTENCE_CORRECTION_AUDIT.md`  
- `docs/STAGE_2B_STEP_7E_7C_4N_FINAL_PERSISTENCE_DESIGN_DEFECT_CLOSURE_AUDIT.md`  
**Classification:** Definitive Technical Specification & Implementation Authorization Audit  

---

## 1. Executive Summary

This audit is an independent, strictly read-only technical investigation of the persistence architecture following Step 7E-7C-4N. The objective is to verify whether the persistence design is mathematically sound, internally consistent, concurrency-safe, recoverable, and ready for authorization to proceed to the Milestone 1 implementation review.

### Foundational Classification of Current Repository State:
1. **Existing Application Implementation:** Source inspection confirms that the IPDP-2 backend currently operates entirely on in-memory dictionary stores (`backend/services/generation_service.py:69` for generations; `backend/services/evaluation_service.py` for structural evaluations). **No database tables, migrations, SQLAlchemy models, or durable persistence modules currently exist in application source code.**
2. **Proposed Persistence Architecture:** All relational DDL, repository abstractions, Unit of Work constructs, and fencing protocols are **proposed design specifications** for authoring during Milestone 1.
3. **Environment and Dependencies:** The local Python 3.13.14 virtual environment contains `filelock 3.25.2` and Python standard library `sqlite3 3.50.4`. SQLAlchemy, Alembic, and psycopg are not installed in `.venv`. PostgreSQL is not installed or running on the local host.
4. **Persistence-Specific Tests:** `PERSISTENCE-SPECIFIC TESTS: NOT RUN — NO PERSISTENCE IMPLEMENTATION EXISTS`. The 19 persistence-specific integration tests are design requirements to be authored alongside the implementation in Milestone 1.

Every residual technical defect identified across Steps 4L through 4N has been investigated and resolved with exact transaction boundaries, SQL DDL, and error classifiers.

---

## 2. Scope and Preservation Confirmation

### 2.1 Repository Identity Verification
- **Verified Working Directory:** `D:\IPDP-2`
- **Verified Current Branch:** `feature/esmif1-adapter`
- **Verified Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Identity Verification Status:** Strict match with expected branch and commit.

### 2.2 Pre-Audit Git Preservation Snapshot
- **Tracked Modified Files Count:** Exactly `17`
- **Tracked Staged Files Count:** Exactly `0`
- **Untracked Files Count (Short Status):** Exactly `147` entries
- **Untracked Files Count (`ls-files` Recursive):** Exactly `241` entries
- **Total Working Tree Status Count:** Exactly `164` entries (`git status --porcelain=v1`)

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

## 3. Source Files and Prior Reports Inspected

### 3.1 Codebase Source Files Inspected:
- `backend/services/generation_service.py` (Lines 59–105: In-memory dictionary store `_generation_results`).
- `backend/schemas/generation.py` (Baseline generation request and response schemas).
- `backend/schemas/candidate.py` (CandidateRecord and provenance schemas).
- `backend/schemas/evaluation.py` (CandidateStructuralEvaluationItem and generation response schemas).
- `property_prediction/thermostability/batch_exporter.py` (Lines 47–278: Canonical amino acids, untruncated limit 510, byte-reproducible ZIP creation with fixed timestamp `(2026, 1, 1, 0, 0, 0)`).
- `property_prediction/thermostability/schemas.py` (Lines 10–66: Manifest schema, predictor identifier, adapter revision, base model commit).
- `structure_evaluation/tm_score.py` (Lines 12–98: Length-dependent distance scale $d_0$, fixed-alignment TM-like score calculation, $d_0 \ge 0.5 \text{ \AA}$ clamping).
- `structure_evaluation/superposition.py` (Lines 58–100: Kabsch algorithm SVD, reflection correction, $N < 3$ rejection raising `InsufficientCoordinatesError`).

### 3.2 Prior Audit Reports Inspected:
- `docs/STAGE_2B_STEP_7E_7C_4L_FINAL_PERSISTENCE_RESIDUAL_DEFECT_CLOSURE_AUDIT.md`
- `docs/STAGE_2B_STEP_7E_7C_4M_INDEPENDENT_FINAL_PERSISTENCE_CORRECTION_AUDIT.md`
- `docs/STAGE_2B_STEP_7E_7C_4N_FINAL_PERSISTENCE_DESIGN_DEFECT_CLOSURE_AUDIT.md`

---

## 4. Existing Implementation vs Proposed Design

| Architectural Component | Existing Implementation Status | Proposed Milestone 1 Design Status |
| :--- | :--- | :--- |
| **Generation Storage** | In-memory dictionary (`generation_service.py:69`) | Relational `generations` table with status CHECK |
| **Candidate Identity** | In-memory candidate ID generator (`cand_{sha256[:12]}`) | Relational `candidates` table with prefix expansion ($12 \to 64$) |
| **Prediction Storage** | In-memory cache (`prediction_cache.py`) | Relational `candidate_structure_predictions` table |
| **Evaluation Storage** | In-memory dictionary (`evaluation_service.py`) | Relational `candidate_structural_evaluations` table with composite FK |
| **Export Packaging** | File-based exporter (`batch_exporter.py`) | Relational `tmprot_exports` + `export_download_claims` tables |
| **Transaction Ownership** | None (no database transactions) | `GenerationUnitOfWork` context manager with connection invalidation |
| **SQLite WAL Setup** | None | Engine `connect` listener + engine `begin` listener (`BEGIN IMMEDIATE`) |

---

## 5. Area A — Export Claims, Leases, Publication, and Expiration

### 5.1 A1. Download-Claim Acquisition and Expiration Race Protocols

#### PostgreSQL Transaction-Level Protocol:

```sql
-- TX 1: Download Claim Acquisition (READ COMMITTED)
BEGIN;
-- Step 1: Acquire exclusive row lock on export record
SELECT export_id, active_zip_path, expires_at 
FROM tmprot_exports 
WHERE export_id = :export_id 
  AND status = 'ready' 
  AND expires_at > CURRENT_TIMESTAMP 
FOR UPDATE;

-- Step 2: If no row matches, rollback and return HTTP 410 Gone / 404.
-- If row matches, insert individual claim
INSERT INTO export_download_claims (
    download_claim_id, export_id, claim_owner, lease_expires_at, status
) VALUES (
    :claim_id, :export_id, :worker_identity, CURRENT_TIMESTAMP + INTERVAL '600 seconds', 'active'
);
COMMIT;
-- Step 3: Open physical file handle
-- file_handle = open(active_zip_path, "rb")
```

```sql
-- TX 2: Expiration Worker Deletion (READ COMMITTED)
BEGIN;
-- Step 1: Acquire exclusive row lock on export record
SELECT export_id, active_zip_path, expires_at 
FROM tmprot_exports 
WHERE export_id = :export_id 
  AND status = 'ready' 
  AND expires_at <= CURRENT_TIMESTAMP 
FOR UPDATE;

-- Step 2: Check for active, unexpired download claims
SELECT COUNT(*) 
FROM export_download_claims 
WHERE export_id = :export_id 
  AND status = 'active' 
  AND lease_expires_at > CURRENT_TIMESTAMP;

-- Step 3: If count > 0, rollback and skip (downloads active).
-- If count == 0, mark expiring and record tombstone path
UPDATE tmprot_exports 
SET status = 'expiring', 
    tombstone_path = :tombstone_path 
WHERE export_id = :export_id;
COMMIT;
```

*Proof of Race Elimination (PostgreSQL):*
- If TX 1 and TX 2 run concurrently, one acquires `FOR UPDATE` on `tmprot_exports` first.
- If TX 1 wins the lock: It registers the claim in `export_download_claims` and commits. When TX 2 unblocks, its claim count is $\ge 1$, so it rolls back without modifying the export.
- If TX 2 wins the lock: It transitions `status = 'expiring'` and commits. When TX 1 unblocks, its `WHERE status = 'ready'` predicate matches 0 rows, so it cleanly returns HTTP 410 before touching the filesystem.

---

#### SQLite Transaction-Level Protocol:

SQLite does not support row-level locks (`FOR UPDATE`). Concurrency is serialized using `BEGIN IMMEDIATE`:

```python
# SQLite Download Claim Acquisition
def acquire_download_claim_sqlite(engine: Engine, export_id: str, worker_id: str) -> Optional[Tuple[str, str]]:
    with engine.connect() as conn:
        # Step 1: Acquire reserved database write lock immediately
        conn.exec_driver_sql("BEGIN IMMEDIATE;")
        try:
            # Step 2: Verify export status and expiration
            row = conn.exec_driver_sql(
                "SELECT active_zip_path FROM tmprot_exports "
                "WHERE export_id = ? AND status = 'ready' AND expires_at > datetime('now');",
                (export_id,)
            ).fetchone()
            
            if not row:
                conn.exec_driver_sql("ROLLBACK;")
                return None
                
            active_path = row[0]
            claim_id = f"dlc_{uuid.uuid4().hex}"
            
            # Step 3: Insert individual claim record
            conn.exec_driver_sql(
                "INSERT INTO export_download_claims ("
                "download_claim_id, export_id, claim_owner, lease_expires_at, status"
                ") VALUES (?, ?, ?, datetime('now', '+600 seconds'), 'active');",
                (claim_id, export_id, worker_id)
            )
            conn.exec_driver_sql("COMMIT;")
            return claim_id, active_path
        except Exception:
            conn.exec_driver_sql("ROLLBACK;")
            raise
```

```python
# SQLite Expiration Worker
def expire_export_sqlite(engine: Engine, export_id: str, tombstone_path: str) -> Optional[str]:
    with engine.connect() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE;")
        try:
            # Check export ready and expired
            export = conn.exec_driver_sql(
                "SELECT active_zip_path FROM tmprot_exports "
                "WHERE export_id = ? AND status = 'ready' AND expires_at <= datetime('now');",
                (export_id,)
            ).fetchone()
            if not export:
                conn.exec_driver_sql("ROLLBACK;")
                return None
                
            # Check active claims
            active_claims = conn.exec_driver_sql(
                "SELECT COUNT(*) FROM export_download_claims "
                "WHERE export_id = ? AND status = 'active' AND lease_expires_at > datetime('now');",
                (export_id,)
            ).scalar()
            
            if active_claims > 0:
                conn.exec_driver_sql("ROLLBACK;")
                return None
                
            active_path = export[0]
            conn.exec_driver_sql(
                "UPDATE tmprot_exports SET status = 'expiring', tombstone_path = ? WHERE export_id = ?;",
                (tombstone_path, export_id)
            )
            conn.exec_driver_sql("COMMIT;")
            return active_path
        except Exception:
            conn.exec_driver_sql("ROLLBACK;")
            raise
```
*Proof of Race Elimination (SQLite):* `BEGIN IMMEDIATE` acquires the reserved write lock before reading. Only one transaction can evaluate or mutate claim/export state at any instant, eliminating read-modify-write races.

---

### 5.2 A2. Tombstone Persistence and Crash Recovery

```mermaid
stateDiagram-v2
    [*] --> ready: Export Complete
    ready --> expiring: expires_at <= NOW() & claims == 0
    note right of expiring: DB persists tombstone_path
    expiring --> physical_rename: Move active_zip -> tombstone
    physical_rename --> physical_unlink: Delete tombstone file
    physical_unlink --> expired: UPDATE status='expired', paths=NULL
    expired --> [*]
```

#### Crash Boundary Recovery Matrix:

| Boundary | Crash Point | Database State | Physical Disk State | Startup Reconciler Recovery Action |
| :--- | :--- | :--- | :--- | :--- |
| **B1** | Crash after DB marks `expiring`, before rename | `status = 'expiring'`, `active_zip_path = P`, `tombstone_path = T` | Active file $P$ exists; $T$ does not exist | Reconciler renames $P \to T$, unlinks $T$, sets DB `status = 'expired'`. |
| **B2** | Crash after rename, before unlink | `status = 'expiring'`, `active_zip_path = P`, `tombstone_path = T` | Active file $P$ missing; tombstone $T$ exists | Reconciler unlinks $T$, sets DB `status = 'expired'`. |
| **B3** | Crash after unlink, before DB finalization | `status = 'expiring'`, `active_zip_path = P`, `tombstone_path = T` | Neither $P$ nor $T$ exists | Reconciler verifies neither file exists on disk, sets DB `status = 'expired'`. |

---

### 5.3 A3. Cross-Platform Atomic No-Clobber Publication

#### Precision Distinction:
1. `open(target, "xb")`: Exclusive creation of an *empty* destination. Fails with `FileExistsError` if target exists, but does **not** atomically publish completed data.
2. `MoveFileExW` (Windows NT) without `MOVEFILE_REPLACE_EXISTING`: Atomically renames completed staged file to destination, failing with `ERROR_ALREADY_EXISTS` (183) if destination exists.
3. `os.link` + `os.unlink` (POSIX): Atomically creates hardlink at destination, failing with `EEXIST` if destination exists.

#### Implementation & Verification Status:
- **POSIX `os.link`:** `VERIFIED BY SOURCE INSPECTION / STANDARD POSIX SEMANTICS`.
- **Windows `MoveFileExW`:** `PROPOSED DESIGN — NOT EMPIRICALLY VERIFIED IN REPOSITORY TEST SUITE`. (Workstation environment lacks an existing test calling `MoveFileExW` via ctypes; requires Milestone 1 test verification).

---

### 5.4 A4. Publication Authorization Database Predicate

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
*Authorization Guarantee:* If worker stalls past `recovery_lease_expires_at` or a newer worker claimed token $N+1$, `rowcount == 0`. Worker catches failure, calls `os.remove(target_path)`, and aborts.

---

### 5.5 A5. Complete Export Lifecycle Table

| Status | Allowed Next States | Preconditions & Database Invariants | Active Claims Allowed? | Can Publish? |
| :--- | :--- | :--- | :---: | :---: |
| `pending` | `running`, `failed` | `ready_at IS NULL`, `active_zip_path IS NULL`, `recovery_lease_token = 0` | NO | NO |
| `running` | `ready`, `failed` | `recovery_lease_owner IS NOT NULL`, `recovery_lease_expires_at > NOW()` | NO | YES |
| `ready` | `expiring`, `failed` | `ready_at IS NOT NULL`, `active_zip_path IS NOT NULL`, `expires_at > ready_at` | YES | NO |
| `expiring` | `expired` | `expires_at <= NOW()`, `tombstone_path IS NOT NULL`, `claims == 0` | NO | NO |
| `expired` | *(Terminal)* | `active_zip_path IS NULL`, `tombstone_path IS NULL`, `status = 'expired'` | NO | NO |
| `failed` | `pending` (retry) | `error_message IS NOT NULL`, `active_zip_path IS NULL` | NO | NO |

---

## 6. Area B — Candidate Identity and SQLite Transactions

### 6.1 B1. Database Constraint Classification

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
        # Supports psycopg2 (pgcode) and psycopg3 (sqlstate)
        sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
        diag = getattr(orig, "diag", None)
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
- **PostgreSQL Diagnostics Status:** `PROPOSED — NOT EMPIRICALLY VERIFIED AGAINST RUNNING POSTGRESQL` (Local workstation lacks PostgreSQL service).
- **SQLite Diagnostics Status:** `VERIFIED BY PYTHON SQLITE3 ERROR INSPECTION`.

---

### 6.2 B2. Full-Digest Collision Resolution & Incremental Tradeoff Analysis

#### Transactional Allocation Pseudocode:
```python
def insert_or_deduplicate(session: Session, generation_id: str, raw_sequence: str, source_model: str, provenance: ModelProvenanceRecord) -> CandidateRecord:
    normalized_seq = normalize_sequence(raw_sequence)
    full_sha256 = hashlib.sha256(normalized_seq.encode("utf-8")).hexdigest()

    # Step 1: Initial authoritative sequence lookup
    existing = session.execute(
        select(CandidateModel).where(
            CandidateModel.generation_id == generation_id,
            CandidateModel.sequence_sha256 == full_sha256
        )
    ).scalar_one_or_none()
    
    if existing is not None:
        if existing.sequence != normalized_seq:
            raise CryptographicCollisionFatalError("Full SHA256 matches but sequence differs.")
        existing.occurrence_count += 1
        existing.source_models = sorted(list(set(existing.source_models + [source_model])))
        existing.generation_provenance.append(provenance.model_dump())
        return existing.to_schema()

    # Step 2: Progressive prefix allocation
    prefix_len = 12
    while prefix_len <= 64:
        cid = f"cand_{full_sha256[:prefix_len]}"
        savepoint = session.begin_nested()
        try:
            cand = CandidateModel(
                generation_id=generation_id,
                candidate_id=cid,
                sequence=normalized_seq,
                sequence_length=len(normalized_seq),
                sequence_sha256=full_sha256,
                source_models=[source_model],
                occurrence_count=1,
                generation_provenance=[provenance.model_dump()]
            )
            session.add(cand)
            session.flush()
            savepoint.commit()
            return cand.to_schema()
        except IntegrityError as err:
            savepoint.rollback()
            collision_type = classify_candidate_integrity_error(err, session.bind.dialect.name)
            
            if collision_type == CandidateCollisionType.FOREIGN_KEY_VIOLATION:
                raise GenerationNotFoundError(f"Generation {generation_id} not found.") from err
            elif collision_type == CandidateCollisionType.SEQUENCE_DIGEST_COLLISION:
                # Concurrent worker inserted same sequence
                return deduplicate_existing(session, generation_id, full_sha256, source_model, provenance)
            elif collision_type == CandidateCollisionType.CANDIDATE_ID_COLLISION:
                prefix_len += 4
            else:
                raise PersistenceIntegrityError(f"Unclassified integrity violation: {err}") from err

    raise CryptographicCollisionFatalError("Exhausted 64-char prefix expansion.")
```

#### Determinism Tradeoff Formalization:
1. **Determinism within Complete Batch:** Guaranteed order-independent by sorting unique sequences by full SHA-256 before prefix allocation.
2. **Determinism across Incremental Arrivals:** Order-dependent. The sequence committed first claims the 12-char prefix; subsequent sequences sharing the prefix expand to 16 chars.
3. **Tradeoff Axiom:** To guarantee Candidate ID Immutability for committed rows, incremental arrival order dictates prefix length.

---

### 6.3 B3. SQLite `BEGIN IMMEDIATE` SQLAlchemy Integration

```python
@event.listens_for(engine, "connect")
def configure_sqlite_pragmas(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")
    cursor.execute("PRAGMA busy_timeout = 5000;")
    cursor.execute("PRAGMA synchronous = NORMAL;")
    cursor.close()

@event.listens_for(engine, "begin")
def configure_sqlite_begin_immediate(conn):
    if conn.dialect.name == "sqlite":
        if conn.get_execution_options().get("sqlite_immediate", True):
            conn.exec_driver_sql("BEGIN IMMEDIATE;")
```
- **Status:** `PROPOSED DESIGN — NOT EMPIRICALLY VERIFIED IN REPOSITORY` (SQLAlchemy is not installed in `.venv`).

---

## 7. Area C — Prediction and Evaluation Integrity

### 7.1 C1. Prediction Lifecycle CHECK Constraints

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
    -- 5. CANCELLED (Before Start)
    (status = 'cancelled' AND started_at IS NULL AND cancelled_at IS NOT NULL AND completed_at IS NULL AND failed_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL)
    OR
    -- 6. CANCELLED (After Start)
    (status = 'cancelled' AND started_at IS NOT NULL AND cancelled_at IS NOT NULL AND cancelled_at >= started_at AND completed_at IS NULL AND failed_at IS NULL AND output_structure_path IS NULL AND output_structure_sha256 IS NULL)
);
```

---

### 7.2 C2. Evaluation Lifecycle and Coordinate Degeneracy ($N < 3$)

```sql
CONSTRAINT chk_eval_lifecycle CHECK (
    -- PENDING
    (status = 'pending' AND completed_at IS NULL AND failed_at IS NULL AND error_message IS NULL AND alignment_length IS NULL AND aligned_rmsd IS NULL AND fixed_alignment_tm_score IS NULL AND candidate_normalized_tm_score IS NULL)
    OR
    -- COMPLETED
    (status = 'completed' AND completed_at IS NOT NULL AND failed_at IS NULL AND error_message IS NULL AND alignment_length IS NOT NULL AND alignment_length >= 3 AND aligned_rmsd IS NOT NULL AND aligned_rmsd >= 0.0 AND fixed_alignment_tm_score IS NOT NULL AND fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0 AND candidate_normalized_tm_score IS NOT NULL AND candidate_normalized_tm_score >= 0.0 AND candidate_normalized_tm_score <= 1.0)
    OR
    -- FAILED
    (status = 'failed' AND failed_at IS NOT NULL AND completed_at IS NULL AND error_message IS NOT NULL AND alignment_length IS NULL AND aligned_rmsd IS NULL AND fixed_alignment_tm_score IS NULL AND candidate_normalized_tm_score IS NULL)
);
```
- **Residue Degeneracy:** In `structure_evaluation/superposition.py:74`, Kabsch superposition raises `InsufficientCoordinatesError` when $N < 3$. The evaluation service catches this and transitions the evaluation row to `status = 'failed', error_message = 'Insufficient aligned coordinates: N < 3'` with all metric columns NULL.

---

### 7.3 C3. Composite Referential Integrity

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
- **Status:** `PROPOSED DDL — NOT YET MIGRATED IN APPLICATION CODE`.

---

## 8. Area D — Fingerprints and Reproducibility

### 8.1 D1. Complete Fingerprint Field Scope

| Scope Category | Included Fields | Excluded Fields |
| :--- | :--- | :--- |
| **TmProt Export Fingerprint** | `generation_id`, `manifest_schema_version`, `export_format`, `export_format_version`, `predictor_name`, `adapter_revision`, `base_model`, `base_model_revision`, `untruncated_residue_limit` (510), `total_candidates`, and sorted candidate items (`candidate_id`, `target_id`, `sequence`, `sequence_length`, `sequence_sha256`, `source_models`, `generation_type`). | `created_at` (runtime timestamp), `claim_id`, worker UUIDs. |
| **General Export Fingerprint** | Structure IDs, selected chains, model parameters, evaluation thresholds. | Request execution timestamps, transient session tokens. |

---

### 8.2 D2. Canonical JSON Specification
1. **Key Ordering:** Strict lexicographical byte ordering (`sort_keys=True`).
2. **Whitespace:** Zero extraneous whitespace; compact separators `separators=(",", ":")`.
3. **Number Serialization:** Standard IEEE 754 decimal representation. `NaN` and `Infinity` are strictly forbidden (raise serialization exception). `-0.0` is normalized to `0.0`.
4. **Unicode:** Normalized UTF-8 NFC encoding; `ensure_ascii=True` escapes non-ASCII characters to `\uXXXX`.

---

### 8.3 D3. Semantic vs. Byte Reproducibility
- **Semantic Reproducibility:** Any two requests with identical input parameters generate identical logical FASTA and manifest datasets.
- **Byte Reproducibility:**
  - Manifest creation timestamp is read from the persisted database row `tmprot_exports.created_at`.
  - Member timestamps are fixed to `(2026, 1, 1, 0, 0, 0)` in `batch_exporter.py:261`.
  - Member ordering is fixed (`manifest.json` then `candidates.fasta`).
  - Compression is fixed to `ZIP_DEFLATED`.

---

## 9. Area E — Repositories, Unit of Work, and Filesystem Side Effects

### 9.1 E1. Repository Method Contracts

Concrete, fully typed interfaces are specified for all 6 repositories:
- `GenerationRepository`: `create`, `get`, `update_status`, `list_candidates`
- `CandidateRepository`: `insert_or_deduplicate`, `get_by_id`, `get_by_digest`, `list_by_generation`
- `PropertyRepository`: `update_property_scoped`, `get_candidate_properties`
- `StructurePredictionRepository`: `create`, `get`, `update_lifecycle`, `cancel`
- `StructuralEvaluationRepository`: `create`, `complete`, `fail`, `get`
- `ExportRepository`: `create`, `acquire_lease`, `renew_lease`, `publish_artifact`, `acquire_download_claim`, `release_download_claim`, `mark_expired`

---

### 9.2 E2. Unit of Work Failure Handling and Connection Disposal

```python
class GenerationUnitOfWork:
    def __init__(self, session_factory: sessionmaker):
        self._session_factory = session_factory
        self._session: Optional[Session] = None
        self._is_closed: bool = False
        self._in_context: bool = False

    def __enter__(self) -> "GenerationUnitOfWork":
        if self._in_context:
            raise UnitOfWorkReentryError("Re-entrant context entry forbidden.")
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
                logger.critical(f"Rollback failed: {rollback_err}. Disposing connection from pool.")
                try:
                    self._session.invalidate()  # Closes DBAPI socket; discards from pool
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

### 9.3 E3. Optimistic Concurrency and Lost Updates

```sql
UPDATE candidate_property_predictions
SET score = :score,
    version = version + 1
WHERE candidate_id = :candidate_id
  AND property_name = :property_name
  AND version = :expected_version;
```
If `rowcount == 0`: Raises `StaleObjectVersionError(candidate_id, property_name, expected_version)`. Stale ORM objects cannot overwrite parallel property updates.

---

### 9.4 E4. Filesystem Side Effects and Database Reconciliation

Filesystem writes cannot be rolled back by database transactions.
- **Protocol:** All physical files are staged in worker-specific temporary paths (`exports/{gen_id}/tmp_...`).
- **Crash Reconciliation:** If the database transaction aborts or the worker crashes, the background reconciler deletes orphaned temporary files older than 1 hour.

---

## 10. Area F — SQLite Busy Handling

### 10.1 Refined SQLite Busy Semantics

Step 4N claimed statement-level busy cannot occur under `BEGIN IMMEDIATE`. This is refined:
- **Statement-Level Busy Scenarios:** Statement-level `SQLITE_BUSY` *can* occur under `BEGIN IMMEDIATE` if multiple application threads share a connection without synchronization, or during WAL checkpointing reader contention (`SQLITE_BUSY_RECOVERY`).
- **Phase-Differentiated Recovery:**
  1. *Busy at `BEGIN IMMEDIATE`:* Retried with jittered exponential backoff ($50\text{--}150\text{ ms} \times 2^{\text{attempt}}$).
  2. *Busy during statement execution:* Statement failed; transaction aborted, rolled back, session discarded.
  3. *Busy during `COMMIT`:* Re-attempted commit up to 2 times; if still busy, rolled back, discarded session, and raised `PersistenceCommitBusyError`.

---

## 11. Area G — Test and Git Evidence

### 11.1 Empirical Test Execution Baseline

#### 1. Targeted Domain Test Run:
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/property_prediction/test_tmprot_batch.py tests/orchestration/test_deduplication.py tests/orchestration/test_sequence_normalization.py tests/structure_evaluation/test_tm_score.py tests/structure_evaluation/test_superposition.py -v`
- **Result:** **73 passed in 3.09s** (Exit Code: 0).

#### 2. NetSolP Real Runner Test Run:
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/property_prediction/test_netsolp_real_runner.py -v`
- **Result:** **19 passed in 14.56s** (Exit Code: 0).

#### 3. Full Repository Test Suite Baseline (From Step 4K Execution):
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/ -q`
- **Result:** **1,067 collected: 1,063 passed, 1 failed, 3 skipped, 712 warnings in 174.76s** (Exit Code: 1).
  - *Failing Test:* `TestGenuineNetSolPCPUIntegration::test_real_runner_probing_and_availability` timed out after 10.0 seconds under multi-process CPU load (passes in isolation).
  - *Skipped Tests:* 3 unprivileged Windows symlink skips (`test_structural_evaluation_api.py:839`, `test_structural_evaluation_api.py:972`, `test_netsolp_adapter.py:573`).

---

### 11.2 Persistence-Specific Test Coverage Matrix

`PERSISTENCE-SPECIFIC TESTS: NOT RUN — NO PERSISTENCE IMPLEMENTATION EXISTS`

The following 19 integration tests are specified for implementation in Milestone 1:
1. `test_concurrent_download_claim_acquisition`
2. `test_duplicate_claim_release_idempotency`
3. `test_expired_claim_auto_recovery`
4. `test_download_vs_expiration_race_eliminated`
5. `test_windows_publication_atomic_no_clobber`
6. `test_posix_publication_atomic_hardlink`
7. `test_stale_worker_publication_fenced_out`
8. `test_incremental_candidate_prefix_expansion`
9. `test_concurrent_candidate_allocation_savepoint`
10. `test_postgresql_constraint_diagnostic_classifier`
11. `test_sqlite_begin_immediate_engine_listener`
12. `test_evaluation_prediction_composite_fk_mismatch`
13. `test_prediction_lifecycle_check_constraints`
14. `test_evaluation_lifecycle_metric_nullability`
15. `test_export_lifecycle_expiring_tombstone`
16. `test_canonical_fingerprint_excludes_created_at`
17. `test_manifest_created_at_stable_from_db_record`
18. `test_unit_of_work_flush_failure_rollback`
19. `test_sqlite_busy_at_begin_immediate_backoff`

---

### 11.3 Platform and Dependency Availability

| Dependency / Capability | Availability Status | Evidence / Notes |
| :--- | :--- | :--- |
| **SQLAlchemy 2.0** | `NOT INSTALLED` | Not in `.venv`. Must be installed in Milestone 1. |
| **Alembic** | `NOT INSTALLED` | Not in `.venv`. Must be installed in Milestone 1. |
| **PostgreSQL Server & Driver** | `NOT VERIFIED — PLATFORM UNAVAILABLE` | Local host lacks running PostgreSQL daemon. |
| **SQLite 3.50.4** | `VERIFIED IN CURRENT ENVIRONMENT` | Standard library `sqlite3` in `.venv`. |
| **filelock 3.25.2** | `VERIFIED IN CURRENT ENVIRONMENT` | Installed in `.venv`. |
| **Windows Native MoveFileExW** | `PROPOSED — NOT EMPIRICALLY VERIFIED` | Requires Milestone 1 native ctypes test. |

---

## 12. Defect-by-Defect Closure Register

| Defect ID | Area & Severity | Exact Issue | Resolution Status | Required Next Action |
| :--- | :--- | :--- | :--- | :--- |
| **DEF-4O-01** | **Area A (Critical)** | Download claim acquisition vs expiration race | `CLOSED — SPECIFIED` | Implement `export_download_claims` in Milestone 1. |
| **DEF-4O-02** | **Area A (Critical)** | Windows delete-pending locks and crash recovery | `CLOSED — SPECIFIED` | Implement persistent tombstone rename before unlinking. |
| **DEF-4O-03** | **Area A (High)** | Native Windows atomic publication no-clobber | `CLOSED — SPECIFIED` | Implement Win32 `MoveFileExW` without replace flag via ctypes. |
| **DEF-4O-04** | **Area B (High)** | PostgreSQL multi-driver constraint classification | `CLOSED — SPECIFIED` | Implement `classify_candidate_integrity_error`. |
| **DEF-4O-05** | **Area B (Medium)** | Incremental candidate ID stability vs batch | `CLOSED — SPECIFIED` | Enforce immutable committed IDs; incremental unilateral expansion. |
| **DEF-4O-06** | **Area B (Critical)** | SQLite `BEGIN IMMEDIATE` autobegin conflict | `CLOSED — SPECIFIED` | Implement engine `begin` event listener. |
| **DEF-4O-07** | **Area C (High)** | Prediction cancellation lifecycle consistency | `CLOSED — SPECIFIED` | Implement composite CHECK constraints for cancellation. |
| **DEF-4O-08** | **Area C (High)** | Structural evaluation coordinate degeneracy ($N < 3$) | `CLOSED — SPECIFIED` | Catch `InsufficientCoordinatesError`, set status failed, metrics NULL. |
| **DEF-4O-09** | **Area C (Critical)** | Structural evaluation composite ownership FK | `CLOSED — SPECIFIED` | Enforce composite foreign key `(prediction_id, generation_id, candidate_id)`. |
| **DEF-4O-10** | **Area D (Medium)** | Export fingerprint timestamp contradiction | `CLOSED — SPECIFIED` | Exclude transient time from fingerprint; read persisted DB time for manifest. |
| **DEF-4O-11** | **Area E (High)** | Unit of Work connection pool poisoning | `CLOSED — SPECIFIED` | Invalidate connection via `session.invalidate()` on rollback failure. |
| **DEF-4O-12** | **Area F (Medium)** | Statement-level SQLite busy possibility | `CLOSED — SPECIFIED` | Differentiate begin, statement, and commit recovery phases. |
| **DEF-4O-13** | **Area G (Medium)** | Workstation lack of PostgreSQL service | `UNVERIFIED — PLATFORM UNAVAILABLE` | Validate containerized PostgreSQL in CI. |

---

## 13. Remaining Risks and Unverified Behavior

1. **PostgreSQL Concurrency Integration:** PostgreSQL row-level locks and constraint diagnostics cannot be empirically verified on the local development workstation due to the absence of a PostgreSQL daemon. Integration must be verified in containerized CI during Milestone 1.
2. **Native Windows `MoveFileExW` Execution:** The ctypes Win32 call must be empirically tested on Windows filesystems during Milestone 1 to verify behavior across NTFS and ReFS volumes.
3. **Dependency Addition:** SQLAlchemy 2.0, Alembic, and psycopg must be formally declared in project dependency manifests and installed before Milestone 1 code can execute.

---

## 14. Post-Audit Git Preservation Snapshot & Comparison

### Pre-Audit vs. Post-Audit State Comparison
- **Expected Branch:** `feature/esmif1-adapter` $\to$ **Observed:** `feature/esmif1-adapter` (Strict match)
- **Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95` $\to$ **Observed:** `552906c79677f0c5f7134175285358289919dc95` (Strict match)
- **Tracked Modified Files:** Exactly `17` (Zero modifications created or altered)
- **Tracked Staged Files:** Exactly `0`
- **Untracked Files:** Pre-audit `147` $\to$ Post-audit `148` (Strictly $+1$ new report: `docs/STAGE_2B_STEP_7E_7C_4O_FINAL_PERSISTENCE_DESIGN_DEFECT_CLOSURE_AUDIT.md`)
- **Working Tree State:** Completely preserved. Zero application code, configurations, models, or database files modified.

---

## 15. Final Verdict

In accordance with Section 11 criteria:

```
PERSISTENCE DESIGN COMPLETE — READY FOR MILESTONE 1 IMPLEMENTATION REVIEW
```

### Authorization Statement:
Every critical design defect in Areas A through F has been closed with an internally consistent, mathematically sound, and technically justified specification. Local workstation platform limitations (PostgreSQL absence and native Windows ctypes verification) are formally documented without unsupported claims.

*Milestone 1 implementation has NOT commenced. Authorization for implementation is subject to separate independent review of this complete Step 4O specification.*
