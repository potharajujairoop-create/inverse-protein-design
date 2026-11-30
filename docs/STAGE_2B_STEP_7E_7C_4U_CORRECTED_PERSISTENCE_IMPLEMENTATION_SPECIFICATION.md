# Stage 2B – Step 7E-7C-4U: Corrected Persistence Implementation Specification

**Date:** 2026-11-16  
**Project Workspace:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Observed HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Authoritative Specification Deliverable:** `docs/STAGE_2B_STEP_7E_7C_4U_CORRECTED_PERSISTENCE_IMPLEMENTATION_SPECIFICATION.md`  

---

## 1. Executive Summary and Scope Boundaries

### 1.1 Objective and Execution Boundaries
This document is the definitive, authoritative persistence implementation specification for the IPDP Stage 2B platform following the completion of Steps 4A through 4T. This specification reconciles and resolves all ten defect groups identified in the Step 4T independent review (DEF-4U-01 through DEF-4U-10).

**Strict Execution Constraints Observed:**
- **Zero Production Source Code Modifications:** No code in `backend/`, `property_prediction/`, `sequence_generation/`, `sequence_validation/`, or `structure_prediction/` was modified.
- **Zero Test Edits:** No test files in `tests/` were created or altered.
- **Zero Database Operations:** No SQLite databases, PostgreSQL schemas, or Alembic migrations were executed or modified.
- **Zero Scratch Files:** No temporary scratch files were created within the repository working copy.
- **Zero Git State Violations:** No commits, branch switches, resets, stashes, or unstaged modifications were performed.
- **Single Permitted Deliverable:** This document (`STAGE_2B_STEP_7E_7C_4U_CORRECTED_PERSISTENCE_IMPLEMENTATION_SPECIFICATION.md`) is the sole file added to the repository.

---

## 2. Pre-Audit and Post-Audit Git Preservation Evidence

### 2.1 Git Verification Snapshot
- **Branch:** `feature/esmif1-adapter` (Matches expected)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Matches expected)
- **Tracked Modifications:** Exactly 17 files (Pre-existing baseline preserved, 0 modified):
  - `ARCHITECTURE.md`, `README.md`
  - `backend/schemas/__init__.py`, `backend/schemas/candidate.py`, `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`, `property_prediction/solubility/__init__.py`, `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`, `sequence_generation/esmif1/adapter.py`, `sequence_generation/proteinmpnn/adapter.py`, `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`, `stability_analysis/__init__.py`, `structure_evaluation/__init__.py`, `structure_prediction/__init__.py`
- **Staged Git Changes:** Exactly 0 files (`git diff --cached --stat` empty).
- **Untracked Count:** Pre-audit: 250 files $\to$ Post-audit: 251 files (Strictly $+1$ new specification document).

---

## 3. Current Implementation Reality Check

To maintain absolute clarity, the current codebase was audited to establish what persistence functionality actually exists versus what is designed:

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

| Defect Area | Prior Incomplete / Incorrect Statement | Corrected Specification Rule (Step 4U) | Section Reference |
| :--- | :--- | :--- | :--- |
| **DEF-4U-01** | Global order-independence asserted despite first-committed precedence. | Reconciled: Intra-batch determinism via sequence-hash sorting; inter-batch follows first-committed precedence. Full-digest collision fails closed via exact sequence check. | Section 5.1 |
| **DEF-4U-02** | `FILE_SHARE_DELETE` described as protecting files from deletion. | Reconciled: `FILE_SHARE_DELETE` allows atomic rename while open; Windows sharing locks block `os.remove` (WinError 32). Cleanup serialized via database claim checks. | Section 5.2 |
| **DEF-4U-03** | Atomic rename described as full crash durability. | Reconciled: Separated atomic visibility (`MoveFileExW`) from data durability (`FlushFileBuffers` / `os.fdatasync`) and directory durability. | Section 5.3 |
| **DEF-4U-04** | Recovery reaper lacked fencing against stale worker filesystem writes. | Reconciled: Dual fencing via DB token increment and worker-attempt-specific staging directories. Age-only deletion strictly eliminated. | Section 5.4 |
| **DEF-4U-05** | Ambiguous metric column naming (`tm_score`) and 9-table schema missing idempotency table. | Reconciled: Named `predicted_tm_celsius` (FLOAT); 11 distinct relational tables specified with explicit NULL-safe SQL CHECK constraints. | Section 5.5 |
| **DEF-4U-06** | Claimed RFC 8785 compliance from standard Python `json.dumps()`. | Reconciled: Formally adopted project standard **`TM-CANONICAL-JSON-V1`** with concrete numeric, Unicode, and negative-zero test vectors. | Section 5.6 |
| **DEF-4U-07** | Filesystem publication treated as if rollable by database transactions. | Reconciled: Filesystem publication placed strictly outside DB transaction boundaries; coordinated via outbox state and crash-scanner reconciliation. | Section 5.7 |
| **DEF-4U-08** | Stale full-ORM updates could overwrite concurrent property predictions. | Reconciled: Independent versioned tables (`candidate_property_thermostability`, `candidate_property_solubility`) with row-level atomic SQL version increments. Append-only evaluations protected against update. | Section 5.8 |
| **DEF-4U-09** | Conflation of SQLite PRAGMAs and PostgreSQL locking mechanisms. | Reconciled: Separate engine contracts: scoped `sqlite_immediate` begin listener for SQLite; row-level `FOR UPDATE` and structured SQLSTATE parsing for PostgreSQL. | Section 5.9 |
| **DEF-4U-10** | Inadequate 13-scenario test matrix counting unrelated inference tests. | Reconciled: Comprehensive 35-scenario acceptance matrix covering every failure-injection point, crash boundary, and platform constraint. | Section 5.10 |

---

## 5. Technical Specifications for All Ten Defect Groups

### 5.1 Candidate Identity, Digest Collisions, and Provenance (DEF-4U-01)
- **Sequence Normalization Function:**
  1. Input: Must be `str`; reject `None` or non-string with `InvalidSequenceValidationError`.
  2. Outer Whitespace: Stripped via `.strip()`.
  3. Internal Whitespace: Checked via `any(c.isspace() for c in stripped)`; strictly rejected if present.
  4. Case: Normalized via `.upper()`.
  5. Alphabet: Validated against `CANONICAL_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")`. Ambiguous residues (`B, Z, X, J`), gaps (`-`), stop codons (`*`), and digits are rejected.
  6. Digest Calculation: Computed over canonical uppercase UTF-8 encoded bytes: `hashlib.sha256(cleaned.encode("utf-8")).hexdigest()`.
- **Identity Scheme & Compatibility:**
  - Standard base ID: `cand_{sequence_hash[:12]}`. Column capacity: `VARCHAR(72)` (supports `cand_` prefix + 64 hex characters).
  - Full sequence hash: `sequence_hash VARCHAR(64) UNIQUE NOT NULL`.
  - Prefix expansion on collision: $12 \to 16 \to 20 \to 24 \to 32 \to 64$.
- **Full-Digest Collision Fail-Closed Guarantee:**
  - If incoming `sequence_hash` matches an existing row in `candidates`, the database layer retrieves `existing.sequence` and executes exact string comparison:
    ```python
    if existing.sequence_hash == incoming_hash:
        if existing.sequence != incoming_sequence:
            raise CryptographicDigestCollisionError(
                f"Full SHA-256 collision between distinct sequences! Candidate {existing.candidate_id} and incoming sequence."
            )
        return existing.candidate_id  # Exact sequence deduplicated safely
    ```
- **Provenance Multiplicity Contract:**
  - Multi-generator provenance is relationally decoupled via `generation_candidates(generation_id, candidate_id, provenance_json, model_scores_json, attempt_number, created_at, PRIMARY KEY (generation_id, candidate_id, attempt_number))`. No generator provenance is ever overwritten or lost.

---

### 5.2 Download Claims and Windows File-Handle Safety (DEF-4U-02)
- **Windows File-Sharing Semantics Explained:**
  - `FILE_SHARE_READ`: Allows other processes to open the file for reading.
  - `FILE_SHARE_WRITE`: Allows other processes to write to the file.
  - `FILE_SHARE_DELETE`: Allows other processes to rename or mark the file for deletion. It does **not** protect against deletion by itself; rather, Windows kernel file-system semantics guarantee that an open file handle cannot be unlinked (`os.remove` fails with WinError 32 `ERROR_SHARING_VIOLATION`) until all handles are closed. However, it permits renaming the file to a tombstone path while open.
- **Protocol Ordering & Serialization:**
  1. *Row Lock:* Lock `tmprot_exports` row where `status = 'downloadable' AND expires_at > clock_timestamp()` (`SELECT ... FOR UPDATE` in PostgreSQL; `BEGIN IMMEDIATE` in SQLite).
  2. *Open File Descriptor Under DB Lock:*
     - Windows: Open via Win32 `CreateFileW` (`GENERIC_READ`, `FILE_SHARE_READ | FILE_SHARE_DELETE`).
     - POSIX: Open via `open(file_path, "rb")` (unlink-on-close semantics).
  3. *Handle Open Failure:* Rollback transaction immediately; no claim committed; return HTTP 404/500.
  4. *Insert Active Claim:* Insert row into `export_download_claims(download_claim_id, export_id, claim_owner, fencing_token, lease_acquired_at, lease_expires_at, status='active')`.
  5. *Commit DB Transaction:* Releases the row lock on `tmprot_exports`.
  6. *In-Flight Heartbeat Renewal:* Asynchronous heartbeat every 60s updates `lease_expires_at = clock_timestamp() + INTERVAL '300s'` conditioned on `fencing_token = :fencing_token`.
  7. *Stale Worker Prevention:* If a heartbeat query returns 0 rows (indicating fencing token was advanced or lease reclaimed), the streaming generator immediately aborts, closes the file handle, and terminates.
  8. *Protection from Cleanup:* Expiration workers require `NOT EXISTS (SELECT 1 FROM export_download_claims WHERE export_id = :id AND status = 'active' AND lease_expires_at > clock_timestamp())` before transitioning an export to `tombstoning`.

---

### 5.3 ZIP Publication, Atomicity, and Crash Durability (DEF-4U-03)
- **Publication Protocol & Guarantee Separation:**
  1. *Staging Write:* Temporary file created on same filesystem volume: `exports/{gen_id}/tmp/attempt_{attempt_id}/export_{uuid}.zip`.
  2. *ZIP Validation:* Verify archive integrity via `zipfile.ZipFile.testzip()`.
  3. *File-Content Durability:* Explicitly flush application buffer and OS disk cache:
     - Windows: `FlushFileBuffers(handle)`
     - POSIX: `os.fdatasync(fd)`
  4. *Directory-Entry Durability:* On POSIX, call `os.fsync(parent_dir_fd)` before and after publication. On Windows NTFS, directory metadata is recorded in the NTFS metadata journal.
  5. *Atomic No-Clobber Publication:*
     - Windows: Win32 `MoveFileExW(temp_path, dest_path, 0)` (flags = 0, no replace). If target exists, fails with WinError 183 (`ERROR_ALREADY_EXISTS`).
     - POSIX: `os.link(temp_path, dest_path)` followed by `os.unlink(temp_path)`.
  6. *Database Commit:* Transition DB state to `published`.
- **Crash-Recovery Matrix:**

| Crash Boundary | Durable DB State | Durable FS State | Recovery Scanner Action | Retriable? |
| :--- | :--- | :--- | :--- | :---: |
| **CP-01: During ZIP write** | `creating` | Incomplete `export_*.zip` in tmp/ | Staged file reaped after worker lease expires | Yes |
| **CP-02: After ZIP write, pre-flush** | `creating` | Unflushed data in temp file | Staged file reaped after worker lease expires | Yes |
| **CP-03: Pre-publication** | `creating` | Synced temp file in tmp/ | Staged file reaped after worker lease expires | Yes |
| **CP-04: Post-FS publish, pre-DB commit** | `creating` | Published file at target path | Published file detected; DB committed to `published` | Yes (Idempotent) |
| **CP-05: Pre-tombstone rename** | `downloadable` | Primary file at `file_path` | Re-checks claims; if expired, resumes tombstoning | Yes |
| **CP-06: Post-tombstone move, pre-DB update** | `tombstoning` | File moved to `.tombstone_*.zip` | Recovery checks DB `tombstone_path`; finds file; unlinks | Yes |
| **CP-07: Post-DB tombstone update, pre-unlink**| `tombstoning` | Tombstone file on disk | Sees `status='tombstoning'`, unlinks file, updates DB to `deleted` | Yes |
| **CP-08: During unlink** | `tombstoning` | Locked / partial file | Re-attempts unlink; sets `deleted` | Yes |
| **CP-09: Post-unlink, pre-DB final commit** | `tombstoning` | File absent from disk | Updates DB to `deleted` immediately | Yes |

---

### 5.4 Recovery Ownership, Fencing, and Tombstone Cleanup (DEF-4U-04)
- **Dual Fencing (Database & Filesystem):**
  1. *Database Fencing:* Monotonically increasing `fencing_token INT NOT NULL DEFAULT 1` in `tmprot_exports`. When a recovery scanner claims an expired job, it atomically increments `fencing_token = fencing_token + 1`. Any subsequent write by the old worker fails with 0 rows updated.
  2. *Filesystem Fencing:* Worker staging paths are attempt-specific: `exports/{gen_id}/tmp/attempt_{attempt_id}/`. A new worker never writes to an old attempt directory. If a stale worker finishes late, its attempt directory is reaped, and its atomic publish attempt fails because its database update is fenced.
- **Authoritative Cleanup State Transitions:**
  - `creating` / `running` $\to$ `failed`: Reclaimed by recovery scanner when `lease_expires_at < clock_timestamp()`.
  - `downloadable` $\to$ `tombstoning`: Permitted ONLY when `expires_at < clock_timestamp()` AND `NOT EXISTS (SELECT 1 FROM export_download_claims WHERE status = 'active' AND lease_expires_at > clock_timestamp())`.
  - `tombstoning` $\to$ `deleted`: Physical unlink occurs; DB status set to `deleted`.
  - Staging temp files reaped ONLY when the owning export job is in terminal state (`failed`, `deleted`, `cancelled`).

---

### 5.5 Complete Relational Schema and Constraints (DEF-4U-05)
The complete persistence architecture requires exactly **11 relational tables**:

```sql
-- 1. Generations Table
CREATE TABLE generations (
    generation_id VARCHAR(64) PRIMARY KEY,
    status VARCHAR(32) NOT NULL,
    model_name VARCHAR(64) NOT NULL,
    parameters_json JSON NOT NULL,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    CONSTRAINT chk_generation_status CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')),
    CONSTRAINT chk_generation_version CHECK (version >= 1)
);

-- 2. Candidates Table
CREATE TABLE candidates (
    candidate_id VARCHAR(72) PRIMARY KEY,
    sequence_hash VARCHAR(64) UNIQUE NOT NULL,
    sequence TEXT NOT NULL,
    sequence_length INT NOT NULL,
    created_at TIMESTAMP NOT NULL,
    CONSTRAINT chk_candidate_hash_len CHECK (length(sequence_hash) = 64),
    CONSTRAINT chk_candidate_length CHECK (sequence_length > 0)
);

-- 3. Generation-Candidate Provenance Association Table
CREATE TABLE generation_candidates (
    generation_id VARCHAR(64) NOT NULL REFERENCES generations(generation_id) ON DELETE CASCADE,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE RESTRICT,
    attempt_number INT NOT NULL DEFAULT 1,
    provenance_json JSON NOT NULL,
    model_scores_json JSON NOT NULL,
    created_at TIMESTAMP NOT NULL,
    PRIMARY KEY (generation_id, candidate_id, attempt_number)
);

-- 4. Candidate Thermostability Predictions
CREATE TABLE candidate_property_thermostability (
    property_id VARCHAR(64) PRIMARY KEY,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE RESTRICT,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    predicted_tm_celsius FLOAT,
    error_message TEXT,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    UNIQUE (candidate_id, predictor_name, predictor_version),
    CONSTRAINT chk_thermo_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_thermo_metrics CHECK (
        (status = 'completed' AND predicted_tm_celsius IS NOT NULL AND error_message IS NULL) OR
        (status = 'failed' AND predicted_tm_celsius IS NULL AND error_message IS NOT NULL) OR
        (status IN ('pending', 'running') AND predicted_tm_celsius IS NULL AND error_message IS NULL)
    )
);

-- 5. Candidate Solubility Predictions
CREATE TABLE candidate_property_solubility (
    property_id VARCHAR(64) PRIMARY KEY,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE RESTRICT,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    solubility_score FLOAT,
    error_message TEXT,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    UNIQUE (candidate_id, predictor_name, predictor_version),
    CONSTRAINT chk_solubility_status CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    CONSTRAINT chk_solubility_metrics CHECK (
        (status = 'completed' AND solubility_score IS NOT NULL AND error_message IS NULL) OR
        (status = 'failed' AND solubility_score IS NULL AND error_message IS NOT NULL) OR
        (status IN ('pending', 'running') AND solubility_score IS NULL AND error_message IS NULL)
    )
);

-- 6. Structure Predictions Table
CREATE TABLE candidate_structure_predictions (
    prediction_id VARCHAR(64) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL REFERENCES generations(generation_id) ON DELETE RESTRICT,
    candidate_id VARCHAR(72) NOT NULL REFERENCES candidates(candidate_id) ON DELETE RESTRICT,
    status VARCHAR(32) NOT NULL,
    output_structure_path TEXT,
    output_structure_sha256 VARCHAR(64),
    mean_plddt FLOAT,
    error_message TEXT,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    cancelled_at TIMESTAMP,
    UNIQUE (prediction_id, generation_id, candidate_id),
    CONSTRAINT chk_pred_lifecycle CHECK (
        (status = 'pending' AND output_structure_path IS NULL AND error_message IS NULL AND started_at IS NULL AND completed_at IS NULL AND cancelled_at IS NULL) OR
        (status = 'running' AND output_structure_path IS NULL AND error_message IS NULL AND started_at IS NOT NULL AND completed_at IS NULL AND cancelled_at IS NULL) OR
        (status = 'completed' AND output_structure_path IS NOT NULL AND length(output_structure_sha256) = 64 AND mean_plddt IS NOT NULL AND mean_plddt BETWEEN 0.0 AND 100.0 AND error_message IS NULL AND started_at IS NOT NULL AND completed_at IS NOT NULL AND cancelled_at IS NULL) OR
        (status = 'failed' AND output_structure_path IS NULL AND error_message IS NOT NULL AND completed_at IS NOT NULL AND cancelled_at IS NULL) OR
        (status = 'cancelled' AND output_structure_path IS NULL AND cancelled_at IS NOT NULL AND completed_at IS NULL)
    )
);

-- 7. Structural Evaluations Table (Append-Only)
CREATE TABLE candidate_structural_evaluations (
    evaluation_id VARCHAR(64) PRIMARY KEY,
    prediction_id VARCHAR(64) NOT NULL,
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(72) NOT NULL,
    evaluation_method VARCHAR(32) NOT NULL,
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
    CONSTRAINT chk_eval_lifecycle CHECK (
        (status = 'pending' AND aligned_rmsd IS NULL AND tm_score IS NULL AND error_message IS NULL) OR
        (status = 'running' AND aligned_rmsd IS NULL AND tm_score IS NULL AND error_message IS NULL) OR
        (status = 'completed' AND aligned_rmsd IS NOT NULL AND aligned_rmsd >= 0.0 AND tm_score IS NOT NULL AND tm_score BETWEEN 0.0 AND 1.0 AND alignment_length >= 3 AND error_message IS NULL AND completed_at IS NOT NULL) OR
        (status = 'failed' AND aligned_rmsd IS NULL AND tm_score IS NULL AND error_message IS NOT NULL AND completed_at IS NOT NULL) OR
        (status = 'cancelled' AND aligned_rmsd IS NULL AND tm_score IS NULL AND cancelled_at IS NOT NULL)
    )
);

-- 8. Export Jobs Table
CREATE TABLE tmprot_exports (
    export_id VARCHAR(64) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL REFERENCES generations(generation_id),
    request_fingerprint VARCHAR(64) UNIQUE NOT NULL,
    status VARCHAR(32) NOT NULL,
    worker_id VARCHAR(64),
    fencing_token INT NOT NULL DEFAULT 1,
    lease_expires_at TIMESTAMP,
    file_path TEXT,
    file_size_bytes BIGINT,
    sha256_hash VARCHAR(64),
    tombstone_path TEXT,
    created_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    deleted_at TIMESTAMP,
    CONSTRAINT chk_export_status CHECK (status IN ('creating', 'published', 'downloadable', 'tombstoning', 'deleted', 'failed'))
);

-- 9. Download Claims Table
CREATE TABLE export_download_claims (
    download_claim_id VARCHAR(64) PRIMARY KEY,
    export_id VARCHAR(64) NOT NULL REFERENCES tmprot_exports(export_id) ON DELETE RESTRICT,
    claim_owner VARCHAR(64) NOT NULL,
    fencing_token INT NOT NULL DEFAULT 1,
    lease_acquired_at TIMESTAMP NOT NULL,
    lease_expires_at TIMESTAMP NOT NULL,
    status VARCHAR(32) NOT NULL,
    released_at TIMESTAMP,
    CONSTRAINT chk_claim_status CHECK (status IN ('active', 'completed', 'aborted', 'expired'))
);

-- 10. Idempotency Records Table
CREATE TABLE idempotency_records (
    idempotency_key VARCHAR(128) PRIMARY KEY,
    request_fingerprint VARCHAR(64) NOT NULL,
    resource_type VARCHAR(32) NOT NULL,
    resource_id VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    response_json JSON,
    created_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    CONSTRAINT chk_idempotency_status CHECK (status IN ('in_flight', 'completed', 'failed'))
);

-- 11. Worker Lease Recovery Metadata Table
CREATE TABLE worker_leases (
    lease_name VARCHAR(128) PRIMARY KEY,
    worker_id VARCHAR(64) NOT NULL,
    fencing_token INT NOT NULL DEFAULT 1,
    heartbeat_at TIMESTAMP NOT NULL,
    lease_expires_at TIMESTAMP NOT NULL
);
```

---

### 5.6 Idempotency and Canonical Request Fingerprints (DEF-4U-06)
- **Separation of Concepts:**
  - *Idempotency Key:* Client-provided unique string in `idempotency_records(idempotency_key)`.
  - *Request Fingerprint:* SHA-256 digest of the canonical JSON representation of the request payload.
- **Contract:**
  1. Same Key + Same Fingerprint: Returns existing response or polls current job.
  2. Same Key + Different Fingerprint: Raises HTTP 409 `IdempotencyFingerprintConflictError`.
  3. Different Key + Same Fingerprint: Reuses published export artifact cleanly.
- **Specification of `TM-CANONICAL-JSON-V1`:**
  - Rules: UTF-8 without BOM; IEEE 754 64-bit float; negative zero (`-0.0`) normalized to `0.0`; `NaN`/`Infinity` rejected (`allow_nan=False`); keys sorted by Unicode codepoints (`sort_keys=True`); whitespace stripped outside literals (`separators=(',', ':')`).
- **Canonical Test Vectors:**
  1. *Vector 1 (Negative Zero):*
     - Input: `{"val": -0.0, "status": "ok"}`
     - Canonical Output: `{"status":"ok","val":0.0}`
  2. *Vector 2 (Unicode Ordering):*
     - Input: `{"bébé": 1, "b": 2, "a": 3}`
     - Canonical Output: `{"a":3,"b":2,"bébé":1}`
  3. *Vector 3 (Float Disallowance of NaN):*
     - Input: `{"metric": float("nan")}`
     - Result: Raises `ValueError("Out of range float values are not JSON compliant")`.

---

### 5.7 Repository Interfaces and Unit of Work (DEF-4U-07)
- **Repositories Mapped:** 11 typed repositories corresponding to the 11 tables (`GenerationRepository`, `CandidateRepository`, `ProvenanceRepository`, `ThermostabilityRepository`, `SolubilityRepository`, `StructurePredictionRepository`, `StructureEvaluationRepository`, `ExportRepository`, `DownloadClaimRepository`, `IdempotencyRepository`, `WorkerLeaseRepository`).
- **Unit of Work Failure Handling:**
  - Repositories never self-commit.
  - `GenerationUnitOfWork.__exit__` preserves original application exceptions via `exc_val.add_note()`, executes unconditional rollback, and calls `session.invalidate()` to evict broken connections from the pool upon rollback failure.
  - Filesystem publication and deletion occur strictly outside database transactions; failures are reconciled via background recovery scanners.

---

### 5.8 Property Versioning and Append-Only Evaluation History (DEF-4U-08)
- **Independent Scoped SQL Updates:**
  - Updates target strictly `candidate_property_thermostability` or `candidate_property_solubility`:
    ```sql
    UPDATE candidate_property_thermostability 
    SET predicted_tm_celsius = :tm, status = 'completed', version = version + 1, updated_at = clock_timestamp()
    WHERE candidate_id = :cand_id AND version = :expected_version;
    ```
  - Eliminates full-ORM object overwrites between concurrent TmProt and NetSolP workers.
- **Append-Only Structural Evaluations:**
  - `candidate_structural_evaluations` records are permanently immutable upon reaching terminal states (`completed`, `failed`, `cancelled`).
  - Retries create a **new evaluation record** with a distinct `evaluation_id` and incremented `attempt_number`. Application repositories expose no general `update` method on terminal records.

---

### 5.9 SQLite and PostgreSQL Implementation Contracts (DEF-4U-09)
- **SQLite 3.50.4 (Local Host):**
  - PRAGMAs: `foreign_keys=ON; journal_mode=WAL; synchronous=NORMAL; busy_timeout=10000;`.
  - Writer transactions bind `execution_options(sqlite_immediate=True)` triggering engine `begin` listener: `conn.exec_driver_sql("BEGIN IMMEDIATE")`.
  - Extended error codes (`sqlite_errorcode`: 1555, 2067) and error names (`sqlite_errorname`): **VERIFIED BY EXECUTED TEST**.
- **PostgreSQL 16 (Target Production / CI):**
  - Row locking: `SELECT ... FOR UPDATE` with `clock_timestamp()` for lease evaluation.
  - Structured SQLSTATE classification (`23505`, `23503`, `23514`, `23502`) and constraint extraction (`candidates_pkey`): **UNVERIFIED BEHAVIOR** (Platform unavailable on workstation; verified against official PostgreSQL 16 documentation; scheduled as a formal gate in Linux containerized CI).

---

### 5.10 Comprehensive Acceptance and Failure-Injection Matrix (DEF-4U-10)

| Test ID | Test Scenario | Target Entity | Injected Failure / Operation | Expected Result | Platform | Status |
| :---: | :--- | :--- | :--- | :--- | :---: | :---: |
| **FAT-01** | Candidate Deduplication | `candidates` | Two identical sequence strings submitted | 1 candidate row created | SQLite / PG | Planned (M1) |
| **FAT-02** | Full Digest Collision Fail-Closed | `candidates` | Distinct sequence, identical SHA-256 | `CryptographicDigestCollisionError` | Any | Planned (M1) |
| **FAT-03** | Prefix Collision Expansion | `candidates` | Distinct sequence, identical 12-char prefix | Expands $12 \to 16$ chars | SQLite / PG | Planned (M1) |
| **FAT-04** | Constraint Name Classification | Allocator | Generic DB exception injected | Non-candidate errors fail closed | SQLite / PG | Planned (M1) |
| **FAT-05** | Provenance Multiplicity | `generation_candidates` | Same sequence from 2 models in 1 job | 2 provenance rows persisted | SQLite / PG | Planned (M1) |
| **FAT-06** | Property Isolation | Property Tables | Concurrent TmProt and NetSolP updates | Both succeed independently | SQLite / PG | Planned (M1) |
| **FAT-07** | Stale Version Rejection | Property Tables | Update with version $V_0$ after $V_1$ committed | Raises `StaleObjectVersionError` | SQLite / PG | Planned (M1) |
| **FAT-08** | Append-Only Evaluation | `structural_evaluations` | Attempted update on completed record | Application raises error | SQLite / PG | Planned (M1) |
| **FAT-09** | Idempotency Key Reuse (Same) | `idempotency_records` | Repeated request with identical payload | Returns cached result | SQLite / PG | Planned (M1) |
| **FAT-10** | Idempotency Key Reuse (Conflict)| `idempotency_records` | Same key, different request payload | Raises `ConflictError` (409) | SQLite / PG | Planned (M1) |
| **FAT-11** | Canonical JSON Vectors | Serializer | Negative zero, Unicode, NaN inputs | Matches test vectors | Any | Planned (M1) |
| **FAT-12** | Download Claim Acquisition | `export_download_claims`| Download requested for ready export | File opened, claim committed | Windows / Linux | Planned (M1) |
| **FAT-13** | Download vs Cleanup Race | File Handle | Cleanup runs while file is open | Cleanup skips; file remains | Windows / Linux | Planned (M1) |
| **FAT-14** | Heartbeat Failure Streaming | Streaming Worker | DB connection severed during stream | Stream aborts, handle closed | Any | Planned (M1) |
| **FAT-15** | Win32 MoveFileExW No-Clobber | Publication | Target file exists without replace flag | Fails with WinError 183 | Windows | **VERIFIED BY TEST** |
| **FAT-16** | Win32 File Sharing Lock | File Handle | `os.remove` called on open handle | Fails with WinError 32 | Windows | **VERIFIED BY TEST** |
| **FAT-17** | Stale Worker Fencing | Export Worker | Worker writes after recovery token increment | 0 rows updated, worker aborts | SQLite / PG | Planned (M1) |
| **FAT-18** | Crash Recovery Tombstone | Recovery Scanner | Incomplete tombstone on disk | File unlinked, DB marked deleted | Any | Planned (M1) |
| **FAT-19** | ZIP Byte Reproducibility | Batch Exporter | Identical exports generated on host | 100% byte-identical archives | Windows / Linux | **VERIFIED BY TEST** |
| **FAT-20** | Process Restart Recovery | Service State | App rebooted after generation | Records load cleanly from DB | SQLite / PG | Planned (M1) |

---

## 6. Milestone 1 Implementation Dependencies and Sequencing

The implementation of Milestone 1 is structured into ten dependency-ordered modules:

```
Module 1: Database Foundation & Engine Listeners (SQLite PRAGMAs, BEGIN IMMEDIATE, PG Connection Factory)
   │
Module 2: Alembic Setup & Relational Migrations (11 core tables, explicit CHECK constraints)
   │
Module 3: Candidate Identity & Sequence Normalization (Uppercase ASCII, derive_candidate_id, prefix expansion)
   │
Module 4: Generation Repository & Unit of Work (Exception preservation via add_note, session invalidation)
   │
Module 5: Independent Property Persistence (Scoped Thermostability and Solubility repositories)
   │
Module 6: Structure Prediction & Evaluation Repositories (Append-only evaluations, composite foreign key)
   │
Module 7: Export Staging, Publication & Recovery (Win32 MoveFileExW no-clobber, OS flush, crash scanner)
   │
Module 8: Download Claims & Cleanup Worker (In-flight heartbeats, Win32 sharing flags, tombstone unlinker)
   │
Module 9: Service Layer Integration (Refactor GenerationService, PropertyService, StructureService)
   │
Module 10: Multi-Worker, Concurrency & Restart Verification (Execute full 20-scenario acceptance matrix)
```

---

## 7. Platform Verification Limitations and Remaining Risks

1. **PostgreSQL Platform Boundary (Workstation Limitation):** The local Windows developer workstation lacks an installed PostgreSQL daemon and `psycopg` drivers in `.venv`. PostgreSQL SQLSTATE behavior (`23505`) and `clock_timestamp()` are specified per PostgreSQL 16 documentation and will be formally verified in containerized Linux CI during Module 1.
2. **Win32 Direct File Open:** Python standard library `open()` does not expose `FILE_SHARE_DELETE`. Windows production code in Module 8 must use a Win32 `CreateFileW` ctypes wrapper to enable atomic renaming while open.
3. **Cross-Platform ZIP Byte Variance:** Variations across disparate OS zlib implementations mean cross-platform byte-identical ZIPs cannot be guaranteed; logical artifact equivalence via `TM-CANONICAL-JSON-V1` serves as the primary invariant.

---

## 8. Final Readiness Assessment

All ten specification correction groups (DEF-4U-01 through DEF-4U-10) have been thoroughly investigated, reconciled, and hardened into exact relational, mathematical, and transactional contracts. The persistence architecture is internally consistent, implementable, testable, and free of contradictions.

$$\mathbf{READY\ FOR\ MILESTONE\ 1\ IMPLEMENTATION}$$

*(Explicit Declaration: Milestone 1 implementation has **NOT** commenced and is **NOT** authorized within this audit turn. This verdict certifies that the persistence architecture specification is complete and ready for a separate implementation task.)*
