# Stage 2B – Step 7E – Milestone 1C-A: Property Prediction Persistence Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Date:** 2026-11-16  
**Status:** Complete  
**Deliverable:** Implementation Report for Milestone 1C-A (Property Prediction Persistence)  

---

## 1. Executive Summary

Milestone 1C-A implements the first incremental persistence extension beyond Milestone 1B, introducing durable database models, repository operations, and focused test suites for candidate computational property predictions:
1. **TmProt Thermostability Prediction:** In silico protein melting temperature ($T_m$) estimates in degrees Celsius (°C), preserving model and checkpoint provenance.
2. **NetSolP Solubility Prediction:** Computational $E. coli$ expression solubility probability ($[0.0, 1.0]$) and auxiliary usability scores ($[0.0, 1.0]$).

This milestone strictly implements the database persistence layer (ORM models, check constraints, foreign keys, repositories, and focused persistence tests). It introduces no service-layer mutations, route changes, inference modifications, or Alembic schema modifications.

### Final Readiness Verdict: READY FOR MILESTONE 1C-B

---

## 2. Files Created and Modified

### Created Files
1. `backend/persistence/models/property.py`:
   - Defines `PropertyPredictionModel` mapping the `property_predictions` table.
   - Enforces explicit primary key, `candidates.candidate_id` foreign key with `ON DELETE RESTRICT`, and six NULL-safe check constraints.
2. `backend/persistence/repositories/property_repo.py`:
   - Defines `PropertyPredictionRepository` providing `create`, `get_by_id`, `list_by_candidate`, `filter_by_type`, `filter_by_predictor`, and `list_history` operations.
   - Enforces flush-only semantics without premature commits.
3. `tests/persistence/test_property_persistence.py`:
   - 14 focused tests verifying model instantiation, foreign key enforcement, NULL-safe constraints, numerical validations, multiplicity, rollback, and session lifecycle.
4. `docs/STAGE_2B_STEP_7E_MILESTONE_1C_A_PROPERTY_PREDICTION_PERSISTENCE_IMPLEMENTATION.md`:
   - This implementation report.

### Modified Files (Persistence Package Exports & Relationships)
1. `backend/persistence/models/generation.py`:
   - Added bidirectional relationship `property_predictions` on `CandidateModel` with `passive_deletes=True`.
2. `backend/persistence/models/__init__.py`:
   - Exported `PropertyPredictionModel`.
3. `backend/persistence/repositories/__init__.py`:
   - Exported `PropertyPredictionRepository`.
4. `backend/persistence/__init__.py`:
   - Exported `PropertyPredictionModel` and `PropertyPredictionRepository`.

---

## 3. Actual Property Output Fields Inspected

Source code and schemas for both predictors were inspected directly:

### 3.1 TmProt Thermostability
Inspected `property_prediction/thermostability/schemas.py`:
- **Model Identifier:** `loschmidt/TmProt`
- **Adapter Revision:** `02d4c12b39ffae8a6cde64a401210390ea9cb23f`
- **Base Model:** `facebook/esm2_t33_650M_UR50D` (revision `08e4846e537177426273712802403f7ba8261b6c`)
- **Target Quantity:** `raw_score` representing predicted melting temperature ($T_m$) in degrees Celsius.
- **Units:** Strictly `'°C'`.
- **Optimization Polarity:** `higher_is_better = True`.
- **Status Enum:** `predicted`, `skipped`, `failed`.
- **Scientific Caveat:** In silico estimate with known benchmark generalization error ($\text{RMSE} \approx 14\text{--}15^\circ\text{C}$). Never represented as experimental assay data. Maximum untruncated sequence length is 510 residues.

### 3.2 NetSolP Solubility
Inspected `property_prediction/solubility/netsolp_adapter.py` and `provenance.py`:
- **Model Identifier:** `NetSolP` (`tvinet/NetSolP-1.0@PredictionServer`).
- **Primary Quantity:** `predicted_solubility` (post-sigmoid probability in $[0.0, 1.0]$). Mapped to `raw_score`.
- **Auxiliary Quantity:** `predicted_usability` (optional probability in $[0.0, 1.0]$). Mapped to `auxiliary_score`.
- **Units:** `'dimensionless'`.
- **Optimization Polarity:** `higher_is_better = True`.
- **Model Variants:** `ESM1b` (default), `ESM12`, `Distilled`.
- **Scientific Caveat:** Predicts binary solubility propensity in an $E. coli$ expression context, not universal thermodynamic solubility (e.g. equilibrium solubility in mg/mL).

---

## 4. Final Model Schema: `property_predictions`

### 4.1 Table Definition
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
    higher_is_better BOOLEAN NOT NULL DEFAULT 1,
    method_category VARCHAR(32) NOT NULL DEFAULT 'computational_ml',
    score_interpretation TEXT,
    is_mock BOOLEAN NOT NULL DEFAULT 0,
    error_message TEXT,
    execution_metadata JSON,
    created_at DATETIME NOT NULL,
    completed_at DATETIME,
    PRIMARY KEY (property_prediction_id),
    FOREIGN KEY (candidate_id) REFERENCES candidates (candidate_id) ON DELETE RESTRICT,
    CONSTRAINT chk_ppred_status CHECK (status IN ('predicted', 'skipped', 'failed')),
    CONSTRAINT chk_ppred_type CHECK (prediction_type IN ('thermostability', 'solubility', 'melting_temperature')),
    CONSTRAINT chk_ppred_category CHECK (method_category IN ('computational_ml', 'computational_heuristic')),
    CONSTRAINT chk_ppred_raw_score_status CHECK (
        (status = 'predicted' AND raw_score IS NOT NULL) OR 
        (status IN ('failed', 'skipped') AND raw_score IS NULL)
    ),
    CONSTRAINT chk_ppred_solubility_range CHECK (
        prediction_type != 'solubility' OR status != 'predicted' OR (raw_score >= 0.0 AND raw_score <= 1.0)
    ),
    CONSTRAINT chk_ppred_usability_range CHECK (
        auxiliary_score IS NULL OR (auxiliary_score >= 0.0 AND auxiliary_score <= 1.0)
    )
);

CREATE INDEX idx_ppred_candidate ON property_predictions (candidate_id);
CREATE INDEX idx_ppred_type ON property_predictions (candidate_id, prediction_type);
CREATE INDEX idx_ppred_lookup ON property_predictions (candidate_id, predictor_name, status);
```

### 4.2 Constraint Justifications
1. **`chk_ppred_status`:** Enforces valid state machine values (`predicted`, `skipped`, `failed`).
2. **`chk_ppred_type`:** Enforces valid domain biophysical property types.
3. **`chk_ppred_raw_score_status`:** Enforces NULL-safe semantics: completed predictions must carry a scalar result; failed/skipped predictions must not have fabricated numerical scores.
4. **`chk_ppred_solubility_range`:** Strictly validates that NetSolP probability scores reside within $[0.0, 1.0]$. Does not constrain TmProt melting temperatures, which validly exceed $1.0^\circ\text{C}$.
5. **`chk_ppred_usability_range`:** Validates auxiliary expression scores reside within $[0.0, 1.0]$.
6. **`ON DELETE RESTRICT`:** Prevents accidental cascade deletion of candidate sequences when scientific property predictions reference them.

---

## 5. Repository Methods and Transaction Behavior

Implemented in `backend/persistence/repositories/property_repo.py`:

```python
class PropertyPredictionRepository(BaseRepository):
    def get_by_id(self, property_prediction_id: str) -> Optional[PropertyPredictionModel]: ...
    def create(self, ...) -> PropertyPredictionModel: ...
    def list_by_candidate(self, candidate_id: str) -> List[PropertyPredictionModel]: ...
    def filter_by_type(self, candidate_id: str, prediction_type: str) -> List[PropertyPredictionModel]: ...
    def filter_by_predictor(self, candidate_id: str, predictor_name: str) -> List[PropertyPredictionModel]: ...
    def list_history(self, candidate_id: str, prediction_type: Optional[str] = None) -> List[PropertyPredictionModel]: ...
```

### Transaction Boundaries
- All write operations execute `self._session.add(record)` followed by `self._session.flush()`.
- **Zero repository methods commit transactions.**
- Transaction commitment is strictly owned by the caller (e.g. `with session_scope() as session:`).

---

## 6. Constraint and Index Verification

SQLAlchemy inspection was performed on the generated table:
- **Columns Verified:** All 20 columns mapped with correct types and nullability.
- **Primary Key:** `property_prediction_id` (NOT NULL).
- **Foreign Key:** `candidate_id -> candidates.candidate_id` with `ondelete='RESTRICT'`.
- **Indexes:**
  - `idx_ppred_candidate` on `(candidate_id)`
  - `idx_ppred_type` on `(candidate_id, prediction_type)`
  - `idx_ppred_lookup` on `(candidate_id, predictor_name, status)`

---

## 7. Test Commands and Execution Results

### 7.1 Focused Property Persistence Test Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/test_property_persistence.py -v
```
**Results:** 14 passed in 0.23s
- `test_1_successful_tmprot_record_creation`: PASSED
- `test_2_successful_netsolp_record_creation`: PASSED
- `test_3_multiple_property_predictions_for_one_candidate`: PASSED
- `test_4_multiple_model_versions_for_one_property`: PASSED
- `test_5_repeated_predictions_same_model_version`: PASSED
- `test_6_failed_predictions_with_nullable_outputs`: PASSED
- `test_7_invalid_prediction_status_rejection`: PASSED
- `test_8_foreign_key_enforcement`: PASSED
- `test_9_null_safe_raw_score_constraint`: PASSED
- `test_10_predictor_specific_numerical_validation`: PASSED
- `test_11_historical_record_preservation`: PASSED
- `test_12_repository_filtering_and_retrieval`: PASSED
- `test_13_transaction_rollback`: PASSED
- `test_14_session_closure`: PASSED

### 7.2 Full Persistence Test Suite (Including Milestone 1B Regressions)
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
**Results:** 37 passed, 1 warning in 0.75s (Exit Code: `0`)
- Initial Alembic migration upgrade/downgrade test: PASSED.
- Engine, WAL, and session tests: PASSED.
- Generation, candidate, and provenance tests: PASSED.
- Candidate collision and non-iterable tests: PASSED.
- Property prediction tests: 14/14 PASSED.

### 7.3 Backend Existing Test Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/backend/ -q
```
**Results:** 162 passed, 2 skipped, 1 warning in 10.07s (Exit Code: `0`)
- Zero regressions across existing API endpoints and services.

---

## 8. Migration Status

- **Existing Initial Migration (`5b6a8b1d5927`):** Unmodified and preserved.
- **Milestone 1C-A Migration Position:** In accordance with Section 8 instructions, the initial Alembic migration was **not** edited. The consolidated migration creating all Milestone 1C tables (`property_predictions`, `structure_predictions`, `structural_evaluations`) will be authored during **Milestone 1C-D**.
- In-memory and test-database instances create the table via `Base.metadata.create_all()`.

---

## 9. Git Preservation Evidence

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0`
- **Modified Tracked Files:** Exactly `17` pre-existing modified tracked files preserved untouched:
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
- **Untracked Count (`-uall`):** `288` (includes new model, repo, test, and this report).
- Zero files were staged, committed, pushed, or destructively modified.

---

## 10. Known Limitations & Next Steps

1. **Service Layer Integration:** `PropertyService` in `backend/services/property_service.py` currently continues using its in-memory dictionary cache. Connecting `PropertyService` to `PropertyPredictionRepository` is deferred to Milestone 1D (FastAPI Integration).
2. **Alembic Schema Revision:** Adding the Alembic migration script for `property_predictions` is planned for Milestone 1C-D alongside structural prediction and evaluation tables.

---

### Final Readiness Verdict

> **READY FOR MILESTONE 1C-B**  
> `PropertyPredictionModel` and `PropertyPredictionRepository` are fully implemented, rigorously validated with 14 unit tests, and exhibit 0 regressions across all 37 persistence tests and 162 backend tests.  
> Proceeding to **Milestone 1C-B (Structural Prediction Persistence Implementation)** is authorized.
