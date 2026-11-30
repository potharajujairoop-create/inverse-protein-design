# Stage 2B – Step 7E – Milestone 1C-B: Independent Structural Prediction Persistence Integrity Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Independent Technical Auditor (Antigravity)  
**Execution Context:** Strictly read-only independent technical audit  

---

## 1. Executive Verdict

### **ACCEPTED — READY FOR MILESTONE 1C-C**

The independent technical audit of **Milestone 1C-B (Structural Prediction Persistence Implementation)** confirms that `StructurePredictionModel` and `StructurePredictionRepository` correctly, robustly, and safely extend the accepted Milestone 1B and Milestone 1C-A SQLite persistence foundation.

### Summary of Audit Findings
1. **Git Preservation:** Current branch is `feature/esmif1-adapter`, HEAD is `552906c79677f0c5f7134175285358289919dc95`. Exactly 0 staged changes. All 17 pre-existing modified tracked files remain preserved.
2. **Structural Prediction Semantics:** Persisted fields faithfully represent actual predictor outputs and metadata from `structure_prediction/models.py` and `manager.py`. It distinguishes lifecycle states (`pending`, `running`, `completed`, `failed`, `cancelled`), records structure artifact formats (`pdb`, `mmcif`) and cryptographic SHA-256 digests, and captures confidence metrics (`mean_plddt` in $[0.0, 100.0]$, `confidence_provenance`, `has_pae`, `pae_matrix_path`).
3. **Database Integrity & SQLite Behavior:** In-memory SQLite constraint tests independently proved that all 16 required data-integrity checks pass: multiple predictions per candidate, different predictors, different parameters, repeated attempts, pending/running predictions without artifacts, failed predictions without artifacts, completed predictions requiring artifact path and format, database-level status rejection, hex SHA-256 format rejection, format rejection, pLDDT range validation, NULL-safe CHECK expressions, foreign key enforcement, candidate deletion restriction (`ON DELETE RESTRICT`), and complete history preservation without overwriting.
4. **Repository Contract:** `StructurePredictionRepository` methods adhere strictly to the caller-managed transaction convention (`session.flush()`, no `session.commit()`). History listing returns stable orderings (chronological or reverse-chronological) without overwriting or collapsing prior evaluations.
5. **Milestone 1B and 1C-A Regressions:** All existing persistence models (`GenerationModel`, `CandidateModel`, `GenerationCandidateModel`, `PropertyPredictionModel`), candidate deduplication, SHA-256 identity validation, collision detection, and repository return contracts `(candidate, created)` remain 100% intact. `CandidateModel` has not regained custom iteration behavior.
6. **Test Suite Execution:** Independently executed test suites:
   - Focused structural persistence tests: **21 passed** in 0.33s.
   - Complete persistence test suite: **58 passed, 1 warning** in 1.00s.
   - Backend test regression suite: **162 passed, 2 skipped, 1 warning** in 10.38s.
   - The test failure reported in the initial implementation turn was verified to be a test-fixture typo calling non-existent `create_generation` instead of `create`, which was properly corrected and verified.
7. **Migration Readiness:** Alembic autogenerate cleanly detects `structure_predictions` and its 3 indexes alongside `property_predictions` against the initial schema revision (`5b6a8b1d5927`). The initial migration script was not modified. Migration authoring is properly deferred to Milestone 1C-D as planned.

---

## 2. Git Preservation Evidence

### Pre-Audit and Working Tree Verification
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0` (clean staging area)
- **Modified Tracked Files:** Exactly `17` (unchanged from initial pre-implementation state):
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
- **Untracked File Count (`git status --short -uall`):** `293` (clean additive progression; no files overwritten or destroyed).

---

## 3. Source Files Inspected

The following files were inspected line-by-line during this independent audit:
- `backend/persistence/models/structure.py` (104 lines)
- `backend/persistence/repositories/structure_repo.py` (124 lines)
- `backend/persistence/models/generation.py` (145 lines)
- `backend/persistence/models/property.py` (97 lines)
- `backend/persistence/models/base.py` (15 lines)
- `backend/persistence/models/__init__.py` (19 lines)
- `backend/persistence/repositories/__init__.py` (19 lines)
- `backend/persistence/__init__.py` (32 lines)
- `backend/persistence/session.py` (114 lines)
- `backend/persistence/config.py` (50 lines)
- `backend/persistence/repositories/base.py` (15 lines)
- `tests/persistence/test_structure_persistence.py` (577 lines, 21 test cases)
- `tests/persistence/conftest.py` (41 lines)
- `structure_prediction/models.py` (227 lines)
- `structure_prediction/manager.py` (relevant lifecycle models)
- `structure_prediction/prediction_cache.py` (ephemeral caching schema)
- `docs/STAGE_2B_STEP_7E_MILESTONE_1C_B_STRUCTURE_PREDICTION_PERSISTENCE_IMPLEMENTATION.md`

---

## 4. Structural Prediction Semantics

### Domain Semantics Verification
- **Predictor Names & Provenance:** Predictors include `ESMFold`, `AlphaFold2`, `ColabFold`, and `MockPredictor`.
- **Workflow & Execution:** Supports local execution, external/Colab batch execution, and quarantined mock execution via `is_mock=True`.
- **Output Formats:** Supported structure formats are `pdb` and `mmcif`.
- **Artifact Paths & Digests:** Structure artifact files are addressed by relative or absolute paths, accompanied by SHA-256 cryptographic hashes (`structure_file_sha256`) when completed. Checksums are optional for pending/running/failed attempts.
- **Confidence Provenance:** Confidence values can be `adapter_verified`, `user_declared`, or `unverified`. Per-residue pLDDT and `mean_plddt` are bounded to $[0.0, 100.0]$. PAE matrices are tracked with `has_pae` and `pae_matrix_path`.
- **Distinction from Execution:** The persistence schema does not imply that ESMFold inference has completed merely because an export/import workflow exists. It records actual execution lifecycle states accurately.

---

## 5. Existing Prediction Cache Findings

The codebase contains `structure_prediction/prediction_cache.py`, which provides an ephemeral local SQLite cache (`predictions` table) keyed by SHA-256 hash `cache_key`.
- **Relationship:**
  - `prediction_cache.py` is a computational deduplication cache used during inference runs to avoid re-running expensive models on identical inputs.
  - `structure_predictions` in the central persistence layer provides relational auditability, candidate lineage (`candidates.candidate_id`), full lifecycle state tracking (`pending`, `running`, `completed`, `failed`, `cancelled`), historical re-run preservation, and foreign keys.
  - `prediction_cache.py` remains untouched and functional.

---

## 6. ORM Schema and SQLite Constraint Verification

### Generated DDL Schema
The compiled DDL generated by SQLAlchemy for SQLite matches the specification exactly:
```sql
CREATE TABLE structure_predictions (
	prediction_id VARCHAR(64) NOT NULL, 
	candidate_id VARCHAR(72) NOT NULL, 
	predictor_name VARCHAR(64) NOT NULL, 
	predictor_version VARCHAR(32) NOT NULL, 
	checkpoint_version VARCHAR(64), 
	prediction_parameters JSON, 
	status VARCHAR(32) NOT NULL, 
	output_structure_path TEXT, 
	output_structure_format VARCHAR(16), 
	structure_file_sha256 VARCHAR(64), 
	mean_plddt FLOAT, 
	confidence_provenance VARCHAR(32), 
	has_pae BOOLEAN NOT NULL, 
	pae_matrix_path TEXT, 
	is_mock BOOLEAN NOT NULL, 
	error_message TEXT, 
	execution_metadata JSON, 
	created_at DATETIME NOT NULL, 
	started_at DATETIME, 
	completed_at DATETIME, 
	PRIMARY KEY (prediction_id), 
	CONSTRAINT chk_spred_status CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')), 
	CONSTRAINT chk_spred_format CHECK (output_structure_format IS NULL OR output_structure_format IN ('pdb', 'mmcif')), 
	CONSTRAINT chk_spred_confidence_provenance CHECK (confidence_provenance IS NULL OR confidence_provenance IN ('adapter_verified', 'user_declared', 'unverified')), 
	CONSTRAINT chk_spred_plddt_range CHECK (mean_plddt IS NULL OR (mean_plddt >= 0.0 AND mean_plddt <= 100.0)), 
	CONSTRAINT chk_spred_structure_sha256_format CHECK (structure_file_sha256 IS NULL OR (length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*'))), 
	CONSTRAINT chk_spred_completed_artifacts CHECK (status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL)), 
	CONSTRAINT chk_spred_pending_running_no_artifacts CHECK (status NOT IN ('pending', 'running') OR (output_structure_path IS NULL AND structure_file_sha256 IS NULL)), 
	FOREIGN KEY(candidate_id) REFERENCES candidates (candidate_id) ON DELETE RESTRICT
);
```

### Table Indexes
- `idx_spred_candidate`: `(candidate_id)`
- `idx_spred_predictor`: `(candidate_id, predictor_name)`
- `idx_spred_lookup`: `(candidate_id, status)`

### Verification of the 16 Required Integrity Checks

| # | Check Description | Verification Method | Outcome |
|---|---|---|---|
| 1 | Multiple predictions for one candidate | In-memory SQLite test | **PASSED** (distinct prediction IDs allowed) |
| 2 | Different predictors for one candidate | In-memory SQLite test | **PASSED** (ESMFold and AlphaFold2 coexist) |
| 3 | Different parameter configurations | In-memory SQLite test | **PASSED** (different `num_recycles` preserved) |
| 4 | Repeated attempts with same predictor/params | In-memory SQLite test | **PASSED** (historical re-runs preserved) |
| 5 | Pending predictions exist without artifacts | In-memory SQLite test | **PASSED** (no premature artifacts required) |
| 6 | Running predictions exist without artifacts | In-memory SQLite test | **PASSED** (no premature artifacts required) |
| 7 | Failed predictions exist without artifacts | In-memory SQLite test | **PASSED** (error message preserved) |
| 8 | Completed predictions rejected without path/format | In-memory SQLite test | **PASSED** (`chk_spred_completed_artifacts` triggers `IntegrityError`) |
| 9 | Invalid statuses rejected by database | In-memory SQLite test | **PASSED** (`chk_spred_status` triggers `IntegrityError`) |
| 10 | Invalid SHA-256 format rejected | In-memory SQLite test | **PASSED** (`chk_spred_structure_sha256_format` triggers `IntegrityError`) |
| 11 | Invalid structure formats rejected | In-memory SQLite test | **PASSED** (`chk_spred_format` triggers `IntegrityError`) |
| 12 | Invalid pLDDT rejected | In-memory SQLite test | **PASSED** (`chk_spred_plddt_range` triggers `IntegrityError`) |
| 13 | Nullable check expressions handle null safely | In-memory SQLite test | **PASSED** (null plddt/sha256 pass cleanly) |
| 14 | Foreign key rejects nonexistent candidates | In-memory SQLite test with `PRAGMA foreign_keys=ON` | **PASSED** (`IntegrityError` raised) |
| 15 | Candidate deletion restricted when prediction exists | In-memory SQLite test with `PRAGMA foreign_keys=ON` | **PASSED** (`ON DELETE RESTRICT` prevents deletion) |
| 16 | History intact and not overwritten | In-memory SQLite test | **PASSED** (records preserved chronologically) |

---

## 7. Repository Contract Audit

Inspection of `StructurePredictionRepository` in `backend/persistence/repositories/structure_repo.py`:

1. **Transaction Boundaries:**
   - Methods call `self._session.flush()`, **never** `self._session.commit()`.
   - Transaction commit/rollback ownership remains entirely with the caller.
2. **Creation (`create`):**
   - Takes explicit arguments, instantiates `StructurePredictionModel`, adds to session, and flushes.
   - Assigns defaults: `has_pae=False`, `is_mock=False`.
3. **Retrieval (`get_by_id`):**
   - Retrieves directly using `self._session.get(StructurePredictionModel, prediction_id)`.
   - Returns `Optional[StructurePredictionModel]`.
4. **Candidate-Specific Listings (`list_by_candidate`):**
   - Queries `StructurePredictionModel` filtered by `candidate_id`, ordered ascending by `created_at`.
5. **Filtering Methods (`filter_by_predictor`, `filter_by_status`):**
   - Queries filtered by `candidate_id` and either `predictor_name` or `status`.
   - Ordered chronologically by `created_at`.
6. **History Listing (`list_history`):**
   - Orders descending (`created_at.desc()`), returning newest prediction first.
   - Accepts optional `predictor_name` filter.
   - Does not collapse, overwrite, or mutate prior records.
7. **No Full-Object Update or Generic CRUD Abstractions:**
   - There are no dangerous full-object update methods or generic abstractions that could accidentally overwrite unrelated prediction results.

---

## 8. Relationship and Milestone 1B/1C-A Regression Audit

1. **Candidate Relationship:**
   - In `backend/persistence/models/generation.py`, `CandidateModel.structure_predictions` is defined with `passive_deletes=True`.
   - In `backend/persistence/models/structure.py`, `StructurePredictionModel.candidate` defines `relationship(back_populates="structure_predictions")`.
2. **No Circular Imports:**
   - Uses `TYPE_CHECKING` guards and deferred string class references for relationships across `generation.py`, `property.py`, and `structure.py`.
3. **Candidate Invariants Intact:**
   - `CandidateModel` has **no** `__iter__`, `_created`, or `created` property.
   - `CandidateRepository.create_or_get(seq)` consistently returns `(CandidateModel, bool)`.
   - Candidate normalization (stripping whitespace, uppercasing) and SHA-256 calculation remain unchanged.
   - Collision protection raising `CandidateSequenceCollisionError` remains intact.
   - All 23 Milestone 1B and 14 Milestone 1C-A tests continue to pass without modification.

---

## 9. Test Evidence Audit

All test commands were independently executed in the project virtual environment (`.venv\Scripts\python.exe`):

### 1. Focused Structural Persistence Suite
- **Command:** `pytest tests/persistence/test_structure_persistence.py -v`
- **Exit Code:** `0`
- **Result:** `21 passed in 0.33s`
- **Warnings:** `0`
- **Resolution of Initial Test Interruption:** The initial test failure noted in the implementation log was caused by a fixture helper calling `gen_repo.create_generation` rather than `gen_repo.create`. This was corrected in `test_structure_persistence.py:554` and verified to execute and pass completely.

### 2. Complete Persistence Test Suite
- **Command:** `pytest tests/persistence/ -v`
- **Exit Code:** `0`
- **Result:** `58 passed, 1 warning in 1.00s`
- **Warning Details:**
  `tests/persistence/test_models_and_constraints.py:165: SAWarning: New instance <CandidateModel...> with identity key ... conflicts with persistent instance ...` (expected in simulated collision rejection test).

### 3. Backend Regression Suite
- **Command:** `pytest tests/backend/ -q`
- **Exit Code:** `0`
- **Result:** `162 passed, 2 skipped, 1 warning in 10.38s`
- **Skipped Details:** Real runner tests requiring external assets/GPU as designed.
- **Warning Details:** Duplicate zip entry test in security test suite (`UserWarning: Duplicate name: 'manifest.json'`).

Zero test failures or regressions were observed.

---

## 10. Migration Readiness

1. **Autogeneration Detection:**
   - Alembic MigrationContext configured against an upgraded SQLite schema (`5b6a8b1d5927`).
   - `alembic.autogenerate.compare_metadata` successfully and cleanly detected:
     - `add_table structure_predictions`
     - `add_index idx_spred_candidate`
     - `add_index idx_spred_lookup`
     - `add_index idx_spred_predictor`
     - (alongside the previously registered `property_predictions` table and indexes)
2. **Initial Migration Preservation:**
   - `backend/persistence/migrations/versions/5b6a8b1d5927_initial_sqlite_schema.py` remains untracked and unmodified from Milestone 1B.
3. **Migration Plan:**
   - Migration authoring is deferred to **Milestone 1C-D**, where a single consolidated migration will introduce all Milestone 1C tables together.

---

## 11. Defect Classification

No CRITICAL, HIGH, or MEDIUM defects were identified during this audit.

### Documented Minor Observations (LOW / Non-Blocking)
- **Finding ID:** `M1C-B-OBS-01`
- **Severity:** LOW (Maintainability / Documentation Observation)
- **Location:** `backend/persistence/models/structure.py:65-67`
- **Observation:** `created_at`, `started_at`, and `completed_at` are annotated as `Mapped[Any]` / `Mapped[Optional[Any]]` rather than `Mapped[datetime]` / `Mapped[Optional[datetime]]`.
- **Impact:** None on runtime or SQLite persistence behavior. Timestamps function correctly with default `utc_now`.
- **Recommended Action (Deferred):** Optional typing refinement in a later maintenance cleanup; does not block Milestone 1C-C.

---

## 12. Final Readiness Verdict for Milestone 1C-C

### **ACCEPTED — READY FOR MILESTONE 1C-C**

The persistence layer for structural predictions is complete, robust, and independently verified. Development may safely proceed to **Milestone 1C-C (Structural Evaluation Persistence Implementation)**.
