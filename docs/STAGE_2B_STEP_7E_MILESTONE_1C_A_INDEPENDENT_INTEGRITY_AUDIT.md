# Stage 2B – Step 7E – Milestone 1C-A: Independent Property Prediction Persistence Integrity Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Independent Technical Auditor (Antigravity)  
**Execution Context:** Strictly read-only independent technical audit  

---

## 1. Executive Verdict

### **ACCEPTED — READY FOR MILESTONE 1C-B**

The independent technical audit of **Milestone 1C-A (Property Prediction Persistence Implementation)** confirms that the new `PropertyPredictionModel` and `PropertyPredictionRepository` correctly and robustly extend the accepted Milestone 1B SQLite persistence foundation without any regression or integrity defect.

### Summary of Audit Findings
1. **Git Preservation:** Current branch is `feature/esmif1-adapter`, HEAD is `552906c79677f0c5f7134175285358289919dc95`. Exactly 0 staged changes. All 17 pre-existing modified tracked files remain preserved.
2. **Scientific Output Semantics:** Persisted fields faithfully represent actual TmProt ($T_m$ in °C, computational ML estimate, unmodeled environmental factors) and NetSolP (sigmoid-transformed solubility probability in $[0.0, 1.0]$, auxiliary usability probability in $[0.0, 1.0]$, $E. coli$ expression propensity) contracts. The schema does not confuse estimates with experimental assays or probabilities with raw logits.
3. **Database Integrity & SQLite Behavior:** In-memory SQLite constraint tests independently proved that all 10 core data-integrity checks pass: multiple predictions per candidate, multiple model versions, repeated runs, failed predictions with nullable outputs, database-level status validation, NULL-safe CHECK constraints, scientifically bounded solubility/usability ranges, history preservation, and foreign key enforcement (`ON DELETE RESTRICT`).
4. **Repository Contract:** `PropertyPredictionRepository` methods adhere strictly to the caller-managed transaction convention (`session.flush()`, no `session.commit()`). History listing returns stable orderings (chronological or reverse-chronological) without overwriting or collapsing prior evaluations.
5. **Milestone 1B Regressions:** All existing Milestone 1B models (`GenerationModel`, `CandidateModel`, `GenerationCandidateModel`), candidate deduplication, SHA-256 identity validation, collision detection, and repository return contracts `(candidate, created)` remain 100% intact. `CandidateModel` has not regained custom iteration behavior.
6. **Test Suite Execution:** Independently executed test suites:
   - Focused property persistence tests: **14 passed** in 0.22s.
   - Complete persistence test suite: **37 passed, 1 warning** in 0.70s.
   - Backend test regression suite: **162 passed, 2 skipped, 1 warning** in 10.00s.
7. **Migration Readiness:** Alembic autogenerate cleanly detects `property_predictions` and its 3 indexes against the initial schema revision (`5b6a8b1d5927`). The initial migration script was not modified. Migration authoring is properly deferred to Milestone 1C-D as planned.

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
- **Untracked File Count (`git status --short -uall`):** `288` (matches reported post-Milestone 1C-A count). No files were overwritten or destroyed.

---

## 3. Source Files Inspected

The following files were inspected line-by-line during this independent audit:
- `backend/persistence/models/property.py` (97 lines)
- `backend/persistence/repositories/property_repo.py` (115 lines)
- `backend/persistence/models/__init__.py` (17 lines)
- `backend/persistence/repositories/__init__.py` (17 lines)
- `backend/persistence/__init__.py` (28 lines)
- `backend/persistence/models/generation.py` (139 lines)
- `backend/persistence/models/base.py` (15 lines)
- `backend/persistence/session.py` (114 lines)
- `backend/persistence/config.py` (50 lines)
- `tests/persistence/test_property_persistence.py` (475 lines, 14 test cases)
- `tests/persistence/conftest.py` (41 lines)
- `property_prediction/solubility/netsolp_adapter.py` (relevant parsing and result classes)
- `property_prediction/thermostability/schemas.py` (relevant TmProt manifest and error schemas)
- `docs/STAGE_2B_STEP_7E_MILESTONE_1C_A_PROPERTY_PREDICTION_PERSISTENCE_IMPLEMENTATION.md`

---

## 4. Actual TmProt and NetSolP Output Semantics

### TmProt Output Semantics Verification
- **Upstream Model Identifier:** `loschmidt/TmProt` (adapter commit `02d4c12b39ffae8a6cde64a401210390ea9cb23f`) on base model `facebook/esm2_t33_650M_UR50D` (commit `08e4846e537177426273712802403f7ba8261b6c`).
- **Predicted Quantity:** In silico estimate of protein melting temperature ($T_m$) in degrees Celsius (`°C`).
- **Domain & Limitations:** Sequence length untruncated limit is 510 residues. Upstream benchmark evaluations indicate RMSE 14–15 °C on independent non-proteomics enzyme datasets (FireProt, BRENDA, HLD). Environmental parameters (pH, ionic strength, cofactor binding) are not modeled.
- **Persistence Mapping:**
  - `prediction_type`: `'thermostability'` (or `'melting_temperature'`).
  - `predictor_name`: `'TmProt'`.
  - `raw_score`: Predicted melting temperature in °C. Unbounded above 0 °C (allows thermophilic enzymes > 100 °C).
  - `units`: `'°C'`.
  - `higher_is_better`: `True`.
  - `method_category`: `'computational_ml'`.
  - `score_interpretation`: Explicitly clarifies that the score is a computational machine learning estimate, distinguishing it from wet-lab experimental calorimetry measurements.

### NetSolP Output Semantics Verification
- **Upstream Model Identifier:** `tvinet/NetSolP-1.0@PredictionServer` (variants `ESM1b`, `ESM12`, `Distilled`).
- **Predicted Quantity:** Probability of protein solubility upon heterologous expression in *Escherichia coli*.
- **Post-Sigmoid Transformation:** Upstream CSV contract outputs `predicted_solubility` (post-sigmoid probability) and optional `predicted_usability`.
- **Domain & Limitations:** Predicts binary solubility propensity in an *E. coli* expression context, not universal thermodynamic solubility or reversible folded state solubility.
- **Persistence Mapping:**
  - `prediction_type`: `'solubility'`.
  - `predictor_name`: `'NetSolP'`.
  - `raw_score`: `predicted_solubility` bounded strictly to $[0.0, 1.0]$ via database CHECK constraint.
  - `auxiliary_score`: `predicted_usability` bounded strictly to $[0.0, 1.0]$ via database CHECK constraint.
  - `units`: `'dimensionless'`.
  - `higher_is_better`: `True`.
  - `method_category`: `'computational_ml'`.
  - `score_interpretation`: Explicitly records that the score reflects solubility propensity in an *E. coli* expression system.

---

## 5. Model Schema and Database Integrity Audit

### Generated DDL Schema
The compiled DDL generated by SQLAlchemy for SQLite matches the specification exactly:
```sql
CREATE TABLE property_predictions (
	property_prediction_id VARCHAR(64) NOT NULL, 
	candidate_id VARCHAR(72) NOT NULL, 
	prediction_type VARCHAR(32) NOT NULL, 
	predictor_name VARCHAR(64) NOT NULL, 
	predictor_version VARCHAR(32) NOT NULL, 
	model_variant VARCHAR(64), 
	checkpoint_version VARCHAR(64), 
	status VARCHAR(32) NOT NULL, 
	raw_score FLOAT, 
	normalized_score FLOAT, 
	auxiliary_score FLOAT, 
	units VARCHAR(32), 
	higher_is_better BOOLEAN NOT NULL, 
	method_category VARCHAR(32) NOT NULL, 
	score_interpretation TEXT, 
	is_mock BOOLEAN NOT NULL, 
	error_message TEXT, 
	execution_metadata JSON, 
	created_at DATETIME NOT NULL, 
	completed_at DATETIME, 
	PRIMARY KEY (property_prediction_id), 
	CONSTRAINT chk_ppred_status CHECK (status IN ('predicted', 'skipped', 'failed')), 
	CONSTRAINT chk_ppred_type CHECK (prediction_type IN ('thermostability', 'solubility', 'melting_temperature')), 
	CONSTRAINT chk_ppred_category CHECK (method_category IN ('computational_ml', 'computational_heuristic')), 
	CONSTRAINT chk_ppred_raw_score_status CHECK ((status = 'predicted' AND raw_score IS NOT NULL) OR (status IN ('failed', 'skipped') AND raw_score IS NULL)), 
	CONSTRAINT chk_ppred_solubility_range CHECK (prediction_type != 'solubility' OR status != 'predicted' OR (raw_score >= 0.0 AND raw_score <= 1.0)), 
	CONSTRAINT chk_ppred_usability_range CHECK (auxiliary_score IS NULL OR (auxiliary_score >= 0.0 AND auxiliary_score <= 1.0)), 
	FOREIGN KEY(candidate_id) REFERENCES candidates (candidate_id) ON DELETE RESTRICT
);
```

### Verification of the 10 Required Integrity Checks

| # | Check Description | Verification Method | Outcome |
|---|---|---|---|
| 1 | Multiple TmProt predictions per candidate | In-memory SQLite test | **PASSED** (independent IDs allow multiple runs) |
| 2 | Multiple NetSolP predictions per candidate | In-memory SQLite test | **PASSED** (no spurious candidate-level uniqueness) |
| 3 | Multiple model versions per property | In-memory SQLite test | **PASSED** (`predictor_version` and `model_variant` tracked) |
| 4 | Repeated execution of same model version | In-memory SQLite test | **PASSED** (historical re-runs preserved) |
| 5 | Failed predictions stored with nullable outputs | In-memory SQLite test | **PASSED** (`status='failed'` requires `raw_score IS NULL`) |
| 6 | Invalid statuses rejected by database | In-memory SQLite test | **PASSED** (`chk_ppred_status` triggers `IntegrityError`) |
| 7 | Correct NULL handling in CHECK constraints | In-memory SQLite test | **PASSED** (`chk_ppred_raw_score_status` enforces NULL consistency) |
| 8 | Score ranges restricted only where justified | In-memory SQLite test | **PASSED** (solubility/usability in $[0.0, 1.0]$; $T_m$ unrestricted) |
| 9 | History preservation without overwrites | In-memory SQLite test | **PASSED** (historical records queried chronologically) |
| 10 | Foreign key enforcement on `candidate_id` | In-memory SQLite test with `PRAGMA foreign_keys=ON` | **PASSED** (nonexistent `candidate_id` rejected; `ON DELETE RESTRICT`) |

---

## 6. Repository Contract Audit

Inspection of `PropertyPredictionRepository` in `backend/persistence/repositories/property_repo.py`:

1. **Transaction Boundaries:**
   - Methods call `self._session.flush()`, **never** `self._session.commit()`.
   - Transaction commit/rollback ownership remains entirely with the caller (e.g. `session_scope` or service layer).
2. **Creation (`create`):**
   - Takes explicit arguments, instantiates `PropertyPredictionModel`, adds to session, and flushes.
   - Assigns defaults: `higher_is_better=True`, `method_category="computational_ml"`, `is_mock=False`.
3. **Retrieval (`get_by_id`):**
   - Retrieves directly using `self._session.get(PropertyPredictionModel, property_prediction_id)`.
   - Returns `Optional[PropertyPredictionModel]`.
4. **Candidate-Specific Listings (`list_by_candidate`):**
   - Queries `PropertyPredictionModel` filtered by `candidate_id`, ordered ascending by `created_at`.
5. **Filtering Methods (`filter_by_type`, `filter_by_predictor`):**
   - Queries filtered by `candidate_id` and either `prediction_type` or `predictor_name`.
   - Ordered chronologically by `created_at`.
6. **History Listing (`list_history`):**
   - Orders descending (`created_at.desc()`), returning newest prediction first.
   - Accepts optional `prediction_type` filter.
   - Does not collapse, overwrite, or mutate prior records.
7. **No Full-Object Update or Generic CRUD Abstractions:**
   - There are no dangerous full-object update methods or bloated generic abstractions that could accidentally overwrite unrelated prediction results.

---

## 7. Model Registration and Milestone 1B Regression Audit

1. **Package Exports and Imports:**
   - `backend/persistence/models/__init__.py` imports and exposes `PropertyPredictionModel` in `__all__`.
   - `backend/persistence/repositories/__init__.py` imports and exposes `PropertyPredictionRepository` in `__all__`.
   - `backend/persistence/__init__.py` imports and exposes both `PropertyPredictionModel` and `PropertyPredictionRepository`.
   - Zero circular imports detected.
2. **SQLAlchemy Metadata Registration:**
   - Verified that `Base.metadata.tables` contains:
     - `generations`
     - `candidates`
     - `generation_candidates`
     - `property_predictions`
3. **Candidate Relationship and Invariants:**
   - In `backend/persistence/models/generation.py`, `CandidateModel.property_predictions` is defined with `passive_deletes=True`.
   - `CandidateModel` has **no** `__iter__`, `_created`, or `created` property.
   - `CandidateRepository.create_or_get(seq)` consistently returns `(CandidateModel, bool)`.
   - Candidate normalization (stripping whitespace, uppercasing) and SHA-256 calculation remain unchanged.
   - Collision protection raising `CandidateSequenceCollisionError` remains intact.
   - All 23 Milestone 1B persistence tests continue to pass without modification.

---

## 8. Test Evidence Audit

All test commands were independently executed in the project virtual environment (`.venv\Scripts\python.exe`):

### 1. Focused Property Persistence Suite
- **Command:** `pytest tests/persistence/test_property_persistence.py -v`
- **Exit Code:** `0`
- **Result:** `14 passed in 0.22s`
- **Warnings:** `0`

### 2. Complete Persistence Test Suite
- **Command:** `pytest tests/persistence/ -v`
- **Exit Code:** `0`
- **Result:** `37 passed, 1 warning in 0.70s`
- **Warning Details:**
  `tests/persistence/test_models_and_constraints.py:165: SAWarning: New instance <CandidateModel...> with identity key ... conflicts with persistent instance ...` (expected in simulated collision rejection test).

### 3. Backend Regression Suite
- **Command:** `pytest tests/backend/ -q`
- **Exit Code:** `0`
- **Result:** `162 passed, 2 skipped, 1 warning in 10.00s`
- **Skipped Details:** Real runner tests requiring external assets/GPU as designed.
- **Warning Details:** Duplicate zip entry test in security test suite (`UserWarning: Duplicate name: 'manifest.json'`).

Zero test failures or regressions were observed.

---

## 9. Migration Readiness

1. **Autogeneration Detection:**
   - Alembic MigrationContext was configured against an upgraded SQLite schema (`5b6a8b1d5927`).
   - `alembic.autogenerate.compare_metadata` successfully and cleanly detected:
     - Added table: `property_predictions`
     - Added index: `idx_ppred_candidate`
     - Added index: `idx_ppred_lookup`
     - Added index: `idx_ppred_type`
2. **Initial Migration Preservation:**
   - `backend/persistence/migrations/versions/5b6a8b1d5927_initial_sqlite_schema.py` remains untracked and unmodified from Milestone 1B.
3. **Migration Plan:**
   - Migration authoring is deferred to **Milestone 1C-D**, where a single consolidated migration will introduce `property_predictions`, `structure_predictions`, and `structural_evaluations` together, ensuring atomic migration history.

---

## 10. Defect Classification

No CRITICAL, HIGH, or MEDIUM defects were identified during this audit.

### Documented Minor Observations (LOW / Non-Blocking)
- **Finding ID:** `M1C-A-OBS-01`
- **Severity:** LOW (Maintainability / Documentation Observation)
- **Location:** `backend/persistence/models/property.py:64-65`
- **Observation:** `created_at` and `completed_at` are annotated as `Mapped[Any]` rather than `Mapped[datetime]`.
- **Impact:** None on runtime or SQLite persistence behavior. Timestamps function correctly with default `utc_now`.
- **Recommended Action (Deferred):** Optional typing refinement in a later maintenance cleanup; does not block Milestone 1C-B.

---

## 11. Final Readiness Verdict for Milestone 1C-B

### **ACCEPTED — READY FOR MILESTONE 1C-B**

The persistence layer for property predictions is complete, correct, and independently verified. Development may safely proceed to **Milestone 1C-B (Structural Prediction Persistence Implementation)**.
