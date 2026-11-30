# Stage 2B – Step 7E – Milestone 1C-E2: Property Prediction Persistence Implementation

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Accepted Previous Milestone:** `1C-E1`  
**Implementation Date:** 2026-11-16  

---

## Executive Summary

Milestone 1C-E2 integrates the existing `PropertyService` with the accepted SQLite property prediction persistence layer (`PropertyPredictionModel`, `PropertyPredictionRepository`, `CandidateRepository`, and SQLAlchemy session management). This provides durable persistence for both thermostability (`TmProt`) and solubility (`NetSolP`) predictions while maintaining complete API backward compatibility, historical record preservation, and transaction isolation.

### Final Milestone Verdict
**`PROPERTY PERSISTENCE IMPLEMENTED — READY FOR INDEPENDENT AUDIT`**

---

## 1. Preflight and Repository Integrity Audit

### Git State Verification
- **Branch:** `feature/esmif1-adapter` (confirmed)
- **HEAD:** `552906c79677f0c5f7134175285358289919dc95` (confirmed)
- **Staged Changes:** `0` (clean staging area)
- **Tracked Modified Files:** Exactly 17 files present, unmodified from pre-implementation baseline, unstaged:
  - `ARCHITECTURE.md`
  - `README.md`
  - `backend/schemas/__init__.py`
  - `backend/schemas/candidate.py`
  - `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`
  - `property_prediction/solubility/__init__.py`
  - `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`
  - `sequence_generation/esmif1/adapter.py`
  - `sequence_generation/proteinmpnn/adapter.py`
  - `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`
  - `stability_analysis/__init__.py`
  - `structure_evaluation/__init__.py`
  - `structure_prediction/__init__.py`

### Database State Verification (`data/ipdp.db`)
- **File Size:** Exactly `53,248 bytes` (unmodified)
- **Current Alembic Revision:** `5b6a8b1d5927`
- **Row Counts in Production Database:**
  - `alembic_version`: 1 row (`5b6a8b1d5927`)
  - `candidates`: 0 rows
  - `generations`: 0 rows
  - `generation_candidates`: 0 rows
- **Status:** Pristine; no writes occurred during test suite execution.

---

## 2. Architecture and Integration Implementation

### 2.1 Component Architecture & Session Scope Injection
[backend/services/property_service.py](file:///D:/IPDP-2/backend/services/property_service.py) was updated to support optional SQLAlchemy session factories:
- Added `session_factory: Optional[sessionmaker[Session]] = None` parameter to `__init__`.
- Provided `set_session_factory(factory)` method for runtime lifecycle management and test dependency injection.
- Re-exports `session_scope` context manager from `backend.persistence.session` to guarantee automatic transaction commit, exception rollback, and session closure.

### 2.2 Canonical Candidate ID Resolution and Foreign Key Integrity
The database schema (`property_predictions.candidate_id`) enforces a foreign key against `candidates.candidate_id` (`String(72)`), requiring the canonical 69-character SHA-256 identifier format (`cand_<64 hex sha256>`).
- Implemented `_resolve_candidate_model(cand_repo, session, cand)`:
  1. Resolves candidate identity whether presented with a 17-character public ID (`cand_<12 hex>`) or a 69-character canonical ID (`cand_<64 hex>`) using `CandidateRepository.get_by_id()`.
  2. If candidate is absent from the database, it resolves or creates a canonical `CandidateModel` using SHA-256 calculation on the sequence text.
  3. If sequence text cannot be canonically normalized (e.g. sequence failure tests with `'X'`), it persists the unnormalized sequence with `status="failed"`.
  4. Validates that the sequence text matches the candidate record, raising `CandidateSequenceCollisionError` on discrepancy or ambiguous 17-character prefix collisions.

### 2.3 NetSolP Solubility Persistence
In `PropertyService.predict_generation_solubility()`:
1. **Inference Outside Transaction:** `self._netsolp_adapter.predict_batch()` executes before opening any database transaction.
2. **Transaction Scope:** Opened via `session_scope(self._session_factory)`.
3. **Record Construction:**
   - Generates unique ID: `ppred_sol_<32 hex>`.
   - Resolves canonical `CandidateModel`.
   - Safely extracts raw solubility score $[0.0, 1.0]$.
   - Safely extracts auxiliary usability score $[0.0, 1.0]$ from provenance metadata.
   - Sets `method_category="computational_ml"`, `units="dimensionless"`, `higher_is_better=True`.
   - Accurately persists `is_mock` flag and failure error messages.
4. **Failure Rollback:** If persistence fails, the transaction is rolled back, the database remains unmodified, and HTTP 500 is raised.
5. **Post-Commit Cache Update:** In-memory `CandidateRecord` and cache updates execute strictly after successful database commit.

### 2.4 TmProt Thermostability Persistence
In `PropertyService.import_generation_thermostability()`:
1. **Ingestion & Validation Outside Transaction:** `self.tmprot_importer.import_from_archive_or_path()` parses return archive, verifies manifest, and validates hashes outside the transaction.
2. **Transaction Scope:** Atomic persistence via `session_scope(self._session_factory)`.
3. **Record Construction:**
   - Generates unique ID: `ppred_tm_<32 hex>`.
   - Resolves canonical `CandidateModel`.
   - Persists raw melting temperature score in `°C`.
   - Persists `adapter_revision` and base model identifiers in execution metadata.
4. **Historical & Non-Fabrication Guarantees:**
   - Only evaluated candidates receive persisted rows.
   - Unpredicted candidates in the generation do not receive fabricated prediction rows.
5. **Post-Commit Cache Update:** In-memory candidate containers update strictly after database transaction commit.

### 2.5 Historical Record Preservation
- Repeated predictions or imports for the same candidate do **not** overwrite or mutate existing database rows.
- Each evaluation creates a new row with a distinct `property_prediction_id` and timestamp.
- Added `PropertyService.get_candidate_prediction_history(candidate_id, prediction_type)` which queries `PropertyPredictionRepository.list_by_candidate()` and returns detached entity models.

### 2.6 Reconstruction Across Service Recreation
- In `PropertyService.get_generation_property_status()`, if a generation result is absent from in-memory cache, it retrieves candidates and property predictions from the database via `CandidateRepository` and `PropertyPredictionRepository`.
- Reconstructs typed `PropertyScoreResult` objects from persisted `PropertyPredictionModel` records using `_score_result_from_model()`, restoring generation property prediction status losslessly.

---

## 3. Dedicated Persistence Test Suite

Created [tests/persistence/test_property_service_persistence.py](file:///D:/IPDP-2/tests/persistence/test_property_service_persistence.py) covering 10 comprehensive persistence integration tests:

1. `test_1_public_id_resolves_to_canonical_db_id`: Confirms that 17-character public ID resolves to canonical 69-character candidate row as foreign key in `property_predictions`.
2. `test_2_candidate_sequence_mismatch_rejected`: Confirms that candidate sequence text mismatch raises `CandidateSequenceCollisionError`.
3. `test_3_ambiguous_short_id_raises_collision`: Confirms that prefix collision across candidate records raises collision error.
4. `test_4_successful_netsolp_persisted_with_metadata`: Confirms raw score ($0.742$), auxiliary usability ($0.815$), and metadata persistence.
5. `test_5_failed_netsolp_attempt_persisted`: Confirms failed prediction attempt persists with `status="failed"`, `raw_score=None`, and `error_message`.
6. `test_6_repeated_netsolp_creates_separate_historical_records`: Confirms repeated evaluations create distinct historical rows without mutating prior records.
7. `test_7_propertyservice_recreation_preserves_prediction_history`: Confirms new service instance retrieves full prediction history from SQLite.
8. `test_8_valid_imported_tmprot_persisted`: Confirms valid imported TmProt prediction persists with units `°C` and target metadata.
9. `test_9_missing_candidate_in_import_not_fabricated`: Confirms omitted candidate in partial import receives zero fabricated rows.
10. `test_10_atomicity_and_rollback_on_persistence_failure`: Confirms that persistence exceptions trigger full transaction rollback without modifying memory cache.

---

## 4. Test Verification Results

All tests across persistence, property prediction, and backend API suites were executed against the virtual environment (`D:\IPDP-2\.venv\Scripts\python.exe`):

| Test Suite | Commands Executed | Result |
| :--- | :--- | :--- |
| **Property Service Persistence** | `pytest tests/persistence/test_property_service_persistence.py -v` | **10 Passed** (0.82s) |
| **Property Service & Property API** | `pytest tests/property_prediction/test_property_service.py tests/backend/test_property_api.py -v` | **31 Passed** (5.58s) |
| **Property Import Security** | `pytest tests/backend/test_property_import_security.py -v` | **15 Passed** (5.47s) |
| **All Persistence Tests** | `pytest tests/persistence/ -v` | **98 Passed** (3.90s) |
| **All Backend Tests** | `pytest tests/backend/ -v` | **162 Passed**, 2 skipped (14.30s) |
| **All Property Prediction Tests** | `pytest tests/property_prediction/ -v` | **144 Passed**, 1 skipped (25.07s) |

---

## 5. Scope Boundary Compliance Confirmation

- **Structure Prediction Persistence:** Not implemented (reserved for future milestone).
- **Structural Evaluation Persistence:** Not implemented (reserved for future milestone).
- **Artifact Persistence:** Not implemented (reserved for future milestone).
- **Frontend Changes:** None performed.
- **Git State:** No commit or push performed; all 17 tracked modified files preserved unstaged.

---

## 6. Implementation Verdict

**`PROPERTY PERSISTENCE IMPLEMENTED — READY FOR INDEPENDENT AUDIT`**
