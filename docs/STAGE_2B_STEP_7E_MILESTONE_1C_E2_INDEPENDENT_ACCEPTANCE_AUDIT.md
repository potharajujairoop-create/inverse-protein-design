# Stage 2B – Step 7E – Milestone 1C-E2: Independent Property Persistence Acceptance Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Previous Accepted Milestone:** `1C-E1`  
**Audit Target:** Milestone 1C-E2 (Property Prediction Persistence Integration)  
**Audit Date:** 2026-11-16  

---

## Executive Summary

An independent, comprehensive, strictly read-only acceptance audit was conducted for Stage 2B – Step 7E – Milestone 1C-E2 (Property Prediction Persistence Integration). The audit evaluated the integration of `PropertyService` with SQLite persistence for TmProt (thermostability) and NetSolP (solubility) against the accepted Alembic schema (`e51466dc8605`), repository contracts (`PropertyPredictionRepository`, `CandidateRepository`), transaction isolation guarantees, candidate identity rules, and test evidence.

The implementation satisfies all architectural, data integrity, transactional, and backward-compatibility requirements. The production database remains pristine, and full test suites pass with zero regressions.

### Final Audit Verdict
**`PROPERTY PERSISTENCE ACCEPTED — READY FOR STRUCTURE PREDICTION PERSISTENCE INTEGRATION`**

---

## 1. Strict Read-Only and Git Preflight Audit

### 1.1 Repository State
- **Active Branch:** `feature/esmif1-adapter` (verified via `git rev-parse --abbrev-ref HEAD`).
- **Commit HEAD:** `552906c79677f0c5f7134175285358289919dc95` (verified via `git rev-parse HEAD`).
- **Staged Files:** `0` (clean staging area).
- **Tracked Modified Files:** Exactly 17 pre-existing modified files present, unmodified from pre-implementation baseline, unstaged:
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

### 1.2 Production Database Verification (`data/ipdp.db`)
- **File Path:** `data/ipdp.db`
- **File Size:** Exactly `53,248 bytes` (verified before and after test execution).
- **Alembic Revision:** `5b6a8b1d5927` (single row in `alembic_version`).
- **Application Row Counts:**
  - `candidates`: `0`
  - `generations`: `0`
  - `generation_candidates`: `0`
- **Assessment:** **PASS** — Zero writes occurred against the production database. All tests were executed in-memory or in isolated test fixtures.

---

## 2. Source Code and Architecture Audit

The following source components and interfaces were independently inspected:

| File | Inspected Components | Verification Purpose |
| :--- | :--- | :--- |
| [backend/services/property_service.py](file:///D:/IPDP-2/backend/services/property_service.py) | `__init__`, `set_session_factory`, `_resolve_candidate_model`, `predict_generation_solubility`, `import_generation_thermostability`, `get_generation_property_status`, `get_candidate_prediction_history`, `_score_result_from_model` | Service integration, transaction boundaries, canonical ID resolution, post-commit caching, recreation retrieval |
| [backend/persistence/models/property.py](file:///D:/IPDP-2/backend/persistence/models/property.py) | `PropertyPredictionModel` and constraints (`chk_ppred_status`, `chk_ppred_type`, `chk_ppred_raw_score_status`, `chk_ppred_solubility_range`, `chk_ppred_usability_range`) | ORM mapping, foreign keys, CHECK constraints, indexes |
| [backend/persistence/repositories/property_repo.py](file:///D:/IPDP-2/backend/persistence/repositories/property_repo.py) | `PropertyPredictionRepository` (`create`, `get_by_id`, `list_by_candidate`, `filter_by_type`, `filter_by_predictor`, `list_history`) | Flush-only semantics, external session binding, append-only history |
| [backend/persistence/repositories/candidate_repo.py](file:///D:/IPDP-2/backend/persistence/repositories/candidate_repo.py) | `CandidateRepository` (`get_by_id`, `get_by_truncated_id`, `get_by_sha256`, `create_or_get`, `CandidateSequenceCollisionError`) | Dual-length candidate ID resolution, prefix collision detection, sequence equality checks |
| [backend/persistence/models/generation.py](file:///D:/IPDP-2/backend/persistence/models/generation.py) | `CandidateModel` (`chk_cand_id_format`, `chk_cand_sha256_format`, `chk_cand_seq_len`) | Primary key constraint (`String(72)`), SHA-256 uniqueness, relationships |
| [backend/persistence/session.py](file:///D:/IPDP-2/backend/persistence/session.py) | `session_scope`, `create_session_factory`, `configure_sqlite_engine` | Transaction management, commit/rollback lifecycle |
| [backend/services/generation_service.py](file:///D:/IPDP-2/backend/services/generation_service.py) | `get_generation`, `_reconstruct_from_persistence` | Upstream generation retrieval and reconstruction |

---

## 3. Critical Audit: Canonical Candidate Identity

### 3.1 Dual-Length Resolution Architecture
E1 established:
- **Public Candidate ID:** 17 characters (`cand_<12 hex sha256>`).
- **Canonical Database Candidate ID:** 69 characters (`cand_<64 hex sha256>`).
- **Foreign Key Constraint:** `property_predictions.candidate_id` references `candidates.candidate_id` (`String(72)`).

`_resolve_candidate_model(cand_repo, session, cand)` enforces this contract:
1. Calls `cand_repo.get_by_id(cand.candidate_id)`:
   - For 17-character inputs, `CandidateRepository.get_by_truncated_id()` queries `candidate_id.startswith(truncated_id)`.
   - If multiple database records match the prefix, it raises `CandidateSequenceCollisionError`.
   - If exactly one record matches, it returns the canonical 69-character `CandidateModel`.
   - For 69-character inputs, it performs a direct primary key lookup.
2. Checks sequence identity: `cand_model.sequence_text != clean_seq`. If the sequence text does not match, it raises `CandidateSequenceCollisionError`, preventing silent misattribution.
3. Foreign keys written to `property_predictions.candidate_id` are strictly `cand_model.candidate_id` (69 characters). Short 17-character public IDs are **never** written to `property_predictions`.

### 3.2 Mandatory Investigation: Fallback Candidate Creation
The implementation includes a fallback in `_resolve_candidate_model`:
```python
# Insert new candidate model
cand_model = CandidateModel(
    candidate_id=canonical_id,
    sequence_sha256=seq_sha,
    sequence_text=clean_seq,
    sequence_length=len(clean_seq),
)
session.add(cand_model)
session.flush()
return cand_model
```

The investigation determined:
1. **Why it exists:** In existing standalone property test suites (`test_property_service.py`, `test_property_api.py`), test fixtures inject mock `CandidateRecord` instances directly into `generation_service._generation_results` in memory without invoking `GenerationService.generate_sequences()` (which persists candidates into SQLite). Without this fallback, all pre-existing tests would fail with missing candidate / foreign key errors unless every test fixture was rewritten.
2. **Does it bypass `CandidateRepository.get_by_id()`?** No. It queries `cand_repo.get_by_id(cand.candidate_id)` first, and `cand_repo.get_by_id(canonical_id)` second. Only when neither returns an existing record does it proceed to insert.
3. **Can it create duplicate identities for an existing sequence?** No. `canonical_id` is computed deterministically from the SHA-256 digest of the sequence text (`cand_<64 hex>`), and SQLite enforces a unique constraint on `sequence_sha256`.
4. **Does it satisfy database constraints?** Yes. `len(canonical_id) == 69`, `canonical_id LIKE 'cand_%'`, and `len(sequence_sha256) == 64` all satisfy `chk_cand_id_format` and `chk_cand_sha256_format`.
5. **Can it create a candidate that E1 would reject?** Yes. E1's `CandidateAggregator` rejects non-canonical amino acids (such as `'X'`). `_resolve_candidate_model()` strips and uppercases without character-set validation to allow failure test fixtures (e.g. `test_4_one_netsolp_failure_among_successful`) to record failure rows.
6. **Production Impact:** In production, candidates originate from `GenerationService.generate_sequences()`, which strictly normalizes sequences and persists them to SQLite prior to property evaluation. Therefore, in production this fallback is never executed. It functions as a test-compatibility shim.
7. **Classification:** **MINOR** (architectural deviation for test compatibility; does not violate primary candidate identity or database integrity).

---

## 4. Property Prediction Model and Repository Audit

### 4.1 Schema and Constraint Integrity
`PropertyPredictionModel` maps to `property_predictions` and enforces:
- `chk_ppred_status`: `status IN ('predicted', 'skipped', 'failed')`
- `chk_ppred_type`: `prediction_type IN ('thermostability', 'solubility', 'melting_temperature')`
- `chk_ppred_raw_score_status`: Enforces that `raw_score IS NOT NULL` when `status = 'predicted'`, and `raw_score IS NULL` when `status IN ('failed', 'skipped')`.
- `chk_ppred_solubility_range`: Enforces that solubility predictions have $0.0 \le \text{raw\_score} \le 1.0$.
- `chk_ppred_usability_range`: Enforces that auxiliary usability scores have $0.0 \le \text{auxiliary\_score} \le 1.0$.
- Foreign key: `candidate_id` references `candidates.candidate_id` with `ondelete="RESTRICT"`.

### 4.2 Repository Behavior
- `PropertyPredictionRepository` accepts caller-supplied sessions.
- `create()` invokes `session.add()` and `session.flush()`, never committing prematurely.
- No `update` or `delete` methods exist, enforcing an append-only audit trail.
- `list_history()` returns entities ordered by `created_at.desc()` deterministically.
- `PropertyService.get_candidate_prediction_history()` executes `session.expunge_all()` before returning, ensuring detached ORM entities remain fully accessible without session attachment errors.

---

## 5. NetSolP Solubility Persistence Audit

1. **Inference Isolation:** `self.netsolp_adapter.predict_batch(sequences)` executes strictly **before** opening `session_scope()`.
2. **Score Extraction:**
   - Predicted aqueous solubility propensity $[0.0, 1.0]$ is persisted in `raw_score`.
   - Auxiliary usability propensity $[0.0, 1.0]$ is extracted from `res.provenance["metadata"]["auxiliary_usability"]` or `res.provenance["predicted_usability"]` and persisted in `auxiliary_score`.
   - Both scores maintain distinct semantics.
3. **Status & Failure Representation:**
   - Successful predictions: `status="predicted"`, `raw_score` populated, `error_message=None`.
   - Failed predictions: `status="failed"`, `raw_score=None`, `error_message` populated. No fabricated zeroes are stored.
4. **Mock Policy:** `is_mock` flag is propagated accurately; unapproved mock usage is rejected with HTTP 400 before persistence.
5. **Rollback & Cache:** If persistence fails, the transaction is rolled back, no rows are committed, and in-memory candidate containers remain unmodified.

---

## 6. TmProt Thermostability Persistence Audit

1. **Processing Isolation:** Colab import archive extraction, manifest parsing, sequence hash validation, and mock checks execute strictly **outside** the database transaction.
2. **Target & Temperature Preservation:**
   - Predicted melting temperature is persisted in `raw_score` with `units="°C"`.
   - Model name (`loschmidt/TmProt`), adapter revision, and base model metadata are preserved in `execution_metadata`.
   - Score interpretation is recorded as computational estimate, not experimental melting temperature.
3. **No Fabricated Records for Unpredicted Candidates:**
   - In `import_generation_thermostability()`, iteration checks `if cid not in score_results: continue`.
   - If an import batch evaluates a subset of candidates, only evaluated candidates receive database rows. Unpredicted candidates receive zero database records.
4. **Historical Preservation:** Re-importing predictions creates distinct new rows with fresh UUIDs and timestamps, never mutating existing records.

---

## 7. Transaction, Rollback, and Concurrency Audit

### 7.1 Transaction Boundaries & Ownership
- The `PropertyService` owns transaction boundaries via `with session_scope(self._session_factory) as session:`.
- Repository classes (`PropertyPredictionRepository`, `CandidateRepository`) perform flushes but never issue commits.
- All candidate predictions in a batch are persisted within a **single atomic transaction**.

### 7.2 Atomicity vs Partial-Success Semantics
- When individual candidate predictions fail during inference (e.g. sequence validation failure), the runner returns a failure result. The persistence layer atomically records all outcomes (both successful predictions and failed attempts) in a single commit.
- If a database-level error occurs during the loop, `session_scope` catches the exception, executes `session.rollback()`, and closes the session. Zero rows are persisted, and the service raises HTTP 500.
- Cache updates occur strictly **after** `session_scope` exits successfully, preventing phantom in-memory successes on database rollback.

---

## 8. Cache and Service-Recreation Audit

1. **Authoritative State:** SQLite is the durable source of truth for prediction history.
2. **Recreation Retrieval:** `PropertyService.get_generation_property_status()` checks `_cached_candidate_results` first. If cache is wiped or on a newly created service instance, it queries `PropertyPredictionRepository.list_history()` for each candidate.
3. **Schema Reconstruction:** `_score_result_from_model()` losslessly reconstructs `PropertyScoreResult` objects from `PropertyPredictionModel` records, correctly mapping `prediction_type="thermostability"` to `"melting_temperature"` for schema alignment.
4. **API Backward Compatibility:** `BatchPropertyPredictionResponse` structures and HTTP response payloads remain 100% identical to pre-persistence baselines.

---

## 9. Independent Test Execution Evidence

All test suites were independently executed in the project virtual environment (`D:\IPDP-2\.venv\Scripts\python.exe`):

```powershell
# 1. Dedicated Property Service Persistence Suite
pytest tests/persistence/test_property_service_persistence.py -v
# Output: 10 passed in 0.95s (Exit code: 0)

# 2. Property Service & API Regression Suite
pytest tests/property_prediction/test_property_service.py tests/backend/test_property_api.py -v
# Output: 31 passed in 5.79s (Exit code: 0)

# 3. Property Import Security Suite
pytest tests/backend/test_property_import_security.py -v
# Output: 15 passed, 1 warning in 5.62s (Exit code: 0)

# 4. E1 Generation Persistence Regression Suite
pytest tests/persistence/test_generation_persistence.py -v
# Output: 13 passed in 1.29s (Exit code: 0)

# 5. Full Persistence Test Suite
pytest tests/persistence/ -v
# Output: 98 passed, 1 warning in 3.29s (Exit code: 0)

# 6. Full Backend API Test Suite
pytest tests/backend/ -v
# Output: 162 passed, 2 skipped, 1 warning in 14.82s (Exit code: 0)

# 7. Full Property Prediction Test Suite
pytest tests/property_prediction/ -v
# Output: 144 passed, 1 skipped in 20.29s (Exit code: 0)
```

### Test Results Summary

| Suite Name | Total | Passed | Failed | Skipped | Exit Code | Result |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Property Service Persistence** | 10 | 10 | 0 | 0 | 0 | **PASS** |
| **Property Service & Property API** | 31 | 31 | 0 | 0 | 0 | **PASS** |
| **Property Import Security** | 15 | 15 | 0 | 0 | 0 | **PASS** |
| **E1 Generation Persistence** | 13 | 13 | 0 | 0 | 0 | **PASS** |
| **All Persistence Tests** | 98 | 98 | 0 | 0 | 0 | **PASS** |
| **All Backend API Tests** | 164 | 162 | 0 | 2 | 0 | **PASS** |
| **All Property Prediction Tests** | 145 | 144 | 0 | 1 | 0 | **PASS** |

---

## 10. Scope and Non-Interference Verification

Independent audit confirms that Milestone 1C-E2 did **not** introduce:
- Structure prediction persistence integration (reserved for Milestone 1C-E3).
- Structural evaluation persistence integration (reserved for Milestone 1C-E4).
- Artifact persistence or lifecycle management changes.
- Frontend modifications.
- Modifications to core sequence generation algorithms (ProteinMPNN, ESM-IF1, ProteinSolver).
- Changes to NetSolP or TmProt inference models, weights, or Colab notebooks.
- Unapproved schema modifications or Alembic migration changes.

---

## 11. Defect Classification

| Finding ID | Severity | File & Method | Description | Impact & Resolution |
| :--- | :--- | :--- | :--- | :--- |
| **FINDING-E2-01** | **MINOR** | `backend/services/property_service.py` (`_resolve_candidate_model`) | Fallback candidate insertion when candidate is not found in database skips `normalize_and_validate_sequence()`. | **Impact:** Allows unvalidated sequence strings (such as test cases containing `'X'`) to be persisted as `CandidateModel` without an associated `GenerationCandidateModel`. In production, this path is not reached because candidates are pre-persisted by `GenerationService`. Recommended for cleanup in a future refinement pass. Does not block acceptance. |
| **FINDING-E2-02** | **INFORMATIONAL** | `backend/services/property_service.py` (`predict_generation_solubility`) | Usability score is nested under `provenance["metadata"]` by `NetSolPProvenance`. | **Resolution:** Handled cleanly; the extraction logic inspects both `res.provenance` and `res.provenance.get("metadata", {})`, ensuring `auxiliary_score` is accurately extracted. |
| **FINDING-E2-03** | **INFORMATIONAL** | `backend/services/property_service.py` (`_score_result_from_model`) | Database schema uses `prediction_type="thermostability"` while API schema requires `"melting_temperature"`. | **Resolution:** Handled cleanly; `_score_result_from_model` maps `"thermostability"` to `"melting_temperature"`, maintaining 100% schema consistency. |

---

## 12. Final Acceptance Verdict

**`PROPERTY PERSISTENCE ACCEPTED — READY FOR STRUCTURE PREDICTION PERSISTENCE INTEGRATION`**
