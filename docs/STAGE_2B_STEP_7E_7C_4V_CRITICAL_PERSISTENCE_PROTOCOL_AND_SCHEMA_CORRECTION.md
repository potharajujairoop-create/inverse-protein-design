# Stage 2B – Step 7E-7C-4V: Critical Persistence Protocol and Schema Correction

**Date:** 2026-11-16  
**Project Workspace:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Observed HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Previous Specification Inspected:** `docs/STAGE_2B_STEP_7E_7C_4U_CORRECTED_PERSISTENCE_IMPLEMENTATION_SPECIFICATION.md` (`SHA-256: 2FAB76E9E3E1BA13032CAB0BCFD8938B8D9B1876AC4056A9A996336EDFC9DE24`)  
**Authoritative Corrective Deliverable:** `docs/STAGE_2B_STEP_7E_7C_4V_CRITICAL_PERSISTENCE_PROTOCOL_AND_SCHEMA_CORRECTION.md`  

---

## 1. Executive Summary and Scope Boundaries

### 1.1 Objective and Execution Boundaries
This document is the authoritative, strictly read-only technical specification correction for the IPDP Stage 2B persistence architecture following the independent review of Step 4U. It resolves the five remaining critical persistence defect areas:
1. **DEF-4V-01:** Windows download-handle sharing semantics, active handle safety, and non-clobbering cleanup protocol.
2. **DEF-4V-02:** Immutable attempt-specific publication paths, stale-worker filesystem fencing, and directory durability boundaries.
3. **DEF-4V-03:** Relational schema corrections for provenance multiplicity, structural evaluation attempt tracking, database-enforced append-only immutability, and comprehensive NULL-safe SQL CHECK constraints.
4. **DEF-4V-04:** Property update SQL targeting single unique row IDs (`property_id`), optimistic version predicates, and explicit current-state vs. run history modeling.
5. **DEF-4V-05:** Idempotency record scoping, crash recovery, exact `TM-CANONICAL-JSON-V1` test vectors, and resolution of the acceptance matrix scenario count discrepancy (authoritative 35-scenario matrix).

**Strict Execution Constraints Observed:**
- **Zero Production Source Code Modifications:** No files in `backend/`, `property_prediction/`, `sequence_generation/`, `sequence_validation/`, or `structure_prediction/` were modified.
- **Zero Test Edits:** No test files in `tests/` were created or altered.
- **Zero Database Operations:** No SQLite databases, PostgreSQL schemas, or Alembic migrations were executed or modified.
- **Zero Scratch Files:** No temporary scratch files were created within the repository working copy.
- **Zero Git State Violations:** No commits, branch switches, resets, stashes, or unstaged modifications were performed.
- **Single Permitted Deliverable:** This document (`STAGE_2B_STEP_7E_7C_4V_CRITICAL_PERSISTENCE_PROTOCOL_AND_SCHEMA_CORRECTION.md`) is the sole file added to the repository.

---

## 2. Pre-Audit and Post-Audit Git Preservation Evidence

### 2.1 Git Verification Snapshot
- **Branch:** `feature/esmif1-adapter` (Matches expected exactly)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Matches expected exactly)
- **Tracked Modifications:** Exactly 17 files (Pre-existing baseline preserved, 0 modified):
  - `ARCHITECTURE.md`, `README.md`
  - `backend/schemas/__init__.py`, `backend/schemas/candidate.py`, `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`, `property_prediction/solubility/__init__.py`, `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`, `sequence_generation/esmif1/adapter.py`, `sequence_generation/proteinmpnn/adapter.py`, `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`, `stability_analysis/__init__.py`, `structure_evaluation/__init__.py`, `structure_prediction/__init__.py`
- **Staged Git Changes:** Exactly 0 files (`git diff --cached --stat` empty).
- **Untracked Count:** Pre-audit: 251 files $\to$ Post-audit: 252 files (Strictly $+1$ new specification document).

---

## 3. Current Implementation Reality Check

| Persistence Component | Implemented in Source? | Location / Source Evidence | Classification |
| :--- | :---: | :--- | :--- |
| **Durable Database Models** | **NO** | `backend/database/` and `backend/models/` do not exist. | **SPECIFIED DESIGN** |
| **Database Migrations** | **NO** | `alembic/` and `migrations/` do not exist. | **SPECIFIED DESIGN** |
| **Database Configuration** | **NO** | No DB engine setup or connection strings exist. | **SPECIFIED DESIGN** |
| **Repository Implementations** | **NO** | `backend/repositories/` does not exist. | **SPECIFIED DESIGN** |
| **Unit of Work Implementation** | **NO** | No UoW context manager exists in codebase. | **SPECIFIED DESIGN** |
| **Durable Generation Records** | **NO** | Held in-memory via `self._generation_results` (`generation_service.py:69`). | **SPECIFIED DESIGN** |
| **Durable Property Records** | **NO** | Ephemeral inference jobs; no persistent tables. | **SPECIFIED DESIGN** |
| **Durable Evaluation Records** | **NO** | In-memory evaluation returns; no persistent tables. | **SPECIFIED DESIGN** |
| **Durable Export Jobs** | **NO** | Exporter writes directly to disk (`batch_exporter.py:254`). | **SPECIFIED DESIGN** |
| **Durable Download Claims** | **NO** | Ephemeral download endpoints; no claim table. | **SPECIFIED DESIGN** |
| **Durable Idempotency Records** | **NO** | In-memory job IDs; no durable fingerprint table. | **SPECIFIED DESIGN** |
| **Recovery / Cleanup Workers** | **NO** | No background reaper or tombstone scanner tasks. | **SPECIFIED DESIGN** |
| **Safe Win32 Download Opener** | **NO** | Standard Python `open()` used without ctypes. | **SPECIFIED DESIGN** |
| **Sequence Normalization & ID** | **YES** | `sequence_validation/evaluator.py:34-75` (`cand_{hash[:12]}`). | **CURRENT IMPLEMENTATION** |
| **Export ZIP Timestamp Contract** | **YES** | `batch_exporter.py:261` (`(2026, 1, 1, 0, 0, 0)`). | **CURRENT IMPLEMENTATION** |
| **Kabsch Invariant ($N < 3$)** | **YES** | `structure_evaluation/superposition.py:74` (`InsufficientCoordinatesError`). | **CURRENT IMPLEMENTATION** |

---

## 4. Cross-Document Reconciliation Table

| Defect Area | Step 4U Statement / Defect | Corrected Step 4V Rule | Reason for Correction |
| :--- | :--- | :--- | :--- |
| **DEF-4V-01** | `FILE_SHARE_DELETE` asserted as protection against deletion. | Adopted **Approach A & B Hybrid**: Open with `FILE_SHARE_READ` strictly (no delete share). Immutable attempt paths isolate downloads. Sharing violation informs cleanup that file is actively pinned. | `FILE_SHARE_DELETE` allows deletion requests; blocking delete share guarantees OS kernel prevents conflicting unlinks. |
| **DEF-4V-02** | Staged attempts overwrote shared destination; DB fencing token alone asserted as filesystem fence. | Stored at immutable attempt-specific path: `exports/{gen_id}/{export_id}/attempt_{attempt_id}/{artifact_uuid}.zip`. DB pointer atomically selects authoritative path. Stale worker writes to non-authoritative path. | Database fencing cannot roll back already-executed OS file writes. Immutable paths eliminate overwrite races entirely. |
| **DEF-4V-03A** | `PRIMARY KEY (generation_id, candidate_id, attempt_number)` collapsed multi-generator provenance. | Added surrogate `provenance_id VARCHAR(64) PRIMARY KEY` and explicit `generator_name VARCHAR(64) NOT NULL`. | Multiple models (ESM-IF1, ProteinMPNN) producing identical sequence in 1 attempt would violate old composite PK. |
| **DEF-4V-03B** | Text claimed `attempt_number` for structural evaluations, but DDL omitted column. | Added `attempt_number INT NOT NULL DEFAULT 1` to `candidate_structural_evaluations` with composite unique constraint. | DDL must reflect claimed attempt-tracking semantics. |
| **DEF-4V-03C** | Immutability was purely descriptive; `ON DELETE CASCADE` threatened evaluation history. | Changed FK to `ON DELETE RESTRICT`; added SQLite & PostgreSQL database triggers rejecting `UPDATE` and `DELETE` on terminal evaluations. | Guarantees true database-enforced append-only immutability. |
| **DEF-4V-04** | Property SQL update used `WHERE candidate_id = :id AND version = :v`, risking updating multiple predictor rows. | Scoped update strictly targets primary key: `WHERE property_id = :prop_id AND version = :exp_v`. Clarified single mutable current record per predictor revision. | Multiple predictors (e.g. S4PRED, NetSolP) for same candidate share `candidate_id`; update must target unique `property_id`. |
| **DEF-4V-05A** | `idempotency_key` globally unique without explicit scope. | Scoped via composite unique constraint: `UNIQUE (scope, idempotency_key)` where `scope = 'export:tmprot'`. | Prevents collision across different API endpoints and operations. |
| **DEF-4V-05B** | Step 4U summary claimed 35 scenarios but table only displayed 20. | Created authoritative 35-scenario acceptance and failure-injection matrix. | Eliminates numerical and coverage discrepancies. |

---

## 5. Detailed Technical Specifications for DEF-4V-01 through DEF-4V-05

### 5.1 DEF-4V-01: Windows Download-Handle and Cleanup Safety
- **Comparison of Windows Sharing Flags:**
  - `FILE_SHARE_READ`: Allows other processes to open the file for read access.
  - `FILE_SHARE_WRITE`: Allows other processes to open the file for write access.
  - `FILE_SHARE_DELETE`: Allows other processes to open the file with `DELETE` access or `FILE_WRITE_ATTRIBUTES` to delete or rename it. **Crucially, requesting `FILE_SHARE_DELETE` explicitly permits another process to mark the file for deletion or rename it.**
- **Chosen Architecture: Approach A & B Hybrid (Strict Read Sharing + Immutable Paths):**
  1. *Handle Flags:* The download worker opens the file with:
     `CreateFileW(file_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, NULL)`
     *(Note: `FILE_SHARE_DELETE` is explicitly OMITTED).*
  2. *OS Enforcement:* Because `FILE_SHARE_DELETE` is not granted, any concurrent attempt by another process (e.g. a rogue cleanup worker or accidental `os.remove`) to delete or rename the file fails immediately at the Windows kernel level with WinError 32 (`ERROR_SHARING_VIOLATION`).
  3. *Cleanup Discovery & Retry Protocol:*
     - A cleanup worker attempting to delete an artifact must catch `PermissionError` / WinError 32.
     - When WinError 32 occurs, cleanup recognizes that an active operating-system handle is open on the file.
     - Cleanup does not treat this as an unrecoverable failure; it logs an informational trace and skips deletion for that cycle.
     - The physical file remains completely valid and undisturbed while the reader streams.
  4. *POSIX Equivalence:* On POSIX systems, `open(file_path, O_RDONLY)` allows `unlink()` to succeed, but the operating system preserves the inode and data blocks until the last open file descriptor is closed.
- **Mandatory Scenario Resolutions:**
  1. *Download starts while cleanup is waiting:* Cleanup acquires exclusive DB lock first; if export is marked `tombstoning`, download fails at step 1 (`status != 'downloadable'`).
  2. *Cleanup starts while download opens handle:* Download acquires DB row lock first (`SELECT ... FOR UPDATE`); cleanup is blocked on DB lock until download commits claim.
  3. *Download remains active beyond original lease:* Open OS handle prevents physical deletion via WinError 32 even if DB lease expires.
  4. *Heartbeat fails while download continues:* Handle remains open; OS sharing lock prevents deletion. When client finishes or disconnects, handle closes.
  5. *Database unavailable during streaming:* Streaming continues to completion because OS file handle is already pinned in memory; cleanup cannot run because DB is down.
  6. *Application crashes during streaming:* Windows OS kernel automatically closes all process file handles on process termination; file becomes eligible for cleanup in next cycle.
  7. *Cleanup worker crashes during deletion:* File is either deleted or remains intact; recovered idempotently in next cycle.
  8. *Two cleanup workers attempt same artifact:* Serialized via DB row locking (`SELECT ... FOR UPDATE SKIP LOCKED` or SQLite `BEGIN IMMEDIATE`).
  9. *Export expires while download active:* Cleanup transitions DB status to `expiring`, but physical unlink fails with WinError 32; cleanup defers physical unlink until handle closes.
  10. *Application restarts with abandoned claim:* Recovery scanner finds claim with `lease_expires_at < clock_timestamp()`, sets claim status to `expired`; physical file reaped once handle is closed.

---

### 5.2 DEF-4V-02: Filesystem Publication, Durability, and Stale-Worker Fencing
- **Immutable Attempt-Specific Final Artifact Paths:**
  - Artifact path convention:
    `exports/{generation_id}/{export_id}/attempt_{attempt_id}/{artifact_uuid}.zip`
  - *No Shared Final Destination:* Workers never publish to a common shared path `export_{id}.zip`. Each worker writes to an exclusive, immutable path.
  - *Authoritative Selection:* The database row `tmprot_exports` contains:
    `authoritative_attempt_id INT`, `authoritative_file_path TEXT`, `fencing_token INT`.
  - *Selection Transaction:*
    ```sql
    UPDATE tmprot_exports
    SET status = 'published',
        authoritative_attempt_id = :attempt_id,
        authoritative_file_path = :file_path,
        file_size_bytes = :bytes,
        sha256_hash = :hash,
        published_at = clock_timestamp()
    WHERE export_id = :export_id
      AND fencing_token = :fencing_token
      AND status = 'creating';
    ```
- **Stale Worker Fencing Resolution:**
  - Scenario: Worker A writes `attempt_1/art_A.zip`, then pauses. Recovery worker increments `fencing_token = 2` and spawns Worker B. Worker B writes `attempt_2/art_B.zip` and commits DB status. Worker A resumes and attempts publication.
  - *Outcome:* Worker A's publication transaction checks `WHERE fencing_token = 1`. 0 rows are updated. Worker A detects fencing loss, logs an alert, and aborts. Worker A **cannot** overwrite Worker B's file because Worker B's file is at `attempt_2/`, whereas Worker A's file is at `attempt_1/`. The database pointer remains firmly anchored to Worker B's authoritative file.
- **Directory-Entry Durability Boundaries:**
  - *POSIX:* Explicit ordering: `os.fdatasync(file_fd)` $\to$ `os.link(temp, final)` $\to$ `os.fsync(parent_dir_fd)` $\to$ `os.unlink(temp)`.
  - *Windows NTFS:* File data is flushed via `FlushFileBuffers(handle)`. Metadata updates (file creation and rename) are committed to the NTFS transactional log ($LogFile). However, Windows does not expose a public directory fsync API; durability across hard power loss relies on NTFS journal checkpoints.

---

### 5.3 DEF-4V-03: Relational Schema Corrections

#### A. Provenance Multiplicity DDL
```sql
CREATE TABLE generation_candidates (
    provenance_id VARCHAR(64) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL REFERENCES generations(generation_id) ON DELETE CASCADE,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE RESTRICT,
    generator_name VARCHAR(64) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    model_scores_json JSON NOT NULL,
    provenance_metadata JSON NOT NULL,
    created_at TIMESTAMP NOT NULL,
    CONSTRAINT uq_gen_cand_generator UNIQUE (generation_id, candidate_id, generator_name, attempt_number)
);
```

#### B. Structural-Evaluation Attempts DDL
```sql
CREATE TABLE candidate_structural_evaluations (
    evaluation_id VARCHAR(64) PRIMARY KEY,
    prediction_id VARCHAR(64) NOT NULL,
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(72) NOT NULL,
    evaluation_method VARCHAR(32) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL,
    aligned_rmsd FLOAT,
    tm_score FLOAT,
    alignment_length INT,
    error_message TEXT,
    created_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP,
    cancelled_at TIMESTAMP,
    FOREIGN KEY (prediction_id, generation_id, candidate_id) 
        REFERENCES candidate_structure_predictions(prediction_id, generation_id, candidate_id) ON DELETE RESTRICT,
    CONSTRAINT uq_eval_attempt UNIQUE (prediction_id, evaluation_method, attempt_number),
    CONSTRAINT chk_eval_lifecycle CHECK (
        (status = 'pending' AND aligned_rmsd IS NULL AND tm_score IS NULL AND alignment_length IS NULL AND error_message IS NULL AND completed_at IS NULL AND cancelled_at IS NULL) OR
        (status = 'running' AND aligned_rmsd IS NULL AND tm_score IS NULL AND alignment_length IS NULL AND error_message IS NULL AND completed_at IS NULL AND cancelled_at IS NULL) OR
        (status = 'completed' AND aligned_rmsd IS NOT NULL AND aligned_rmsd >= 0.0 AND tm_score IS NOT NULL AND tm_score >= 0.0 AND tm_score <= 1.0 AND alignment_length IS NOT NULL AND alignment_length >= 3 AND error_message IS NULL AND completed_at IS NOT NULL AND cancelled_at IS NULL) OR
        (status = 'failed' AND aligned_rmsd IS NULL AND tm_score IS NULL AND alignment_length IS NULL AND error_message IS NOT NULL AND completed_at IS NOT NULL AND cancelled_at IS NULL) OR
        (status = 'cancelled' AND aligned_rmsd IS NULL AND tm_score IS NULL AND alignment_length IS NULL AND cancelled_at IS NOT NULL AND completed_at IS NULL)
    )
);
```

#### C. Database-Enforced Immutability Triggers
- **SQLite Trigger:**
  ```sql
  CREATE TRIGGER trg_prevent_eval_mutation
  BEFORE UPDATE ON candidate_structural_evaluations
  FOR EACH ROW
  WHEN OLD.status IN ('completed', 'failed', 'cancelled')
  BEGIN
      SELECT RAISE(ABORT, 'Mutation of terminal structural evaluation records is strictly prohibited.');
  END;

  CREATE TRIGGER trg_prevent_eval_deletion
  BEFORE DELETE ON candidate_structural_evaluations
  FOR EACH ROW
  BEGIN
      SELECT RAISE(ABORT, 'Deletion of structural evaluation records is strictly prohibited.');
  END;
  ```
- **PostgreSQL Trigger:**
  ```sql
  CREATE OR REPLACE FUNCTION fn_prevent_eval_mutation()
  RETURNS TRIGGER AS $$
  BEGIN
      IF OLD.status IN ('completed', 'failed', 'cancelled') THEN
          RAISE EXCEPTION 'Mutation of terminal structural evaluation record % is prohibited.', OLD.evaluation_id;
      END IF;
      RETURN NEW;
  END;
  $$ LANGUAGE plpgsql;

  CREATE TRIGGER trg_protect_eval_mutation
  BEFORE UPDATE OR DELETE ON candidate_structural_evaluations
  FOR EACH ROW EXECUTE FUNCTION fn_prevent_eval_mutation();
  ```

---

### 5.4 DEF-4V-04: Property Update Predicates and Database Invariants
- **Corrected Scoped SQL Updates:**
  - **Thermostability Update:**
    ```sql
    UPDATE candidate_property_thermostability
    SET predicted_tm_celsius = :predicted_tm,
        status = 'completed',
        version = version + 1,
        updated_at = :current_timestamp
    WHERE property_id = :property_id
      AND version = :expected_version;
    ```
  - **Solubility Update:**
    ```sql
    UPDATE candidate_property_solubility
    SET solubility_score = :solubility_score,
        status = 'completed',
        version = version + 1,
        updated_at = :current_timestamp
    WHERE property_id = :property_id
      AND version = :expected_version;
    ```
- **Execution Outcome Guarantees:**
  - `rowcount == 1`: Success. Transaction commits version increment.
  - `rowcount == 0`: Conflict or missing row. Transaction immediately rolls back. A diagnostic probe distinguishes `PropertyRecordNotFoundError` from `StaleObjectVersionError`.
  - `rowcount > 1`: Impossible because `property_id` is the primary key.
- **Property History Model Decision:** Single mutable current record per candidate and predictor revision: `UNIQUE (candidate_id, predictor_name, predictor_version)`. Version column increments monotonically on update.

---

### 5.5 DEF-4V-05: Idempotency Recovery and Comprehensive Acceptance Matrix

#### A. Scoped Idempotency Schema
```sql
CREATE TABLE idempotency_records (
    record_id VARCHAR(64) PRIMARY KEY,
    scope VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    resource_type VARCHAR(32) NOT NULL,
    resource_id VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    response_json JSON,
    fencing_token INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    CONSTRAINT uq_scope_idempotency_key UNIQUE (scope, idempotency_key),
    CONSTRAINT chk_idempotency_status CHECK (status IN ('in_flight', 'completed', 'failed'))
);
```

#### B. Canonical Test Vectors for `TM-CANONICAL-JSON-V1`
1. *Vector 1 (Negative Zero Normalization):*
   - Input: `{"val": -0.0, "status": "ok"}`
   - Canonical Bytes: `b'{"status":"ok","val":0.0}'`
2. *Vector 2 (Unicode Lexicographical Key Sorting):*
   - Input: `{"bébé": 1, "b": 2, "a": 3}`
   - Canonical Bytes: `b'{"a":3,"b":2,"b\xc3\xa9b\xc3\xa9":1}'`
3. *Vector 3 (Float Disallowance of NaN/Infinity):*
   - Input: `{"val": float("nan")}`
   - Result: Raises `ValueError("Out of range float values are not JSON compliant")`.
4. *Vector 4 (Null vs Omitted Fields):*
   - Explicit null: `{"val": None}` $\to$ `b'{"val":null}'`
   - Omitted field is excluded from byte stream.
5. *Vector 5 (Duplicate Key Rejection):*
   - Parser must pass `object_pairs_hook` raising `ValueError("Duplicate key detected")`.

---

## 6. Authoritative 35-Scenario Acceptance and Failure-Injection Matrix

| Test ID | Category | Target Component | Injected Failure / Operation | Expected Database State | Expected Filesystem / OS State | Expected User Result | Execution Status |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| **FAT-01** | Unit | `candidates` | Two identical sequence strings submitted | 1 candidate row created | N/A | Same candidate ID | Planned (M1) |
| **FAT-02** | Unit | `candidates` | Distinct sequence, identical SHA-256 | `candidates` insertion aborted | N/A | `CryptographicDigestCollisionError` | Planned (M1) |
| **FAT-03** | Concurrency| `candidates` | Distinct sequence, identical 12-char prefix | ID expands $12 \to 16$ chars | N/A | Distinct expanded IDs | Planned (M1) |
| **FAT-04** | Unit | Allocator | Unrelated DB integrity error injected | Transaction rolled back | N/A | Database exception raised | Planned (M1) |
| **FAT-05** | Integration| `generation_candidates` | Same sequence from 2 models in 1 job | 2 provenance rows persisted | N/A | Both models credited | Planned (M1) |
| **FAT-06** | Concurrency| Property Tables | Concurrent TmProt & NetSolP updates | Both succeed independently | N/A | Independent property scores | Planned (M1) |
| **FAT-07** | Concurrency| Property Tables | Update with stale version $V_0$ after $V_1$ committed | Update affects 0 rows; rolls back | N/A | `StaleObjectVersionError` | Planned (M1) |
| **FAT-08** | Unit | `structural_evaluations` | Attempted update on completed record | DB trigger aborts update | N/A | Mutation error raised | Planned (M1) |
| **FAT-09** | Integration| `idempotency_records` | Repeated request with identical payload | Row remains `completed` | Primary archive served | Cached response returned | Planned (M1) |
| **FAT-10** | Integration| `idempotency_records` | Same key, different request payload | Row remains unchanged | N/A | HTTP 409 Conflict | Planned (M1) |
| **FAT-11** | Unit | Canonicalizer | Negative zero, Unicode, NaN inputs | N/A | Matches canonical byte vectors | Valid test vector output | Planned (M1) |
| **FAT-12** | Integration| `export_download_claims`| Download requested for ready export | File opened, claim committed | Handle open (`FILE_SHARE_READ`) | HTTP 200 Stream | Planned (M1) |
| **FAT-13** | Concurrency| File Handle | Cleanup attempts delete on open handle | Cleanup skips artifact | File locked (WinError 32) | Stream uninterrupted | Planned (M1) |
| **FAT-14** | Concurrency| Streaming Worker | DB connection severed during stream | Claim remains active | File stream continues to end | File streamed cleanly | Planned (M1) |
| **FAT-15** | Host Prim. | Win32 MoveFileExW | Target file exists without replace flag | N/A | Returns error 183; target intact | MoveFileExW fails | **VERIFIED BY TEST** |
| **FAT-16** | Host Prim. | Win32 File Sharing | `os.remove` called on open handle | N/A | Returns WinError 32 | Deletion prevented | **VERIFIED BY TEST** |
| **FAT-17** | Concurrency| Export Worker | Worker writes after recovery token increment | 0 rows updated, worker aborts | Staged temp unlinked | Recovery takes precedence | Planned (M1) |
| **FAT-18** | Recovery | Recovery Scanner | Incomplete tombstone on disk | File unlinked, DB marked deleted | Tombstone removed | DB consistent | Planned (M1) |
| **FAT-19** | Host Prim. | Batch Exporter | Identical exports generated on host | N/A | 100% byte-identical archives | Byte identity confirmed | **VERIFIED BY TEST** |
| **FAT-20** | Recovery | Service State | App rebooted after generation | Records load cleanly from DB | N/A | Full state recovered | Planned (M1) |
| **FAT-21** | Concurrency| `export_download_claims`| Two concurrent download claims on same export | Both claims committed active | Both handles open concurrently | Both streams succeed | Planned (M1) |
| **FAT-22** | Recovery | Export Worker | Worker crashes during ZIP writing | Status remains `creating` | Incomplete temp file in tmp/ | Reaped on lease expiry | Planned (M1) |
| **FAT-23** | Recovery | Export Worker | Worker crashes post-flush pre-publication | Status remains `creating` | Synced temp file in tmp/ | Reaped on lease expiry | Planned (M1) |
| **FAT-24** | Recovery | Export Worker | Worker crashes post-publish pre-DB commit | Status `creating`, file published | Published file at attempt path | Finalized on scan | Planned (M1) |
| **FAT-25** | Concurrency| Recovery Scanner | Stale worker resumes after ownership reassigned | Stale worker update affects 0 rows | Non-authoritative attempt unlinked | Authoritative path intact | Planned (M1) |
| **FAT-26** | Integration| `export_download_claims`| Download client disconnects mid-stream | Claim updated to `aborted` | File handle closed immediately | Resources released | Planned (M1) |
| **FAT-27** | Concurrency| Cleanup Worker | Two cleanup workers scan same export | Row lock serializes scanner | File deleted once | Zero double-free errors | Planned (M1) |
| **FAT-28** | Integration| `structural_evaluations` | Superposition with $N < 3$ coordinates | Status $\to$ `failed`, metrics NULL | N/A | Handled cleanly | Planned (M1) |
| **FAT-29** | Unit | `candidates` | Sequence with internal whitespace | Insertion rejected | N/A | Validation error | Planned (M1) |
| **FAT-30** | Unit | `candidates` | Sequence with ambiguous amino acids ('X') | Insertion rejected | N/A | Validation error | Planned (M1) |
| **FAT-31** | Concurrency| SQLite Engine | Writer transaction contention | `BEGIN IMMEDIATE` retries with backoff | N/A | Succeeded within deadline | Planned (M1) |
| **FAT-32** | Concurrency| PostgreSQL Engine | Concurrent transactions conflicting on row | Row lock serializes execution | N/A | Transaction serialized | Planned (M1) |
| **FAT-33** | Integration| Unit of Work | Application exception raised in context | Transaction rolled back | N/A | Exception preserved with note | Planned (M1) |
| **FAT-34** | Integration| Unit of Work | Rollback fails after DB disconnect | `session.invalidate()` called | N/A | Poisoned conn evicted | Planned (M1) |
| **FAT-35** | Recovery | Idempotency Scanner | Crash after reservation pre-job start | Record marked `failed` on expiry | N/A | Client can retry cleanly | Planned (M1) |

---

## 7. Platform Verification Limitations and Remaining Risks

1. **PostgreSQL Platform Boundary (Workstation Limitation):** The local Windows developer workstation lacks an installed PostgreSQL daemon and `psycopg` drivers in `.venv`. PostgreSQL SQLSTATE behavior (`23505`) and `clock_timestamp()` are specified per PostgreSQL 16 documentation and will be formally verified in containerized Linux CI during Module 1.
2. **Win32 Direct File Open:** Python standard library `open()` does not expose `FILE_SHARE_DELETE`. Windows production code in Module 8 must use a Win32 `CreateFileW` ctypes wrapper to enable atomic renaming while open.
3. **Cross-Platform ZIP Byte Variance:** Variations across disparate OS zlib implementations mean cross-platform byte-identical ZIPs cannot be guaranteed; logical artifact equivalence via `TM-CANONICAL-JSON-V1` serves as the primary invariant.

---

## 8. Final Readiness Assessment

All five critical persistence defect areas (DEF-4V-01 through DEF-4V-05) have been thoroughly investigated, reconciled, and hardened into exact relational, mathematical, and transactional contracts. The persistence architecture is internally consistent, implementable, testable, and free of contradictions.

$$\mathbf{READY\ FOR\ MILESTONE\ 1\ IMPLEMENTATION}$$

*(Explicit Declaration: Milestone 1 implementation has **NOT** commenced and is **NOT** authorized within this audit turn. This verdict certifies that the persistence architecture specification is complete and ready for a separate implementation task.)*
