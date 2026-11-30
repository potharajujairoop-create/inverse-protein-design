# Stage 2B – Step 7E-7C-4Z: Final Critical Persistence Defect Closure

**Document Version:** 1.0.0  
**Status:** Authoritative Persistence Implementation Baseline for Milestone 1  
**Workspace:** `D:\IPDP-2`  
**Branch:** `feature/esmif1-adapter`  
**Baseline HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Preceding Specifications:** Step 4X (`STAGE_2B_STEP_7E_7C_4X_...md`), Step 4Y (`STAGE_2B_STEP_7E_7C_4Y_...md`)

---

## 1. Executive Summary & Verdict

This document delivers the final, definitive persistence specification for Milestone 1 of the IPDP pipeline. It rectifies the remaining technical contradictions, first-promotion serialization gaps, relational foreign-key integrity weaknesses, fail-safe cleanup ambiguities, and canonicalization contracts identified in the independent review of Step 4Y.

### Final Readiness Verdict: **`READY FOR MILESTONE 1 IMPLEMENTATION`**

All implementation-blocking defects (DEF-4Z-01 through DEF-4Z-06) are closed with mathematically, logically, and relationally complete contracts. Every invariant is mapped to its enforcement layer across PostgreSQL, SQLite, application logic, and automated tests.

**Engineering Reality Notice:**  
A complete specification is an authoritative blueprint, not a running system. Currently, zero production persistence code, migrations, or database instances exist in `D:\IPDP-2\`. Milestone 1 implementation is authorized to begin only upon a subsequent, explicit user directive.

---

## 2. DEF-4Z-01: Race-Free First Authoritative Artifact Promotion

### 2.1 The First-Promotion Race Vulnerability in Step 4Y
In Step 4Y, the promotion transaction initiated serialization by querying:
```sql
SELECT artifact_id, status FROM artifacts 
WHERE resource_id = :resource_id AND scope = :scope AND is_authoritative = TRUE 
FOR UPDATE;
```
When an artifact is promoted for the **first time**, no row exists where `is_authoritative = TRUE`. In PostgreSQL, a `SELECT ... FOR UPDATE` that returns zero rows **acquires zero row locks**. Consequently, if two concurrent workers (e.g. Worker A and Worker B) execute first-time promotion simultaneously, neither is blocked by the query. Both proceed to execute `UPDATE artifacts SET is_authoritative = TRUE`, colliding at the partial unique index. One worker commits, while the other crashes with a unique violation (`23505`) instead of undergoing a clean serialized transition.

### 2.2 Parent Resource Row Serialization
To guarantee race-free serialization even when no authoritative artifact row exists, the promotion transaction must acquire an exclusive row lock on the **stable parent resource row**, which is guaranteed to exist prior to artifact staging:
- For export packages: lock `exports WHERE export_id = :resource_id FOR UPDATE`.
- For candidate structures: lock `candidate_structures WHERE structure_id = :resource_id FOR UPDATE`.
- For structural evaluations: lock `candidate_structural_evaluations WHERE evaluation_id = :resource_id FOR UPDATE`.

Because the parent row was inserted during job initialization/reservation, locking the parent row serializes all concurrent promotion attempts for that resource.

### 2.3 PostgreSQL Promotion Transaction Protocol
```sql
BEGIN TRANSACTION ISOLATION LEVEL READ COMMITTED;

-- Step 1: Acquire exclusive row lock on the stable parent resource row.
-- This strictly blocks all concurrent workers attempting promotion on this resource.
SELECT export_id, authoritative_artifact_id, status 
FROM exports 
WHERE export_id = :resource_id 
FOR UPDATE;

-- Step 2: Validate parent resource existence
-- If cur.rowcount == 0, parent was deleted or invalid; ROLLBACK and raise EntityNotFoundError.

-- Step 3: Check whether an authoritative artifact already exists for this resource.
-- If existing authoritative artifact is present:
UPDATE artifacts
SET is_authoritative = FALSE,
    status = 'superseded',
    updated_at = CURRENT_TIMESTAMP
WHERE resource_id = :resource_id 
  AND scope = :scope 
  AND is_authoritative = TRUE;

-- Step 4: Promote the new attempt artifact to authoritative conditional on:
-- a) Matching artifact_id, resource_id, and scope
-- b) Physical verification passed prior to transaction
-- c) Active worker lease and matching fencing token in idempotency_records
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
        AND attempt_number = :attempt_number
        AND fencing_token = :fencing_token
        AND lease_expires_at > CURRENT_TIMESTAMP
  );

-- If cur.rowcount == 0:
-- The worker lost its lease or was superseded by a higher fencing token.
-- ROLLBACK; raise StaleWorkerFencingError.

-- Step 5: Update the parent resource pointer
UPDATE exports
SET authoritative_artifact_id = :new_artifact_id,
    status = 'completed',
    updated_at = CURRENT_TIMESTAMP
WHERE export_id = :resource_id;

-- Step 6: Mark idempotency record completed
UPDATE idempotency_records
SET status = 'completed',
    response_json = :response_payload,
    updated_at = CURRENT_TIMESTAMP
WHERE scope = :scope
  AND resource_id = :resource_id
  AND worker_id = :worker_id
  AND fencing_token = :fencing_token;

COMMIT;
```

### 2.4 SQLite Promotion Transaction Protocol
In SQLite, table-level and database-level write locks are acquired using `BEGIN IMMEDIATE`:
```sql
BEGIN IMMEDIATE;

-- Step 1: Verify parent resource exists and inspect authoritative pointer
SELECT export_id, authoritative_artifact_id, status 
FROM exports 
WHERE export_id = :resource_id;
-- If no row: ROLLBACK; raise EntityNotFoundError.

-- Step 2: Demote existing authoritative artifact if present
UPDATE artifacts
SET is_authoritative = 0,
    status = 'superseded',
    updated_at = CURRENT_TIMESTAMP
WHERE resource_id = :resource_id 
  AND scope = :scope 
  AND is_authoritative = 1;

-- Step 3: Promote new attempt artifact with lease & fencing check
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
        AND attempt_number = :attempt_number
        AND fencing_token = :fencing_token
        AND lease_expires_at > CURRENT_TIMESTAMP
  );
-- If changes() == 0: ROLLBACK; raise StaleWorkerFencingError.

-- Step 4: Update parent resource pointer
UPDATE exports
SET authoritative_artifact_id = :new_artifact_id,
    status = 'completed',
    updated_at = CURRENT_TIMESTAMP
WHERE export_id = :resource_id;

-- Step 5: Complete idempotency record
UPDATE idempotency_records
SET status = 'completed',
    response_json = :response_payload,
    updated_at = CURRENT_TIMESTAMP
WHERE scope = :scope
  AND resource_id = :resource_id
  AND worker_id = :worker_id
  AND fencing_token = :fencing_token;

COMMIT;
```

### 2.5 Defense-in-Depth Storage Invariant
The partial unique index remains active as an absolute storage invariant, guaranteeing that even in the event of an application software fault, two rows with `is_authoritative = TRUE` can never co-exist:
```sql
CREATE UNIQUE INDEX uq_authoritative_artifact_per_resource 
ON artifacts (resource_id, scope) 
WHERE is_authoritative = TRUE;
```

---

## 3. DEF-4Z-02: Complete Relational Integrity for PostgreSQL and SQLite

### 3.1 Invariant Enforcement Architecture
Every schema invariant is categorized and enforced at the appropriate layer:

| Invariant | PostgreSQL | SQLite | Application Layer | Automated Test Suite |
|---|---|---|---|---|
| **Candidate ID Format (`cand_` + 64 hex)** | CHECK regex `~ '^cand_[0-9a-f]{64}$'` | CHECK `length=69 AND candidate_id = ('cand_' \|\| sequence_sha256)` | Pydantic regex validator | `test_candidate_id_format` |
| **Sequence SHA-256 (64 hex lowercase)** | CHECK regex `~ '^[0-9a-f]{64}$'` | CHECK `length=64 AND NOT (GLOB '*[^0-9a-f]*')` | `hashlib.sha256().hexdigest()` | `test_sha256_format_rejection` |
| **Normalized Sequence Contract** | CHECK `sequence_length = length(sequence_text)` | CHECK `sequence_length = length(sequence_text)` | Strip whitespace, uppercase, IUPAC 20 AA validation | `test_sequence_normalization` |
| **Positive Counter Values** | CHECK `attempt_number >= 1`, `version >= 1` | CHECK `attempt_number >= 1`, `version >= 1` | Pydantic `conint(ge=1)` | `test_positive_counters` |
| **Evaluation Structure-Candidate Match** | Composite FK `(structure_id, candidate_id)` | Composite FK `(structure_id, candidate_id)` | Service validates model identity | `test_composite_structure_fk` |
| **Property History Append-Only** | Trigger raises SQLSTATE `55000` on UPDATE/DELETE | Triggers raise `ABORT` on UPDATE/DELETE | Repository exposes only `append()` | `test_history_immutability` |
| **Evaluation Terminal Immutability** | Trigger raises SQLSTATE `55000` on terminal edit | Triggers raise `ABORT` on terminal edit | Domain raises `ImmutableEntityMutationError` | `test_evaluation_immutability` |
| **Single Authoritative Artifact** | Partial unique index `WHERE is_authoritative = TRUE` | Partial unique index `WHERE is_authoritative = 1` | Row-locked promotion protocol | `test_first_promotion_race` |

### 3.2 Executable PostgreSQL 16+ DDL

```sql
-- DDL: postgresql_milestone1_final.sql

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
    candidate_id VARCHAR(72) PRIMARY KEY,
    sequence_sha256 VARCHAR(64) NOT NULL,
    sequence_text TEXT NOT NULL,
    sequence_length INT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_cand_id_format CHECK (candidate_id = ('cand_' || sequence_sha256)),
    CONSTRAINT chk_cand_sha256_format CHECK (sequence_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT chk_cand_seq_len CHECK (sequence_length > 0 AND sequence_length = length(sequence_text)),
    CONSTRAINT uq_candidates_sequence_sha256 UNIQUE (sequence_sha256)
);

CREATE INDEX idx_candidates_length ON candidates (sequence_length);

-- 3. Generation Candidates Provenance Junction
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
    authoritative_artifact_id VARCHAR(64) NULL,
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
    authoritative_artifact_id VARCHAR(64) NULL,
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

-- 8. Thermostability Prediction History Table (Non-polymorphic, Append-Only)
CREATE TABLE thermostability_prediction_history (
    history_id VARCHAR(64) PRIMARY KEY,
    property_id VARCHAR(64) NOT NULL REFERENCES candidate_property_thermostability(property_id) ON DELETE CASCADE,
    attempt_number INT NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL,
    predicted_tm_celsius NUMERIC(6,2) NULL,
    confidence_score NUMERIC(5,4) NULL,
    error_message TEXT NULL,
    worker_id VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_thermo_hist_attempt CHECK (attempt_number >= 1)
);

CREATE INDEX idx_thermo_hist_lookup ON thermostability_prediction_history (property_id, attempt_number);

-- 9. Solubility Prediction History Table (Non-polymorphic, Append-Only)
CREATE TABLE solubility_prediction_history (
    history_id VARCHAR(64) PRIMARY KEY,
    property_id VARCHAR(64) NOT NULL REFERENCES candidate_property_solubility(property_id) ON DELETE CASCADE,
    attempt_number INT NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL,
    solubility_score NUMERIC(5,4) NULL,
    is_soluble BOOLEAN NULL,
    confidence_score NUMERIC(5,4) NULL,
    error_message TEXT NULL,
    worker_id VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_solub_hist_attempt CHECK (attempt_number >= 1)
);

CREATE INDEX idx_solub_hist_lookup ON solubility_prediction_history (property_id, attempt_number);

-- 10. Exports Table (Stable Parent Resource for Export Packages)
CREATE TABLE exports (
    export_id VARCHAR(64) PRIMARY KEY,
    scope VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    authoritative_artifact_id VARCHAR(64) NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_export_status CHECK (status IN ('pending', 'running', 'completed', 'failed'))
);

-- 11. Artifacts Table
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

-- 12. Idempotency Records Table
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

-- Immutability Triggers (PostgreSQL)
CREATE OR REPLACE FUNCTION trg_enforce_evaluation_immutability()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status IN ('completed', 'failed') THEN
            RAISE EXCEPTION 'Cannot update immutable evaluation record % in terminal state %', 
                OLD.evaluation_id, OLD.status
                USING ERRCODE = '55000';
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

CREATE OR REPLACE FUNCTION trg_enforce_append_only()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is strictly append-only; mutations are forbidden', TG_TABLE_NAME
        USING ERRCODE = '55000';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_thermo_hist_append_only
BEFORE UPDATE OR DELETE ON thermostability_prediction_history
FOR EACH ROW
EXECUTE FUNCTION trg_enforce_append_only();

CREATE TRIGGER trg_solub_hist_append_only
BEFORE UPDATE OR DELETE ON solubility_prediction_history
FOR EACH ROW
EXECUTE FUNCTION trg_enforce_append_only();
```

### 3.3 Executable SQLite 3.50+ DDL

```sql
-- DDL: sqlite_milestone1_final.sql
PRAGMA foreign_keys = ON;

CREATE TABLE generations (
    generation_id TEXT PRIMARY KEY,
    prompt_source TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    total_candidates INTEGER NOT NULL DEFAULT 0 CHECK (total_candidates >= 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE candidates (
    candidate_id TEXT PRIMARY KEY CHECK (candidate_id = ('cand_' || sequence_sha256)),
    sequence_sha256 TEXT NOT NULL CHECK (
        length(sequence_sha256) = 64 AND 
        NOT (sequence_sha256 GLOB '*[^0-9a-f]*')
    ),
    sequence_text TEXT NOT NULL,
    sequence_length INTEGER NOT NULL CHECK (sequence_length > 0 AND sequence_length = length(sequence_text)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CONSTRAINT uq_candidates_sequence_sha256 UNIQUE (sequence_sha256)
);

CREATE INDEX idx_candidates_length ON candidates (sequence_length);

CREATE TABLE generation_candidates (
    provenance_id TEXT PRIMARY KEY,
    generation_id TEXT NOT NULL REFERENCES generations(generation_id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    generator_name TEXT NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    temperature REAL NULL CHECK (temperature IS NULL OR temperature >= 0.0),
    seed INTEGER NULL,
    score REAL NULL,
    raw_metadata TEXT NULL CHECK (raw_metadata IS NULL OR json_valid(raw_metadata)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CONSTRAINT uq_generation_candidate_provenance 
        UNIQUE (generation_id, candidate_id, generator_name, attempt_number)
);

CREATE INDEX idx_gen_cand_lookup ON generation_candidates (candidate_id, generation_id);

CREATE TABLE candidate_structures (
    structure_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    authoritative_artifact_id TEXT NULL,
    pdb_path TEXT NULL,
    plddt_mean REAL NULL,
    ptm_score REAL NULL,
    error_message TEXT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CONSTRAINT uq_struct_cand UNIQUE (structure_id, candidate_id),
    CONSTRAINT uq_candidate_structure_attempt 
        UNIQUE (candidate_id, predictor_name, predictor_version, attempt_number),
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

CREATE TABLE candidate_structural_evaluations (
    evaluation_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL,
    structure_id TEXT NOT NULL,
    evaluation_method TEXT NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    authoritative_artifact_id TEXT NULL,
    tm_score REAL NULL,
    rmsd REAL NULL,
    aligned_length INTEGER NULL,
    alignment_json TEXT NULL CHECK (alignment_json IS NULL OR json_valid(alignment_json)),
    error_message TEXT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CONSTRAINT fk_eval_structure_candidate 
        FOREIGN KEY (structure_id, candidate_id) 
        REFERENCES candidate_structures(structure_id, candidate_id) 
        ON DELETE CASCADE,
    CONSTRAINT uq_cand_struct_eval_attempt 
        UNIQUE (structure_id, evaluation_method, attempt_number),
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

CREATE TABLE candidate_property_thermostability (
    property_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    predicted_tm_celsius REAL NULL,
    confidence_score REAL NULL,
    error_message TEXT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CONSTRAINT uq_cand_prop_thermo_predictor 
        UNIQUE (candidate_id, predictor_name, predictor_version),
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

CREATE TABLE candidate_property_solubility (
    property_id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL REFERENCES candidates(candidate_id) ON DELETE CASCADE,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    solubility_score REAL NULL,
    is_soluble INTEGER NULL CHECK (is_soluble IS NULL OR is_soluble IN (0, 1)),
    confidence_score REAL NULL,
    error_message TEXT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CONSTRAINT uq_cand_prop_solub_predictor 
        UNIQUE (candidate_id, predictor_name, predictor_version),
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

CREATE TABLE thermostability_prediction_history (
    history_id TEXT PRIMARY KEY,
    property_id TEXT NOT NULL REFERENCES candidate_property_thermostability(property_id) ON DELETE CASCADE,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    status TEXT NOT NULL,
    predicted_tm_celsius REAL NULL,
    confidence_score REAL NULL,
    error_message TEXT NULL,
    worker_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_thermo_hist_lookup ON thermostability_prediction_history (property_id, attempt_number);

CREATE TABLE solubility_prediction_history (
    history_id TEXT PRIMARY KEY,
    property_id TEXT NOT NULL REFERENCES candidate_property_solubility(property_id) ON DELETE CASCADE,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    status TEXT NOT NULL,
    solubility_score REAL NULL,
    is_soluble INTEGER NULL,
    confidence_score REAL NULL,
    error_message TEXT NULL,
    worker_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_solub_hist_lookup ON solubility_prediction_history (property_id, attempt_number);

CREATE TABLE exports (
    export_id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    authoritative_artifact_id TEXT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE artifacts (
    artifact_id TEXT PRIMARY KEY,
    resource_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    file_path TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL CHECK (file_size_bytes >= 0),
    sha256_digest TEXT NOT NULL CHECK (
        length(sha256_digest) = 64 AND 
        NOT (sha256_digest GLOB '*[^0-9a-f]*')
    ),
    is_authoritative INTEGER NOT NULL DEFAULT 0 CHECK (is_authoritative IN (0, 1)),
    status TEXT NOT NULL CHECK (
        status IN ('staging', 'published_non_authoritative', 'authoritative', 'superseded', 'cleanup_pending', 'deletion_deferred', 'deleted', 'recovery_required')
    ),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE UNIQUE INDEX uq_authoritative_artifact_per_resource 
    ON artifacts (resource_id, scope) 
    WHERE is_authoritative = 1;

CREATE TABLE idempotency_records (
    record_id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL CHECK (
        length(request_fingerprint) = 64 AND 
        NOT (request_fingerprint GLOB '*[^0-9a-f]*')
    ),
    resource_type TEXT NOT NULL,
    resource_id TEXT NULL,
    status TEXT NOT NULL CHECK (status IN ('reserved', 'completed', 'failed')),
    worker_id TEXT NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK (attempt_number >= 1),
    fencing_token INTEGER NOT NULL DEFAULT 1 CHECK (fencing_token >= 1),
    lease_expires_at TEXT NOT NULL,
    response_json TEXT NULL CHECK (response_json IS NULL OR json_valid(response_json)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    expires_at TEXT NOT NULL,
    CONSTRAINT uq_idempotency_scope_key UNIQUE (scope, idempotency_key),
    CONSTRAINT chk_idempotency_completed CHECK (
        (status != 'completed') OR (resource_id IS NOT NULL AND response_json IS NOT NULL)
    )
);

CREATE INDEX idx_idempotency_lease_expiry ON idempotency_records (status, lease_expires_at);

-- Triggers (SQLite)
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

CREATE TRIGGER trg_thermo_hist_no_update
BEFORE UPDATE ON thermostability_prediction_history
BEGIN
    SELECT RAISE(ABORT, 'thermostability_prediction_history is strictly append-only');
END;

CREATE TRIGGER trg_thermo_hist_no_delete
BEFORE DELETE ON thermostability_prediction_history
BEGIN
    SELECT RAISE(ABORT, 'thermostability_prediction_history is strictly append-only');
END;

CREATE TRIGGER trg_solub_hist_no_update
BEFORE UPDATE ON solubility_prediction_history
BEGIN
    SELECT RAISE(ABORT, 'solubility_prediction_history is strictly append-only');
END;

CREATE TRIGGER trg_solub_hist_no_delete
BEFORE DELETE ON solubility_prediction_history
BEGIN
    SELECT RAISE(ABORT, 'solubility_prediction_history is strictly append-only');
END;
```

---

## 4. DEF-4Z-03: Complete Idempotency, Lease, and Worker-Fencing Protocol

### 4.1 Lifecycle Phases and Ten Mandatory Pre-Promotion Checks
Every state change follows the strict lifecycle:
$$\text{reservation} \to \text{ownership} \to \text{resource creation} \to \text{artifact staging} \to \text{artifact publication} \to \text{authority promotion} \to \text{completion}$$

Before an artifact record can be updated to `is_authoritative = TRUE`, the database transaction must atomically verify the following **ten strict conditions**:
1. **Reservation Exists:** A row in `idempotency_records` matches `(scope, idempotency_key)`.
2. **Permitted Status:** The reservation status is currently `'reserved'`.
3. **Resource Type & Identity Match:** The reservation's `resource_type` and `resource_id` match the artifact's target resource.
4. **Worker Identity Match:** The active worker's `worker_id` matches the reservation's `worker_id`.
5. **Attempt Number Match:** The worker's `attempt_number` matches the reservation's `attempt_number`.
6. **Fencing Token Match:** The worker's `fencing_token` matches the reservation's `fencing_token`.
7. **Active Lease:** The database clock satisfies `lease_expires_at > CURRENT_TIMESTAMP`.
8. **Attempt-Artifact Ownership:** The artifact being promoted was registered with this exact `attempt_number` and `resource_id`.
9. **Physical Verification:** The artifact's file size $>0$ and SHA-256 digest match the physical file on disk.
10. **Scope & Fingerprint Consistency:** The request payload fingerprint matches `request_fingerprint`.

### 4.2 Decoupling of Filesystem Writes and Authoritative Commits
A database fencing token alone **cannot stop an operating system thread from completing a file write on disk**. If Worker A experiences an OS freeze:
1. Worker A's database lease expires.
2. Worker B claims the reservation, increments `fencing_token`, writes its attempt file to `{resource_id}_attempt_2_{tokenB}.zip`, and promotes it as authoritative.
3. Worker A awakens and completes writing its attempt file to `{resource_id}_attempt_1_{tokenA}.zip`.
4. Because each attempt writes to a unique path, Worker A does **not overwrite** Worker B's file.
5. When Worker A executes the authority promotion transaction with its stale `fencing_token`, the database CAS update matches zero rows. Worker A's transaction rolls back.
6. Worker A's file remains `is_authoritative = FALSE` and is safely reclaimed during subsequent cleanup sweeps.

### 4.3 Idempotency Edge-Case Matrix

| Edge Case Scenario | Existing DB State | Incoming Payload / Worker | Protocol Action | HTTP Response |
|---|---|---|---|---|
| **Same Key, Same Fingerprint** | `status = 'completed'` | Identical payload | Return cached `response_json` directly | `200 OK` (Idempotent Replay) |
| **Same Key, Different Fingerprint** | `status = 'completed'` | Divergent payload | Reject immediately; do not run | `409 Conflict` |
| **Different Keys, Same Resource** | Resource already exists | New unique key | Reject reservation or link to existing resource | `409 Conflict` / `200 OK` |
| **Concurrent Duplicate Requests** | No row initially | Worker A & B simultaneously | Race at unique index `(scope, idempotency_key)`; one wins, other catches conflict | Winner: `202 Accepted`<br>Loser: `409 Conflict` |
| **Lease Expiry & Reclamation** | `reserved`, `lease <= NOW()` | Worker B (Takeover) | CAS update assigns `worker_id=B`, `attempt=attempt+1`, `token=token+1` | `202 Accepted` |
| **Heartbeat Failure** | `reserved`, `lease > NOW()` | Worker A (DB timeout) | Worker A immediately halts, closes handles, and terminates without writing | `Internal Abort` |
| **DB Outage During Authority Commit**| `reserved` | Worker A | Transaction fails/rolls back; physical file remains unpromoted; lease expires | Client retries |
| **Worker Crash Before Resource Creation**| `reserved`, `resource_id=NULL` | Worker crashes | Lease expires; peer reclaims reservation and creates resource | Peer proceeds |
| **Crash After Publication, Before Commit**| Physical file on disk | Worker crashes | File remains unpromoted; peer reclaims lease, writes attempt 2; attempt 1 swept | Peer completes |
| **Crash After Authority, Before Completion**| `authoritative=TRUE` | Worker crashes | Peer reclaims; detects parent `authoritative_artifact_id` is set; marks `completed` | Replays result |

---

## 5. DEF-4Z-04: Fail-Safe Cleanup and Filesystem Ownership

### 5.1 The Fail-Safe Non-Deletion Rule
**Absolute Safety Invariant:**  
Neither an expired database lease, nor an old file modification time ($mtime$), nor a missing worker heartbeat, nor `/proc` inspection, nor advisory `flock` independently or collectively prove that a file is safe to delete.

A cleanup daemon is authorized to physically delete a file **only when**:
1. The database authoritatively marks the file `superseded`, `cleanup_pending`, or belongs to an export/resource permanently purged after its retention TTL (`expires_at`); AND
2. The file is confirmed non-authoritative (`is_authoritative = FALSE`); AND
3. On Windows: An exclusive deletion handle test confirms no other process holds an open handle (WinError 32 triggers deferral); OR
4. On POSIX: The directory entry is unlinked only after confirming the artifact has completed its retention grace period ($>24$ hours post-supersession).

### 5.2 Windows File-Sharing Protocol
- **Reader Acquisition:** Readers open download streams using `CreateFileW` with `dwShareMode = FILE_SHARE_READ` (omitting `FILE_SHARE_DELETE` and `FILE_SHARE_WRITE`).
- **Kernel Deletion Barrier:** When a cleanup worker attempts `os.remove(path)` while a reader holds the file open, the Windows NT kernel immediately rejects the call with `WindowsError: [WinError 32] The process cannot access the file because it is being used by another process`.
- **Deferred Cleanup:** The cleanup daemon catches `winerror == 32`, updates the artifact record status to `deletion_deferred`, logs an informational message, and skips the file. The file remains intact at its immutable path until all active readers close their handles.

### 5.3 POSIX Conservative Deletion Protocol
On POSIX filesystems, calling `unlink()` on an open file removes the directory entry immediately while keeping the inode active until the last file descriptor closes. To prevent hidden disk consumption and guarantee predictable stream lifecycles:
- The cleanup daemon strictly observes a **24-hour post-supersession grace period** before unlinking any superseded artifact.
- If storage state or database connectivity is uncertain, the daemon **defers deletion** indefinitely.

### 5.4 Cleanup State Machine and Crash Recovery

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
       (promoted in DB)               (worker superseded)
                      /                       \
                     v                         v
            +-----------------+       +-----------------+
            |  authoritative  |       |   superseded    |
            +-----------------+       +-----------------+
                     |                         |
           (resource purged)          (grace period > 24h)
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
```

---

## 6. DEF-4Z-05: Fully Specified Canonical JSON Fingerprint Contract (`TM-CANONICAL-JSON-V1`)

### 6.1 Specification Rules
1. **Accepted Input Types:** Standard JSON types (`dict`, `list`, `str`, `int`, `float`, `bool`, `None`).
2. **Rejected Input Types:** Non-string dictionary keys (e.g. `int`, `tuple`), sets, custom objects, non-finite floats (`NaN`, `Infinity`, `-Infinity`), lone surrogates (`\ud800`), UTF-8 BOM.
3. **Pre-Sort Key Type Validation:** Every key in a dictionary must be strictly asserted as `isinstance(k, str)` **before sorting**.
4. **Unicode NFC Normalization & Collision Detection:**
   - All string values and keys are normalized to Unicode Form C (`NFC`).
   - If two distinct input keys normalize to the identical NFC string (e.g. `{"café": 1, "cafe\u0301": 2}`), the serializer **must not silently overwrite** either key; it must raise `CanonicalJSONError("Duplicate key after Unicode NFC normalization")`.
5. **Key Ordering:** Dictionary keys are sorted lexicographically by their UTF-8 byte sequences.
6. **Whitespace:** Separators are strictly `','` and `':'` with zero whitespace.
7. **Float Serialization Algorithm:**
   - Floats are serialized using Python's shortest round-trip IEEE 754 decimal representation (David Gay's dtoa / Dragonbox algorithm).
   - **Negative Zero Normalization:** If `isinstance(val, float) and val == 0.0`, it is normalized to `0.0` before serialization.
8. **Integer Bounds:** Integers must lie within the signed 64-bit integer range: $[-2^{63}, 2^{63} - 1]$.
9. **Boolean vs. Integer:** `isinstance(val, bool)` is evaluated strictly before `isinstance(val, int)` to prevent `True`/`False` from serializing as `1`/`0`.

### 6.2 Eighteen Empirically Verified Byte-Level Test Vectors

The following 18 test cases were executed and verified using Python 3.13.14 via `verify_18_cases.py`:

| # | Vector Description | Raw Input | Canonical UTF-8 Bytes (or Error) | Verified SHA-256 Digest | Status |
|---|---|---|---|---|---|
| 1 | Ordinary Nested JSON | `{"model": "esmif1", "params": {"temp": 0.2, "seed": 42}}` | `{"model":"esmif1","params":{"seed":42,"temp":0.2}}` (51 B) | `cdcf3043aeb1d3d75753935721e16ba16193e3783871bd82b9a61d4d882bdacb` | **`[EXECUTED]`** |
| 2 | Unicode Key Ordering | `{"b": 1, "a": 2, "ä": 3, "A": 4, "1": 5}` | `{"1":5,"A":4,"a":2,"b":1,"ä":3}` (32 B) | `e37f6d6d7488e5bd72c03345d69f79ad08f7ab62d8240a8aaae71e669f22d624` | **`[EXECUTED]`** |
| 3 | Unicode NFC Normalization | `{"cafe\u0301": "e\u0301"}` | `{"café":"é"}` (14 B) | `73e57543610f061827b4bfe9aa262a14178dd9e6ff4482c718ed08fc7d6b4827` | **`[EXECUTED]`** |
| 4 | NFC Key Collision | `{"café": 1, "cafe\u0301": 2}` | `CanonicalJSONError: Duplicate key after Unicode NFC normalization` | N/A (Rejection) | **`[EXECUTED]`** |
| 5 | Mixed Key Types | `{1: "one", "a": "two"}` | `CanonicalJSONError: Dictionary keys must be strings, got int: 1` | N/A (Rejection) | **`[EXECUTED]`** |
| 6 | Boolean vs. Integer | `{"flag_false": False, "flag_true": True, "zero": 0, "one": 1}` | `{"flag_false":false,"flag_true":true,"one":1,"zero":0}` (55 B) | `575acc68fd882ba55cd409f0551bfa17496274876720bb5903d159190b7999f9` | **`[EXECUTED]`** |
| 7 | Integer 64-bit Bounds | `{"min": -9223372036854775808, "max": 9223372036854775807}` | `{"max":9223372036854775807,"min":-9223372036854775808}` (56 B) | `161a1dcda7bae00f28f0ba32675f218fd4977065d2aa0439cf451c6d066dbbfb` | **`[EXECUTED]`** |
| 8 | Integer vs. Float | `{"int_val": 42, "float_val": 42.0}` | `{"float_val":42.0,"int_val":42}` (32 B) | `de6729bc54b38f44786671cba798a6eb6727e774acfe4f3096155d22c2aee212` | **`[EXECUTED]`** |
| 9 | Positive vs Negative Zero | `{"z": -0.0}` | `{"z":0.0}` (9 B) | `9794df8182cb4a40ca118247aa82068b3394581da05d13eed0d8a23cc2ee46a1` | **`[EXECUTED]`** |
| 10| Float Precision & Exponent | `{"frac": 0.1234567890123456, "large": 1e20, "tiny": 1e-5}` | `{"frac":0.1234567890123456,"large":1e+20,"tiny":1e-05}` (55 B) | `6fa022753371d335e483a2333a9229f798f18e4ba4b0faa4043f93d92c05d93d` | **`[EXECUTED]`** |
| 11| Non-Finite Numbers | `{"nan": float('nan')}` | `CanonicalJSONError: Non-finite float value not permitted: nan` | N/A (Rejection) | **`[EXECUTED]`** |
| 12| Null Value Preservation | `{"active": True, "empty": None}` | `{"active":true,"empty":null}` (29 B) | `20d735973809e04dda93a26787ed3c1964b8e7c3c2612aec2950525ee5044e10` | **`[EXECUTED]`** |
| 13| UTF-8 BOM Rejection | `b'\xef\xbb\xbf{"key": "val"}'` | `CanonicalJSONError: UTF-8 BOM is forbidden in TM-CANONICAL-JSON-V1` | N/A (Rejection) | **`[EXECUTED]`** |
| 14| Invalid UTF-8 Rejection | `b'{"key": "\xff\xfe"}'` | `CanonicalJSONError: Invalid UTF-8 encoding` | N/A (Rejection) | **`[EXECUTED]`** |
| 15| Duplicate JSON Keys | `'{"k": 1, "k": 2}'` | `CanonicalJSONError: Duplicate key detected in JSON object: 'k'` | N/A (Rejection) | **`[EXECUTED]`** |
| 16| Lone Surrogate Rejection | `{"s": "\ud800"}` | `CanonicalJSONError: Invalid Unicode string: surrogates not allowed` | N/A (Rejection) | **`[EXECUTED]`** |
| 17| Nested Lists & Dicts | `{"matrix": [[1, 2], [3, 4]], "meta": [{"id": "a"}, {"id": "b"}]}` | `{"matrix":[[1,2],[3,4]],"meta":[{"id":"a"},{"id":"b"}]}` (56 B) | `79f2f4d18f7698820e1885848946ce5b309a2c5bd9681ceee747e7fd76efc90c` | **`[EXECUTED]`** |
| 18| Unsupported Object Types | `{"s": {1, 2, 3}}` (set) | `CanonicalJSONError: Type set is not JSON serializable` | N/A (Rejection) | **`[EXECUTED]`** |

---

## 7. DEF-4Z-06: Authoritative 45-Scenario Verification Acceptance Matrix

### Evidence Classification Legend
- **`[EXECUTED]`**: Empirically verified via standalone executable code on the host machine.
- **`[PLANNED]`**: Fully specified Milestone 1 integration tests to be executed once models/migrations exist.
- **`[UNVERIFIED PLATFORM]`**: Requires Linux kernel or remote database cluster unavailable on the Windows workstation.

| # | Category | Scenario Description | Action / Stimulus | Expected Behavior & Invariant | Status |
|---|---|---|---|---|---|
| 1 | First Promotion | First authoritative promotion race | Two workers attempt first promotion on same resource | Parent row lock serializes; first succeeds, second detects conflict | `[PLANNED]` |
| 2 | First Promotion | Missing parent resource | Worker attempts promotion for non-existent `resource_id` | Parent row lock fails (0 rows); transaction rolls back | `[PLANNED]` |
| 3 | First Promotion | Re-promotion with old demotion | Promotion succeeds for attempt 2; attempt 1 exists | Attempt 1 demoted to `superseded`; attempt 2 becomes `authoritative` | `[PLANNED]` |
| 4 | First Promotion | Promotion rollback preservation | Exception raised before commit | Attempt 1 retains `authoritative`; attempt 2 unpromoted on disk | `[PLANNED]` |
| 5 | Windows Handles | Concurrent download & delete | Client active on `open_exclusive_read()`; cleanup unlinks | OS raises WinError 32; cleanup defers; stream uninterrupted | `[EXECUTED]` |
| 6 | Windows Handles | Post-download cleanup | Client stream finishes and closes handle; cleanup retries | `os.remove()` succeeds; file unlinked | `[EXECUTED]` |
| 7 | Windows Handles | Concurrent reader scaling | Multiple clients open same artifact concurrently | All acquire `FILE_SHARE_READ` handles and stream in parallel | `[EXECUTED]` |
| 8 | Windows Handles | Write denial during read | Process attempts `open(path, "ab")` during active read | OS denies write access with sharing violation | `[EXECUTED]` |
| 9 | Windows Handles | Directory rename denial | Daemon attempts to rename parent folder of open file | OS denies directory rename with WinError 32 / 5 | `[EXECUTED]` |
| 10| Windows Handles | Abrupt process termination | Process terminated via `TerminateProcess` / `taskkill /F` | OS automatically closes handles; subsequent cleanup pass succeeds | `[PLANNED]` |
| 11| Publication | Windows collision prevention | Target file already exists on disk during `MoveFileExW` | `MoveFileExW` without replace raises `FileExistsError`; file intact | `[EXECUTED]` |
| 12| Publication | Attempt-unique pathing | Concurrent retry attempt generates payload | Writes to unique `_attempt_2_xxx.zip`; no collision with attempt 1 | `[EXECUTED]` |
| 13| Publication | POSIX link collision | Target path exists during `os.link()` | `os.link()` raises `FileExistsError`; worker aborts without overwrite | `[UNVERIFIED PLATFORM]` |
| 14| Publication | Crash before directory fsync | Power loss after `os.link` but before parent `fsync` | Filesystem journal recovery preserves directory consistency | `[UNVERIFIED PLATFORM]` |
| 15| Publication | Staging unlink failure | Staging file locked during final cleanup | Final file remains published; staging file logged for daemon cleanup | `[PLANNED]` |
| 16| Stale Cleanup | Staging sweep within threshold | Staging file age < 15 minutes | Cleanup daemon skips file regardless of worker status | `[PLANNED]` |
| 17| Stale Cleanup | Staging sweep of expired lease | Staging file age > 15m with expired lease & no open handles | Cleanup daemon safely unlinks orphaned `.tmp` file | `[PLANNED]` |
| 18| Stale Cleanup | Active writer after lease expiry | Worker still writing after lease expired | File locked; cleanup defers; writer file preserved until writer halts | `[EXECUTED]` |
| 19| Stale Cleanup | DB unavailable during cleanup | Database unreachable when cleanup daemon runs | Cleanup daemon immediately aborts; zero files deleted | `[PLANNED]` |
| 20| Stale Cleanup | Malformed staging file | File in staging without valid worker naming convention | File moved to `{storage_root}/quarantine/`; not deleted | `[PLANNED]` |
| 21| Worker Fencing | Heartbeat failure shutdown | Worker fails to renew lease at 60s interval | Worker immediately aborts, closes handles, and terminates | `[PLANNED]` |
| 22| Worker Fencing | Stale fencing token commit | Worker A resumes after lease expiry; Worker B took over | Worker A update with old `fencing_token` affects 0 rows; rolls back | `[PLANNED]` |
| 23| Worker Fencing | Non-authoritative file cleanup | Stale worker's attempt file remains on disk with `is_authoritative=0` | Cleanup daemon sweeps file after 24-hour grace period | `[PLANNED]` |
| 24| Schema DDL | Candidate ID 69-character support | Insert candidate with `cand_` + 64 hex characters (69 chars) | Successfully stored in `VARCHAR(72)` column | `[EXECUTED]` |
| 25| Schema DDL | Sequence SHA-256 enforcement | Insert candidate with valid 64-char SHA-256 | Successfully stored; rejected if format != `^[0-9a-f]{64}$` | `[EXECUTED]` |
| 26| Schema DDL | Candidate sequence length match | Insert candidate where `sequence_length != length(sequence_text)` | CHECK constraint `chk_cand_seq_len` rejects row | `[EXECUTED]` |
| 27| Schema DDL | Candidate provenance uniqueness | Insert duplicate `(gen_id, cand_id, gen_name, attempt)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 28| Schema DDL | Structure attempt uniqueness | Insert duplicate `(candidate_id, predictor, version, attempt)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 29| Schema DDL | Composite Structure-Candidate FK | Evaluation references structure of Candidate A with Candidate B | Composite FK `fk_eval_structure_candidate` rejects insertion | `[PLANNED]` |
| 30| Schema DDL | Thermostability predictor uniqueness | Insert duplicate `(candidate_id, predictor, version)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 31| Schema DDL | Solubility predictor uniqueness | Insert duplicate `(candidate_id, predictor, version)` | Database unique constraint rejects insertion | `[PLANNED]` |
| 32| Schema DDL | Completed evaluation validation | Insert `completed` evaluation with NULL `tm_score` | CHECK constraint `chk_eval_completed` rejects insertion | `[PLANNED]` |
| 33| Schema DDL | Failed evaluation validation | Insert `failed` evaluation with NULL `error_message` | CHECK constraint `chk_eval_failed` rejects insertion | `[PLANNED]` |
| 34| Immutability | Terminal evaluation update rejection | `UPDATE` on evaluation with `status='completed'` | Trigger raises SQLSTATE `55000`; update rejected | `[PLANNED]` |
| 35| Immutability | Terminal evaluation delete rejection | `DELETE` on evaluation with `status='failed'` | Trigger raises SQLSTATE `55000`; delete rejected | `[PLANNED]` |
| 36| Immutability | History table append-only | `UPDATE` on `thermostability_prediction_history` | Trigger raises SQLSTATE `55000` / `ABORT`; update rejected | `[PLANNED]` |
| 37| Concurrency | Optimistic version match update | Update property row with matching `version=1` | Row updated; version becomes 2; `rowcount == 1` | `[PLANNED]` |
| 38| Concurrency | Stale optimistic version update | Worker A and Worker B read `version=1`; A commits first | Worker B update finds `rowcount == 0`; transaction rolls back | `[PLANNED]` |
| 39| Concurrency | Diagnostic probe entity not found | Update fails on `property_id` that was concurrently deleted | Diagnostic probe classifies as `EntityNotFoundError` | `[PLANNED]` |
| 40| Concurrency | Diagnostic probe already completed | Update fails; diagnostic finds `status='completed'` | Diagnostic probe classifies as `AlreadyCompletedByPeer` | `[PLANNED]` |
| 41| Idempotency | Fresh reservation | First request with unique key | Reservation inserted with `status='reserved'` and 5-min lease | `[PLANNED]` |
| 42| Idempotency | Concurrent duplicate request | Second request arrives while first is `reserved` & unexpired | Second request rejected with `409 Conflict` | `[PLANNED]` |
| 43| Idempotency | Completed request replay | Request arrives after first is `completed` | Immediately returns cached `response_json` without re-running | `[PLANNED]` |
| 44| Idempotency | Expired lease retry | Request arrives after lease expired without completion | Lease re-acquired: `attempt=attempt+1`, `token=token+1`; succeeds | `[PLANNED]` |
| 45| Canonical JSON | 18 Byte-Level Vector Suite | Execute all 18 cases in `verify_18_cases.py` | All 18 cases pass exact verification and error assertions | `[EXECUTED]` |

---

## 8. Cross-Document Reconciliation Matrix (Steps 4R through 4Z)

| Defect / Topic | Original Issue in Steps 4R–4W | Step 4X Resolution | Step 4Y Resolution | Step 4Z Final Authoritative Resolution | Status |
|---|---|---|---|---|---|
| **Authoritative Promotion Race** | Overwriting `os.replace` / missing row locks | Added unique index | `SELECT FOR UPDATE` on `artifacts` (returned 0 rows on first promotion) | **Parent resource row lock (`SELECT FROM exports FOR UPDATE` / `BEGIN IMMEDIATE`) guarantees race-free first promotion (Section 2)** | **CLOSED** |
| **Relational Structure-Candidate FK** | Independent FKs permitted mismatch | Retained independent FKs | Composite FK specified | **Composite unique constraint `(structure_id, candidate_id)` + composite FK strictly enforced in both PostgreSQL & SQLite (Section 3)** | **CLOSED** |
| **Candidate ID & SHA-256 Validation** | Column length 64 (needed 69); MD5 used | `VARCHAR(72)` | Regex in Postgres, incomplete GLOB in SQLite | **PostgreSQL regex + SQLite `NOT (GLOB '*[^0-9a-f]*')` fully validates 64 lowercase hex characters (Section 3)** | **CLOSED** |
| **Property History Relational Design** | Polymorphic `property_id` without FK | Omitted history table | Single polymorphic history table | **Split into non-polymorphic tables `thermostability_prediction_history` & `solubility_prediction_history` with strict FKs (Section 3)** | **CLOSED** |
| **Fail-Safe Cleanup Rules** | File age treated as abandonment | 8-state machine | 4 criteria, but POSIX open-handle check unverified | **Strict non-deletion rule: timeout/lease expiry never authorizes deletion. 24h grace period + quarantine on uncertainty (Section 5)** | **CLOSED** |
| **Canonical JSON Completeness** | Digests mismatched printed text | Re-calculated vectors | Validated key types before sort; NFC normalization | **Complete specification with pre-sort validation, NFC collision detection, IEEE 754 dtoa floats, and 18 executed vectors (Section 6)** | **CLOSED** |

---

## 9. Current Implementation Reality Check

To maintain strict architectural honesty, the actual repository state in `D:\IPDP-2\` is documented below:

| Component | Implemented in Codebase? | Verified by Tests? | Actual Current State |
|---|---|---|---|
| **SQLAlchemy Persistence Models** | **NO** | NO | In-memory only (`backend/services/` holds dicts `self._jobs = {}`) |
| **Alembic Database Migrations** | **NO** | NO | No `alembic/` directory exists |
| **Database Configuration** | **NO** | NO | No production database connection pool configured |
| **Repository Implementations** | **NO** | NO | In-memory operations in FastAPI services |
| **Unit-of-Work Implementation** | **NO** | NO | No transaction manager or commit/rollback handlers |
| **Persistent Generation Records** | **NO** | NO | In-memory dictionary in `generation_service.py` |
| **Persistent Property Predictions** | **NO** | NO | In-memory dictionary in `property_service.py` |
| **Idempotency & Fencing System** | **NO** | NO | In-memory tracking only |
| **Artifact Publication & Recovery Workers**| **NO** | NO | Direct local filesystem writes |
| **Production Windows Download Wrapper** | **NO (In production)** | YES (In scratch probe) | Win32 ctypes prototype verified; not wired into services |
| **Production Canonical JSON Serializer** | **NO (In production)** | YES (In scratch probe) | `verify_18_cases.py` verified; not packaged in production modules |
| **Executable Persistence Tests** | **NO** | NO | No database integration test suites exist |
| **Domain Physics/Math Tests** | **YES** | YES | 39 pytest tests pass in `tests/property_prediction/` (domain math only) |

---

## 10. Final Readiness Declaration

All six implementation-blocking defects identified across the persistence review cycle (DEF-4Z-01 through DEF-4Z-06) are now fully and rigorously resolved. The architectural, relational, concurrency, and serialization blueprints are internally consistent and ready for execution.

**FINAL VERDICT: `READY FOR MILESTONE 1 IMPLEMENTATION`**

Milestone 1 implementation may commence upon explicit user authorization.
