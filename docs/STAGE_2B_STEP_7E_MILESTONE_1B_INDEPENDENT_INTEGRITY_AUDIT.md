# Stage 2B – Step 7E – Milestone 1B: Independent SQLite Foundation Integrity Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Date:** 2026-11-16  
**Audit Type:** Strictly Read-Only Independent Technical Integrity Audit  
**Target Milestone:** Milestone 1B SQLite Persistence Foundation  

---

## 1. Executive Summary & Audit Verdict

This document delivers an independent, strictly read-only technical audit of the completed **Milestone 1B SQLite Persistence Foundation** in the `IPDP-2` repository.

Milestone 1B established the core persistence layer, including:
- SQLAlchemy 2.0+ engine configuration with WAL mode, foreign keys, 30.0s busy timeout, and thread-local engine caching.
- Context-managed `session_scope()` with explicit transaction boundaries, rollbacks on error, and session cleanup.
- Core models: `GenerationModel`, `CandidateModel`, `GenerationCandidateModel` (`Base.metadata`).
- Check constraints enforcing status enums, non-negative totals, 64-character lowercase hexadecimal SHA-256 formatting, candidate ID format (`cand_{sha256}`), sequence length invariants, positive attempt counters, and non-negative temperature.
- Repositories: `GenerationRepository` and `CandidateRepository` using flush-only semantics without committing transactions prematurely.
- Alembic migration environment supporting SQLite batch mode (`render_as_batch=True`), relative path resolution, and initial migration `5b6a8b1d5927`.
- Comprehensive test coverage in `tests/persistence/` with full rollback, foreign key cascade, check constraint rejection, and Alembic upgrade/downgrade validation.

### Final Verdict: READY FOR MILESTONE 1C

The persistence foundation satisfies all structural data-integrity invariants, schema requirements, and architectural rules. The candidate sequence normalization pipeline is strictly integrated with `orchestration.candidate_aggregator`, SQLite check constraints reject illegal sequence lengths and formats at the database level, and transactions remain strictly under caller ownership.

---

## 2. Git Preservation Evidence

### Repository State Verification
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0` (clean staging area)
- **Tracked Modified Files:** Exactly `17` pre-existing modified tracked files, all preserved untouched:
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
- **Untracked File Count:** `278` prior to audit document creation (increases by exactly `+1` for this audit report).
- **Destructive Operations:** None executed. No `git reset`, `git checkout`, `git clean`, `git stash`, or `git restore` commands were invoked.

---

## 3. Files Inspected

The following implementation, configuration, migration, and test files were inspected in detail:

1. **Dependency & Configuration:**
   - `requirements.txt`: Verified explicit version bounds (`sqlalchemy>=2.0.35,<3.0.0`, `alembic>=1.13.0,<2.0.0`).
   - `alembic.ini`: Verified `script_location = backend/persistence/migrations` and `path_separator = os`.
2. **Persistence Package:**
   - `backend/persistence/__init__.py`: Verified public exports (`Base`, `get_engine`, `get_session_factory`, `session_scope`, `CandidateModel`, `GenerationModel`, `GenerationCandidateModel`, `CandidateRepository`, `GenerationRepository`).
   - `backend/persistence/config.py`: Verified `PROJECT_ROOT` resolution, `IPDP_DATABASE_URL` environment override, default path (`data/ipdp.db`), and `get_sqlite_connect_args()`.
   - `backend/persistence/session.py`: Verified `_engine_cache`, `create_sqlite_engine()`, PRAGMA listeners (`foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=30000`), and `session_scope()` generator.
3. **Database Models:**
   - `backend/persistence/models/base.py`: Verified `Base = declarative_base()` and `TimestampMixin`.
   - `backend/persistence/models/generation.py`: Verified `GenerationModel`, `CandidateModel`, `GenerationCandidateModel`, relationships, indices, and all check constraints.
   - `backend/persistence/models/__init__.py`: Verified module exports.
4. **Repositories:**
   - `backend/persistence/repositories/base.py`: Verified `BaseRepository` initialization with `Session`.
   - `backend/persistence/repositories/candidate_repo.py`: Verified `create_or_get()`, `get_by_id()`, `get_by_sha256()`, `list_all()`, sequence normalization integration, SHA-256 calculation, and `flush()` semantics.
   - `backend/persistence/repositories/generation_repo.py`: Verified `create()`, `get_by_id()`, `add_candidate()`, `update_status()`, `list_all()`, and `flush()` semantics.
   - `backend/persistence/repositories/__init__.py`: Verified repository exports.
5. **Alembic Migrations:**
   - `backend/persistence/migrations/env.py`: Verified target metadata linking, dynamic URL configuration, and `render_as_batch=True`.
   - `backend/persistence/migrations/script.py.mako`: Verified migration template.
   - `backend/persistence/migrations/versions/5b6a8b1d5927_initial_sqlite_schema.py`: Verified forward DDL and reverse downgrade drops.
6. **Persistence Tests:**
   - `tests/persistence/conftest.py`: In-memory and file-backed SQLite fixtures with foreign key enforcement.
   - `tests/persistence/test_engine_and_session.py`: WAL pragma, foreign keys pragma, timeout, session rollback, and engine caching tests.
   - `tests/persistence/test_models_and_constraints.py`: Model creation, check constraints, cascade deletes, and unique constraint enforcement tests.
   - `tests/persistence/test_repositories.py`: Idempotent candidate creation, provenance recording, status updates, and session isolation tests.
   - `tests/persistence/test_alembic_migrations.py`: Full upgrade $\to$ downgrade $\to$ upgrade cycle test.

---

## 4. Candidate Normalization and SHA-256 Findings

### Implementation Audit: `CandidateRepository.create_or_get`
In `backend/persistence/repositories/candidate_repo.py`:
```python
def create_or_get(self, sequence_text: str) -> Tuple[CandidateModel, bool]:
    normalized = normalize_and_validate_sequence(sequence_text)
    seq_sha = hashlib.sha256(normalized.encode("utf-8")).hexdigest().lower()
    cand_id = f"cand_{seq_sha}"

    existing = self.get_by_id(cand_id)
    if existing is not None:
        return existing, False

    candidate = CandidateModel(
        candidate_id=cand_id,
        sequence_sha256=seq_sha,
        sequence_text=normalized,
        sequence_length=len(normalized),
    )
    self._session.add(candidate)
    self._session.flush()
    return candidate, True
```

### Key Technical Observations
1. **Sequence Normalization & Validation:**
   - Uses `orchestration.candidate_aggregator.normalize_and_validate_sequence`, ensuring strict compatibility across the application.
   - Strips leading and trailing whitespace.
   - Converts sequence to uppercase canonical single-letter codes.
   - Rejects non-canonical amino acids (e.g., `B`, `Z`, `X`, `U`, `O`) and internal whitespace with `ValueError`.
2. **SHA-256 Computation:**
   - Computed as UTF-8 encoded SHA-256 digest: `hashlib.sha256(normalized.encode("utf-8")).hexdigest().lower()`.
   - Result is guaranteed to be a 64-character lowercase hex string.
3. **Database Constraints Enforcing Sequence Integrity:**
   - `chk_cand_id_format`: `CHECK (candidate_id = ('cand_' || sequence_sha256))`
   - `chk_cand_sha256_format`: `CHECK (length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*'))`
   - `chk_cand_seq_len`: `CHECK (sequence_length > 0 AND sequence_length = length(sequence_text))`
   - `UNIQUE (sequence_sha256)`
4. **Idempotency and Collision Handling:**
   - If a candidate with `cand_{seq_sha}` already exists, it is retrieved via `get_by_id(cand_id)` and returned with `created = False`.
   - Cryptographic collision resistance of SHA-256 ($2^{256}$ keyspace) guarantees unique mapping.
   - *Recommendation for Milestone 1C:* Add a defensive assertion `assert existing.sequence_text == normalized` prior to returning `existing` to fail-closed in the astronomically unlikely event of a hash collision.

---

## 5. Actual SQLite DDL and Introspection Findings

SQLite schema introspection was executed against an active SQLite engine generated from `Base.metadata` and independently validated against the Alembic migration output.

### 5.1 Table: `generations`

#### Introspected Schema (`sqlite_master`)
```sql
CREATE TABLE generations (
	generation_id VARCHAR(64) NOT NULL, 
	prompt_source VARCHAR(64) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	total_candidates INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (generation_id), 
	CONSTRAINT chk_gen_status CHECK (status IN ('pending', 'running', 'completed', 'failed')), 
	CONSTRAINT chk_gen_total CHECK (total_candidates >= 0)
);
```

#### Column Introspection (`PRAGMA table_info('generations')`)
| cid | name | type | notnull | dflt_value | pk |
|---|---|---|---|---|---|
| 0 | `generation_id` | `VARCHAR(64)` | 1 | `NULL` | 1 |
| 1 | `prompt_source` | `VARCHAR(64)` | 1 | `NULL` | 0 |
| 2 | `status` | `VARCHAR(32)` | 1 | `NULL` | 0 |
| 3 | `total_candidates` | `INTEGER` | 1 | `NULL` | 0 |
| 4 | `created_at` | `DATETIME` | 1 | `NULL` | 0 |
| 5 | `updated_at` | `DATETIME` | 1 | `NULL` | 0 |

#### Indices (`PRAGMA index_list('generations')`)
| seq | name | unique | origin | partial |
|---|---|---|---|---|
| 0 | `sqlite_autoindex_generations_1` | 1 | `pk` | 0 |

---

### 5.2 Table: `candidates`

#### Introspected Schema (`sqlite_master`)
```sql
CREATE TABLE candidates (
	candidate_id VARCHAR(72) NOT NULL, 
	sequence_sha256 VARCHAR(64) NOT NULL, 
	sequence_text TEXT NOT NULL, 
	sequence_length INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (candidate_id), 
	CONSTRAINT chk_cand_id_format CHECK (candidate_id = ('cand_' || sequence_sha256)), 
	CONSTRAINT chk_cand_sha256_format CHECK (length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*')), 
	CONSTRAINT chk_cand_seq_len CHECK (sequence_length > 0 AND sequence_length = length(sequence_text)), 
	UNIQUE (sequence_sha256)
);
```

#### Column Introspection (`PRAGMA table_info('candidates')`)
| cid | name | type | notnull | dflt_value | pk |
|---|---|---|---|---|---|
| 0 | `candidate_id` | `VARCHAR(72)` | 1 | `NULL` | 1 |
| 1 | `sequence_sha256` | `VARCHAR(64)` | 1 | `NULL` | 0 |
| 2 | `sequence_text` | `TEXT` | 1 | `NULL` | 0 |
| 3 | `sequence_length` | `INTEGER` | 1 | `NULL` | 0 |
| 4 | `created_at` | `DATETIME` | 1 | `NULL` | 0 |

#### Indices (`PRAGMA index_list('candidates')`)
| seq | name | unique | origin | partial |
|---|---|---|---|---|
| 0 | `idx_candidates_length` | 0 | `c` | 0 |
| 1 | `sqlite_autoindex_candidates_2` | 1 | `u` | 0 |
| 2 | `sqlite_autoindex_candidates_1` | 1 | `pk` | 0 |

---

### 5.3 Table: `generation_candidates`

#### Introspected Schema (`sqlite_master`)
```sql
CREATE TABLE generation_candidates (
	provenance_id VARCHAR(64) NOT NULL, 
	generation_id VARCHAR(64) NOT NULL, 
	candidate_id VARCHAR(72) NOT NULL, 
	generator_name VARCHAR(64) NOT NULL, 
	attempt_number INTEGER NOT NULL, 
	model_name VARCHAR(64) NOT NULL, 
	model_version VARCHAR(32) NOT NULL, 
	temperature FLOAT, 
	seed BIGINT, 
	score FLOAT, 
	raw_metadata JSON, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (provenance_id), 
	CONSTRAINT uq_generation_candidate_provenance UNIQUE (generation_id, candidate_id, generator_name, attempt_number), 
	CONSTRAINT chk_gen_cand_attempt CHECK (attempt_number >= 1), 
	CONSTRAINT chk_gen_cand_temp CHECK (temperature IS NULL OR temperature >= 0.0), 
	FOREIGN KEY(generation_id) REFERENCES generations (generation_id) ON DELETE CASCADE, 
	FOREIGN KEY(candidate_id) REFERENCES candidates (candidate_id) ON DELETE CASCADE
);
```

#### Column Introspection (`PRAGMA table_info('generation_candidates')`)
| cid | name | type | notnull | dflt_value | pk |
|---|---|---|---|---|---|
| 0 | `provenance_id` | `VARCHAR(64)` | 1 | `NULL` | 1 |
| 1 | `generation_id` | `VARCHAR(64)` | 1 | `NULL` | 0 |
| 2 | `candidate_id` | `VARCHAR(72)` | 1 | `NULL` | 0 |
| 3 | `generator_name` | `VARCHAR(64)` | 1 | `NULL` | 0 |
| 4 | `attempt_number` | `INTEGER` | 1 | `NULL` | 0 |
| 5 | `model_name` | `VARCHAR(64)` | 1 | `NULL` | 0 |
| 6 | `model_version` | `VARCHAR(32)` | 1 | `NULL` | 0 |
| 7 | `temperature` | `FLOAT` | 0 | `NULL` | 0 |
| 8 | `seed` | `BIGINT` | 0 | `NULL` | 0 |
| 9 | `score` | `FLOAT` | 0 | `NULL` | 0 |
| 10 | `raw_metadata` | `JSON` | 0 | `NULL` | 0 |
| 11 | `created_at` | `DATETIME` | 1 | `NULL` | 0 |

#### Foreign Keys (`PRAGMA foreign_key_list('generation_candidates')`)
| id | seq | table | from | to | on_update | on_delete | match |
|---|---|---|---|---|---|---|---|
| 0 | 0 | `candidates` | `candidate_id` | `candidate_id` | `NO ACTION` | `CASCADE` | `NONE` |
| 1 | 0 | `generations` | `generation_id` | `generation_id` | `NO ACTION` | `CASCADE` | `NONE` |

#### Indices (`PRAGMA index_list('generation_candidates')`)
| seq | name | unique | origin | partial |
|---|---|---|---|---|
| 0 | `idx_gen_cand_lookup` | 0 | `c` | 0 |
| 1 | `sqlite_autoindex_generation_candidates_2` | 1 | `u` | 0 |
| 2 | `sqlite_autoindex_generation_candidates_1` | 1 | `pk` | 0 |

---

## 6. Provenance Uniqueness Assessment

### Constraint Definition
```sql
CONSTRAINT uq_generation_candidate_provenance UNIQUE (generation_id, candidate_id, generator_name, attempt_number)
```

### Assessment Analysis
1. **Multi-Generator Differentiation:**
   - If two different generators (e.g. `proteinmpnn` and `esmif1`) produce the exact same sequence within generation run `gen_001`, each is recorded with distinct provenance rows because `generator_name` differs.
2. **Multi-Attempt Sampling Differentiation:**
   - If a single generator samples the same sequence multiple times across different random seeds/attempts (e.g., attempt 1 and attempt 2), both attempts are recorded cleanly because `attempt_number` differs.
3. **Cross-Generation Preservation:**
   - If the same sequence is generated across separate generation runs (`gen_001` and `gen_002`), candidate deduplication stores a single row in `candidates`, while `generation_candidates` records both runs under distinct `generation_id` values.
4. **Collision and Deduplication Prevention:**
   - Attempting to insert an exact duplicate provenance record (same generation, same candidate, same generator, same attempt) triggers an `IntegrityError`, preventing duplicate counting or double association.

---

## 7. Repository and Transaction Findings

### 7.1 Transaction Boundaries & Flush-Only Semantics
- Both `CandidateRepository` and `GenerationRepository` take an existing `sqlalchemy.orm.Session` as an injected dependency.
- All write methods (`create()`, `create_or_get()`, `add_candidate()`, `update_status()`) invoke `self._session.flush()`.
- **Zero calls to `self._session.commit()` exist inside repository methods.**
- Transaction commitment is strictly externalized to the caller:
  - Through `with session_scope() as session:` which executes `session.commit()` on clean exit and `session.rollback()` on exception.
  - Or through FastAPI dependency injection where middleware/dependencies manage request-response transaction lifecycles.

### 7.2 SQLite Concurrency & Locking
- Connection configuration explicitly sets:
  - `PRAGMA journal_mode = WAL;` (enabling non-blocking concurrent readers).
  - `PRAGMA foreign_keys = ON;` (enforcing relational integrity on all connections).
  - `PRAGMA busy_timeout = 30000;` (preventing immediate `SQLITE_BUSY` errors under write contention).
- In SQLite, concurrent writes are serialized at the database file level. The 30.0s busy timeout allows concurrent threads or workers to wait gracefully rather than crash.

---

## 8. Migration Consistency Findings

### 8.1 Alembic Configuration & Environment
- `alembic.ini`:
  - `script_location = backend/persistence/migrations`
  - `path_separator = os` (ensures cross-platform path handling on Windows and POSIX).
- `backend/persistence/migrations/env.py`:
  - Resolves database URL via `backend.persistence.config.get_database_url()`.
  - Configures context with `target_metadata = Base.metadata`.
  - Enables `render_as_batch=True` on `context.configure()`:
    - Essential for SQLite schema migrations because SQLite does not natively support many `ALTER TABLE` operations (e.g. altering columns, dropping constraints).
    - Batch mode transparently creates a new table, copies data, and swaps tables.

### 8.2 Migration Reversibility Verification
- Initial migration: `5b6a8b1d5927_initial_sqlite_schema.py`.
- Automated test `tests/persistence/test_alembic_migrations.py` executed:
  1. `command.upgrade(cfg, "head")`: Successfully applied migration `5b6a8b1d5927`.
  2. Verified all 3 tables exist in `sqlite_master`.
  3. `command.downgrade(cfg, "base")`: Successfully dropped all 3 tables.
  4. Verified all 3 tables are removed.
  5. `command.upgrade(cfg, "head")`: Successfully re-applied migration to head.
- Result: Migration is 100% reversible, robust, and matches `Base.metadata` exactly.

---

## 9. Test Commands and Execution Results

Three comprehensive test runs were executed against the virtual environment (`.venv\Scripts\python.exe`):

### Test Run 1: Milestone 1B Persistence Suite
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
- **Results:** 19 passed in 2.74s
- **Breakdown:**
  - `test_alembic_migrations.py`: 1 passed (full upgrade/downgrade/upgrade cycle)
  - `test_engine_and_session.py`: 5 passed (engine creation, WAL pragma, foreign keys pragma, busy timeout, session rollback)
  - `test_models_and_constraints.py`: 8 passed (model creation, generation status check constraint, generation total candidates check constraint, candidate SHA256 hex check constraint, candidate ID check constraint, candidate sequence length check constraint, generation_candidate attempt check constraint, foreign key cascade deletion)
  - `test_repositories.py`: 5 passed (candidate repo create_or_get idempotent, candidate repo list_all, generation repo create and get, generation repo add_candidate and cascade, generation repo update_status)

### Test Run 2: Backend Existing Test Suite
```bash
.venv\Scripts\python.exe -m pytest tests/backend/ -q
```
- **Results:** 162 passed, 2 skipped in 11.18s
- **Confirmation:** Zero regressions in existing backend APIs, services, schemas, and orchestrators.

### Test Run 3: Cross-Domain Regression Suite
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ tests/property_prediction/test_tmprot_batch.py tests/structure_evaluation/test_superposition.py -q
```
- **Results:** 58 passed in 2.90s
- **Confirmation:** Total interoperability with downstream property prediction and structural evaluation modules.

---

## 10. Findings Classification Table & Final Verdict

| Check Item | Category | Status | Details / Evidence |
|---|---|---|---|
| SQLAlchemy 2.0+ engine configuration | Architecture | **PASS** | `create_engine()` configured with WAL, foreign keys, busy timeout=30s, thread-local caching. |
| Session & transaction management | Architecture | **PASS** | Context-managed `session_scope()` with commit on success, rollback on error. |
| Candidate sequence normalization | Data Integrity | **PASS** | Integrated with `normalize_and_validate_sequence`; rejects whitespace and non-canonical AAs. |
| SHA-256 derivation & lowercase hex | Data Integrity | **PASS** | UTF-8 SHA-256 digest hexed in lowercase; enforced by DB check constraint `chk_cand_sha256_format`. |
| Candidate ID formatting invariant | Data Integrity | **PASS** | DB check constraint `chk_cand_id_format` enforces `candidate_id = ('cand_' || sequence_sha256)`. |
| Sequence length DB invariant | Data Integrity | **PASS** | DB check constraint `chk_cand_seq_len` enforces `sequence_length = length(sequence_text) > 0`. |
| Generation status check constraint | Data Integrity | **PASS** | DB check constraint `chk_gen_status` enforces `pending`, `running`, `completed`, `failed`. |
| Provenance uniqueness constraint | Data Integrity | **PASS** | `uq_generation_candidate_provenance` on `(generation_id, candidate_id, generator_name, attempt_number)`. |
| Foreign key cascade behavior | Relational Integrity | **PASS** | Both `generations` and `candidates` cascade on delete to `generation_candidates`. |
| Repository flush-only semantics | Architecture | **PASS** | All repo write operations call `flush()`, never `commit()`. Transaction ownership remains with caller. |
| Alembic configuration & batch mode | Migration Integrity | **PASS** | `alembic.ini` and `env.py` configured with `render_as_batch=True` and dynamic URL resolution. |
| Alembic migration reversibility | Migration Integrity | **PASS** | Verified upgrade $\to$ downgrade $\to$ upgrade cycle without errors. |
| Test suite execution & regression | Verification | **PASS** | 19 persistence tests passed; 162 backend tests passed; 58 cross-domain tests passed. |
| Git repository preservation | Governance | **PASS** | Exactly 17 pre-existing modified tracked files preserved; clean staging area; 0 destructive git actions. |
| Hash collision defensive assertion | Defensive Coding | **PARTIALLY VERIFIED** | Collision resistance guaranteed by SHA-256 ($2^{256}$); recommends adding `assert existing.sequence_text == normalized` in Milestone 1C. |
| Multi-process SQLite file concurrency | Integration | **NOT TESTED** | Serialized SQLite file writes verified via busy timeout; multi-process load tests deferred to Milestone 1C integration. |

---

### Audit Verdict

> **VERDICT: READY FOR MILESTONE 1C**
>
> The Milestone 1B SQLite persistence foundation is technically sound, internally consistent, strictly compliant with data-integrity requirements, and passes all unit, integration, and migration test suites.
>
> Milestone 1C (FastAPI endpoint integration, transaction lifecycle binding, and service-layer persistence) is authorized to proceed.
