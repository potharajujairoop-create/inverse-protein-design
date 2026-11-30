# Stage 2B – Step 7E – Milestone 1C-B: Structural Prediction Persistence Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Date:** 2026-11-16  
**Author:** AI Engineering Assistant (Antigravity)  
**Status:** Implementation Complete & Verified  

---

## 1. Executive Summary

Milestone 1C-B extends the accepted Milestone 1B and Milestone 1C-A SQLite persistence foundation by introducing durable persistence models, repositories, and focused tests for protein structural predictions.

### Key Accomplishments
1. **Model Implementation:** Created `StructurePredictionModel` mapped to table `structure_predictions` in `backend/persistence/models/structure.py`.
2. **Repository Implementation:** Created `StructurePredictionRepository` in `backend/persistence/repositories/structure_repo.py`.
3. **Candidate Relationship:** Extended `CandidateModel` in `backend/persistence/models/generation.py` to establish a `structure_predictions` relationship with `passive_deletes=True`.
4. **Export & Package Integration:** Registered the model and repository in `backend/persistence/models/__init__.py`, `backend/persistence/repositories/__init__.py`, and `backend/persistence/__init__.py`.
5. **Database Integrity & Constraints:** Defined explicit table constraints:
   - Foreign key to `candidates.candidate_id` with `ON DELETE RESTRICT`.
   - `chk_spred_status`: Enforces status in `('pending', 'running', 'completed', 'failed', 'cancelled')`.
   - `chk_spred_format`: Validates structure formats in `('pdb', 'mmcif')`.
   - `chk_spred_confidence_provenance`: Validates provenance tiers in `('adapter_verified', 'user_declared', 'unverified')`.
   - `chk_spred_plddt_range`: Validates `mean_plddt` in $[0.0, 100.0]$ when not null.
   - `chk_spred_structure_sha256_format`: Validates hex SHA-256 (64 characters, lowercase hex).
   - `chk_spred_completed_artifacts`: Requires non-null `output_structure_path` and `output_structure_format` for `status = 'completed'`.
   - `chk_spred_pending_running_no_artifacts`: Ensures `output_structure_path` and `structure_file_sha256` remain null for `pending` or `running` states.
6. **Tests & Test Evidence:**
   - 21 focused structure persistence tests in `tests/persistence/test_structure_persistence.py` (**21 passed**).
   - Complete persistence test suite: **58 passed, 1 warning** in 1.01s.
   - Backend regression suite: **162 passed, 2 skipped, 1 warning** in 9.96s.
7. **Git Preservation:** All 17 pre-existing modified tracked files preserved untouched; 0 staged changes.

---

## 2. Files Created and Modified

### Created Files
- `backend/persistence/models/structure.py`: SQLAlchemy ORM model `StructurePredictionModel`.
- `backend/persistence/repositories/structure_repo.py`: Repository `StructurePredictionRepository`.
- `tests/persistence/test_structure_persistence.py`: 21 focused unit and constraint tests.
- `docs/STAGE_2B_STEP_7E_MILESTONE_1C_B_STRUCTURE_PREDICTION_PERSISTENCE_IMPLEMENTATION.md`: This implementation report.

### Modified Files (Persistence Layer Only)
- `backend/persistence/models/generation.py`: Added `structure_predictions` relationship to `CandidateModel`.
- `backend/persistence/models/__init__.py`: Exported `StructurePredictionModel`.
- `backend/persistence/repositories/__init__.py`: Exported `StructurePredictionRepository`.
- `backend/persistence/__init__.py`: Exported `StructurePredictionModel` and `StructurePredictionRepository`.

---

## 3. Actual Structural Prediction Source Findings

Inspection of `structure_prediction/models.py`, `structure_prediction/manager.py`, and related modules revealed the exact operational semantics:
- **Prediction Lifecycle:** Valid statuses are `pending`, `running`, `completed`, `failed`, `cancelled`.
- **Prediction Request:** Contains `candidate_id`, `input_sequence`, `sequence_sha256`, `predictor_name`, `prediction_parameters` (e.g. `num_recycles`), and `metadata`.
- **Prediction Result:** Contains `prediction_id`, `candidate_id`, `predictor_name`, `predictor_version`, `checkpoint_version`, `prediction_timestamp`, `prediction_status`, `output_structure_path`, `output_structure_format` (`pdb` or `mmcif`), `structure_file_sha256`, `confidence_metadata`, `warnings`, `errors`, and `is_mock`.
- **Confidence Provenance:** Confidence tiers include `adapter_verified`, `user_declared`, and `unverified`. Per-residue pLDDT is $[0.0, 100.0]$ with `mean_plddt`. PAE is indexed by `candidate_sequence` or `structure_residue_order` with optional matrix storage path.
- **Scientific Safety:** Confidence cannot be assumed to be universally available. Heuristic predictors or mock predictors may lack pLDDT or PAE. Output structure paths and SHA-256 hashes exist only upon completion.

---

## 4. Existing Prediction Cache Findings

The codebase currently contains `structure_prediction/prediction_cache.py`, which manages an ephemeral SQLite cache (`predictions` table) keyed by `cache_key = compute_prediction_cache_key(...)`.
- **Relationship to Central Persistence:**
  - `prediction_cache.py` acts as a computational cache intended to prevent re-running expensive structure prediction inference for identical sequence + predictor + parameter tuples.
  - The central database table `structure_predictions` serves as the authoritative, durable relational record linking candidate identities (`candidates.candidate_id`) to prediction attempts, lifecycle states, scientific provenance, and evaluation records.
  - Unlike `prediction_cache.py`, the central persistence table preserves multiple repeated attempts with identical parameters, historical failed attempts with error messages, pending/running jobs, and strict foreign keys to `candidates`.
  - In Milestone 1C-B, `prediction_cache.py` was neither modified nor deleted, maintaining 100% backward compatibility.

---

## 5. Final Model Schema

The compiled DDL generated for SQLite by SQLAlchemy:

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

---

## 6. Database Constraints and Index Verification

The schema constraints were tested against an in-memory SQLite database:
1. **Primary Key:** `prediction_id` (unique, non-null).
2. **Foreign Key:** `candidate_id` references `candidates.candidate_id` with `ON DELETE RESTRICT`. Deleting a candidate with existing predictions is rejected by SQLite (`IntegrityError`). Non-existent candidate references are rejected.
3. **Status Check:** Invalid statuses (e.g. `'in_progress'`) are rejected.
4. **Format Check:** Output format restricted to `pdb` or `mmcif` (or NULL).
5. **pLDDT Check:** Restricted to $[0.0, 100.0]$ when present.
6. **SHA-256 Check:** If provided, must be a 64-character lowercase hex string; malformed hashes are rejected.
7. **Lifecycle Artifact Checks:**
   - Completed predictions require non-null `output_structure_path` and `output_structure_format`.
   - Pending/running predictions cannot have premature structure paths or checksums.

---

## 7. Repository Contract

`StructurePredictionRepository` (`backend/persistence/repositories/structure_repo.py`) adheres strictly to IPDP-2 persistence conventions:
- **`create(...) -> StructurePredictionModel`**: Flushes the session, but **never** commits. Leaves transaction ownership to the caller.
- **`get_by_id(prediction_id: str) -> Optional[StructurePredictionModel]`**: Retrieves by primary key.
- **`list_by_candidate(candidate_id: str) -> List[StructurePredictionModel]`**: Returns candidate predictions ordered chronologically (`created_at` ascending).
- **`filter_by_predictor(candidate_id: str, predictor_name: str) -> List[StructurePredictionModel]`**: Filtered by predictor name.
- **`filter_by_status(candidate_id: str, status: str) -> List[StructurePredictionModel]`**: Filtered by status.
- **`list_history(candidate_id: str, predictor_name: Optional[str] = None) -> List[StructurePredictionModel]`**: Returns history ordered newest first (`created_at.desc()`), preventing overwrites.

---

## 8. Test Commands and Results

All test runs were executed using the active project virtual environment (`.venv\Scripts\python.exe`):

### 1. Focused Structural Persistence Tests
- **Command:** `pytest tests/persistence/test_structure_persistence.py -v`
- **Exit Code:** `0`
- **Result:** `21 passed in 0.37s`

### 2. Complete Persistence Test Suite
- **Command:** `pytest tests/persistence/ -v`
- **Exit Code:** `0`
- **Result:** `58 passed, 1 warning in 1.01s`
- **Warning:** Expected collision rejection warning in `test_models_and_constraints.py`.

### 3. Backend Regression Suite
- **Command:** `pytest tests/backend/ -q`
- **Exit Code:** `0`
- **Result:** `162 passed, 2 skipped, 1 warning in 9.96s`
- **Regressions:** Zero regressions.

---

## 9. Migration Status

- The existing initial migration `5b6a8b1d5927_initial_sqlite_schema.py` was preserved untouched.
- Alembic autogeneration was verified against an upgraded database: it successfully and cleanly detected `structure_predictions` (and its 3 indexes) alongside `property_predictions`.
- Migration authoring is deferred to **Milestone 1C-D** (Consolidated Alembic Migration), as designed.

---

## 10. Git Preservation Evidence

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0`
- **Modified Tracked Files Count:** Exactly `17` (pre-existing modifications preserved).
- **Untracked File Count:** `292` (includes new implementation files, test file, audit, and report).

---

## 11. Known Limitations

1. **Storage Decoupling:** `StructurePredictionModel` records artifact file paths and checksums, but does not manage filesystem storage, file deletion, or artifact download leases. Artifact naming based on `prediction_id` (e.g. `data/structures/{prediction_id}.pdb`) is recommended for future service wiring.
2. **Evaluation Decoupling:** Structural evaluation metrics (RMSD, TM-score) are not part of `structure_predictions`; they will be modeled in `structural_evaluations` during Milestone 1C-C.
3. **Alembic Migration Deferred:** Production tables for `structure_predictions` will be created during the consolidated Milestone 1C-D migration.

---

## 12. Readiness Verdict for Milestone 1C-C

### **READY FOR MILESTONE 1C-C**

The structural prediction persistence foundation is complete, robust, and verified. The repository is ready to proceed to **Milestone 1C-C (Structural Evaluation Persistence Implementation)**.
