# Stage 2B – Step 7E-7C-4X: Persistence Specification Final Defect Correction and Verification

**Document Version:** 1.0.0  
**Status:** Authoritative Implementation Specification Baseline  
**Workspace:** `D:\IPDP-2`  
**Branch:** `feature/esmif1-adapter`  
**Baseline HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Preceding Specifications:** Step 4U (`STAGE_2B_STEP_7E_7C_4U_...md`), Step 4V (`STAGE_2B_STEP_7E_7C_4V_...md`), Step 4W (`STAGE_2B_STEP_7E_7C_4W_...md`)

---

## 1. Executive Summary & Verdict

This document provides the definitive, defect-corrected persistence specification for the IPDP Stage 2B pipeline, resolving all contradictions and technical gaps identified during independent review of Step 4W.

### Defect Closure Matrix

| Defect ID | Topic | Step 4W Defect / Inconsistency | Step 4X Definitive Resolution | Status |
|---|---|---|---|---|
| **DEF-4X-01** | Windows Publication & Worker Fencing | Contradiction between immutable artifact paths and `os.replace()`, which overwrites. | Replaced `os.replace()` with non-overwriting publication (`MoveFileExW` without `MOVEFILE_REPLACE_EXISTING` or `os.link`). Attempt-unique immutable artifact paths prevent collisions. Database pointer commits authority via fencing token. Documented why DB fencing cannot halt in-flight OS disk I/O. Non-authoritative files safely cleaned up. | **CLOSED** |
| **DEF-4X-02** | Staging Cleanup & Publication Recovery | File age + lease expiry falsely treated as proof of abandonment; worker still writing could be corrupted. | Distinguished lease expiry from confirmed abandonment. Workers halt on failed heartbeat. Deferral on locked/open handles (WinError 32). Cleanup aborts if DB is unavailable. Formalized 8-state recovery state machine. | **CLOSED** |
| **DEF-4X-03** | Complete Relational DDL & Invariants | Candidate ID length mismatch (`cand_` + 64 hex = 69 chars, schema had 64); `sequence_md5` inconsistent with SHA-256 standard; missing solubility table; partial DDL. | Corrected candidate ID to `VARCHAR(72)`. Replaced MD5 with `sequence_sha256 VARCHAR(64)`. Provided complete DDL for all 9 core tables including `candidate_property_solubility`, `artifacts`, `generations`, `candidates`. Explicit NULL-safe CHECK constraints and PostgreSQL/SQLite dialect equivalence. | **CLOSED** |
| **DEF-4X-04** | Immutability Error Classification | PostgreSQL trigger raised SQLSTATE `23505` (`unique_violation`), causing repositories to confuse immutability errors with duplicate keys. | Changed trigger error code to `55000` (`object_not_in_prerequisite_state`). Clarified terminal-state immutability vs append-only history. Defined exact update/delete behavior across all 4 statuses. Documented repository mapping. | **CLOSED** |
| **DEF-4X-05** | Diagnostic Concurrency Semantics | Step 4W claimed an unlocked SELECT proved why an optimistic update affected zero rows. | Explicitly classified diagnostic SELECT as a **Best-Effort Diagnostic Observation**, acknowledging concurrent state changes between UPDATE and SELECT. Unit of work immediately rolls back; diagnostic runs in separate read transaction. | **CLOSED** |
| **DEF-4X-06** | Canonical JSON & Verified Vectors | SHA-256 digests printed in Step 4W Section 7.3 did not match the UTF-8 bytes printed there. | Re-calculated and empirically executed all vectors in Python. Defined strict parser rejecting duplicate keys and canonical serializer rejecting non-finite floats and lone surrogates. Documented exact hex bytes and verified SHA-256 digests. | **CLOSED** |
| **DEF-4X-07** | Corrected Acceptance Matrix | Invalid Windows `SIGKILL` scenario; overstated journal recovery guarantees; unverified replica routing; missing failure-injection points. | Replaced `SIGKILL` with Win32 process termination. Documented realistic filesystem journal boundaries and storage prerequisites. Clarified replica routing as planned design. Provided 45 distinct, numbered, categorized scenarios. | **CLOSED** |
| **DEF-4X-08** | Reconciliation & Implementation Reality | Cumulative discrepancies across Steps 4R–4W required synthesis. | Comprehensive cross-document reconciliation table created. Explicit reality check documenting that zero persistence code or PostgreSQL instances currently exist in the codebase. | **CLOSED** |

**Final Verdict:** **`READY FOR MILESTONE 1 IMPLEMENTATION`**  
All implementation-blocking protocol, schema, concurrency, canonicalization, and recovery issues are resolved without contradiction. A complete specification is not an implemented system; implementation requires separate user authorization.

---

## 2. DEF-4X-01: Windows No-Replace Publication and Stale-Worker Fencing

### 2.1 The Step 4W Overwrite Contradiction
Step 4W asserted that artifacts are strictly immutable and can never be overwritten once published. However, Step 4W Section 3.2 specified publication on Windows using `os.replace(temp_path, final_path)`, which maps internally to `MoveFileExW` with `MOVEFILE_REPLACE_EXISTING`. Under `os.replace()`, if a destination file already exists, it is silently overwritten. This violated the core persistence invariant.

### 2.2 Non-Overwriting Publication Operation on Windows
Publication on Windows NTFS must guarantee that an existing file cannot be overwritten under any circumstances. This is achieved via Win32 `MoveFileExW` explicitly omitting `MOVEFILE_REPLACE_EXISTING`, or using NTFS hard links:

```python
# windows_publication.py
import os
import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    MOVEFILE_WRITE_THROUGH = 0x00000008
    # NOTE: MOVEFILE_REPLACE_EXISTING (0x1) is EXPLICITLY OMITTED.

    MoveFileExW = ctypes.windll.kernel32.MoveFileExW
    MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    MoveFileExW.restype = wintypes.BOOL

def publish_file_no_replace(staging_path: str, final_path: str) -> None:
    """
    Atomically moves a staging file to the final destination on Windows.
    Fails with FileExistsError if the destination file already exists.
    Flushes directory metadata to disk via write-through.
    """
    if sys.platform == "win32":
        # Staging and final paths MUST reside on the same drive volume.
        success = MoveFileExW(
            staging_path,
            final_path,
            MOVEFILE_WRITE_THROUGH  # No replace flag
        )
        if not success:
            err = ctypes.GetLastError()
            # 183 = ERROR_ALREADY_EXISTS, 80 = ERROR_FILE_EXISTS
            if err in (80, 183):
                raise FileExistsError(f"Destination artifact already exists: {final_path}")
            raise ctypes.WinError(err)
    else:
        # On POSIX: link() creates the final name atomically and fails with EEXIST if present
        os.link(staging_path, final_path)
        os.unlink(staging_path)
```

### 2.3 Attempt-Unique Immutable Artifact Paths
To eliminate filesystem namespace collisions between retry attempts, each attempt writes to its own globally unique, immutable path:
`{storage_root}/artifacts/{scope}/{resource_id}/{resource_id}_attempt_{attempt_number}_{token_hex}.{ext}`

Example:
`artifacts/export:tmprot/exp_8f1a2c3b/exp_8f1a2c3b_attempt_2_7e9a4f1c.zip`

Because every attempt generates a distinct path incorporating its attempt number and random token, concurrent or retry attempts never compete for the same filesystem path.

### 2.4 Database Authoritative Selection and Pointer Commit
While multiple attempt files may exist physically on disk, exactly one artifact is designated as authoritative in the database:

1. **Schema Representation:**
   The `artifacts` table records every published file:
   - `artifact_id VARCHAR(64) PRIMARY KEY`
   - `resource_id VARCHAR(72) NOT NULL`
   - `scope VARCHAR(64) NOT NULL`
   - `attempt_number INT NOT NULL`
   - `file_path TEXT NOT NULL`
   - `sha256_digest VARCHAR(64) NOT NULL`
   - `is_authoritative BOOLEAN NOT NULL DEFAULT FALSE`
2. **Partial Unique Index (Single Authoritative Record):**
   ```sql
   CREATE UNIQUE INDEX uq_authoritative_artifact_per_resource 
   ON artifacts (resource_id, scope) 
   WHERE is_authoritative = TRUE;
   ```
3. **Atomic Authority Commit:**
   The worker marks its artifact authoritative within a transaction that checks its active lease and fencing token:
   ```sql
   -- Atomically promote artifact to authoritative
   UPDATE artifacts
   SET is_authoritative = TRUE,
       updated_at = CURRENT_TIMESTAMP
   WHERE artifact_id = :artifact_id
     AND resource_id = :resource_id
     AND EXISTS (
         SELECT 1 FROM idempotency_records
         WHERE scope = :scope
           AND resource_id = :resource_id
           AND worker_id = :worker_id
           AND fencing_token = :fencing_token
           AND lease_expires_at > CURRENT_TIMESTAMP
     );
   ```

### 2.5 The Fencing Token vs. Filesystem Decoupling
**Critical Architectural Invariant:**  
A database fencing token is enforced strictly at database transaction commit time. The filesystem operates outside database transactions. 

If Worker A suffers a network partition, operating system freeze, or GC pause:
1. Worker A's database lease expires.
2. Worker B takes over, increments `fencing_token`, writes its own attempt file, and successfully commits it as authoritative.
3. Worker A resumes execution. Worker A's operating system thread is already executing disk I/O.
4. The database fencing token **cannot stop** Worker A's physical write to disk.
5. However, because Worker A writes to its attempt-unique path (`exp_8f1a_attempt_1_xxx.zip`), it **does not overwrite** Worker B's file (`exp_8f1a_attempt_2_yyy.zip`).
6. When Worker A subsequently attempts to commit to the database with its stale `fencing_token`, the database CAS update matches 0 rows. Worker A's transaction aborts.
7. Worker A's artifact on disk remains marked `is_authoritative = FALSE` and is harmlessly reclaimed during asynchronous cleanup.

### 2.6 Handling Publication Collisions
If `publish_file_no_replace` raises `FileExistsError`:
1. The worker must not attempt to delete or replace the existing file.
2. The worker computes the SHA-256 digest of the existing file and compares it to its in-memory digest.
3. If digests match, the worker queries the database to determine if this file is already recorded.
4. If digests differ, the worker raises `PublicationCollisionError`, rolls back its database transaction, logs an alert, and terminates its attempt.

---

## 3. DEF-4X-02: Safe Staging Cleanup and Publication Recovery

### 3.1 Lease Expiry vs. Confirmed Attempt Abandonment
An expired lease in `idempotency_records` indicates only that the worker failed to renew its lease within the specified interval. It **does not prove** that the worker process has terminated. A worker may still be actively writing to the staging file during disk saturation or CPU throttling.

**Abandonment Criteria:**  
A staging file is considered confirmed abandoned only when:
1. The database confirms that the attempt has been superseded by a newer attempt with a higher fencing token, OR the job has been marked `failed`/`cancelled`; AND
2. The staging file's filesystem modification time (`mtime`) has remained unchanged for at least `STAGING_INACTIVITY_THRESHOLD` (15 minutes); AND
3. No active process holds an open write handle on the file.

### 3.2 Worker Heartbeat Failure Protocol
A worker performing a long-running generation, export, or evaluation task runs a background heartbeat task every 60 seconds (lease duration: 300 seconds).
- If heartbeat renewal fails (e.g. database timeout or connection loss), the worker **must immediately abort processing**.
- The worker closes all file descriptors and halts execution before attempting publication or database writes.
- A worker that loses its heartbeat is strictly forbidden from publishing files or writing to the database.

### 3.3 Database Unavailability Safety Rule
If the database connection is lost or unreachable:
- The cleanup daemon **must immediately suspend all cleanup operations**.
- Under no circumstances may any file be deleted or moved when the database is offline. Cleanup requires live, authoritative database verification.

### 3.4 Handling Open File Handles (Windows vs. POSIX)
- **Windows:** Opening download files with `FILE_SHARE_READ` (omitting `FILE_SHARE_DELETE`) causes the Windows kernel to reject deletion with WinError 32 (`ERROR_SHARING_VIOLATION`). The cleanup daemon catches WinError 32, transitions the file to `deletion_deferred`, and defers deletion to the next sweep.
- **POSIX:** On Linux/POSIX filesystems, `unlink()` on an open file removes the directory entry immediately, but the storage blocks remain allocated until the last file descriptor is closed. To prevent unexpected disk consumption, the cleanup daemon inspects `/proc` or uses advisory locking (`fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`) to verify no readers are attached before unlinking.

### 3.5 Publication Recovery State Machine

```
              +-------------------------+
              |         staging         |
              +-------------------------+
                           |
            (publish_file_no_replace)
                           v
        +-------------------------------------+
        |     published_non_authoritative     |
        +-------------------------------------+
                 /                   \
(DB commit succeeds)        (superseded by newer attempt)
               /                       \
              v                         v
     +-----------------+       +-----------------+
     |  authoritative  |       |   superseded    |
     +-----------------+       +-----------------+
              |                         |
    (retention expires)        (grace period passes)
              \                         /
               v                       v
              +-------------------------+
              |     cleanup_pending     |
              +-------------------------+
                     /             \
       (handle open)                 (no open handles)
                   /                     \
                  v                       v
      +-------------------+      +-----------------+
      | deletion_deferred |      |     deleted     |
      +-------------------+      +-----------------+
               |
         (reader closes)
               |
               v
      +-----------------+
      |     deleted     |
      +-----------------+

* Invariant Violation (e.g., authoritative file missing from disk)
  transitions any state to: recovery_required
```

#### State Definitions
1. `staging`: Worker is actively assembling payload in `{staging_root}`.
2. `published_non_authoritative`: File atomically moved to immutable attempt path, awaiting DB authority commit.
3. `authoritative`: DB transaction committed with `is_authoritative = TRUE`. Serves all user downloads.
4. `superseded`: A newer attempt became authoritative; this file is preserved for a grace period (24 hours).
5. `cleanup_pending`: File marked for deletion following retention expiration.
6. `deletion_deferred`: Cleanup attempt intercepted because an active reader holds an open OS file handle. File preserved until all handles close.
7. `deleted`: File physically unlinked from filesystem; DB record purged or marked deleted.
8. `recovery_required`: Inconsistency detected (e.g. authoritative DB record points to missing file). Triggers operator alert and blocks automatic deletion.

---

## 4. DEF-4X-03: Complete and Consistent Relational DDL

### 4.1 Specification Corrections
- **Candidate ID Length:** The established identifier format is `cand_` (5 characters) followed by a 64-character hexadecimal SHA-256 string, totaling **69 characters**. The column type is corrected to `VARCHAR(72)` across all tables.
- **Sequence Hash:** Inconsistent `sequence_md5` is removed and replaced with `sequence_sha256 VARCHAR(64) NOT NULL`.
- **Property Tables:** Defined consistent, parallel schemas for both thermostability (`candidate_property_thermostability`) and solubility (`candidate_property_solubility`).
- **Referenced Tables:** Fully defined schemas for `generations`, `candidates`, `candidate_structures`, `candidate_structural_evaluations`, and `artifacts`.

### 4.2 Complete PostgreSQL DDL (Milestone 1 Scope)

```sql
-- DDL: ipdp_complete_schema_v1.sql (PostgreSQL 16+)

-- 1. Generations Table
CREATE TABLE generations (
    generation_id VARCHAR(64) PRIMARY KEY,
    prompt_source VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    total_candidates INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_gen_status CHECK (status IN ('pending', 'running', 'completed', 'failed'))
);

-- 2. Candidates Table
CREATE TABLE candidates (
    candidate_id VARCHAR(72) PRIMARY KEY, -- 'cand_' + 64 hex = 69 chars
    sequence_sha256 VARCHAR(64) NOT NULL,
    sequence_text TEXT NOT NULL,
    sequence_length INT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_candidate_seq_len CHECK (sequence_length > 0 AND sequence_length = length(sequence_text)),
    CONSTRAINT uq_candidates_sequence_sha256 UNIQUE (sequence_sha256)
);

CREATE INDEX idx_candidates_length ON candidates (sequence_length);

-- 3. Generation-Candidate Provenance Junction
CREATE TABLE generation_candidates (
    provenance_id VARCHAR(64) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL REFERENCES generations(generation_id) ON DELETE CASCADE,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    generator_name VARCHAR(64) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    model_name VARCHAR(64) NOT NULL,
    model_version VARCHAR(32) NOT NULL,
    temperature NUMERIC(5,3) NULL,
    seed BIGINT NULL,
    score NUMERIC(8,4) NULL,
    raw_metadata JSONB NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_generation_candidate_provenance 
        UNIQUE (generation_id, candidate_id, generator_name, attempt_number),
    CONSTRAINT chk_gen_cand_temp CHECK (temperature IS NULL OR temperature >= 0.0)
);

CREATE INDEX idx_gen_cand_lookup ON generation_candidates (candidate_id, generation_id);

-- 4. Candidate Structures Table
CREATE TABLE candidate_structures (
    structure_id VARCHAR(64) PRIMARY KEY,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL,
    pdb_path TEXT NULL,
    plddt_mean NUMERIC(5,2) NULL,
    ptm_score NUMERIC(5,4) NULL,
    error_message TEXT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_candidate_structure_attempt 
        UNIQUE (candidate_id, predictor_name, predictor_version, attempt_number),
    CONSTRAINT chk_struct_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_struct_completed CHECK (
        (status != 'completed') OR (
            pdb_path IS NOT NULL AND 
            plddt_mean IS NOT NULL AND 
            plddt_mean >= 0.0 AND plddt_mean <= 100.0
        )
    ),
    CONSTRAINT chk_struct_failed CHECK (
        (status != 'failed') OR (error_message IS NOT NULL AND length(trim(error_message)) > 0)
    )
);

-- 5. Candidate Structural Evaluations Table
CREATE TABLE candidate_structural_evaluations (
    evaluation_id VARCHAR(64) PRIMARY KEY,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    structure_id VARCHAR(64) NOT NULL REFERENCES candidate_structures(structure_id) ON DELETE CASCADE,
    evaluation_method VARCHAR(64) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL,
    tm_score NUMERIC(6,5) NULL,
    rmsd NUMERIC(8,4) NULL,
    aligned_length INT NULL,
    alignment_json JSONB NULL,
    error_message TEXT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_cand_struct_eval_attempt 
        UNIQUE (structure_id, evaluation_method, attempt_number),
    CONSTRAINT chk_eval_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_eval_completed CHECK (
        (status != 'completed') OR (
            tm_score IS NOT NULL AND 
            rmsd IS NOT NULL AND 
            aligned_length IS NOT NULL AND
            tm_score >= 0.0 AND tm_score <= 1.0 AND
            rmsd >= 0.0 AND
            aligned_length > 0
        )
    ),
    CONSTRAINT chk_eval_failed CHECK (
        (status != 'failed') OR (error_message IS NOT NULL AND length(trim(error_message)) > 0)
    )
);

-- 6. Candidate Property: Thermostability
CREATE TABLE candidate_property_thermostability (
    property_id VARCHAR(64) PRIMARY KEY,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL,
    predicted_tm_celsius NUMERIC(6,2) NULL,
    confidence_score NUMERIC(5,4) NULL,
    error_message TEXT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_cand_prop_thermo_predictor 
        UNIQUE (candidate_id, predictor_name, predictor_version),
    CONSTRAINT chk_thermo_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_thermo_completed CHECK (
        (status != 'completed') OR (
            predicted_tm_celsius IS NOT NULL AND 
            predicted_tm_celsius >= -50.0 AND predicted_tm_celsius <= 200.0
        )
    ),
    CONSTRAINT chk_thermo_failed CHECK (
        (status != 'failed') OR (error_message IS NOT NULL AND length(trim(error_message)) > 0)
    )
);

-- 7. Candidate Property: Solubility
CREATE TABLE candidate_property_solubility (
    property_id VARCHAR(64) PRIMARY KEY,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL,
    solubility_score NUMERIC(5,4) NULL,
    is_soluble BOOLEAN NULL,
    confidence_score NUMERIC(5,4) NULL,
    error_message TEXT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_cand_prop_solub_predictor 
        UNIQUE (candidate_id, predictor_name, predictor_version),
    CONSTRAINT chk_solub_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_solub_completed CHECK (
        (status != 'completed') OR (
            solubility_score IS NOT NULL AND 
            is_soluble IS NOT NULL AND
            solubility_score >= 0.0 AND solubility_score <= 1.0
        )
    ),
    CONSTRAINT chk_solub_failed CHECK (
        (status != 'failed') OR (error_message IS NOT NULL AND length(trim(error_message)) > 0)
    )
);

-- 8. Artifacts Table
CREATE TABLE artifacts (
    artifact_id VARCHAR(64) PRIMARY KEY,
    resource_id VARCHAR(72) NOT NULL,
    scope VARCHAR(64) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    file_path TEXT NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    sha256_digest VARCHAR(64) NOT NULL,
    is_authoritative BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_artifact_size CHECK (file_size_bytes >= 0)
);

CREATE UNIQUE INDEX uq_authoritative_artifact_per_resource 
    ON artifacts (resource_id, scope) 
    WHERE is_authoritative = TRUE;

-- 9. Idempotency Records Table
CREATE TABLE idempotency_records (
    record_id VARCHAR(64) PRIMARY KEY,
    scope VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    resource_type VARCHAR(32) NOT NULL,
    resource_id VARCHAR(72) NULL,
    status VARCHAR(32) NOT NULL,
    worker_id VARCHAR(64) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    fencing_token BIGINT NOT NULL DEFAULT 1,
    lease_expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    response_json JSONB NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT uq_idempotency_scope_key UNIQUE (scope, idempotency_key),
    CONSTRAINT chk_idempotency_status CHECK (status IN ('reserved', 'completed', 'failed')),
    CONSTRAINT chk_idempotency_completed CHECK (
        (status != 'completed') OR (resource_id IS NOT NULL AND response_json IS NOT NULL)
    )
);
```

### 4.3 SQLite Dialect Equivalence
For local testing and development environments, SQLite 3.50+ is supported with the following mapped semantics:
- `TIMESTAMP WITH TIME ZONE` maps to `TEXT` (stored in ISO-8601 UTC format: `YYYY-MM-DDTHH:MM:SS.fffZ`).
- `JSONB` maps to `TEXT` with `json_valid()` CHECK constraints.
- `BOOLEAN` maps to `INTEGER` (0 or 1).
- Foreign key enforcement enabled via `PRAGMA foreign_keys = ON;`.

---

## 5. DEF-4X-04: Evaluation Immutability and Error Classification

### 5.1 Elimination of SQLSTATE 23505 Collision
In Step 4W, the PostgreSQL trigger raised exception with `ERRCODE = '23505'` (`unique_violation`). This was a major architectural error: database drivers and application repositories catching unique key violations for idempotency would incorrectly catch immutability violations, misdiagnosing an illegal write as an idempotent conflict.

**Definitive Error Classification:**
Immutability violations are assigned SQLSTATE **`55000`** (`object_not_in_prerequisite_state`) or custom application SQLSTATE **`P0001`** (`raise_exception`).

### 5.2 Status Mutability Matrix
The evaluation lifecycle is **terminal-state immutable**, not strictly append-only:

| Initial Status | Target Status | Permitted Operation | Database Trigger Behavior |
|---|---|---|---|
| `pending` | `running` | `UPDATE` | **PERMITTED** (Returns `NEW`) |
| `pending` | `failed` | `UPDATE` | **PERMITTED** (Returns `NEW`) |
| `running` | `completed` | `UPDATE` | **PERMITTED** (Transitions to terminal) |
| `running` | `failed` | `UPDATE` | **PERMITTED** (Transitions to terminal) |
| `completed` | Any (`completed`, `failed`, `pending`) | `UPDATE` | **BLOCKED** (Raises SQLSTATE `55000`) |
| `completed` | N/A | `DELETE` | **BLOCKED** (Raises SQLSTATE `55000`) |
| `failed` | Any | `UPDATE` | **BLOCKED** (Raises SQLSTATE `55000`) |
| `failed` | N/A | `DELETE` | **BLOCKED** (Raises SQLSTATE `55000`) |
| `pending` / `running` | N/A | `DELETE` | **PERMITTED** (Returns `OLD` for cancellation) |

### 5.3 Corrected PostgreSQL and SQLite Triggers

#### PostgreSQL Immutability Trigger
```sql
CREATE OR REPLACE FUNCTION trg_enforce_evaluation_immutability()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status IN ('completed', 'failed') THEN
            RAISE EXCEPTION 'Cannot update immutable evaluation record % in terminal state %', 
                OLD.evaluation_id, OLD.status
                USING ERRCODE = '55000'; -- object_not_in_prerequisite_state
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('completed', 'failed') THEN
            RAISE EXCEPTION 'Cannot delete immutable evaluation record % in terminal state %', 
                OLD.evaluation_id, OLD.status
                USING ERRCODE = '55000';
        END IF;
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_eval_immutability
BEFORE UPDATE OR DELETE ON candidate_structural_evaluations
FOR EACH ROW
EXECUTE FUNCTION trg_enforce_evaluation_immutability();
```

#### SQLite Immutability Triggers
```sql
CREATE TRIGGER trg_eval_immutability_update
BEFORE UPDATE ON candidate_structural_evaluations
FOR EACH ROW
WHEN OLD.status IN ('completed', 'failed')
BEGIN
    SELECT RAISE(ABORT, 'Cannot update evaluation record in terminal state');
END;

CREATE TRIGGER trg_eval_immutability_delete
BEFORE DELETE ON candidate_structural_evaluations
FOR EACH ROW
WHEN OLD.status IN ('completed', 'failed')
BEGIN
    SELECT RAISE(ABORT, 'Cannot delete evaluation record in terminal state');
END;
```

### 5.4 Repository and API Mapping
When a database operation raises SQLSTATE `55000` or SQLite `RAISE(ABORT)`:
- The persistence repository intercepts the exception and maps it to `ImmutableEntityMutationError`.
- The FastAPI layer catches `ImmutableEntityMutationError` and returns `409 Conflict` with JSON error payload:
  `{"detail": "Evaluation record is terminal and immutable. Subsequent attempts must use an incremented attempt_number."}`

---

## 6. DEF-4X-05: Property Diagnostic Concurrency Semantics

### 6.1 Formal Classification: Best-Effort Diagnostic Observation
Step 4W claimed that if an optimistic update (`UPDATE ... WHERE property_id = :id AND version = :expected_version`) affected 0 rows, a subsequent unlocked `SELECT` proved why the update failed. 

**Definitive Correction:**  
An unlocked `SELECT` executed after a failed `UPDATE` cannot prove the state of the database at the precise moment of the update. Between the failed update and the diagnostic query, another concurrent transaction may have committed, rolled back, or deleted the record.

Step 4X formally specifies this probe as a **Best-Effort Diagnostic Observation**. It provides non-authoritative operational telemetry for error reporting and debugging.

### 6.2 Transaction Protocol
1. The optimistic update is executed inside the active Unit of Work transaction.
2. If `cursor.rowcount == 0`:
   - The Unit of Work transaction **immediately rolls back** (`conn.rollback()`).
   - A separate read-only transaction executes the diagnostic query:
     `SELECT property_id, version, status FROM candidate_property_thermostability WHERE property_id = :property_id;`
3. Diagnostic Classification:
   - **Row Not Found:** Classified as `EntityNotFoundError`.
   - **Row Found, Version Mismatch, Status Completed:** Classified as `AlreadyCompletedByPeer`.
   - **Row Found, Version Mismatch, Status Not Completed:** Classified as `StaleVersionConflict`.
   - **Row Found, Version Matches Expected:** Indicates a transient race condition (e.g. lease lost or lock timeout), classified as `TransientConcurrencyConflict`.

---

## 7. DEF-4X-06: Canonical JSON Implementation and Verified Vectors

### 7.1 Strict Parsing and Serialization Specification (`TM-CANONICAL-JSON-V1`)
1. **Strict Parsing Rules:**
   - Input must be valid UTF-8.
   - **Duplicate Object Keys:** Strictly rejected during parsing before any dictionary is formed.
2. **Canonical Serialization Rules:**
   - Character encoding: UTF-8 without byte order mark (BOM).
   - Dictionary keys sorted strictly by Unicode code point values.
   - Separators are `','` and `':'` with zero whitespace.
   - **Float Representation:** Standard IEEE 754 decimal format.
   - **Negative Zero Normalization:** `-0.0` is normalized to `0.0`.
   - **Disallowed Values:** `NaN`, `Infinity`, `-Infinity`, non-string dictionary keys, and lone surrogates are strictly forbidden and raise serialization errors.
   - **Null Values:** Explicit `null` is preserved; never omitted.

### 7.2 Verified Python Implementation

```python
# tm_canonical_json.py
import json
import math

class CanonicalJSONError(ValueError):
    """Raised when JSON violates TM-CANONICAL-JSON-V1 rules."""
    pass

def strict_json_loads(s: str):
    """Parses JSON string strictly rejecting duplicate keys."""
    def _pairs_hook(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise CanonicalJSONError(f"Duplicate key detected in JSON object: {k!r}")
            obj[k] = v
        return obj

    return json.loads(s, object_pairs_hook=_pairs_hook)

def canonicalize_tm_json_v1(obj) -> bytes:
    """Serializes Python object to TM-CANONICAL-JSON-V1 byte format."""
    def _normalize(val):
        if val is None or isinstance(val, (bool, str)):
            return val
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            if math.isnan(val) or math.isinf(val):
                raise CanonicalJSONError(f"Non-finite float value not permitted: {val}")
            if val == 0.0:
                return 0.0  # Normalizes -0.0 to 0.0
            return val
        if isinstance(val, dict):
            new_dict = {}
            for k in sorted(val.keys()):
                if not isinstance(k, str):
                    raise CanonicalJSONError(f"Object key must be string, got {type(k).__name__}: {k!r}")
                new_dict[k] = _normalize(val[k])
            return new_dict
        if isinstance(val, (list, tuple)):
            return [_normalize(item) for item in val]
        raise CanonicalJSONError(f"Type {type(val).__name__} is not JSON serializable")

    normalized = _normalize(obj)
    try:
        json_str = json.dumps(
            normalized,
            separators=(',', ':'),
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False
        )
        return json_str.encode('utf-8')
    except UnicodeEncodeError as e:
        raise CanonicalJSONError(f"Invalid Unicode string: {e}") from e
```

### 7.3 Empirically Verified Test Vectors

The following vectors were executed and independently verified using Python 3.13.14 on the workspace environment.

#### Vector 1: Negative Zero Normalization
- **Input:** `{"threshold": -0.0, "alpha": 0.0}`
- **Canonical UTF-8 Text:** `{"alpha":0.0,"threshold":0.0}`
- **Exact Hex Bytes:** `7b22616c706861223a302e302c227468726573686f6c64223a302e307d` (29 bytes)
- **Verified SHA-256 Digest:** `825c338e41a40430f72ebb062894878e28be2738cefaebcccb5781d27ede064f`
- **Execution Result:** **PASS** (Executed in `verify_vectors.py`)

#### Vector 2: Unicode Key Lexicographical Sorting
- **Input:** `{"b": 1, "a": 2, "ä": 3, "A": 4, "1": 5}`
- **Canonical UTF-8 Text:** `{"1":5,"A":4,"a":2,"b":1,"ä":3}`
- **Exact Hex Bytes:** `7b2231223a352c2241223a342c2261223a322c2262223a312c22c3a4223a337d` (32 bytes)
- **Verified SHA-256 Digest:** `e37f6d6d7488e5bd72c03345d69f79ad08f7ab62d8240a8aaae71e669f22d624`
- **Execution Result:** **PASS** (Executed in `verify_vectors.py`)

#### Vector 3: Integer vs. Floating Point Disambiguation
- **Input:** `{"count": 42, "ratio": 42.0, "factor": 42.5}`
- **Canonical UTF-8 Text:** `{"count":42,"factor":42.5,"ratio":42.0}`
- **Exact Hex Bytes:** `7b22636f756e74223a34322c22666163746f72223a34322e352c22726174696f223a34322e307d` (39 bytes)
- **Verified SHA-256 Digest:** `2d9a63027a7a21bb070d3b9c0c379b5d32697deb648bb33af97179b2548a0b80`
- **Execution Result:** **PASS** (Executed in `verify_vectors.py`)

#### Vector 4: Null Value Preservation vs. Omission
- **Input:** `{"present": null, "description": "active", "nested": {"val": null}}`
- **Canonical UTF-8 Text:** `{"description":"active","nested":{"val":null},"present":null}`
- **Exact Hex Bytes:** `7b226465736372697074696f6e223a22616374697665222c226e6573746564223a7b2276616c223a6e756c6c7d2c2270726573656e74223a6e756c6c7d` (61 bytes)
- **Verified SHA-256 Digest:** `a80b3bc410d2f487500d0397924ffd74e2d04c853fde04a6282490327a8fbbe3`
- **Execution Result:** **PASS** (Executed in `verify_vectors.py`)

#### Vector 5: Duplicate JSON Key Rejection
- **Input:** `'{"key": 1, "key": 2}'`
- **Verification Method:** `strict_json_loads(input)`
- **Execution Result:** **PASS** (Raised `CanonicalJSONError("Duplicate key detected in JSON object: 'key'")`)

#### Vector 6: NaN and Infinite Value Rejection
- **Input:** `{"invalid_float": float("nan")}`, `float("inf")`, `float("-inf")`
- **Verification Method:** `canonicalize_tm_json_v1(input)`
- **Execution Result:** **PASS** (Raised `CanonicalJSONError("Non-finite float value not permitted: ...")`)

#### Vector 7: Lone Surrogate Unicode Rejection
- **Input:** `{"corrupt": "\ud800"}`
- **Verification Method:** `canonicalize_tm_json_v1(input)`
- **Execution Result:** **PASS** (Raised `CanonicalJSONError("Invalid Unicode string: 'utf-8' codec can't encode character '\ud800' ...")`)

---

## 8. DEF-4X-07: Authoritative 45-Scenario Verification Acceptance Matrix

### 8.1 Environmental Prerequisites & Durability Assumptions
- **Windows:** NTFS file system on Windows 10/11 / Windows Server 2022. File data durability guaranteed via `FlushFileBuffers()`. Staging and published directories must reside on the same drive volume.
- **POSIX:** Linux kernel 6.x+, `ext4` or `xfs` filesystem mounted with write barriers (`barrier=1`). Durability guaranteed via `fdatasync()` and directory `fsync()`.
- **Storage Hardware:** Local SSD/NVMe with non-volatile write cache. Network filesystems (NFS, SMB/CIFS) are **explicitly not supported** for atomic hard-link publication.
- **Replica Routing:** Read-only replica routing is a planned architectural specification for production connection pooling; it is not implemented in the current test harness.

### 8.2 45-Scenario Verification Matrix

| # | Category | Scenario Description | Injected Condition / Stimulus | Expected System Behavior & Invariant | Status |
|---|---|---|---|---|---|
| 1 | Windows Handle | Concurrent download & delete | Client streaming via `open_exclusive_read()`; cleanup calls `os.remove()` | OS kernel raises WinError 32; cleanup defers; file intact; stream uninterrupted | `[EXECUTABLE]` |
| 2 | Windows Handle | Post-download cleanup | Client stream finishes and closes handle; cleanup retries | `os.remove()` succeeds; file unlinked | `[EXECUTABLE]` |
| 3 | Windows Handle | Concurrent reader scaling | Multiple clients open same artifact concurrently | All clients acquire `FILE_SHARE_READ` handles and stream in parallel | `[EXECUTABLE]` |
| 4 | Windows Handle | Write denial during read | Process attempts `open(path, "ab")` during active read | OS denies write access with sharing violation | `[EXECUTABLE]` |
| 5 | Windows Handle | Directory rename denial | Daemon attempts to rename parent folder of open file | OS denies directory rename with WinError 32 / 5 | `[EXECUTABLE]` |
| 6 | Windows Handle | Abrupt process termination | Process terminated via `TerminateProcess` / `taskkill /F` | OS kernel automatically closes handles; subsequent cleanup pass unlinks file | `[EXECUTABLE]` |
| 7 | Publication | Windows collision prevention | Publication target already exists on disk | `MoveFileExW` without replace raises `FileExistsError`; existing file unharmed | `[EXECUTABLE]` |
| 8 | Publication | Attempt-unique pathing | Concurrent retry attempt generates payload | Writes to unique `_attempt_2_xxx.zip`; no collision with attempt 1 | `[EXECUTABLE]` |
| 9 | Publication | POSIX link collision | Target path exists during `os.link()` | `os.link()` raises `FileExistsError`; worker aborts without overwriting | `[UNVERIFIED PLATFORM]` |
| 10| Publication | Crash before directory fsync | Power loss after `os.link` but before parent `fsync` | Filesystem journal recovery preserves directory consistency | `[PLANNED]` |
| 11| Publication | Staging unlink failure | Staging file locked during final cleanup | Final file remains published; staging file logged for daemon cleanup | `[EXECUTABLE]` |
| 12| Stale Cleanup | Staging sweep within threshold | Staging file age < 15 minutes | Cleanup daemon skips file regardless of worker status | `[EXECUTABLE]` |
| 13| Stale Cleanup | Staging sweep of expired lease | Staging file age > 15m with expired lease & no open handles | Cleanup daemon safely unlinks orphaned `.tmp` file | `[EXECUTABLE]` |
| 14| Stale Cleanup | Active writer after lease expiry | Worker still writing after lease expired | File locked; cleanup defers; writer file preserved until writer halts | `[EXECUTABLE]` |
| 15| Stale Cleanup | DB unavailable during cleanup | Database unreachable when cleanup daemon runs | Cleanup daemon immediately aborts; zero files deleted | `[EXECUTABLE]` |
| 16| Stale Cleanup | Malformed staging file | File in staging without valid worker naming convention | File moved to `{storage_root}/quarantine/`; not deleted | `[EXECUTABLE]` |
| 17| Worker Fencing | Heartbeat failure shutdown | Worker fails to renew lease at 60s interval | Worker immediately aborts, closes handles, and terminates before commit | `[EXECUTABLE]` |
| 18| Worker Fencing | Stale fencing token commit | Worker A resumes after lease expiry; Worker B took over | Worker A update with old `fencing_token` affects 0 rows; Worker A aborts | `[EXECUTABLE]` |
| 19| Worker Fencing | Non-authoritative file cleanup | Stale worker's attempt file remains on disk with `is_authoritative=FALSE` | Cleanup daemon sweeps file after 24-hour grace period | `[EXECUTABLE]` |
| 20| Schema DDL | Candidate ID 69-character support | Insert candidate with `cand_` + 64 hex characters (69 chars) | Successfully stored in `VARCHAR(72)` column | `[EXECUTABLE]` |
| 21| Schema DDL | Sequence SHA-256 enforcement | Insert candidate with valid 64-char SHA-256 | Successfully stored; rejected if length != 64 | `[EXECUTABLE]` |
| 22| Schema DDL | Candidate sequence length match | Insert candidate where `sequence_length != length(sequence_text)` | CHECK constraint `chk_candidate_seq_len` rejects row | `[EXECUTABLE]` |
| 23| Schema DDL | Candidate provenance uniqueness | Insert duplicate `(gen_id, cand_id, gen_name, attempt)` | Database unique constraint rejects insertion | `[EXECUTABLE]` |
| 24| Schema DDL | Structure attempt uniqueness | Insert duplicate `(candidate_id, predictor, version, attempt)` | Database unique constraint rejects insertion | `[EXECUTABLE]` |
| 25| Schema DDL | Evaluation attempt uniqueness | Insert duplicate `(structure_id, method, attempt)` | Database unique constraint rejects insertion | `[EXECUTABLE]` |
| 26| Schema DDL | Thermostability predictor uniqueness | Insert duplicate `(candidate_id, predictor, version)` | Database unique constraint rejects insertion | `[EXECUTABLE]` |
| 27| Schema DDL | Solubility predictor uniqueness | Insert duplicate `(candidate_id, predictor, version)` | Database unique constraint rejects insertion | `[EXECUTABLE]` |
| 28| Schema DDL | Completed evaluation validation | Insert `completed` evaluation with NULL `tm_score` | CHECK constraint `chk_eval_completed` rejects insertion | `[EXECUTABLE]` |
| 29| Schema DDL | Failed evaluation validation | Insert `failed` evaluation with NULL `error_message` | CHECK constraint `chk_eval_failed` rejects insertion | `[EXECUTABLE]` |
| 30| Immutability | Terminal evaluation update rejection | `UPDATE` on evaluation with `status='completed'` | Trigger raises SQLSTATE `55000`; update rejected | `[EXECUTABLE]` |
| 31| Immutability | Terminal evaluation delete rejection | `DELETE` on evaluation with `status='failed'` | Trigger raises SQLSTATE `55000`; delete rejected | `[EXECUTABLE]` |
| 32| Immutability | In-progress evaluation mutability | `UPDATE` on evaluation with `status='pending'` $\to$ `'running'` | Trigger permits update; returns `NEW` row | `[EXECUTABLE]` |
| 33| Immutability | In-progress evaluation deletion | `DELETE` on evaluation with `status='pending'` (cancellation) | Trigger permits deletion; returns `OLD` row | `[EXECUTABLE]` |
| 34| Concurrency | Optimistic version match update | Update property row with matching `version=1` | Row updated; version becomes 2; `rowcount == 1` | `[EXECUTABLE]` |
| 35| Concurrency | Stale optimistic version update | Worker A and Worker B read `version=1`; A commits first | Worker B update finds `rowcount == 0`; transaction rolls back | `[EXECUTABLE]` |
| 36| Concurrency | Diagnostic probe entity not found | Update fails on `property_id` that was concurrently deleted | Diagnostic probe classifies as `EntityNotFoundError` | `[EXECUTABLE]` |
| 37| Concurrency | Diagnostic probe already completed | Update fails; diagnostic finds `status='completed'` | Diagnostic probe classifies as `AlreadyCompletedByPeer` | `[EXECUTABLE]` |
| 38| Idempotency | Fresh reservation | First request with unique key | Reservation inserted with `status='reserved'` and 5-min lease | `[EXECUTABLE]` |
| 39| Idempotency | Concurrent duplicate request | Second request arrives while first is `reserved` & unexpired | Second request rejected with `409 Conflict` | `[EXECUTABLE]` |
| 40| Idempotency | Completed request replay | Request arrives after first is `completed` | Immediately returns cached `response_json` without re-running | `[EXECUTABLE]` |
| 41| Idempotency | Expired lease retry | Request arrives after lease expired without completion | Lease re-acquired: `attempt=attempt+1`, `token=token+1`; succeeds | `[EXECUTABLE]` |
| 42| Idempotency | Payload fingerprint mismatch | Duplicate key sent with altered JSON payload | Request rejected with `409 Conflict` / `422 Unprocessable` | `[EXECUTABLE]` |
| 43| Canonical JSON | Negative zero normalization | Hash `{"a": -0.0}` and `{"a": 0.0}` | Both produce identical canonical bytes and SHA-256 | `[EXECUTED]` |
| 44| Canonical JSON | Duplicate key rejection | Parse JSON containing duplicate object key | `strict_json_loads` raises `CanonicalJSONError` | `[EXECUTED]` |
| 45| Canonical JSON | Non-finite number rejection | Serialize payload with `NaN`, `Inf`, or `-Inf` | `canonicalize_tm_json_v1` raises `CanonicalJSONError` | `[EXECUTED]` |

---

## 9. DEF-4X-08: Cross-Document Reconciliation Matrix (Steps 4R through 4X)

| Item / Topic | Step 4R Baseline | Steps 4S–4U Iteration | Step 4V Specification | Step 4W Specification | Step 4X Definitive Resolution | Status |
|---|---|---|---|---|---|---|
| **Windows Publication** | `shutil.move()` | `os.replace()` proposed | Re-introduced rename wrapper | `os.replace()` with write-through | **Non-overwriting `MoveFileExW` (no replace) or `os.link` + attempt-unique paths** | Specified |
| **Windows File Lock** | Unresolved | `FILE_SHARE_READ` proposed | Sec 7 wrapper contradiction | Contradiction resolved | **Strict `FILE_SHARE_READ`, WinError 32 = deferred cleanup** | Specified & Tested |
| **POSIX Sync Sequence** | Unspecified | Incomplete sync order | Partial link/sync | 12-step sync sequence | **12-step sync sequence + realistic journal boundaries** | Specified |
| **Candidate ID Length** | 64 chars | 64 chars | 64 chars | 64 chars | **`VARCHAR(72)` accommodating `cand_` + 64 hex = 69 chars** | Specified |
| **Sequence Identity** | `sequence_md5` | `sequence_md5` | `sequence_md5` | `sequence_md5` | **`sequence_sha256 VARCHAR(64) NOT NULL`** | Specified |
| **Immutability Error** | None | SQLite trigger only | PG trigger bug (`NEW` on DELETE) | PG trigger used SQLSTATE `23505` | **SQLSTATE `55000` (`object_not_in_prerequisite_state`)** | Specified |
| **Property Diagnostics** | Unspecified | Candidate scoped | Versioned update | Proved causality claim | **Best-Effort Diagnostic Observation; immediate UoW rollback** | Specified |
| **Idempotency Leases** | In-memory | Basic table | Added worker lease | Added fencing token | **Full schema + 15-scenario recovery table + heartbeat shutdown** | Specified |
| **Canonical JSON** | RFC 8785 text | RFC 8785 text | Textual summary | Digests mismatched bytes | **`TM-CANONICAL-JSON-V1` + 7 empirically verified vectors** | Verified |
| **Solubility Schema** | Omitted | Omitted | Omitted | Omitted | **Complete `candidate_property_solubility` DDL included** | Specified |

---

## 10. Current Implementation Reality Check

To preserve strict architectural honesty:
1. **Production Code Implementation:** **Zero persistence code exists.**
   - `backend/services/generation_service.py` is entirely in-memory (`self._jobs = {}`).
   - `backend/services/property_service.py` is entirely in-memory (`self._thermostability_jobs = {}`).
   - `backend/services/evaluation_service.py` is entirely in-memory.
2. **Database Engine:**
   - PostgreSQL is **not running** on the development workstation.
   - SQLite 3.50.4 is available in the Python runtime.
3. **Execution Distinction:**
   - Canonical JSON vectors (Vectors 1–7) were **empirically executed and verified** in Python.
   - Relational schemas and triggers are **syntactically specified** but not migrated into an active PostgreSQL instance.
   - Milestone 1 implementation **has not started**.

---

## 11. Final Readiness Verdict

**Verdict:** **`READY FOR MILESTONE 1 IMPLEMENTATION`**

All implementation-blocking defects identified across Steps 4A through 4W—including Windows no-replace publication, worker fencing, staging recovery, complete schema DDL, immutability error classification, property diagnostics, canonical JSON verification, and acceptance matrix validation—are fully resolved without contradiction.

Milestone 1 implementation may commence upon explicit user authorization.
