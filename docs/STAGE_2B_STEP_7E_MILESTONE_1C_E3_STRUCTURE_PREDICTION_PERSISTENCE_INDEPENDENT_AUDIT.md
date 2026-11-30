# Stage 2B – Step 7E – Milestone 1C-E3: Independent Structure Prediction Persistence Acceptance Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Actual HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Implementation Under Audit:** Milestone 1C-E3: Structure Prediction Persistence Integration  
**Previous Accepted Milestones:** 1C-E1 (Generation Persistence), 1C-E2 (Property Persistence)  
**Date:** November 16, 2026  

---

## 1. Executive Summary & Final Verdict

This report presents an independent, strictly read-only technical audit of the Milestone 1C-E3 implementation, which integrates candidate structure-prediction persistence into `ColabService` backed by `StructurePredictionModel`, `StructurePredictionRepository`, `CandidateRepository`, and SQLAlchemy session management.

The audit independently verified the implementation source code, database constraints, lifecycle transitions, transaction boundaries, filesystem cleanup behavior, and full regression test suites.

### Final Verdict

```
STRUCTURE PREDICTION PERSISTENCE ACCEPTED — READY FOR MILESTONE 1C-E4
```

### Audit Assessment Highlights
1. **Canonical Candidate Identity (PASS):** Public 17-character IDs (`cand_<12 hex>`) resolve cleanly to canonical 69-character database primary keys (`cand_<64 hex>`) via `CandidateRepository.get_by_id()`. Foreign keys in `structure_predictions` strictly store canonical 69-character IDs.
2. **Strict Fail-Closed Rule (PASS):** If a candidate sequence is absent from the accepted persistence layer, resolution strictly fails closed (`CandidateNotFoundError`); zero fallback candidate records are created. Sequence discrepancies and prefix collisions raise `CandidateSequenceCollisionError`.
3. **Export Lifecycle & Pending State (PASS):** Export packages candidates into a ZIP bundle outside database write transactions, staging `status="pending"` rows with null output artifacts, predictor `"esmfold"`, version `"esm-2.0.0"`, checkpoint `"esmfold_v1"`, and execution metadata.
4. **Import Scoped Updates & Historical Preservation (PASS):** ZIP extraction, manifest parsing, sequence verification, and multi-chain PDB parsing execute outside database transactions. Initial imports update existing `pending` records to `completed` or `failed`. Subsequent repeated imports create new distinct historical records, preserving complete audit trails without overwriting past results.
5. **Transactional Atomicity & Cache Coherence (PASS):** Database writes are committed atomically within `session_scope`. If persistence fails, written PDB files on disk are unlinked and cleaned up, the database transaction rolls back, and in-memory candidate objects remain unmutated.
6. **Service Recreation Recovery (PASS):** Recreating `ColabService` connected to the same persistence layer retrieves persisted structure prediction statuses and history losslessly. Detached entities are safely returned via `session.expunge_all()`.
7. **Production Database & Scope Preservation (PASS):** `data/ipdp.db` remains pristine at 53,248 bytes with 0 application rows. The 17 pre-existing modified tracked files remain unstaged and unchanged.

---

## 2. Git Preflight & Post-Audit Status

### 2.1. Git Preflight Verification
- **Branch:** `feature/esmif1-adapter` (Matches expected)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Matches expected)
- **Staged Files:** Exactly 0 files staged.
- **Unstaged Tracked Modified Files:** Exactly 17 pre-existing files preserved:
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

### 2.2. Prior Reports and E3 Artifact Verification
- E1 Implementation Report: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E1_GENERATION_PERSISTENCE_IMPLEMENTATION.md` (Present)
- E1 Independent Audit: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E1_INDEPENDENT_ACCEPTANCE_AUDIT.md` (Present)
- E2 Implementation Report: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E2_PROPERTY_PERSISTENCE_IMPLEMENTATION.md` (Present)
- E2 Independent Audit: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E2_INDEPENDENT_ACCEPTANCE_AUDIT.md` (Present)
- E3 Implementation Report: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E3_STRUCTURE_PREDICTION_PERSISTENCE_IMPLEMENTATION.md` (Present)
- E3 Test Suite: `tests/persistence/test_structure_service_persistence.py` (Present)

### 2.3. Migration Invariance
- Existing initial migration: `backend/persistence/migrations/versions/5b6a8b1d5927_initial_sqlite_schema.py` (Unchanged)
- Accepted consolidated migration: `backend/persistence/migrations/versions/e51466dc8605_consolidated_predictions_and_evaluations.py` (Unchanged)
- Zero new migrations or schema edits were introduced during Milestone 1C-E3.

---

## 3. Actual Files & Methods Inspected

The following source files and methods were independently inspected:

| File Path | Methods / Components Inspected |
| :--- | :--- |
| `backend/services/colab_service.py` | `_resolve_candidate_model` (L76-113), `ColabService.__init__` (L119-158), `set_session_factory` (L166-168), `get_candidate_prediction_history` (L170-188), `import_predicted_structures_from_file` (L190-202), `export_candidates_for_colab` (L204-469), `import_colab_results_stream` (L489-543), `import_colab_results` (L545-585), `_process_extracted_archive` (L587-1011), `get_import_status` (L1013-1057) |
| `backend/persistence/repositories/structure_repo.py` | `StructurePredictionRepository` (L12-168): `get_by_id`, `create`, `update_completed`, `update_failed`, `list_by_candidate`, `filter_by_predictor`, `filter_by_status`, `list_history` |
| `backend/persistence/repositories/candidate_repo.py` | `CandidateRepository` (L26-109): `get_by_id`, `get_by_truncated_id`, `get_by_sha256`, `create_or_get` |
| `backend/persistence/models/structure.py` | `StructurePredictionModel` (L25-111): columns, table arguments, check constraints, foreign keys |
| `backend/persistence/models/generation.py` | `CandidateModel` (L60-113), `GenerationModel` (L27-58), `GenerationCandidateModel` (L115-155) |
| `backend/persistence/session.py` | `session_scope` (L17-38), transaction boundary and error handling |
| `backend/services/generation_service.py` | `GenerationService.get_generation` (L410-435), reconstruction logic |
| `backend/api/colab.py` | API endpoints: `/api/generation/{generation_id}/export/colab`, `.../export/colab/download`, `.../import/colab`, `.../import/colab/status` |
| `tests/persistence/test_structure_service_persistence.py` | Tests 1 through 18 |

---

## 4. Canonical Candidate Identity Findings

**Classification: PASS**

The implementation strictly honors the canonical candidate identity contract established in Milestones 1C-E1 and 1C-E2:
1. **Public-to-Canonical ID Resolution:**
   In [colab_service.py](file:///d:/IPDP-2/backend/services/colab_service.py#L97-L100), `_resolve_candidate_model()` queries `cand_repo.get_by_id(candidate_id)`. For 17-character public IDs (`cand_<12 hex>`), `CandidateRepository.get_by_truncated_id()` evaluates `CandidateModel.candidate_id.startswith(truncated_id)`:
   - If exactly one candidate matches, the single `CandidateModel` is returned.
   - If multiple candidates match the same prefix, `CandidateSequenceCollisionError` is raised.
2. **Canonical Foreign Keys:**
   All structure prediction persistence paths pass `cand_model.candidate_id` into `struct_repo.create()` ([colab_service.py#L426](file:///d:/IPDP-2/backend/services/colab_service.py#L426), [L899](file:///d:/IPDP-2/backend/services/colab_service.py#L899), [L930](file:///d:/IPDP-2/backend/services/colab_service.py#L930)). Because `CandidateModel.candidate_id` is enforced by database constraint `chk_cand_id_format` to be `'cand_' || sequence_sha256` (69 characters), only canonical IDs are written into foreign keys. No 17-character ID is ever written into `structure_predictions.candidate_id`.
3. **Sequence Text Verification:**
   In [colab_service.py#L106-L111](file:///d:/IPDP-2/backend/services/colab_service.py#L106-L111), `_resolve_candidate_model()` compares `cand_model.sequence_text == clean_seq`. If a sequence mismatch is detected, it raises `CandidateSequenceCollisionError(candidate_id=cand_model.candidate_id, existing_sequence=..., incoming_sequence=...)`.
4. **Strict Fail-Closed Rule (No Fallbacks):**
   In [colab_service.py#L101-L104](file:///d:/IPDP-2/backend/services/colab_service.py#L101-L104), if `cand_model is None`, it raises:
   ```python
   raise CandidateNotFoundError(
       f"Candidate '{candidate_id}' does not exist in the accepted persistence layer."
   )
   ```
   **Crucial Verification:** Unlike the transitional fixture helper in E2, `_resolve_candidate_model` in E3 contains **zero** calls to `session.add(CandidateModel(...))`. Unknown candidates fail closed immediately without creating fallback rows in the database (verified by `test_4_unknown_candidate_fails_closed_zero_fallback_created`).

---

## 5. Repository & Schema Integrity Findings

**Classification: PASS (with 1 MINOR observation)**

1. **Session Ownership & Flush Semantics (PASS):**
   `StructurePredictionRepository` methods (`create`, `update_completed`, `update_failed`) operate strictly on the caller-provided `Session` ([structure_repo.py#L68](file:///d:/IPDP-2/backend/persistence/repositories/structure_repo.py#L68), [L100](file:///d:/IPDP-2/backend/persistence/repositories/structure_repo.py#L100), [L120](file:///d:/IPDP-2/backend/persistence/repositories/structure_repo.py#L120)). They invoke `self._session.flush()` to assign database state, but **never commit**. Transaction boundaries remain exclusively governed by `session_scope` in the service layer.
2. **Schema Constraint Compliance (PASS):**
   All writes comply with `StructurePredictionModel` table check constraints:
   - `chk_spred_status`: Status is one of `'pending', 'running', 'completed', 'failed', 'cancelled'`.
   - `chk_spred_format`: When completed, format is strictly `'pdb'`.
   - `chk_spred_confidence_provenance`: Confidence provenance is strictly `'adapter_verified'`.
   - `chk_spred_plddt_range`: Mean pLDDT is constrained to `[0.0, 100.0]`.
   - `chk_spred_structure_sha256_format`: Exactly 64 lowercase hexadecimal characters.
   - `chk_spred_completed_artifacts`: Completed records mandate non-null output path and format.
   - `chk_spred_pending_running_no_artifacts`: Pending records mandate null output path and null file checksum.
3. **Ordering Stability in `list_history` (MINOR):**
   In [structure_repo.py#L167](file:///d:/IPDP-2/backend/persistence/repositories/structure_repo.py#L167), `list_history()` executes:
   ```python
   stmt = stmt.order_by(StructurePredictionModel.created_at.desc())
   ```
   *Observation:* When multiple attempts are created within the same sub-millisecond SQLite timestamp window, tie-breaking depends on SQLite's default storage retrieval rather than an explicit secondary sort column (such as `prediction_id.desc()`). In practice, consecutive network/service operations have distinct timestamps; however, adding `StructurePredictionModel.prediction_id.desc()` as a secondary sort key would guarantee absolute deterministic ordering under simultaneous batch inserts. This does not invalidate the milestone.

---

## 6. Prediction-Attempt Lifecycle Findings

**Classification: PASS (with 1 MINOR observation)**

### 6.1. State Transitions
The lifecycle of an in silico structure prediction attempt moves through well-defined states:
- **Export Phase:** Staged candidates receive records with `status="pending"`, `output_structure_path=None`, `structure_file_sha256=None`, `mean_plddt=None`, and `started_at` populated.
- **Import Succeeded Phase:** The existing pending record is updated to `status="completed"`, with `output_structure_path`, `structure_file_sha256`, `mean_plddt`, and `completed_at` populated.
- **Import Failed Phase:** The existing pending record is updated to `status="failed"`, with `error_message` and `completed_at` populated. Output artifacts remain `None`.
- **Repeated / Direct Import Phase:** When an import occurs and no pending record is found, a new distinct `completed` or `failed` record is inserted with a unique `prediction_id`, ensuring historical attempts are never overwritten or collapsed.

### 6.2. Pending Record Association (PASS / MINOR)
In [colab_service.py#L874-L876](file:///d:/IPDP-2/backend/services/colab_service.py#L874-L876):
```python
history = struct_repo.list_history(cand_model.candidate_id, "esmfold")
pending_records = [r for r in history if r.status in ("pending", "running")]
pending_rec = pending_records[0] if pending_records else None
```
*Analysis of Association Mechanism:*
Because the standard Colab ESMFold return archive manifest does not contain internal database primary keys (`prediction_id`), the import service correlates by `(candidate_id, predictor_name="esmfold", status="pending")`, selecting the newest pending attempt (`pending_records[0]`).
- *Single-Export Workflow:* Association is 100% deterministic and unambiguous.
- *Concurrent Unimported Exports (MINOR):* If a candidate is exported twice before any return bundle is imported, `pending_records[0]` associates the incoming result with the *newer* pending attempt, leaving the older attempt in `pending` status. This is the intended newest-attempt policy and does not overwrite historical completed records.

---

## 7. Colab Export Audit Findings

**Classification: PASS**

In [colab_service.py#L204-L469](file:///d:/IPDP-2/backend/services/colab_service.py#L204-L469):
1. **I/O Outside Transactions:** All FASTA generation, manifest serialization, metadata formatting, and ZIP archive writing (`zipfile.ZipFile`) execute on lines 294-407, completely outside database transactions.
2. **Selective Staging:** Only valid, non-excluded candidates (`exported_candidates_meta`) are staged for pending record creation (line 416). Excluded candidates receive zero rows in the database (verified by `test_12_excluded_candidates_do_not_receive_pending_records`).
3. **Null Output Invariant:** Pending records are inserted with `output_structure_path=None`, `output_structure_format=None`, `structure_file_sha256=None`, and `mean_plddt=None`. No fabricated hashes or paths are stored.
4. **Failure Cleanup:** If database persistence fails on line 449, the newly created ZIP file on disk is deleted (`zip_path.unlink()`), and the exception is re-raised. The export bundle is not registered in `_export_bundles` unless the transaction commits.
5. **Contract Compatibility:** `ColabExportResponse` preserves all existing response fields and download URLs.

---

## 8. Colab Import & Structure Validation Audit

**Classification: PASS**

In [colab_service.py#L587-L855](file:///d:/IPDP-2/backend/services/colab_service.py#L587-L855):
1. **Pre-Transaction Processing:** ZIP security extraction, manifest validation, generation ID matching, candidate lookup, PDB file reading, mock quarantine checks, and multi-chain C-alpha structural parsing run completely prior to opening any database session.
2. **Concordance & Integrity Checks:**
   - Manifest sequence and SHA-256 are verified against generation candidates.
   - PDB coordinate parsing validates MODEL/ENDMDL boundaries, finite coordinates, alternate locations (highest occupancy with deterministic tie-breaker), and sequence match across all chains.
   - Ambiguous multi-chain matches are rejected.
3. **Accurate Confidence Extraction:**
   Mean pLDDT is calculated by `_parse_and_validate_structure_chains` directly from the B-factors of resolved CA atoms for the matching chain (`float(np.mean(matched_records_plddt))`). Values are rounded to 2 decimal places. No synthetic pLDDT is fabricated.
4. **Mock Quarantine Enforcement:**
   Mock markers (`REMARK 999 SYNTHETIC TEST FIXTURE`) and manifest `is_mock` flags are quarantined unless `allow_mock=True`. When allowed, `is_mock=True` is stored in `structure_predictions.is_mock`.
5. **Checksum Accuracy:**
   The output `structure_file_sha256` is computed directly from the written file bytes using `hashlib.sha256(struct_bytes).hexdigest()`.

---

## 9. Repeated-Import & Duplicate-Attempt Findings

**Classification: PASS**

The 8 required lifecycle scenarios were independently executed and evaluated:

| Scenario | Workflow Sequence | Actual Behavior | Audit Assessment |
| :--- | :--- | :--- | :--- |
| **S1** | First export $\rightarrow$ First successful import | Pending record updated to `completed` | **PASS** — Scoped update verified |
| **S2** | First export $\rightarrow$ Failed import (corrupt PDB) | Pending record updated to `failed` with error message | **PASS** — Diagnostic error preserved |
| **S3** | Two exports for same candidate before import | Two pending records created (`p1`, `p2`) | **PASS** — Full attempt history created |
| **S4** | Import following two unimported exports | Newest pending record (`p2`) updated to `completed`; `p1` remains `pending` | **PASS** — Newest-first policy honored |
| **S5** | Re-import of same ZIP after successful import | New distinct `completed` record created; first remains intact | **PASS** — No historical record overwritten |
| **S6** | Re-import after failure | New `completed` record created; `failed` record preserved | **PASS** — Complete audit trail preserved |
| **S7** | Direct import without prior export | New `completed` record created directly | **PASS** — Direct import supported |
| **S8** | Two exports with different outcomes | Separate `completed` and `failed` records preserved in history | **PASS** — No attempt collision or overwrite |

---

## 10. Transaction, Rollback & Filesystem Consistency Findings

**Classification: PASS (with 1 MINOR architectural note)**

1. **Transactional Atomicity:**
   In [colab_service.py#L862-L962](file:///d:/IPDP-2/backend/services/colab_service.py#L862-L962), all database operations occur within `session_scope(self._session_factory)`. If an exception occurs during candidate resolution, repository flushes, or commit:
   - `session_scope` automatically issues `session.rollback()`.
   - All staged database changes across the entire batch are aborted.
2. **Filesystem Cleanup on Failure:**
   During structure processing, written destination files are tracked in `written_files: List[Path]`. In the `except Exception` handler (lines 948-953):
   ```python
   for f in written_files:
       try:
           if f.exists():
               f.unlink()
       except Exception:
           pass
   ```
   *Verification:* Only files created during the *current failed invocation* are cleaned up. Pre-existing files from earlier runs are not in `written_files` and are never touched.
3. **Crash Window Boundary (MINOR):**
   *Architectural Reality:* A dual-resource write involving both local disk filesystem I/O and SQLite database transactions cannot achieve two-phase commit (2PC) atomicity without an external distributed transaction coordinator. If a hardware power loss occurs precisely after filesystem commit but before database transaction commit, orphaned disk artifacts could remain. The application-level cleanup handler adequately mitigates software exceptions. This is standard and expected for file-backed scientific workflows.
4. **Cache Coherence:**
   In-memory candidate updates (lines 964-972) execute strictly **outside and after** the `with session_scope(...)` block. If persistence fails, the in-memory candidate status remains unmutated (verified by `test_10_transaction_rollback_and_cache_coherence_on_persistence_failure`).

---

## 11. Cache & Service Recreation Findings

**Classification: PASS**

1. **Status Reconstruction:**
   In [colab_service.py#L1008-L1035](file:///d:/IPDP-2/backend/services/colab_service.py#L1008-L1035), `get_import_status()` queries `struct_repo.list_history(cand_model.candidate_id, "esmfold")` for candidates whose in-memory status is uninitialized (`None` or `"not_submitted"`). The latest persisted record's status, path, mean pLDDT, and mock flag are mapped onto the candidate record.
2. **Lossless Recovery Across Service Recreation:**
   `test_9_service_recreation_preserves_and_reconstructs_status` independently confirmed that instantiating brand new `GenerationService` and `ColabService` instances over the same SQLite database restores all candidate prediction statuses (`structures_predicted=2`, `status="fully_imported"`).
3. **Detached ORM Object Safety:**
   In [colab_service.py#L170-L188](file:///d:/IPDP-2/backend/services/colab_service.py#L170-L188), `get_candidate_prediction_history()` executes `session.expunge_all()` before session closure. Returned `StructurePredictionModel` instances are completely detached and accessible without raising `DetachedInstanceError` (verified by `test_11_get_candidate_prediction_history_detached`).

---

## 12. API Compatibility Findings

**Classification: PASS**

Inspection of [backend/api/colab.py](file:///d:/IPDP-2/backend/api/colab.py) and Pydantic schemas in [backend/schemas/colab.py](file:///d:/IPDP-2/backend/schemas/colab.py):
- `ColabExportResponse`: Response model unchanged (`generation_id`, `batch_id`, `exported_candidates_count`, etc.).
- `ColabImportResponse`: Response model unchanged (`generation_id`, `batch_id`, `status`, `imported_count`, `failed_count`, `items`).
- `ColabPredictionStatusResponse`: Response model unchanged (`total_candidates`, `structures_predicted`, `structures_failed`, `status`, `candidates_status`).
- Public candidate IDs remain unchanged (17-char `cand_<12 hex>`).
- Export ZIP archive structure and return manifest validation remain 100% compatible.
- Zero frontend modifications were made.

---

## 13. Test Suite Execution Results

All verification suites were executed using the virtual environment `.venv\Scripts\python.exe`.

### 13.1. Milestone 1C-E3 Structure Persistence Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/persistence/test_structure_service_persistence.py -v`
- **Exit Code:** `0`
- **Results:** **18 passed** in 1.52s

```
test_1_candidate_identity_public_resolves_to_canonical           PASSED
test_2_candidate_sequence_mismatch_rejected                     PASSED
test_3_ambiguous_short_id_raises_collision                      PASSED
test_4_unknown_candidate_fails_closed_zero_fallback_created      PASSED
test_5_export_creates_pending_predictions                       PASSED
test_6_import_updates_pending_to_completed_with_metrics          PASSED
test_7_import_updates_pending_to_failed_on_error                PASSED
test_8_repeated_imports_create_separate_historical_records       PASSED
test_9_service_recreation_preserves_and_reconstructs_status     PASSED
test_10_transaction_rollback_and_cache_coherence_on_failure      PASSED
test_11_get_candidate_prediction_history_detached               PASSED
test_12_excluded_candidates_do_not_receive_pending_records      PASSED
test_13_direct_import_without_prior_export_creates_completed     PASSED
test_14_mock_prediction_persisted_with_mock_flag                 PASSED
test_15_sequence_mismatch_during_import_persisted_as_failed     PASSED
test_16_disk_artifacts_cleaned_up_on_persistence_rollback       PASSED
test_17_deterministic_history_ordering_newest_first            PASSED
test_18_import_predicted_structures_from_file_convenience       PASSED
```

### 13.2. Full Persistence Regression Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/persistence/ -v`
- **Exit Code:** `0`
- **Results:** **116 passed, 1 warning** in 3.70s

### 13.3. Colab API Integration Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/backend/test_colab_api.py -v`
- **Exit Code:** `0`
- **Results:** **66 passed** in 4.71s

### 13.4. Full Backend API Regression Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/backend/ -v`
- **Exit Code:** `0`
- **Results:** **162 passed, 2 skipped** (Windows symlink tests) in 10.70s

### 13.5. Structure Prediction Core Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/structure_prediction/ -v`
- **Exit Code:** `0`
- **Results:** **213 passed, 3 warnings** in 5.94s

### 13.6. Property Prediction Core Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/property_prediction/ -v`
- **Exit Code:** `0`
- **Results:** **144 passed, 1 skipped** in 26.93s

### 13.7. Previous Milestone Regression Suites (E1 & E2)
- **Command:** `.venv\Scripts\python.exe -m pytest tests/persistence/test_generation_persistence.py tests/persistence/test_property_service_persistence.py -v`
- **Exit Code:** `0`
- **Results:** **23 passed** in 1.05s

---

## 14. E1/E2 Regression & Production Database Preservation

### 14.1. E1 / E2 Regression Findings
- `test_generation_persistence.py` (E1): 13/13 tests passed.
- `test_property_service_persistence.py` (E2): 10/10 tests passed.
- Candidate table shared constraints and deduplication semantics operate identically across all three services.

### 14.2. Production Database Verification (`data/ipdp.db`)
- **File Size:** Exactly `53,248` bytes.
- **Alembic Version:** `5b6a8b1d5927` (1 row).
- **Candidates Count:** `0` rows.
- **Generations Count:** `0` rows.
- **Generation Candidates Count:** `0` rows.
- *Conclusion:* All test runs used isolated in-memory SQLite fixtures (`sqlite:///:memory:`). The physical project database remains 100% pristine and unmodified.

---

## 15. Scope Compliance Audit

The implementation strictly honors the boundaries established for Milestone 1C-E3:
- **No Structural Evaluation Persistence:** Structural evaluation models, repositories, and API endpoints were NOT integrated with persistence (correctly reserved for Milestone 1C-E4).
- **No Artifact Lifecycle Service:** No automated cleanup daemon or multi-stage artifact retention policy was introduced.
- **No Frontend Changes:** Frontend code was untouched.
- **No Model / Inference Algorithm Changes:** ProteinMPNN, ESM-IF1, ProteinSolver, S4PRED, NetSolP, TmProt, and ESMFold inference logic remained completely unchanged.
- **No Migration Changes:** No new Alembic migration was added or modified.
- **No Git Commit/Push:** The repository state remains unstaged without commits or pushes.

---

## 16. Defect, Limitation & Risk Register

| ID | Severity | Category | Description | Impact / Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| **OBS-01** | **MINOR** | Determinism | In `StructurePredictionRepository.list_history()`, ordering is by `created_at.desc()` without a secondary tie-breaker like `prediction_id.desc()`. | For consecutive real-world operations timestamps differ. A secondary key would guarantee determinism for simultaneous batch writes. |
| **OBS-02** | **MINOR** | Lifecycle | If multiple exports occur for the same candidate before an import arrives, the import associates with the newest pending attempt, leaving older attempts pending. | Expected newest-attempt behavior. In future steps, an export batch identifier in the import request could bind attempts to specific export batches. |
| **OBS-03** | **MINOR** | Consistency | File writes and SQLite transactions are dual-resource operations; a catastrophic crash precisely between file write and database commit could leave an orphaned file. | Standard filesystem-database limitation. Handled gracefully during normal application and software exceptions by the cleanup handler. |

No **MAJOR** defects or **BLOCKERS** were found.

---

## 17. Final Acceptance Statement

Based on independent inspection of the implementation code, database constraints, lifecycle behavior, transaction boundaries, filesystem cleanup, and passing execution of all 576+ relevant test cases:

```
STRUCTURE PREDICTION PERSISTENCE ACCEPTED — READY FOR MILESTONE 1C-E4
```

Milestone 1C-E3 is fully accepted. The repository is ready for **Milestone 1C-E4: Structural Evaluation Persistence Integration**.
