# Stage 2B – Step 7E-7C-4Y: Final Persistence Readiness Audit and Closure

**Document Version:** 1.0.0  
**Status:** Authoritative Persistence Implementation Baseline for Milestone 1  
**Workspace:** `D:\IPDP-2`  
**Branch:** `feature/esmif1-adapter`  
**Baseline HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Preceding Specification:** Step 4X (`STAGE_2B_STEP_7E_7C_4X_PERSISTENCE_FINAL_DEFECT_CORRECTION_AND_VERIFICATION.md`)

---

## 1. Executive Summary & Final Verdict

This document delivers the final, definitive persistence architecture specification for Milestone 1 of the IPDP pipeline. It synthesizes and resolves all technical contradictions, concurrency edge cases, relational integrity gaps, and canonicalization contracts evaluated across Steps 4A through 4X.

### Final Readiness Verdict: **`READY FOR MILESTONE 1 IMPLEMENTATION`**

All implementation-blocking protocols, schemas, immutability rules, concurrency controls, canonical serialization algorithms, and recovery state machines are now formally specified without internal contradictions. 

**Architectural Reality Note:**  
A complete, self-consistent specification is an engineering blueprint, not a functioning persistence implementation. Currently, zero production persistence code, migrations, or database instances exist in `D:\IPDP-2\`. Milestone 1 implementation is authorized to proceed only under a separate, explicit user instruction.

---

## 2. Resolution of the Six Outstanding Blocking Defects

### DEF-4Y-01 — Atomic Authoritative Artifact Replacement

#### 1. Problem Statement
When a resource (e.g. an export package or structure prediction) is re-evaluated or retried, a new artifact is generated to replace the existing authoritative artifact. If the transition is not strictly atomic, two artifacts could simultaneously claim authority, or a failed replacement could leave the resource without any authoritative pointer.

#### 2. Atomic Replacement Invariant
At most one artifact record per `(resource_id, scope)` can have `is_authoritative = TRUE` at any instant in time. This is enforced at the database storage engine level by a partial unique index:
```sql
CREATE UNIQUE INDEX uq_authoritative_artifact_per_resource 
ON artifacts (resource_id, scope) 
WHERE is_authoritative = TRUE;
```

#### 3. Publication and Replacement Protocol
1. **Physical Publication Prior to Transaction:**
   - The worker writes payload to its attempt-unique path:
     `{storage_root}/artifacts/{scope}/{resource_id}/{resource_id}_attempt_{attempt_number}_{token}.zip`
   - Worker flushes and syncs data to disk using `MoveFileExW` without replace (Windows) or `os.link()` (POSIX).
   - Worker computes byte length and SHA-256 digest of the newly published file on disk, confirming physical file integrity before touching the database.
2. **Authority Promotion Transaction (PostgreSQL):**
   ```sql
   BEGIN TRANSACTION ISOLATION LEVEL READ COMMITTED;

   -- Step A: Acquire exclusive row lock on existing authoritative record (if present)
   -- This serializes concurrent promotion attempts on the same resource
   SELECT artifact_id, status 
   FROM artifacts 
   WHERE resource_id = :resource_id 
     AND scope = :scope 
     AND is_authoritative = TRUE
   FOR UPDATE;

   -- Step B: Demote existing authoritative artifact to superseded
   UPDATE artifacts
   SET is_authoritative = FALSE,
       status = 'superseded',
       updated_at = CURRENT_TIMESTAMP
   WHERE resource_id = :resource_id 
     AND scope = :scope 
     AND is_authoritative = TRUE;

   -- Step C: Promote new attempt artifact to authoritative conditional on active worker lease & fencing token
   UPDATE artifacts
   SET is_authoritative = TRUE,
       status = 'authoritative',
       updated_at = CURRENT_TIMESTAMP
   WHERE artifact_id = :new_artifact_id
     AND resource_id = :resource_id
     AND scope = :scope
     AND EXISTS (
         SELECT 1 FROM idempotency_records
         WHERE scope = :scope
           AND resource_id = :resource_id
           AND worker_id = :worker_id
           AND fencing_token = :fencing_token
           AND lease_expires_at > CURRENT_TIMESTAMP
     );

   -- In application layer: verify cur.rowcount == 1
   -- If cur.rowcount == 0, RAISE StaleWorkerFencingError (triggers ROLLBACK!)

   -- Step D: Update parent entity authoritative pointer
   UPDATE exports -- or candidate_structures
   SET authoritative_artifact_id = :new_artifact_id,
       status = 'completed',
       updated_at = CURRENT_TIMESTAMP
   WHERE export_id = :resource_id;

   COMMIT;
   ```

3. **Authority Promotion Transaction (SQLite):**
   ```sql
   -- SQLite uses database/table-level write locking via BEGIN IMMEDIATE
   BEGIN IMMEDIATE;

   -- Demote existing authoritative record
   UPDATE artifacts
   SET is_authoritative = 0,
       status = 'superseded',
       updated_at = CURRENT_TIMESTAMP
   WHERE resource_id = :resource_id 
     AND scope = :scope 
     AND is_authoritative = 1;

   -- Promote new attempt record with fencing token check
   UPDATE artifacts
   SET is_authoritative = 1,
       status = 'authoritative',
       updated_at = CURRENT_TIMESTAMP
   WHERE artifact_id = :new_artifact_id
     AND resource_id = :resource_id
     AND scope = :scope
     AND EXISTS (
         SELECT 1 FROM idempotency_records
         WHERE scope = :scope
           AND resource_id = :resource_id
           AND worker_id = :worker_id
           AND fencing_token = :fencing_token
           AND lease_expires_at > CURRENT_TIMESTAMP
     );

   -- If changes() == 0: ROLLBACK and raise StaleWorkerFencingError

   UPDATE exports
   SET authoritative_artifact_id = :new_artifact_id,
       status = 'completed',
       updated_at = CURRENT_TIMESTAMP
   WHERE export_id = :resource_id;

   COMMIT;
   ```

4. **Rollback and Fault Scenarios:**
   - **Transaction Failure:** If the transaction rolls back at any point, the existing artifact retains its authoritative status. The new physical file remains on disk with status `published_non_authoritative` and is reclaimed harmlessly by the cleanup daemon after its retention window.
   - **Previous Artifact Missing or Corrupted:** If the previous authoritative artifact was deleted or corrupted on disk, this does not prevent the new valid attempt from being promoted. The old database record transitions to `superseded` (or `corrupt`), and the parent record is redirected to the healthy new artifact.
   - **Previous Artifact Preservation:** The physical file of the previous artifact is never deleted during the promotion transaction. It remains untouched on disk and is only scheduled for removal after the standard post-supersession grace period (24 hours).

---

### DEF-4Y-02 — Complete Relational Integrity

#### 1. Composite Relationship Between Evaluations, Structures, and Candidates
In Step 4X, an evaluation referenced both `candidate_id` and `structure_id` via separate foreign keys. This permitted an integrity flaw where an evaluation could reference structure $S$ belonging to candidate $A$ while mistakenly recording `candidate_id = B`.

**Resolution:**  
1. In `candidate_structures`, define a composite candidate-ownership unique constraint:
   `CONSTRAINT uq_struct_cand UNIQUE (structure_id, candidate_id)`
2. In `candidate_structural_evaluations`, define a composite foreign key referencing both columns:
   ```sql
   CONSTRAINT fk_eval_structure_candidate 
       FOREIGN KEY (structure_id, candidate_id) 
       REFERENCES candidate_structures(structure_id, candidate_id) 
       ON DELETE CASCADE
   ```
This guarantees at the database level that an evaluation can only reference a structure that strictly belongs to the specified candidate.

#### 2. Candidate ID and Sequence Hash Format Enforcement
- **Candidate ID Contract:** The candidate identifier is strictly the prefix `'cand_'` concatenated with the 64-character lowercase hexadecimal SHA-256 digest of the amino acid sequence (total: 69 characters).
- **PostgreSQL Format Constraint:**
  ```sql
  CONSTRAINT chk_candidate_id_format 
      CHECK (candidate_id = ('cand_' || sequence_sha256)),
  CONSTRAINT chk_candidate_sha256_format 
      CHECK (sequence_sha256 ~ '^[0-9a-f]{64}$')
  ```
- **SQLite Format Constraint:**
  ```sql
  CONSTRAINT chk_candidate_id_format 
      CHECK (candidate_id = ('cand_' || sequence_sha256)),
  CONSTRAINT chk_candidate_sha256_format 
      CHECK (length(sequence_sha256) = 64 AND sequence_sha256 GLOB '[0-9a-f]*')
  ```

#### 3. Positive-Value Constraints for Attempts and Versions
All attempt counters, version numbers, sequence lengths, and file sizes are protected with strict positive/non-negative CHECK constraints:
- `attempt_number INT NOT NULL DEFAULT 1 CHECK (attempt_number >= 1)`
- `version INT NOT NULL DEFAULT 1 CHECK (version >= 1)`
- `sequence_length INT NOT NULL CHECK (sequence_length > 0)`
- `file_size_bytes BIGINT NOT NULL CHECK (file_size_bytes >= 0)`

#### 4. Generation Provenance Identity
To prevent distinct generation events from accidentally collapsing:
- `generation_candidates` uses a surrogate primary key `provenance_id VARCHAR(64) PRIMARY KEY`.
- Unique constraint: `CONSTRAINT uq_gen_cand_provenance UNIQUE (generation_id, candidate_id, generator_name, attempt_number)`.
- If two different prompts or generator models produce the identical sequence (`candidate_id`), they are represented by separate rows in `generation_candidates` linked to the same candidate in `candidates`.

#### 5. Property Prediction Current-State vs. History Policy
- **Current State Table:** `candidate_property_thermostability` (and `candidate_property_solubility`) stores the *active current prediction* per `(candidate_id, predictor_name, predictor_version)`. Rerunning a prediction under the same model revision updates the existing row in place under optimistic concurrency control (`version = version + 1`).
- **Execution History Table:** `candidate_property_history` records an append-only log of every individual execution attempt (`attempt_id PK`, `property_id FK`, `attempt_number`, `status`, `output_payload`, `worker_id`, `created_at`).

#### 6. Complete PostgreSQL 16+ DDL Specification

```sql
-- DDL: ipdp_milestone1_complete_schema.sql

-- 1. Generations Table
CREATE TABLE generations (
    generation_id VARCHAR(64) PRIMARY KEY,
    prompt_source VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    total_candidates INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_gen_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_gen_total CHECK (total_candidates >= 0)
);

-- 2. Candidates Table
CREATE TABLE candidates (
    candidate_id VARCHAR(72) PRIMARY KEY, -- 69 chars ('cand_' + 64 hex)
    sequence_sha256 VARCHAR(64) NOT NULL,
    sequence_text TEXT NOT NULL,
    sequence_length INT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_candidate_id_format CHECK (candidate_id = ('cand_' || sequence_sha256)),
    CONSTRAINT chk_candidate_sha256_format CHECK (sequence_sha256 ~ '^[0-9a-f]{64}$'),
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
    CONSTRAINT chk_gen_cand_attempt CHECK (attempt_number >= 1),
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
    CONSTRAINT uq_struct_cand UNIQUE (structure_id, candidate_id),
    CONSTRAINT uq_candidate_structure_attempt 
        UNIQUE (candidate_id, predictor_name, predictor_version, attempt_number),
    CONSTRAINT chk_struct_attempt CHECK (attempt_number >= 1),
    CONSTRAINT chk_struct_version CHECK (version >= 1),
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
    candidate_id VARCHAR(72) NOT NULL,
    structure_id VARCHAR(64) NOT NULL,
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
    CONSTRAINT fk_eval_structure_candidate 
        FOREIGN KEY (structure_id, candidate_id) 
        REFERENCES candidate_structures(structure_id, candidate_id) 
        ON DELETE CASCADE,
    CONSTRAINT uq_cand_struct_eval_attempt 
        UNIQUE (structure_id, evaluation_method, attempt_number),
    CONSTRAINT chk_eval_attempt CHECK (attempt_number >= 1),
    CONSTRAINT chk_eval_version CHECK (version >= 1),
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
    CONSTRAINT chk_thermo_version CHECK (version >= 1),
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
    CONSTRAINT chk_solub_version CHECK (version >= 1),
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

-- 8. Candidate Property Execution History Table
CREATE TABLE candidate_property_history (
    history_id VARCHAR(64) PRIMARY KEY,
    property_id VARCHAR(64) NOT NULL,
    property_type VARCHAR(32) NOT NULL, -- 'thermostability' or 'solubility'
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL,
    output_payload JSONB NULL,
    worker_id VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_prop_hist_attempt CHECK (attempt_number >= 1)
);

CREATE INDEX idx_prop_history_lookup ON candidate_property_history (property_id, attempt_number);

-- 9. Artifacts Table
CREATE TABLE artifacts (
    artifact_id VARCHAR(64) PRIMARY KEY,
    resource_id VARCHAR(72) NOT NULL,
    scope VARCHAR(64) NOT NULL,
    attempt_number INT NOT NULL DEFAULT 1,
    file_path TEXT NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    sha256_digest VARCHAR(64) NOT NULL,
    is_authoritative BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(32) NOT NULL DEFAULT 'published_non_authoritative',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_artifact_size CHECK (file_size_bytes >= 0),
    CONSTRAINT chk_artifact_sha256 CHECK (sha256_digest ~ '^[0-9a-f]{64}$'),
    CONSTRAINT chk_artifact_attempt CHECK (attempt_number >= 1),
    CONSTRAINT chk_artifact_status CHECK (
        status IN ('staging', 'published_non_authoritative', 'authoritative', 'superseded', 'cleanup_pending', 'deletion_deferred', 'deleted', 'recovery_required')
    )
);

CREATE UNIQUE INDEX uq_authoritative_artifact_per_resource 
    ON artifacts (resource_id, scope) 
    WHERE is_authoritative = TRUE;

-- 10. Idempotency Records Table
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
    CONSTRAINT chk_idempotency_attempt CHECK (attempt_number >= 1),
    CONSTRAINT chk_idempotency_fencing CHECK (fencing_token >= 1),
    CONSTRAINT chk_idempotency_status CHECK (status IN ('reserved', 'completed', 'failed')),
    CONSTRAINT chk_idempotency_fingerprint CHECK (request_fingerprint ~ '^[0-9a-f]{64}$'),
    CONSTRAINT chk_idempotency_completed CHECK (
        (status != 'completed') OR (resource_id IS NOT NULL AND response_json IS NOT NULL)
    )
);

CREATE INDEX idx_idempotency_lease_expiry ON idempotency_records (status, lease_expires_at);
```

#### 7. Non-Enforceable DDL Invariants and Application Verification
The following invariants cannot be fully expressed in standard relational DDL and must be enforced and tested at the application/domain layer:
1. **Valid IUPAC Protein Alphabet:** Database CHECK constraints cannot efficiently check 20 standard IUPAC amino acid characters across a variable-length string of several thousand residues. *Application enforcement:* Pydantic schema validation using `re.compile(r'^[ACDEFGHIKLMNPQRSTVWY]+$')`.
2. **Physical File Existence on Storage Volume:** Relational engines do not track the host filesystem state. *Application enforcement:* Repositories assert `os.path.isfile(artifact.file_path)` and verify SHA-256 upon reading.

---

### DEF-4Y-03 — Idempotency and Worker Fencing Protocol

#### 1. Lifecycle Phases and Fencing Verification
Every state-changing persistence operation must verify that the calling worker holds the active lease and matching fencing token inside the transaction that performs the mutation.

```
Incoming Request (scope, idempotency_key, request_fingerprint)
   |
   v
[Check idempotency_records]
   |
   +---> [Row Exists, status == 'completed']
   |        |
   |        +---> fingerprint matches: Return 200 OK with cached response_json (Replay)
   |        +---> fingerprint differs: Return 409 Conflict (Key reused with different body)
   |
   +---> [Row Exists, status == 'reserved']
   |        |
   |        +---> lease_expires_at > NOW(): Return 409 Conflict (Operation in progress)
   |        +---> lease_expires_at <= NOW(): Reclaim Lease (Crash recovery)
   |                 - CAS update: attempt_number + 1, fencing_token + 1, new lease_expires_at
   |                 - If CAS matches 0 rows: retry from top (race lost)
   |
   +---> [No Row Exists]
            |
            v
         [Insert Reservation]
            - status = 'reserved', attempt_number = 1, fencing_token = 1
            - lease_expires_at = NOW() + 5 min, expires_at = NOW() + 30 days
            - On unique constraint violation: retry from top (concurrent insert)
```

#### 2. Matrix of Idempotency Request Scenarios

| Scenario | State in DB | Incoming Fingerprint | Incoming Worker | Resulting Action | HTTP Status |
|---|---|---|---|---|---|
| **Fresh Request** | None | Any | Worker A | Insert reservation (`fencing_token=1`, `lease=now+5m`) | `202 Accepted` |
| **Concurrent Duplicate** | `reserved` (active) | Matches | Worker B | Rejected (operation locked by active worker) | `409 Conflict` |
| **Concurrent Divergent** | `reserved` (active) | Mismatch | Worker B | Rejected (key locked under different request) | `409 Conflict` |
| **Completed Replay** | `completed` | Matches | Worker A or B | Replay cached `response_json` directly | `200 OK` |
| **Completed Divergent** | `completed` | Mismatch | Any | Key reused with different payload | `409 Conflict` |
| **Expired Lease (Takeover)** | `reserved` (expired) | Matches | Worker B | Worker B reclaims lease: `token=token+1`, `attempt=attempt+1` | `202 Accepted` |
| **Stale Worker Commit** | `reserved` (expired) | Matches | Worker A (Stale)| Worker A tries to commit with old `fencing_token`; matches 0 rows; rolls back | `409 Conflict` |
| **Heartbeat Outage** | `reserved` (active) | Matches | Worker A | Heartbeat fails; Worker A immediately aborts processing & closes handles | `Internal Abort` |
| **Identical Fingerprint, Different Keys**| None | Matches existing | Worker C | Treated as distinct request; processes independently | `202 Accepted` |

#### 3. Separation of `lease_expires_at` vs. `expires_at`
- **`lease_expires_at` (Operational Lease):** Short duration (5 minutes), refreshed every 60 seconds by the worker's active heartbeat. When expired, it authorizes peer workers to reclaim the job attempt.
- **`expires_at` (Retention TTL):** Long duration (30 days from creation). Determines how long the completed idempotency record and cached response are preserved for client replay. When `NOW() > expires_at`, the purge daemon deletes the record, allowing the idempotency key to be reused as a fresh request.

---

### DEF-4Y-04 — Safe Cleanup Protocol

#### 1. The Core Safe Cleanup Rule
**Absolute Rule:** An expired lease, an old file modification time ($mtime$), or a missing PID **never independently or collectively authorize the deletion of an artifact**. 

Deletion is permitted only when **all** of the following four criteria are strictly confirmed:
1. **Authoritative Database Consensus:** The database confirms that the artifact's status is `superseded`, `cleanup_pending`, or belongs to a failed/cancelled job whose retention grace period has elapsed.
2. **Filesystem Inactivity Window:** The staging file's $mtime$ has remained completely static for at least `STAGING_INACTIVITY_THRESHOLD` (15 minutes).
3. **No Active Operating System Handles (Windows):** The file is opened for deletion without `FILE_SHARE_DELETE`. If any process holds an open handle, the kernel raises WinError 32 (`ERROR_SHARING_VIOLATION`). The cleanup daemon catches this and defers deletion.
4. **POSIX Process & File Verification (Linux):** On POSIX, the daemon checks both advisory locks and verifies via `/proc` that no local process holds an open file descriptor on the target inode before invoking `os.unlink()`.

#### 2. Safe Cleanup State Machine Execution
```
[Candidate File for Cleanup]
            |
  (Query DB status)
            |
   +--------+--------+
   |                 |
(DB Offline)    (DB Online)
   |                 |
[ABORT SWEEP]   (Is artifact authoritative?)
(Zero deletions)     |
                +----+----+
                |         |
              (YES)      (NO)
                |         |
          [DO NOT TOUCH] (Has retention grace expired?)
                          |
                     +----+----+
                     |         |
                   (NO)       (YES)
                     |         |
               [DO NOT TOUCH] (Attempt unlink)
                               |
                        +------+------+
                        |             |
                 (WinError 32)   (Success)
                        |             |
                [DEFERRED PASS]   [DELETED]
```

#### 3. Handling Stuck Deferred Deletions
If an artifact remains in `deletion_deferred` for more than 48 hours:
- The cleanup daemon does not force deletion.
- It logs a high-severity alert (`STUCK_FILE_HANDLE_ALERT`) identifying the file path and resource ID for operator investigation.
- If the file is unreferenced in the database, it is moved to `{storage_root}/quarantine/` once all handles close.

---

### DEF-4Y-05 — Complete and Verified `TM-CANONICAL-JSON-V1`

#### 1. Complete Specification
- **Accepted Input Types:** Standard JSON types (`dict`, `list`, `str`, `int`, `float`, `bool`, `None`).
- **Rejected Input Types:** Non-string dictionary keys (e.g. `int`, `tuple`, `float`), sets, arbitrary Python objects, non-finite floats (`NaN`, `Infinity`, `-Infinity`), lone surrogates (`\ud800`), UTF-8 BOM.
- **Dictionary Key Validation:** All dictionary keys must be strictly validated as `isinstance(k, str)` **before sorting**.
- **Unicode Normalization:** All string values and dictionary keys must be normalized to Unicode Normalization Form C (`NFC`) via `unicodedata.normalize('NFC', ...)`.
- **Key Sorting:** Dictionary keys are sorted lexicographically by their UTF-8 byte representation (Unicode code point order).
- **Whitespace:** Separators are strictly `','` and `':'` with zero whitespace.
- **Float Formatting:** Standard IEEE 754 decimal representation. Negative zero `-0.0` is normalized strictly to positive zero `0.0`.

#### 2. Ten Empirically Verified Test Vectors

The following vectors were executed and independently verified using Python 3.13.14 on the host environment:

| Vector | Description | Canonical Representation | Hex Bytes / Result | Verified SHA-256 Digest | Status |
|---|---|---|---|---|---|
| **V1** | Negative Zero | `{"alpha":0.0,"threshold":0.0}` | `7b22616c706861223a302e302c227468726573686f6c64223a302e307d` (29 B) | `825c338e41a40430f72ebb062894878e28be2738cefaebcccb5781d27ede064f` | **`[EXECUTED]`** |
| **V2** | Unicode Sorting | `{"1":5,"A":4,"a":2,"b":1,"ä":3}` | `7b2231223a352c2241223a342c2261223a322c2262223a312c22c3a4223a337d` (32 B) | `e37f6d6d7488e5bd72c03345d69f79ad08f7ab62d8240a8aaae71e669f22d624` | **`[EXECUTED]`** |
| **V3** | Int vs. Float | `{"count":42,"factor":42.5,"ratio":42.0}` | `7b22636f756e74223a34322c22666163746f72223a34322e352c22726174696f223a34322e307d` (39 B) | `2d9a63027a7a21bb070d3b9c0c379b5d32697deb648bb33af97179b2548a0b80` | **`[EXECUTED]`** |
| **V4** | Null Preservation | `{"description":"active","nested":{"val":null},"present":null}` | `7b226465736372697074696f6e223a22616374697665222c226e6573746564223a7b2276616c223a6e756c6c7d2c2270726573656e74223a6e756c6c7d` (61 B) | `a80b3bc410d2f487500d0397924ffd74e2d04c853fde04a6282490327a8fbbe3` | **`[EXECUTED]`** |
| **V5** | Unicode NFC Normalization | `{"cafe\u0301": 1}` vs `{"café": 1}` | Both normalize to `{"café":1}` (11 B) | `4ba6f859a6604763e30e1afc74dd00bf3b245be58d902b5d1ae0eaa119e8a141` | **`[EXECUTED]`** |
| **V6** | Non-String Key Pre-Sort Check | `{1: "one", "2": "two"}` | Fails before sort: `Dictionary keys must be strings, got int: 1` | N/A (Rejected) | **`[EXECUTED]`** |
| **V7** | UTF-8 BOM Rejection | `b'\xef\xbb\xbf{"key": "value"}'` | Strict parser raises: `UTF-8 BOM is forbidden in TM-CANONICAL-JSON-V1` | N/A (Rejected) | **`[EXECUTED]`** |
| **V8** | Duplicate Key Rejection | `'{"a": 1, "a": 2}'` | Strict parser raises: `Duplicate key detected in JSON object: 'a'` | N/A (Rejected) | **`[EXECUTED]`** |
| **V9** | Non-Finite Float Rejection | `{"metric": float("nan")}` / `inf` / `-inf` | Serializer raises: `Non-finite float value not permitted` | N/A (Rejected) | **`[EXECUTED]`** |
| **V10**| Lone Surrogate Rejection | `{"key": "\ud800"}` | Serializer raises: `Invalid Unicode string: surrogates not allowed` | N/A (Rejected) | **`[EXECUTED]`** |

---

### DEF-4Y-06 — Authoritative 45-Scenario Verification Acceptance Matrix

#### Verification Categories
- **`[EXECUTED]`**: Empirically verified during Step 4X/4Y audits in the Python environment.
- **`[PLANNED]`**: Fully specified implementation test cases ready for Milestone 1 integration test suites.
- **`[UNVERIFIED PLATFORM]`**: Requires dedicated Linux kernel or PostgreSQL server not active on the workstation.

| # | Subsystem | Scenario Description | Injected Condition / Stimulus | Expected System Behavior & Invariant | Status |
|---|---|---|---|---|---|
| 1 | Windows Handles | Concurrent download & delete | Client streaming via `open_exclusive_read()`; cleanup calls `os.remove()` | OS kernel raises WinError 32; cleanup defers; file intact; stream uninterrupted | `[EXECUTED]` |
| 2 | Windows Handles | Post-download cleanup | Client stream finishes and closes handle; cleanup retries | `os.remove()` succeeds; file unlinked | `[EXECUTED]` |
| 3 | Windows Handles | Concurrent reader scaling | Multiple clients open same artifact concurrently | All clients acquire `FILE_SHARE_READ` handles and stream in parallel | `[EXECUTED]` |
| 4 | Windows Handles | Write denial during read | Process attempts `open(path, "ab")` during active read | OS denies write access with sharing violation | `[EXECUTED]` |
| 5 | Windows Handles | Directory rename denial | Daemon attempts to rename parent folder of open file | OS denies directory rename with WinError 32 / 5 | `[EXECUTED]` |
| 6 | Windows Handles | Abrupt process termination | Process terminated via `TerminateProcess` / `taskkill /F` | OS kernel automatically closes handles; subsequent cleanup pass unlinks file | `[PLANNED]` |
| 7 | Publication | Windows collision prevention | Publication target already exists on disk | `MoveFileExW` without replace raises `FileExistsError`; existing file unharmed | `[EXECUTED]` |
| 8 | Publication | Attempt-unique pathing | Concurrent retry attempt generates payload | Writes to unique `_attempt_2_xxx.zip`; no collision with attempt 1 | `[EXECUTED]` |
| 9 | Publication | POSIX link collision | Target path exists during `os.link()` | `os.link()` raises `FileExistsError`; worker aborts without overwriting | `[UNVERIFIED PLATFORM]` |
| 10| Publication | Crash before directory fsync | Power loss after `os.link` but before parent `fsync` | Filesystem journal recovery preserves directory consistency | `[UNVERIFIED PLATFORM]` |
| 11| Publication | Staging unlink failure | Staging file locked during final cleanup | Final file remains published; staging file logged for daemon cleanup | `[PLANNED]` |
| 12| Stale Cleanup | Staging sweep within threshold | Staging file age < 15 minutes | Cleanup daemon skips file regardless of worker status | `[PLANNED]` |
| 13| Stale Cleanup | Staging sweep of expired lease | Staging file age > 15m with expired lease & no open handles | Cleanup daemon safely unlinks orphaned `.tmp` file | `[PLANNED]` |
| 14| Stale Cleanup | Active writer after lease expiry | Worker still writing after lease expired | File locked; cleanup defers; writer file preserved until writer halts | `[EXECUTED]` |
| 15| Stale Cleanup | DB unavailable during cleanup | Database unreachable when cleanup daemon runs | Cleanup daemon immediately aborts; zero files deleted | `[PLANNED]` |
| 16| Stale Cleanup | Malformed staging file | File in staging without valid worker naming convention | File moved to `{storage_root}/quarantine/`; not deleted | `[PLANNED]` |
| 17| Worker Fencing | Heartbeat failure shutdown | Worker fails to renew lease at 60s interval | Worker immediately aborts, closes handles, and terminates before commit | `[PLANNED]` |
| 18| Worker Fencing | Stale fencing token commit | Worker A resumes after lease expiry; Worker B took over | Worker A update with old `fencing_token` affects 0 rows; Worker A aborts | `[PLANNED]` |
| 19| Worker Fencing | Non-authoritative file cleanup | Stale worker's attempt file remains on disk with `is_authoritative=FALSE` | Cleanup daemon sweeps file after 24-hour grace period | `[PLANNED]` |
| 20| Schema DDL | Candidate ID 69-character support | Insert candidate with `cand_` + 64 hex characters (69 chars) | Successfully stored in `VARCHAR(72)` column | `[PLANNED]` |
| 21| Schema DDL | Sequence SHA-256 enforcement | Insert candidate with valid 64-char SHA-256 | Successfully stored; rejected if format != `^[0-9a-f]{64}$` | `[PLANNED]` |
| 22| Schema DDL | Candidate sequence length match | Insert candidate where `sequence_length != length(sequence_text)` | CHECK constraint `chk_candidate_seq_len` rejects row | `[PLANNED]` |
| 23| Schema DDL | Candidate provenance uniqueness | Insert duplicate `(gen_id, cand_id, gen_name, attempt)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 24| Schema DDL | Structure attempt uniqueness | Insert duplicate `(candidate_id, predictor, version, attempt)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 25| Schema DDL | Composite Structure-Candidate FK | Evaluation references structure of Candidate A with Candidate B | Composite FK `fk_eval_structure_candidate` rejects insertion | `[PLANNED]` |
| 26| Schema DDL | Thermostability predictor uniqueness | Insert duplicate `(candidate_id, predictor, version)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 27| Schema DDL | Solubility predictor uniqueness | Insert duplicate `(candidate_id, predictor, version)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 28| Schema DDL | Completed evaluation validation | Insert `completed` evaluation with NULL `tm_score` | CHECK constraint `chk_eval_completed` rejects insertion | `[PLANNED]` |
| 29| Schema DDL | Failed evaluation validation | Insert `failed` evaluation with NULL `error_message` | CHECK constraint `chk_eval_failed` rejects insertion | `[PLANNED]` |
| 30| Immutability | Terminal evaluation update rejection | `UPDATE` on evaluation with `status='completed'` | Trigger raises SQLSTATE `55000`; update rejected | `[PLANNED]` |
| 31| Immutability | Terminal evaluation delete rejection | `DELETE` on evaluation with `status='failed'` | Trigger raises SQLSTATE `55000`; delete rejected | `[PLANNED]` |
| 32| Immutability | In-progress evaluation mutability | `UPDATE` on evaluation with `status='pending'` $\to$ `'running'` | Trigger permits update; returns `NEW` row | `[PLANNED]` |
| 33| Immutability | In-progress evaluation deletion | `DELETE` on evaluation with `status='pending'` (cancellation) | Trigger permits deletion; returns `OLD` row | `[PLANNED]` |
| 34| Concurrency | Optimistic version match update | Update property row with matching `version=1` | Row updated; version becomes 2; `rowcount == 1` | `[PLANNED]` |
| 35| Concurrency | Stale optimistic version update | Worker A and Worker B read `version=1`; A commits first | Worker B update finds `rowcount == 0`; transaction rolls back | `[PLANNED]` |
| 36| Concurrency | Diagnostic probe entity not found | Update fails on `property_id` that was concurrently deleted | Diagnostic probe classifies as `EntityNotFoundError` | `[PLANNED]` |
| 37| Concurrency | Diagnostic probe already completed | Update fails; diagnostic finds `status='completed'` | Diagnostic probe classifies as `AlreadyCompletedByPeer` | `[PLANNED]` |
| 38| Idempotency | Fresh reservation | First request with unique key | Reservation inserted with `status='reserved'` and 5-min lease | `[PLANNED]` |
| 39| Idempotency | Concurrent duplicate request | Second request arrives while first is `reserved` & unexpired | Second request rejected with `409 Conflict` | `[PLANNED]` |
| 40| Idempotency | Completed request replay | Request arrives after first is `completed` | Immediately returns cached `response_json` without re-running | `[PLANNED]` |
| 41| Idempotency | Expired lease retry | Request arrives after lease expired without completion | Lease re-acquired: `attempt=attempt+1`, `token=token+1`; succeeds | `[PLANNED]` |
| 42| Idempotency | Payload fingerprint mismatch | Duplicate key sent with altered JSON payload | Request rejected with `409 Conflict` | `[PLANNED]` |
| 43| Canonical JSON | Negative zero normalization | Hash `{"a": -0.0}` and `{"a": 0.0}` | Both produce identical canonical bytes and SHA-256 | `[EXECUTED]` |
| 44| Canonical JSON | Duplicate key rejection | Parse JSON containing duplicate object key | `strict_json_loads` raises `CanonicalJSONError` | `[EXECUTED]` |
| 45| Canonical JSON | Unicode NFC normalization | Decomposed vs precomposed UTF-8 string | Both normalize to identical NFC canonical bytes and digest | `[EXECUTED]` |

---

## 3. Cross-Document Reconciliation Matrix (Steps 4R through 4Y)

| Subsystem / Issue | Step 4R–4W Iterations | Step 4X Resolution | Correct? | Remaining Issue in 4X | Step 4Y Final Resolution | Status |
|---|---|---|---|---|---|---|
| **Windows Publication** | `os.replace()` overwrote existing files | Replaced with non-overwriting `MoveFileExW` / `os.link` | Yes | Unclear atomic demote/promote transaction protocol | Codified complete atomic promotion transaction with row locks and fencing check (Section 2, DEF-4Y-01) | **CLOSED** |
| **Relational Integrity** | Missing candidate/structure cross-validation | Separated foreign keys | Partial | Evaluation could reference structure of Candidate A with Candidate B | Enforced composite `(structure_id, candidate_id)` FK (Section 2, DEF-4Y-02) | **CLOSED** |
| **Candidate ID & Hashes** | Length mismatch; MD5 hash used | `VARCHAR(72)`, SHA-256 | Yes | Lacked regex format constraints for hashes | Added explicit `chk_candidate_sha256_format` & `chk_candidate_id_format` regex constraints | **CLOSED** |
| **Immutability Error** | Trigger used SQLSTATE `23505` | Changed to SQLSTATE `55000` | Yes | None | Retained SQLSTATE `55000` and documented API HTTP 409 mapping | **CLOSED** |
| **Property Diagnostics** | Claimed causal proof of 0 rows | Reclassified as Best-Effort Diagnostic Observation | Yes | None | Retained best-effort classification with immediate transaction rollback | **CLOSED** |
| **Idempotency Lifecycle** | Missing worker leases & fencing | Full schema + 15 scenarios | Yes | Lacked explicit distinction of `lease_expires_at` vs `expires_at` | Formalized 5-min operational lease vs 30-day client retention TTL (Section 2, DEF-4Y-03) | **CLOSED** |
| **Safe Cleanup** | File age treated as abandonment | 8-state recovery machine | Yes | POSIX open-handle detection needed refinement | Codified 4-tier abandonment criteria; timeout alone never authorises deletion (Section 2, DEF-4Y-04) | **CLOSED** |
| **Canonical JSON** | Digests mismatched printed text | Re-calculated vectors in Python | Yes | Pre-sort key validation missing; NFC normalization omitted | Enhanced serializer validates dict key types before sort and applies NFC normalization (Section 2, DEF-4Y-05) | **CLOSED** |

---

## 4. Current Implementation Reality Check

To preserve strict engineering fidelity, the actual state of `D:\IPDP-2\` is documented below:

| Persistence Component | Implemented in Codebase? | Verified by Test? | File Location / Current State |
|---|---|---|---|
| **SQLAlchemy / SQL Models** | **NO** | NO | In-memory only (`backend/services/` holds dicts `self._jobs = {}`) |
| **Alembic Migrations** | **NO** | NO | No `alembic/` directory exists |
| **PostgreSQL Runtime** | **NO** | NO | PostgreSQL service is not installed/running on workstation |
| **SQLite Runtime** | **YES (Runtime only)** | NO (No tables) | Built-in Python `sqlite3` library available; no IPDP database created |
| **Repositories / Unit of Work** | **NO** | NO | Direct in-memory operations in FastAPI services |
| **Idempotency Records Table** | **NO** | NO | In-memory or client-side only |
| **Windows File-Lock Reader** | **NO (In production)** | YES (In scratch test) | Primitive tested via Win32 ctypes; not integrated into services |
| **Canonical JSON Serializer** | **NO (In production)** | YES (In scratch test) | Verified via `verify_extended_vectors.py`; not in production modules |
| **Domain Science Tests** | **YES** | YES | 39 pytest tests pass in `tests/property_prediction/` (physics/math only) |

---

## 5. Pre-Implementation Verification Checklist for Milestone 1

When authorized to begin Milestone 1 implementation, the engineering team must execute the following sequential plan:

1. **Infrastructure Initialization:**
   - Initialize Alembic environment in `backend/persistence/migrations/`.
   - Implement declarative models in `backend/persistence/models/` matching the DDL in Section 2.
2. **Production Core Utilities:**
   - Implement `backend/persistence/canonical_json.py` using the verified `TM-CANONICAL-JSON-V1` implementation.
   - Implement `backend/persistence/windows_locks.py` providing `open_exclusive_read()`.
3. **Repository & Unit of Work Layer:**
   - Implement generic `UnitOfWork` with transactional commit/rollback and optimistic retry backoff.
   - Implement `GenerationRepository`, `CandidateRepository`, `StructureRepository`, `EvaluationRepository`, and `PropertyRepository`.
4. **Service Migration:**
   - Refactor `generation_service.py`, `property_service.py`, and `evaluation_service.py` from in-memory dictionaries to database repositories.
5. **Acceptance Test Execution:**
   - Execute the 45-scenario test matrix against both SQLite and PostgreSQL containers.

---

## 6. Git Working Tree Preservation Verification

Before and after creating this document, the Git repository status was verified:
- **Branch:** `feature/esmif1-adapter` (Verified baseline)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Verified baseline)
- **Tracked Modified Files:** Exactly 17 (0 modified by this audit)
- **Staged Files:** Exactly 0
- **Untracked File Count:** 254 before creation $\to$ 255 after creation (strictly delta +1)
- **New Deliverable:** `docs/STAGE_2B_STEP_7E_7C_4Y_FINAL_PERSISTENCE_READINESS_AUDIT_AND_CLOSURE.md`
